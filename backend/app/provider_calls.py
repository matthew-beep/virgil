"""The provider_calls ledger: one row per call to an outside service that costs
money or spends a quota, cache hits included. See docs/specs/research-sources.md,
Milestone 2 §2, and ProviderCall in app/models.py.

Unlike the event log, `record` is awaited: the budget gate counts these rows, so
a call should be written before the next one is allowed. A write that fails is
still logged and dropped, never raised into the tool. The gate then undercounts
by one, and Monid's own throttle (free calls are throttled, never billed) is the
backstop.
"""

import hashlib
import json
import logging
import uuid
from typing import Any

from app import request_context
from app.db import get_sessionmaker
from app.models import ProviderCall

logger = logging.getLogger("virgil.provider_calls")

# Our outcome for the call, whatever the provider's words for it.
STATUSES = ("ok", "empty", "error", "rate_limited", "blocked", "quota_exhausted")
# The error column is a short reason; the detail is in the server log.
ERROR_CHARS = 500


def input_hash(provider: str, endpoint: str, input: dict[str, Any]) -> str:
    """sha256 of the call: provider, endpoint and the input as canonical JSON.
    The cache key, and what the ledger groups repeats by."""
    canonical = json.dumps(input, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    # Joined with a separator no part contains, so "ab"+"c" isn't "a"+"bc".
    return hashlib.sha256("\x1f".join((provider, endpoint, canonical)).encode()).hexdigest()


async def record(
    *,
    provider: str,
    endpoint: str,
    input_hash: str,
    status: str,
    latency_ms: int,
    job_id: uuid.UUID | None = None,
    external_id: str | None = None,
    provider_http_status: int | None = None,
    cost_micro_usd: int | None = None,
    cache_hit: bool = False,
    usage: dict[str, Any] | None = None,
    error: str | None = None,
) -> uuid.UUID | None:
    """Write one call. Returns its id, or None if the write failed (logged).

    `job_id` defaults to the running job's, so a tool inside a job needn't pass
    it; outside one (a plain chat turn) it stays None. An unknown status is a
    bug in the caller and raises."""
    if status not in STATUSES:
        raise ValueError(f"unknown provider_calls status {status!r}; one of {STATUSES}")
    if job_id is None and (jid := request_context.job_id.get()):
        job_id = uuid.UUID(jid)
    row = ProviderCall(
        id=uuid.uuid7(),
        provider=provider,
        endpoint=endpoint,
        input_hash=input_hash,
        job_id=job_id,
        external_id=external_id,
        status=status,
        provider_http_status=provider_http_status,
        cost_micro_usd=cost_micro_usd,
        cache_hit=cache_hit,
        # Through JSON, so a value Postgres can't store becomes a string here.
        usage=json.loads(json.dumps(usage or {}, default=str)),
        latency_ms=latency_ms,
        error=error[:ERROR_CHARS] if error else None,
    )
    try:
        async with get_sessionmaker()() as session:
            session.add(row)
            await session.commit()
    except Exception:
        logger.exception("provider_calls write failed: %s %s %s", provider, endpoint, status)
        return None
    return row.id
