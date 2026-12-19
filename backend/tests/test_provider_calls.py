"""The provider_calls ledger: the input hash, the row a call becomes, and how a
Monid outcome maps onto it. The table is a fake session: no database.
See app/provider_calls.py and docs/specs/research-sources.md, Milestone 2 §2."""

import asyncio
import logging
import uuid

import pytest

from app import provider_calls, request_context
from app.models import ProviderCall
from app.tools.sources import monid


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- input hash


def test_input_hash_ignores_key_order_and_spacing():
    a = provider_calls.input_hash("monid", "/free/reddit/post", {"body": {"post": "x", "limit": 5}})
    b = provider_calls.input_hash("monid", "/free/reddit/post", {"body": {"limit": 5, "post": "x"}})
    assert a == b and len(a) == 64


@pytest.mark.parametrize(
    ("provider", "endpoint", "input"),
    [
        ("monid", "/free/reddit/comments", {"body": {"post": "x", "limit": 5}}),  # other endpoint
        ("deepseek", "/free/reddit/post", {"body": {"post": "x", "limit": 5}}),  # other provider
        ("monid", "/free/reddit/post", {"body": {"post": "y", "limit": 5}}),  # other input
    ],
)
def test_input_hash_differs_when_anything_differs(provider, endpoint, input):
    base = provider_calls.input_hash("monid", "/free/reddit/post", {"body": {"post": "x", "limit": 5}})
    assert provider_calls.input_hash(provider, endpoint, input) != base


def test_input_hash_does_not_run_parts_together():
    # "ab" + "c" must not hash like "a" + "bc".
    assert provider_calls.input_hash("ab", "c", {}) != provider_calls.input_hash("a", "bc", {})


# ---------------------------------------------------------------- writing a row


class FakeSession:
    def __init__(self, fail: bool = False) -> None:
        self.added: list[ProviderCall] = []
        self.committed = False
        self.fail = fail

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        if self.fail:
            raise OSError("connection refused")
        self.committed = True


@pytest.fixture
def table(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(provider_calls, "get_sessionmaker", lambda: lambda: session)
    return session


def record(**overrides):
    fields = dict(
        provider="monid", endpoint="/free/reddit/post", input_hash="h" * 64,
        status="ok", latency_ms=4400,
    )
    return run(provider_calls.record(**{**fields, **overrides}))


def test_record_writes_one_row(table):
    row_id = record(external_id="01M9", provider_http_status=200, cost_micro_usd=0, usage={"results": 1})
    (row,) = table.added
    assert table.committed
    assert row.id == row_id and row.id.version == 7
    assert (row.provider, row.endpoint, row.status, row.external_id) == ("monid", "/free/reddit/post", "ok", "01M9")
    assert (row.provider_http_status, row.cost_micro_usd, row.usage, row.latency_ms) == (200, 0, {"results": 1}, 4400)
    assert row.cache_hit is False and row.error is None


def test_record_takes_the_job_from_the_running_job(table):
    job = uuid.uuid4()
    token = request_context.job_id.set(str(job))
    try:
        record()
    finally:
        request_context.job_id.reset(token)
    assert table.added[0].job_id == job


def test_record_outside_a_job_has_no_job(table):
    record()
    assert table.added[0].job_id is None


def test_record_explicit_job_wins(table):
    job = uuid.uuid4()
    record(job_id=job)
    assert table.added[0].job_id == job


def test_record_refuses_an_unknown_status(table):
    with pytest.raises(ValueError):
        record(status="fine")
    assert table.added == []


def test_record_trims_a_long_error(table):
    record(status="error", error="x" * 5000)
    assert len(table.added[0].error) == provider_calls.ERROR_CHARS


def test_record_failure_is_logged_not_raised(monkeypatch, caplog):
    session = FakeSession(fail=True)
    monkeypatch.setattr(provider_calls, "get_sessionmaker", lambda: lambda: session)
    with caplog.at_level(logging.ERROR, logger="virgil.provider_calls"):
        assert record() is None
    assert "provider_calls" in caplog.text


# ---------------------------------------------------------------- a Monid outcome as a row


def result(**kw):
    fields = dict(output={"id": "x"}, empty=False, run_id="01M9", provider_http_status=200,
                  cost_micro_usd=0, result_count=1, latency_ms=4400)
    return monid.RunResult(**{**fields, **kw})


def test_ledger_fields_for_a_result():
    assert monid.ledger_fields(result()) == {
        "status": "ok", "external_id": "01M9", "provider_http_status": 200,
        "cost_micro_usd": 0, "usage": {"results": 1}, "error": None,
    }


def test_ledger_fields_for_an_empty_result():
    fields = monid.ledger_fields(result(empty=True, result_count=0, provider_http_status=404, output=None))
    assert (fields["status"], fields["usage"], fields["provider_http_status"]) == ("empty", {"results": 0}, 404)


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (monid.RateLimited("slow", retry_after=3, http_status=429), "rate_limited"),
        (monid.BudgetBlocked("blocked: budget", reason="budget", run_id="r1"), "blocked"),
        (monid.CostCeilingExceeded("over", http_status=400), "blocked"),
        (monid.WalletEmpty("broke", http_status=402), "blocked"),
        (monid.ProviderError("provider answered 500", run_id="r1", provider_http_status=500), "error"),
        (monid.MonidUnavailable("down"), "error"),
        (monid.MonidRequestError("bad input", http_status=400), "error"),
    ],
)
def test_ledger_fields_for_an_error(error, status):
    fields = monid.ledger_fields(error)
    assert fields["status"] == status
    assert fields["error"] == str(error)
    assert fields["external_id"] == error.run_id
    assert fields["provider_http_status"] == error.provider_http_status
    assert fields["cost_micro_usd"] is None and fields["usage"] == {}


def test_every_status_monid_produces_is_one_the_ledger_takes():
    outcomes = [result(), result(empty=True, result_count=0), monid.RateLimited("x", retry_after=None),
                monid.BudgetBlocked("x", reason="x"), monid.MonidUnavailable("x")]
    assert {monid.ledger_fields(o)["status"] for o in outcomes} <= set(provider_calls.STATUSES)
