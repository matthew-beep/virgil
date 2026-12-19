"""Talking to Monid: start a run, wait for it if it's async, and turn every way it
can end into a RunResult or one typed error. See docs/specs/research-sources.md,
Milestone 2 §1, and the spike's findings.

Monid mirrors a provider's HTTP status as its own (a Reddit 404 arrives as an
HTTP 404 whose body is a COMPLETED run), so a run-shaped body is read by its run
`status` first. Only a body that isn't a run (Monid's own error) is read by HTTP
status.

Nothing here touches the ledger, cache or budget: the tools do that around it.
"""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings

BASE_URL = "https://api.monid.ai"
# Free runs took 2.6–7.3 s in the spike; a sync run can take up to Monid's own
# time budget, after which it answers 408.
TIMEOUT_S = 90
# A 202 run is polled this often, for this long (the spike's limits).
POLL_EVERY_S = 2.0
POLL_FOR_S = 60.0

RUN_STATUSES = {"READY", "RUNNING", "STOPPING", "COMPLETED", "FAILED", "BLOCKED", "STOPPED", "TIMED_OUT"}
TERMINAL = {"COMPLETED", "FAILED", "BLOCKED", "STOPPED", "TIMED_OUT"}
# Monid's tag rule: 1–128 printable ASCII, no '#', no space at either end.
_TAG = re.compile(r"^[\x21-\x22\x24-\x7e](?:[\x20-\x22\x24-\x7e]{0,126}[\x21-\x22\x24-\x7e])?$")
# billing.reportedCost units, in micro-dollars.
_MICRO_PER_UNIT = {"MICRO_DOLLAR": 1, "CENT": 10_000, "DOLLAR": 1_000_000}


@dataclass(frozen=True)
class RunResult:
    """A run the provider answered. `empty`: it answered with nothing (a 404,
    or no records), which the free tier doesn't count."""

    output: Any
    empty: bool
    run_id: str | None
    provider_http_status: int | None
    # None when Monid didn't say.
    cost_micro_usd: int | None
    # Records in the output: list items, or 1 for a single object.
    result_count: int
    latency_ms: int


class MonidError(Exception):
    """A run that produced no usable answer. Carries what the ledger records."""

    def __init__(
        self,
        message: str,
        *,
        run_id: str | None = None,
        http_status: int | None = None,
        provider_http_status: int | None = None,
        error_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.run_id = run_id
        self.http_status = http_status
        self.provider_http_status = provider_http_status
        self.error_code = error_code


class ProviderError(MonidError):
    """The run completed, but the provider answered 429, 5xx or another non-404 error."""


class RateLimited(MonidError):
    """Monid said 429. Wait `retry_after` seconds (None: it didn't say)."""

    def __init__(self, message: str, *, retry_after: float | None, **kw: Any) -> None:
        super().__init__(message, **kw)
        self.retry_after = retry_after


class CostCeilingExceeded(MonidError):
    """The run would cost more than maxCost. Nothing was charged."""


class BudgetBlocked(MonidError):
    """A workspace control (budget, run cap, wallet balance) blocked the run."""

    def __init__(self, message: str, *, reason: str, **kw: Any) -> None:
        super().__init__(message, **kw)
        self.reason = reason


class WalletEmpty(MonidError):
    """Monid said 402: the wallet can't cover the run."""


class MonidUnavailable(MonidError):
    """Monid failed, timed out, or couldn't be reached."""


class MonidRequestError(MonidError):
    """Monid refused the request itself: a bad key, bad input, a retired endpoint."""


class MonidClient:
    def __init__(
        self,
        api_key: str,
        *,
        http: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        poll_every_s: float = POLL_EVERY_S,
        poll_for_s: float = POLL_FOR_S,
    ) -> None:
        self._key = api_key
        self._http = http or httpx.AsyncClient(base_url=BASE_URL, timeout=TIMEOUT_S)
        self._sleep = sleep
        self._poll_every_s = poll_every_s
        self._poll_for_s = poll_for_s

    async def aclose(self) -> None:
        await self._http.aclose()

    async def run(
        self,
        provider: str,
        endpoint: str,
        input: dict[str, Any],
        *,
        max_cost: float = 0,
        tag: str,
        idempotency_key: str,
    ) -> RunResult:
        """Run an endpoint and wait for it. Raises a MonidError subclass for
        anything but an answer."""
        if not _TAG.match(tag):
            raise ValueError(f"tag must be 1–128 printable ASCII without '#' or edge spaces: {tag!r}")
        started = time.perf_counter()
        body = {"provider": provider, "endpoint": endpoint, "input": input, "maxCost": max_cost, "tag": tag}
        resp = await self._request("POST", "/v1/run", json=body, headers={"idempotency-key": idempotency_key})
        data = _json(resp)
        if resp.status_code == 202 and isinstance(data, dict) and data.get("runId"):
            data = await self._poll(data["runId"])
            return self._outcome(200, data, started)
        return self._outcome(resp.status_code, data, started, retry_after=resp.headers.get("Retry-After"))

    async def get_run(self, run_id: str) -> dict[str, Any]:
        """A run's current state, as Monid gives it."""
        resp = await self._request("GET", f"/v1/runs/{run_id}")
        data = _json(resp)
        if resp.status_code != 200 or not _is_run(data):
            self._raise_error(resp.status_code, data, resp.headers.get("Retry-After"), run_id=run_id)
        return data

    async def _poll(self, run_id: str) -> dict[str, Any]:
        waited = 0.0
        while waited < self._poll_for_s:
            await self._sleep(self._poll_every_s)
            waited += self._poll_every_s
            data = await self.get_run(run_id)
            if data.get("status") in TERMINAL:
                return data
        raise MonidUnavailable(f"run still not finished after {self._poll_for_s:.0f}s", run_id=run_id)

    async def _request(self, method: str, path: str, **kw: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._key}", **kw.pop("headers", {})}
        try:
            return await self._http.request(method, path, headers=headers, **kw)
        except httpx.HTTPError as exc:
            raise MonidUnavailable(f"couldn't reach Monid ({type(exc).__name__})") from None

    def _outcome(self, http_status: int, data: Any, started: float, retry_after: str | None = None) -> RunResult:
        if not _is_run(data):
            self._raise_error(http_status, data, retry_after)
        run_id = data.get("runId")
        status = data["status"]
        provider_status = (data.get("providerResponse") or {}).get("httpStatus")
        ids = {"run_id": run_id, "http_status": http_status, "provider_http_status": provider_status}
        if status == "BLOCKED":
            reason = str(data.get("reason") or "a workspace control blocked the run")
            raise BudgetBlocked(f"blocked: {reason}", reason=reason, **ids)
        if status != "COMPLETED":
            raise MonidUnavailable(f"run ended {status}", **ids)

        output = data.get("output")
        if provider_status == 404:
            empty, count = True, 0
        elif provider_status is not None and not 200 <= provider_status < 300:
            raise ProviderError(f"provider answered {provider_status}", **ids)
        else:
            count = _count(output)
            empty = count == 0
        return RunResult(
            output=output,
            empty=empty,
            run_id=run_id,
            provider_http_status=provider_status,
            cost_micro_usd=_cost(data),
            result_count=count,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )

    def _raise_error(self, http_status: int, data: Any, retry_after: str | None, run_id: str | None = None) -> None:
        """Monid's own error body (not a run), by HTTP status."""
        code = data.get("errorCode") if isinstance(data, dict) else None
        message = str(data.get("message") if isinstance(data, dict) else "") or f"HTTP {http_status}"
        if self._key:
            message = message.replace(self._key, "[key]")
        message = message[:300]
        kw = {"run_id": run_id, "http_status": http_status, "error_code": code}
        if http_status == 429:
            raise RateLimited(f"rate limited: {message}", retry_after=_seconds(retry_after), **kw)
        if code == "MAX_COST_EXCEEDED":
            raise CostCeilingExceeded(f"over maxCost: {message}", **kw)
        if http_status == 402:
            raise WalletEmpty(f"wallet can't cover the run: {message}", **kw)
        if http_status == 408 or http_status >= 500:
            raise MonidUnavailable(f"Monid unavailable (HTTP {http_status}): {message}", **kw)
        raise MonidRequestError(f"Monid refused the request (HTTP {http_status}, {code}): {message}", **kw)


def _json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return None


def _is_run(data: Any) -> bool:
    return isinstance(data, dict) and data.get("status") in RUN_STATUSES and "runId" in data


def _count(output: Any) -> int:
    """Records in an output: a list's length, a wrapper's longest list of
    records, or 1 for a dict that is itself the record. Nothing, or a wrapper
    with only empty lists, is 0.

    A record can hold lists of its own (a video's `hashtags`, a transcript's
    `segments`), possibly empty, so a dict with an id or some text is one
    record whatever its lists hold."""
    if output is None:
        return 0
    if isinstance(output, list):
        return len(output)
    if isinstance(output, dict):
        if not output:
            return 0
        text = output.get("text")
        if output.get("id") or (isinstance(text, str) and text.strip()):
            return 1
        lists = [v for v in output.values() if isinstance(v, list)]
        if lists:
            return max(len(v) for v in lists)
        return 1
    return 1 if output else 0


def _cost(data: dict) -> int | None:
    reported = (data.get("billing") or {}).get("reportedCost") or data.get("cost")
    if not isinstance(reported, dict):
        return None
    per_unit = _MICRO_PER_UNIT.get(str(reported.get("unit")))
    value = reported.get("value")
    if per_unit is None or not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return round(value * per_unit)


def _seconds(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def ledger_fields(outcome: RunResult | MonidError) -> dict[str, Any]:
    """A run's outcome as provider_calls columns (app/provider_calls.py record()).
    The caller adds provider, endpoint, input_hash, latency and cache_hit."""
    if isinstance(outcome, RunResult):
        return {
            "status": "empty" if outcome.empty else "ok",
            "external_id": outcome.run_id,
            "provider_http_status": outcome.provider_http_status,
            "cost_micro_usd": outcome.cost_micro_usd,
            "usage": {"results": outcome.result_count},
            "error": None,
        }
    if isinstance(outcome, RateLimited):
        status = "rate_limited"
    elif isinstance(outcome, (BudgetBlocked, CostCeilingExceeded, WalletEmpty)):
        status = "blocked"
    else:
        status = "error"
    return {
        "status": status,
        "external_id": outcome.run_id,
        "provider_http_status": outcome.provider_http_status,
        # A run that didn't answer isn't charged (Monid bills provider errors,
        # timeouts and blocks at 0), but it didn't say so: unknown.
        "cost_micro_usd": None,
        "usage": {},
        "error": str(outcome),
    }


_client: MonidClient | None = None


def get_client() -> MonidClient | None:
    """One client for every tool call, so connections are reused. None when
    MONID_API_KEY isn't set: the tools then say the sources aren't set up."""
    global _client
    if _client is None:
        key = get_settings().monid_api_key.strip()
        if not key:
            return None
        _client = MonidClient(key)
    return _client


async def close() -> None:
    """Close the shared Monid client. Called from main.py's lifespan."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
