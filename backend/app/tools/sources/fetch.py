"""What every source tool goes through to get items, and the helpers that keep
its result in parts. See docs/specs/research-sources.md, Milestone 2 §6.

monid_fetch is the one way a tool calls Monid: cache, then the budget gate,
then the client, then the adapter, and only then the cache write, with exactly
one provider_calls row per call (a cache hit included). A tool gets back items, a Refused it shows the model as
a status, or an exception that fails the tool the usual way.

A tool's result has to fit the agent loop's cap on one result
(MAX_RESULT_CHARS in app/agents/base.py, counted as JSON), or the loop cuts it
mid-JSON. text_part and items_part hand back one part that fits, and say how to
ask for the next; the next part comes from the cache, so paging is free.
"""

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app import budget, fetch_cache, provider_calls, request_context
from app.tools.sources import monid
from app.tools.sources.adapters import MONID_ADAPTERS, PROVIDER
from app.tools.sources.items import Author, SourceItem

# Monid's slug for its free endpoints.
FREE_PROVIDER = "sft"

# Under the loop's 9,000, leaving room for the cite_as it adds.
RESULT_MAX_CHARS = 8500
# A text part's first try; shrunk when JSON escaping makes it too big.
TEXT_PART_CHARS = 6000
# Most of a result a reader's own details (title, post text, caption...) may
# take, as JSON, so a part of the comments or transcript still fits beside them.
HEAD_MAX_CHARS = 4000
# Room kept for the "more" note while filling a part with items.
_MORE_ROOM = 150


class SourceError(Exception):
    """A source tool can't answer: not set up, nothing there, a bad start."""


@dataclass(frozen=True)
class Fetched:
    items: list[SourceItem]
    # Answered from the fetch cache, not by Monid.
    cached: bool


@dataclass(frozen=True)
class Refused:
    """Not called: our gate or Monid's own throttle said no."""

    # 'monid_hourly', 'monid_daily' (our gate) or 'monid_rate_limit' (Monid's 429).
    limit: str
    resets_at: datetime | None

    def content(self) -> dict[str, Any]:
        """What the model sees: a status, not an error, with nothing to cite."""
        return {"status": "quota_exhausted", "limit": self.limit, "resets_at": _iso(self.resets_at), "note": self.note()}

    def note(self) -> str:
        until = f" until {_iso(self.resets_at)}" if self.resets_at else " for now"
        return f"Not read: the free quota for Reddit, YouTube and TikTok is used up{until}."


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(when: datetime | None) -> str | None:
    return when.isoformat() if when else None


async def monid_fetch(endpoint: str, body: dict[str, Any], *, resource_key: str | None = None) -> Fetched | Refused:
    """One of Monid's free endpoints, as items. Raises SourceError when Monid
    isn't set up, and the client's MonidError when a call fails (after
    recording it)."""
    input = {"body": body}
    hash_ = provider_calls.input_hash(PROVIDER, endpoint, input)
    adapter = MONID_ADAPTERS[endpoint]
    started = time.perf_counter()
    row = {"provider": PROVIDER, "endpoint": endpoint, "input_hash": hash_, "cache_hit": False}

    def elapsed() -> int:
        return round((time.perf_counter() - started) * 1000)

    if (hit := await fetch_cache.get(PROVIDER, endpoint, hash_)) is not None:
        items = [] if hit.empty else adapter(hit.output, run_id=hit.external_id, fetched_at=hit.fetched_at)
        await provider_calls.record(
            **{**row, "cache_hit": True}, status="empty" if hit.empty else "ok", latency_ms=elapsed(),
            external_id=hit.external_id, cost_micro_usd=0, usage={"results": len(items)},
        )
        return Fetched(items, cached=True)

    client = monid.get_client()
    if client is None:
        raise SourceError("Reddit, YouTube and TikTok sources aren't set up (no MONID_API_KEY)")

    decision = await budget.check_monid()
    if not decision.allowed:
        await provider_calls.record(
            **row, status="quota_exhausted", latency_ms=elapsed(),
            usage={"limit": decision.reason, "used": decision.used},
        )
        return Refused(limit=decision.reason or "monid", resets_at=decision.resets_at)

    now = _now()
    try:
        result = await client.run(
            FREE_PROVIDER, endpoint, input,
            max_cost=0,
            # The job's id groups its calls in Monid's dashboard too.
            tag=request_context.job_id.get() or "chat",
            # Per day, not just per call: Monid remembers a key for 7 days and
            # would hand back that old run instead of fetching again.
            idempotency_key=hashlib.sha256(f"{hash_}:{now.date().isoformat()}".encode()).hexdigest(),
        )
    except monid.MonidError as exc:
        await provider_calls.record(**row, **monid.ledger_fields(exc), latency_ms=elapsed())
        if isinstance(exc, monid.RateLimited):
            lifts = now + timedelta(seconds=exc.retry_after) if exc.retry_after is not None else None
            return Refused(limit="monid_rate_limit", resets_at=lifts)
        raise

    # Read the answer before keeping it: one the adapter can't read is
    # recorded as an error and not cached, so the next call asks again.
    try:
        items = [] if result.empty else adapter(result.output, run_id=result.run_id, fetched_at=now)
    except Exception as exc:
        await provider_calls.record(
            **{
                **row, **monid.ledger_fields(result),
                "status": "error", "error": f"unreadable answer: {type(exc).__name__}: {exc}"[:300],
            },
            latency_ms=elapsed(),
        )
        raise SourceError(f"Monid's answer from {endpoint} couldn't be read") from exc
    await fetch_cache.put(
        PROVIDER, endpoint, hash_,
        output=result.output, empty=result.empty, resource_key=resource_key, external_id=result.run_id,
    )
    await provider_calls.record(**row, **monid.ledger_fields(result), latency_ms=elapsed())
    return Fetched(items, cached=False)


# ---------------------------------------------------------------- results for the model


def size(result: dict[str, Any]) -> int:
    """A result's length the way the agent loop measures it."""
    return len(json.dumps(result, default=str))


def clip(text: str | None, chars: int) -> str:
    text = text or ""
    return text if len(text) <= chars else text[: chars - 1] + "…"


def fit(out: dict[str, Any], key: str, max_chars: int) -> dict[str, Any]:
    """Shorten the text at out[key] until `out` takes at most `max_chars` of
    JSON. Escaping counts: an emoji is 12 characters of JSON, so a short
    caption full of them can still be too big. Changes `out` and returns it."""
    while size(out) > max_chars and out.get(key):
        text = out[key]
        as_json = size(text) - 2  # without the quotes
        room = as_json - (size(out) - max_chars)
        # The characters that make `room` characters of JSON, if the text
        # escapes evenly; the loop catches it when it doesn't.
        keep = int(len(text) * room / as_json) - 1
        out[key] = clip(text, keep) if keep > 1 else ""
    return out


def day(when: datetime | None) -> str | None:
    return when.date().isoformat() if when else None


def handle(author: Author | None) -> str | None:
    return author.handle if author else None


def cite(result: dict[str, Any]) -> dict[str, Any] | None:
    """A reader's citation: the thread or video its result is about. None for a
    refusal, which read nothing."""
    if not result.get("url"):
        return None
    return {"url": result["url"], "title": result.get("title"), "date": result.get("date")}


def _break(text: str, start: int, end: int) -> int:
    """Where a part ending near `end` should stop: after a sentence, else a
    line, else a word, in the part's second half; else at `end`."""
    if end >= len(text):
        return len(text)
    floor = start + (end - start) // 2
    for sep in (". ", "\n", " "):
        cut = text.rfind(sep, floor, end)
        if cut != -1:
            return cut + len(sep)
    return end


def text_part(head: dict[str, Any], key: str, text: str, start: int, what: str) -> dict[str, Any]:
    """`head` plus one part of `text` under `key`, from `start`, that fits."""
    total = len(text)
    if start and start >= total:
        raise SourceError(f"start={start} is past the end of the {what} ({total} characters)")
    chars = TEXT_PART_CHARS
    while True:
        end = _break(text, start, min(start + chars, total))
        out = {**head, key: text[start:end], "start": start, "total_chars": total}
        if end < total:
            out["more"] = f"{total - end} more characters of the {what}: ask again with start={end}"
        length = size(out)
        if length <= RESULT_MAX_CHARS or chars <= 200:
            return out
        # Escaping made it too big (an emoji is 12 characters of JSON): scale
        # the part down by how far over it is, and try again.
        chars = max(200, int((end - start) * RESULT_MAX_CHARS / length) - 50)


def items_part(head: dict[str, Any], key: str, items: list[dict[str, Any]], start: int, what: str) -> dict[str, Any]:
    """`head` plus as many of `items` from `start` as fit, at least one."""
    total = len(items)
    if start and start >= total:
        raise SourceError(f"start={start} is past the end of the {what} ({total})")
    out = {**head, key: [], "start": start, f"total_{what}": total}
    end = start
    while end < total:
        out[key].append(items[end])
        if out[key][1:] and size(out) > RESULT_MAX_CHARS - _MORE_ROOM:
            out[key].pop()
            break
        end += 1
    if end < total:
        left = total - end
        # "1 more comment", not "1 more comments".
        noun = what.removesuffix("s") if left == 1 else what
        out["more"] = f"{left} more {noun}: ask again with start={end}"
    return out


async def together(main: Awaitable[Fetched | Refused], extra: Awaitable[Fetched | Refused]) -> tuple[
    Fetched | Refused, Fetched | Refused | BaseException
]:
    """A reader's two calls at once (post and comments, video and transcript):
    each Monid call takes 2-13 s, and neither needs the other.

    Waits for both even when one fails, so neither is cut off between Monid
    answering and its ledger row being written. `main`'s error is raised;
    `extra`'s comes back as the exception, so the reader can still answer."""
    first, second = await asyncio.gather(main, extra, return_exceptions=True)
    if isinstance(first, BaseException):
        raise first
    if isinstance(second, BaseException) and not isinstance(second, monid.MonidError):
        raise second
    return first, second


def transcript_part(
    head: dict[str, Any], got: Fetched | Refused | BaseException, start: int, *, missing: str
) -> dict[str, Any]:
    """`head` plus one part of a video's transcript, or a note saying why
    there's none. The video's own details are already in `head`, so the tool
    still answers when only the transcript fails."""
    if isinstance(got, BaseException):
        return {**head, "transcript": None, "note": f"Transcript not read: {got}"}
    if isinstance(got, Refused):
        return {**head, "transcript": None, "note": got.note()}
    if not got.items or not got.items[0].text:
        return {**head, "transcript": None, "note": missing}
    return text_part(head, "transcript", got.items[0].text, start, "transcript")
