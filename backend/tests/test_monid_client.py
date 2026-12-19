"""The Monid client: every way a run can end, mapped to a result or a typed error.
HTTP is answered by the tests (httpx.MockTransport): no network, no Monid. The
completed run is a recorded response from the spike (tests/fixtures/monid/)."""

import asyncio
import copy
import json
from pathlib import Path

import httpx
import pytest

from app.tools.sources import monid

FIXTURES = Path(__file__).parent / "fixtures" / "monid"
COMPLETED = json.loads((FIXTURES / "run_completed_reddit_post.json").read_text())


def run(coro):
    return asyncio.run(coro)


def completed(output=..., provider_status=200, **extra):
    """The recorded run, with its output or provider status swapped."""
    body = copy.deepcopy(COMPLETED)
    if output is not ...:
        body["output"] = output
    body["providerResponse"] = {"httpStatus": provider_status}
    return {**body, **extra}


class Monid:
    """A fake Monid: queued responses, and every request it was sent."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0)

    def client(self, **kw) -> monid.MonidClient:
        http = httpx.AsyncClient(base_url=monid.BASE_URL, transport=httpx.MockTransport(self.handler))

        async def no_sleep(_s: float) -> None:
            return None

        return monid.MonidClient("monid_live_test", http=http, sleep=no_sleep, **kw)


def go(fake: Monid, **kw):
    client = fake.client(**kw)
    return run(client.run("sft", "/free/reddit/post", {"body": {"post": "1xr8dci"}}, tag="job-1", idempotency_key="k1"))


# ---------------------------------------------------------------- the request


def test_sends_the_run_as_specced():
    fake = Monid(httpx.Response(200, json=completed()))
    go(fake)
    (req,) = fake.requests
    assert req.method == "POST" and req.url.path == "/v1/run"
    assert req.headers["authorization"] == "Bearer monid_live_test"
    assert req.headers["idempotency-key"] == "k1"
    assert json.loads(req.content) == {
        "provider": "sft",
        "endpoint": "/free/reddit/post",
        "input": {"body": {"post": "1xr8dci"}},
        "maxCost": 0,
        "tag": "job-1",
    }


def test_max_cost_is_sent_in_dollars():
    fake = Monid(httpx.Response(200, json=completed()))
    client = fake.client()
    run(client.run("sft", "/x", {}, max_cost=0.25, tag="t", idempotency_key="k"))
    assert json.loads(fake.requests[0].content)["maxCost"] == 0.25


@pytest.mark.parametrize("tag", ["", "has#hash", " lead", "x" * 129, "naïve"])
def test_bad_tag_is_refused_before_sending(tag):
    fake = Monid()
    with pytest.raises(ValueError):
        run(fake.client().run("sft", "/x", {}, tag=tag, idempotency_key="k"))
    assert fake.requests == []


# ---------------------------------------------------------------- the outcome table


def test_completed_2xx_is_a_result():
    result = go(Monid(httpx.Response(200, json=completed())))
    assert result.empty is False
    assert result.output["id"] == "1xr8dci"
    assert result.run_id == COMPLETED["runId"]
    assert result.cost_micro_usd == 0
    assert result.provider_http_status == 200
    assert result.result_count == 1  # one post
    assert result.latency_ms >= 0


def test_completed_provider_404_is_empty():
    # Monid mirrors the provider's status: a 404 arrives as HTTP 404 with a run body.
    body = completed(output=None, provider_status=404)
    result = go(Monid(httpx.Response(404, json=body)))
    assert result.empty is True
    assert result.result_count == 0
    assert result.provider_http_status == 404


@pytest.mark.parametrize("output", [None, [], {}, {"posts": [], "query": "x"}, {"segments": [], "text": ""}])
def test_completed_with_no_records_is_empty(output):
    result = go(Monid(httpx.Response(200, json=completed(output=output))))
    assert result.empty is True
    assert result.result_count == 0


ADAPTER_FIXTURES = FIXTURES / "adapters"


@pytest.mark.parametrize("name", ["reddit_post", "youtube_video", "tiktok_video", "tiktok_transcript"])
def test_a_real_single_record_is_one_record(name):
    # The spike's captures, through the client: a record is 1, however many
    # lists of its own it carries (the TikTok video's hashtags are []).
    output = json.loads((ADAPTER_FIXTURES / f"{name}.json").read_text())
    result = go(Monid(httpx.Response(200, json=completed(output=output))))
    assert (result.empty, result.result_count) == (False, 1)


@pytest.mark.parametrize(
    "output",
    [
        {"id": "7698", "text": "", "hashtags": []},
        {"id": "7698", "text": "caption", "hashtags": ["a", "b", "c", "d", "e"]},
        {"videoId": "7698", "text": "Some speech.", "segments": []},
    ],
)
def test_a_record_with_lists_of_its_own_is_one_record(output):
    result = go(Monid(httpx.Response(200, json=completed(output=output))))
    assert (result.empty, result.result_count) == (False, 1)


def test_list_output_counts_its_records():
    result = go(Monid(httpx.Response(200, json=completed(output={"comments": [{"id": 1}, {"id": 2}], "postId": "p"}))))
    assert (result.empty, result.result_count) == (False, 2)


@pytest.mark.parametrize("status", [429, 500, 503, 400])
def test_completed_provider_error_raises(status):
    body = completed(output=None, provider_status=status)
    with pytest.raises(monid.ProviderError) as err:
        go(Monid(httpx.Response(status, json=body)))
    assert err.value.provider_http_status == status
    assert err.value.run_id == COMPLETED["runId"]


def test_http_429_is_rate_limited_with_retry_after():
    error = {"code": 429, "message": "Too many requests", "errorCode": "RATE_LIMITED"}
    with pytest.raises(monid.RateLimited) as err:
        go(Monid(httpx.Response(429, json=error, headers={"Retry-After": "17"})))
    assert err.value.retry_after == 17
    assert err.value.http_status == 429


def test_http_429_without_retry_after_still_raises():
    with pytest.raises(monid.RateLimited) as err:
        go(Monid(httpx.Response(429, json={"code": 429, "message": "slow down", "errorCode": "RATE_LIMITED"})))
    assert err.value.retry_after is None


def test_max_cost_exceeded():
    error = {"code": 400, "message": "Estimated cost above maxCost", "errorCode": "MAX_COST_EXCEEDED"}
    with pytest.raises(monid.CostCeilingExceeded):
        go(Monid(httpx.Response(400, json=error)))


def test_blocked_carries_the_reason():
    body = {"runId": "r1", "status": "BLOCKED", "reason": "Workspace budget reached", "controls": []}
    with pytest.raises(monid.BudgetBlocked) as err:
        go(Monid(httpx.Response(200, json=body)))
    assert err.value.reason == "Workspace budget reached"
    assert err.value.run_id == "r1"


def test_http_402_is_wallet_empty():
    error = {"code": 402, "message": "Insufficient balance", "errorCode": "WALLET_INSUFFICIENT_FUNDS"}
    with pytest.raises(monid.WalletEmpty):
        go(Monid(httpx.Response(402, json=error)))


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(408, json={**completed(output=None), "status": "TIMED_OUT"}),
        httpx.Response(200, json={**completed(output=None), "status": "FAILED"}),
        httpx.Response(200, json={**completed(output=None), "status": "STOPPED"}),
        httpx.Response(500, json={"code": 500, "message": "boom", "errorCode": "INTERNAL"}),
        httpx.Response(503, json={"code": 503, "message": "wallet not active", "errorCode": "UNAVAILABLE"}),
        httpx.Response(502, text="<html>bad gateway</html>"),
    ],
    ids=["408-timed-out", "failed", "stopped", "500", "503", "502-not-json"],
)
def test_monid_unavailable(response):
    with pytest.raises(monid.MonidUnavailable):
        go(Monid(response))


def test_network_error_is_unavailable():
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    http = httpx.AsyncClient(base_url=monid.BASE_URL, transport=httpx.MockTransport(refuse))
    client = monid.MonidClient("monid_live_test", http=http)
    with pytest.raises(monid.MonidUnavailable):
        run(client.run("sft", "/x", {}, tag="t", idempotency_key="k"))


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "UNAUTHENTICATED"), (400, "VALIDATION_FAILED"), (410, "ENDPOINT_RETIRED"), (422, "IDEMPOTENCY_KEY_REUSED")],
)
def test_other_4xx_is_a_request_error(status, code):
    with pytest.raises(monid.MonidRequestError) as err:
        go(Monid(httpx.Response(status, json={"code": status, "message": "no", "errorCode": code})))
    assert err.value.error_code == code


def test_errors_never_carry_the_key():
    with pytest.raises(monid.MonidRequestError) as err:
        go(Monid(httpx.Response(401, json={"code": 401, "message": "bad key monid_live_test", "errorCode": "UNAUTHENTICATED"})))
    assert "monid_live_test" not in str(err.value)


# ---------------------------------------------------------------- async runs


def accepted(run_id="r9"):
    return httpx.Response(202, json={"runId": run_id, "status": "READY", "provider": "sft", "endpoint": "/x"})


def test_202_is_polled_until_done():
    fake = Monid(
        accepted(),
        httpx.Response(200, json={"runId": "r9", "status": "RUNNING"}),
        httpx.Response(200, json=completed(runId="r9")),
    )
    result = go(fake)
    assert result.run_id == "r9" and result.empty is False
    assert [r.url.path for r in fake.requests] == ["/v1/run", "/v1/runs/r9", "/v1/runs/r9"]


def test_202_polled_result_can_be_an_error():
    fake = Monid(accepted(), httpx.Response(200, json={**completed(output=None), "runId": "r9", "status": "FAILED"}))
    with pytest.raises(monid.MonidUnavailable):
        go(fake)


def test_202_gives_up_after_the_poll_window():
    still = [httpx.Response(200, json={"runId": "r9", "status": "RUNNING"}) for _ in range(5)]
    fake = Monid(accepted(), *still)
    with pytest.raises(monid.MonidUnavailable) as err:
        go(fake, poll_every_s=2, poll_for_s=6)
    assert err.value.run_id == "r9"
    assert len(fake.requests) == 1 + 3  # the run, then 6 s / 2 s of polls


def test_429_while_polling_is_rate_limited_and_keeps_the_run_id():
    fake = Monid(accepted(), httpx.Response(429, json={"code": 429, "message": "slow"}, headers={"Retry-After": "3"}))
    with pytest.raises(monid.RateLimited) as err:
        go(fake)
    assert err.value.run_id == "r9"


# ---------------------------------------------------------------- cost


@pytest.mark.parametrize(
    ("reported", "micro"),
    [
        ({"currency": "USD", "value": 150, "unit": "MICRO_DOLLAR"}, 150),
        ({"currency": "USD", "value": 3, "unit": "CENT"}, 30_000),
        ({"currency": "USD", "value": 2, "unit": "DOLLAR"}, 2_000_000),
        ({"currency": "USD", "value": 2, "unit": "SOMETHING_NEW"}, None),
    ],
)
def test_cost_in_micro_dollars(reported, micro):
    result = go(Monid(httpx.Response(200, json=completed(billing={"reportedCost": reported}))))
    assert result.cost_micro_usd == micro


def test_cost_unknown_when_not_reported():
    body = completed()
    body.pop("billing")
    assert go(Monid(httpx.Response(200, json=body))).cost_micro_usd is None


def test_an_error_with_no_key_set_is_left_as_is():
    client = monid.MonidClient("", http=httpx.AsyncClient())
    with pytest.raises(monid.MonidRequestError) as err:
        client._raise_error(400, {"message": "bad input", "errorCode": "VALIDATION_FAILED"}, None)
    assert "bad input" in str(err.value) and "[key]" not in str(err.value)


@pytest.mark.parametrize(("value", "micro"), [(True, None), (False, None), (2, 20_000), (0.5, 5_000)])
def test_a_cost_is_a_number_not_a_bool(value, micro):
    assert monid._cost({"cost": {"unit": "CENT", "value": value}}) == micro
