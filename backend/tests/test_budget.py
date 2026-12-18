"""The budget gate: whether Monid may be called now, and if not, which limit
stopped it and when that lifts. The decision is tested with numbers and a time;
the ledger query against a fake session. No database.
See app/budget.py and docs/specs/research-sources.md, Milestone 2 §4."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from app import budget

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
LIMITS = SimpleNamespace(monid_free_per_hour=45, monid_free_per_day=190, calls_per_job=80)


def run(coro):
    return asyncio.run(coro)


def used(hour: int = 0, day: int | None = None, job: int | None = None, oldest: datetime | None = None):
    """`hour` calls spread over the last hour, oldest first, unless given."""
    first = oldest or NOW - timedelta(minutes=59)
    times = [first + timedelta(seconds=i) for i in range(hour)]
    return budget.MonidUsage(hour_times=times, day=hour if day is None else day, job=job)


def decide(u, now=NOW):
    return budget.decide_monid(u, now=now, limits=LIMITS)


# ---------------------------------------------------------------- decide


def test_nothing_used_is_allowed():
    d = decide(used())
    assert d.allowed and d.reason is None and d.resets_at is None


def test_one_under_each_limit_is_allowed():
    assert decide(used(hour=44, day=189, job=79)).allowed


def test_the_hourly_limit():
    d = decide(used(hour=45))
    assert not d.allowed
    assert (d.reason, d.used, d.limit) == ("monid_hourly", 45, 45)


def test_the_hourly_limit_lifts_when_the_oldest_call_is_an_hour_old():
    oldest = NOW - timedelta(minutes=40)
    d = decide(used(hour=45, oldest=oldest))
    assert d.resets_at == oldest + timedelta(hours=1)


def test_over_the_hourly_limit_waits_for_enough_calls_to_age_out():
    # 47 calls against 45: three must leave the hour before one more fits.
    u = used(hour=47)
    d = decide(u)
    assert d.resets_at == u.hour_times[2] + timedelta(hours=1)


def test_the_daily_limit_lifts_at_utc_midnight():
    d = decide(used(hour=3, day=190))
    assert not d.allowed and d.reason == "monid_daily"
    assert d.resets_at == datetime(2026, 12, 18, tzinfo=UTC)


@pytest.mark.parametrize(
    ("now", "midnight"),
    [
        (datetime(2026, 12, 17, 23, 59, 59, tzinfo=UTC), datetime(2026, 12, 18, tzinfo=UTC)),
        (datetime(2026, 12, 18, 0, 0, 0, tzinfo=UTC), datetime(2026, 12, 19, tzinfo=UTC)),
        (datetime(2026, 12, 31, 18, 0, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
    ],
)
def test_next_utc_midnight(now, midnight):
    assert budget.next_utc_midnight(now) == midnight


def test_day_start_is_utc_midnight_even_from_another_zone():
    pacific = datetime(2026, 12, 17, 17, 0, tzinfo=UTC).astimezone(
        __import__("zoneinfo").ZoneInfo("America/Los_Angeles"))  # 9am Pacific
    assert budget.utc_day_start(pacific) == datetime(2026, 12, 17, tzinfo=UTC)


def test_the_per_job_cap_never_lifts():
    d = decide(used(job=80))
    assert not d.allowed and d.reason == "job_cap" and d.resets_at is None
    assert (d.used, d.limit) == (80, 80)


def test_no_job_means_no_job_cap():
    assert decide(used(job=None)).allowed


def test_the_job_cap_is_reported_before_the_quota():
    # It's final; the quota would only say "try later".
    assert decide(used(hour=45, day=190, job=80)).reason == "job_cap"


def test_when_both_quotas_block_the_later_reset_is_reported():
    # Nothing can go until both lift, so the answer is whichever lifts last.
    assert decide(used(hour=45, day=190)).reason == "monid_daily"
    late = datetime(2026, 12, 17, 23, 50, tzinfo=UTC)  # the hour lifts after midnight
    d = decide(used(hour=45, day=190, oldest=late - timedelta(minutes=20)), now=late)
    assert d.reason == "monid_hourly" and d.resets_at > budget.next_utc_midnight(late)


# ---------------------------------------------------------------- what counts


def test_statuses_that_spend_the_free_quota():
    assert set(budget.QUOTA_STATUSES) == {"ok", "error"}


def test_statuses_that_count_against_a_job():
    assert set(budget.SENT_STATUSES) == {"ok", "empty", "error", "rate_limited"}


def test_our_own_refusals_never_count():
    # A gate refusal writes a quota_exhausted row; counting it would keep the gate shut.
    for statuses in (budget.QUOTA_STATUSES, budget.SENT_STATUSES):
        assert "quota_exhausted" not in statuses and "blocked" not in statuses


# ---------------------------------------------------------------- reading the ledger


class FakeSession:
    """Answers the gate's queries in order, and keeps them for inspection."""

    def __init__(self, answers: list) -> None:
        self.answers = list(answers)
        self.queries: list[tuple[str, dict]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, stmt, params=None):
        compiled = stmt.compile(dialect=postgresql.dialect())
        self.queries.append((str(compiled), {**compiled.params, **(params or {})}))
        return SimpleNamespace(all=lambda a=self.answers.pop(0): a)

    async def scalar(self, stmt, params=None):
        compiled = stmt.compile(dialect=postgresql.dialect())
        self.queries.append((str(compiled), {**compiled.params, **(params or {})}))
        return self.answers.pop(0)


@pytest.fixture
def ledger(monkeypatch):
    def install(answers):
        session = FakeSession(answers)
        monkeypatch.setattr(budget, "get_sessionmaker", lambda: lambda: session)
        monkeypatch.setattr(budget, "_now", lambda: NOW)
        monkeypatch.setattr(budget, "get_settings", lambda: LIMITS)
        return session

    return install


def test_usage_reads_the_hour_and_day_from_monid_rows(ledger):
    t1, t2 = NOW - timedelta(minutes=50), NOW - timedelta(minutes=5)
    session = ledger([[(t1,), (t2,)], 12])
    u = run(budget.monid_usage(None))
    assert u.hour_times == [t1, t2] and u.day == 12 and u.job is None
    hour_sql, hour_params = session.queries[0]
    day_sql, day_params = session.queries[1]
    for sql in (hour_sql, day_sql):
        assert "provider_calls.provider = " in sql
        assert "provider_calls.cache_hit IS false" in sql
        assert "provider_calls.status IN" in sql
    assert "ORDER BY provider_calls.created_at" in hour_sql
    assert hour_params["provider_1"] == day_params["provider_1"] == "monid"
    assert hour_params["created_at_1"] == NOW - timedelta(hours=1)
    assert day_params["created_at_1"] == datetime(2026, 12, 17, tzinfo=UTC)
    assert set(hour_params["status_1"]) == set(day_params["status_1"]) == {"ok", "error"}


def test_usage_counts_a_jobs_calls_across_providers(ledger):
    job = uuid.uuid4()
    session = ledger([[], 0, 7])
    u = run(budget.monid_usage(job))
    assert u.job == 7
    job_sql, job_params = session.queries[2]
    assert "provider_calls.provider" not in job_sql  # every provider
    assert "provider_calls.cache_hit IS false" in job_sql
    assert job_params["job_id_1"] == job
    assert set(job_params["status_1"]) == {"ok", "empty", "error", "rate_limited"}


def test_no_job_skips_the_job_query(ledger):
    session = ledger([[], 0])
    run(budget.monid_usage(None))
    assert len(session.queries) == 2


# ---------------------------------------------------------------- check


def test_check_blocks_from_the_ledger(ledger):
    times = [(NOW - timedelta(minutes=59) + timedelta(seconds=i),) for i in range(45)]
    ledger([times, 45])
    d = run(budget.check_monid(None))
    assert not d.allowed and d.reason == "monid_hourly"


def test_check_allows(ledger):
    ledger([[], 0, 0])
    assert run(budget.check_monid(uuid.uuid4())).allowed


def test_check_allows_when_the_ledger_cant_be_read(monkeypatch, caplog):
    class Broken(FakeSession):
        async def execute(self, stmt, params=None):
            raise OSError("connection refused")

    monkeypatch.setattr(budget, "get_sessionmaker", lambda: lambda: Broken([]))
    with caplog.at_level(logging.ERROR, logger="virgil.budget"):
        d = run(budget.check_monid(None))
    assert d.allowed
    assert [r.levelname for r in caplog.records if r.name == "virgil.budget"] == ["ERROR"]
