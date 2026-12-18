"""The budget gate: whether an outside call may be made now. See
docs/specs/research-sources.md, Milestone 2 §4.

It guards shared resources (a provider's quota or spend), whatever the agent
does. How much to fetch per run, and when to stop, is the research planner's
call, not this gate's.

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


@dataclass(frozen=True)
class Decision:
    allowed: bool
    # Which limit refused: 'monid_hourly' or 'monid_daily'.
    reason: str | None = None
    used: int | None = None
    limit: int | None = None
    # When a call would be allowed again. None when allowed.
    resets_at: datetime | None = None


ALLOWED = Decision(allowed=True)


@dataclass(frozen=True)
class MonidUsage:
    # When each quota-spending call in the last hour was made, oldest first.
    hour_times: list[datetime]
    # Quota-spending calls since 00:00 UTC.
    day: int


def _now() -> datetime:
    return datetime.now(UTC)


def utc_day_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def next_utc_midnight(now: datetime) -> datetime:
    return utc_day_start(now) + timedelta(days=1)


def decide_monid(used: MonidUsage, *, now: datetime, limits: Any) -> Decision:
    """Allowed, or the limit that refuses and when it lifts. `limits` is the
    settings (anything with the two limit attributes)."""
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


async def monid_usage() -> MonidUsage:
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
    return MonidUsage(hour_times=hour_times, day=day or 0)


async def check_monid() -> Decision:
    """Whether a Monid call may go now."""
    try:
        used = await monid_usage()
    except Exception:
        logger.exception("budget: couldn't read provider_calls; allowing the call")
        return ALLOWED
    return decide_monid(used, now=_now(), limits=get_settings())
