"""The budget gate: whether an outside call may be made now. See
docs/specs/research-sources.md, Milestone 2 §4.

It keeps no state. Each check counts rows in the provider_calls ledger, so it
can't drift from what was actually called. One plain check per provider (only
Monid so far); a general rule model waits until two or three providers show
what their limits share.

The decision (`decide_monid`) is a pure function of the counts and the time;
`monid_usage` reads the counts; `check_monid` does both. A ledger that can't be
read allows the call: Monid's own throttle is the backstop, and free calls over
its limit are throttled, never billed. Revisit that for a paid provider.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app.config import get_settings
from app.db import get_sessionmaker
from app.models import ProviderCall

logger = logging.getLogger("virgil.budget")

# Ledger statuses that spent Monid's free quota. `error` is unclear on Monid's
# side, so it counts, to be safe. `empty` doesn't (Monid says so); nor do
# refusals: Monid's (`rate_limited`, `blocked`) or our own (`quota_exhausted`).
QUOTA_STATUSES = ("ok", "error")
# Calls that went out to a provider, for the per-job cap: a runaway job is
# stopped however its calls turned out. Refusals before sending don't count.
SENT_STATUSES = ("ok", "empty", "error", "rate_limited")


@dataclass(frozen=True)
class Decision:
    allowed: bool
    # Which limit refused: 'job_cap', 'monid_hourly', 'monid_daily'.
    reason: str | None = None
    used: int | None = None
    limit: int | None = None
    # When a call would be allowed again. None: never (the job's cap), or allowed.
    resets_at: datetime | None = None


ALLOWED = Decision(allowed=True)


@dataclass(frozen=True)
class MonidUsage:
    # When each quota-spending call in the last hour was made, oldest first.
    hour_times: list[datetime]
    # Quota-spending calls since 00:00 UTC.
    day: int
    # This job's calls to any provider. None: not in a job.
    job: int | None


def _now() -> datetime:
    return datetime.now(UTC)


def utc_day_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def next_utc_midnight(now: datetime) -> datetime:
    return utc_day_start(now) + timedelta(days=1)


def decide_monid(used: MonidUsage, *, now: datetime, limits: Any) -> Decision:
    """Allowed, or the limit that refuses and when it lifts. `limits` is the
    settings (anything with the three limit attributes)."""
    if used.job is not None and used.job >= limits.calls_per_job:
        # Final, so it's reported first: waiting won't help.
        return Decision(False, "job_cap", used.job, limits.calls_per_job, None)

    blocks = []
    hour = len(used.hour_times)
    if hour >= limits.monid_free_per_hour:
        # One more fits once enough calls leave the hour: with `hour` against a
        # limit of N, the (hour - N + 1)th oldest has to age out.
        lifts = used.hour_times[hour - limits.monid_free_per_hour] + timedelta(hours=1)
        blocks.append(Decision(False, "monid_hourly", hour, limits.monid_free_per_hour, lifts))
    if used.day >= limits.monid_free_per_day:
        blocks.append(Decision(False, "monid_daily", used.day, limits.monid_free_per_day, next_utc_midnight(now)))
    # Nothing goes until every block has lifted: report the last to lift.
    return max(blocks, key=lambda d: d.resets_at) if blocks else ALLOWED


async def monid_usage(job_id: uuid.UUID | None) -> MonidUsage:
    """Read the counts the Monid check needs from the ledger."""
    now = _now()
    quota = (
        ProviderCall.provider == "monid",
        ProviderCall.cache_hit.is_(False),
        ProviderCall.status.in_(QUOTA_STATUSES),
    )
    async with get_sessionmaker()() as session:
        # At most a few dozen rows: the hour's limit is 45.
        result = await session.execute(
            select(ProviderCall.created_at)
            .where(*quota, ProviderCall.created_at >= now - timedelta(hours=1))
            .order_by(ProviderCall.created_at)
        )
        hour_times = [t for (t,) in result.all()]
        day = await session.scalar(
            select(func.count()).select_from(ProviderCall).where(*quota, ProviderCall.created_at >= utc_day_start(now))
        )
        job = None
        if job_id is not None:
            job = await session.scalar(
                select(func.count()).select_from(ProviderCall).where(
                    ProviderCall.job_id == job_id,
                    ProviderCall.cache_hit.is_(False),
                    ProviderCall.status.in_(SENT_STATUSES),
                )
            )
    return MonidUsage(hour_times=hour_times, day=day or 0, job=job)


async def check_monid(job_id: uuid.UUID | None) -> Decision:
    """Whether a Monid call may go now, for this job (None: outside any job)."""
    try:
        used = await monid_usage(job_id)
    except Exception:
        logger.exception("budget: couldn't read provider_calls; allowing the call")
        return ALLOWED
    return decide_monid(used, now=_now(), limits=get_settings())
