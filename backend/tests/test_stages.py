"""A turn's stages (app/stages.py), from events shaped like real ones: the
orchestrator's decisions, each agent's model and tool calls, the reply. See
docs/specs/Monitor.md §9.1."""

import uuid
from datetime import UTC, datetime, timedelta

from app.models import Job, LogEvent
from app.observability import summarize_turn
from app.stages import build_stages

T0 = datetime(2026, 11, 24, 23, 0, 28, tzinfo=UTC)
JOB = uuid.uuid4()


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def ev(kind: str, seconds: float, job_id: uuid.UUID | None = JOB, **data) -> LogEvent:
    return LogEvent(id=uuid.uuid7(), at=at(seconds), kind=kind, level="info", job_id=job_id, data=data)


def job(status: str = "done", finished: float | None = 30) -> Job:
    return Job(
        id=JOB, type="chat_reply", status=status, error=None, created_at=T0,
        finished_at=at(finished) if finished is not None else None,
    )


def decision(seconds: float, ms: int, action: str | None, confidence: float = 0.8) -> list[LogEvent]:
    return [
        ev("llm.call", seconds, name="decision", status="ok", total_ms=ms, prompt_n=900, cache_n=0, gen_tokens=160),
        ev("decision.made", seconds, next_action=action, confidence=confidence, latency_ms=ms),
    ]


def agent_call(seconds: float, ms: int, agent: str, tools: list[str]) -> LogEvent:
    return ev("llm.call", seconds, name=agent, status="ok", total_ms=ms, prompt_n=100, cache_n=2000, tool_calls=tools)


def tool(seconds: float, ms: int, agent: str, name: str, ok: bool = True, error: str | None = None) -> LogEvent:
    return ev("tool.call", seconds, agent=agent, name=name, ok=ok, error=error, latency_ms=ms)


def reply(seconds: float, ms: int) -> list[LogEvent]:
    return [
        ev("llm.first_token", seconds - ms / 1000 + 1, name="chat_reply", chunk="token"),
        ev("llm.call", seconds, name="chat_reply", status="ok", total_ms=ms, ttft_ms=1276, ctx_used=2473, ctx_max=16384),
        ev("reply.saved", seconds + 0.05, length=1760, truncated=False),
    ]


def shape(stages: list[dict]) -> list[tuple]:
    return [(s["kind"], s["name"], s["status"]) for s in stages]


def test_decisions_agents_and_the_reply_each_get_a_stage():
    events = [
        ev("message.sent", 0, job_id=None, think=False),
        ev("job.started", 0),
        *decision(4.6, 4500, "github_agent"),
        agent_call(6.0, 1400, "github_agent", ["get_repo", "get_tree"]),
        tool(6.5, 400, "github_agent", "get_repo"),
        tool(6.8, 260, "github_agent", "get_tree"),
        agent_call(12.0, 5000, "github_agent", []),
        *decision(18.0, 5900, "web_search_agent"),
        agent_call(20.0, 2000, "web_search_agent", ["fetch_page"]),
        tool(21.0, 500, "web_search_agent", "fetch_page", ok=False, error="WebError: The page answered 404"),
        agent_call(23.0, 1500, "web_search_agent", []),
        *decision(28.0, 5000, "ask_user"),
        *reply(36.0, 7800),
        ev("job.finished", 36.1, duration_ms=36100),
        # After the turn: the title isn't a stage.
        ev("llm.call", 37.0, name="title", status="ok", total_ms=800),
    ]
    stages = build_stages(job(finished=36.1), events, now=at(40))
    assert shape(stages) == [
        ("decision", "decision", "ok"),
        ("agent", "github_agent", "ok"),
        ("decision", "decision", "ok"),
        ("agent", "web_search_agent", "ok"),
        ("decision", "decision", "ok"),
        ("reply", "chat_reply", "ok"),
    ]
    assert [s["n"] for s in stages] == [1, 2, 3, 4, 5, 6]
    first, github, _, web, last, answer = stages
    # A model call's stage starts when the call did: its end less its duration.
    assert (first["start_ms"], first["ms"]) == (100, 4500)
    assert (first["next_action"], first["confidence"]) == ("github_agent", 0.8)
    assert last["next_action"] == "ask_user"
    assert (github["start_ms"], github["ms"]) == (4600, 7400)
    assert (github["llm_calls"], github["tool_calls"], github["failed"]) == (2, 2, 0)
    assert (web["failed"], [i["name"] for i in web["items"]]) == (1, ["web_search_agent", "fetch_page", "web_search_agent"])
    assert web["items"][1]["status"] == "error"
    # The first token lands before the reply's llm.call, so the reply starts
    # where the last decision ended, not when its call says it began (28.2 s).
    assert answer["start_ms"] == 28000
    assert [i["name"] for i in answer["items"]] == ["chat_reply", "reply.saved"]
    assert answer["items"][0]["data"]["ctx_used"] == 2473


def test_a_tool_call_over_the_per_step_limit_is_skipped_not_failed():
    events = [
        *decision(3, 2500, "github_agent"),
        agent_call(5, 1500, "github_agent", ["get_file"] * 4),
        *[tool(5.2 + n / 10, 150, "github_agent", "get_file") for n in range(3)],
        tool(5.6, 0, "github_agent", "get_file", ok=False, error="Not run: at most 3 tool calls per step. Ask again if you still need it."),
        agent_call(8, 2000, "github_agent", []),
        *reply(10, 1500),
    ]
    github = build_stages(job(), events, now=at(40))[1]
    assert (github["tool_calls"], github["skipped"], github["failed"]) == (3, 1, 0)
    assert github["items"][4]["status"] == "skipped"


def test_an_answer_with_no_agent_is_a_decision_then_the_reply():
    events = [*decision(2.6, 2500, None, 1.0), *reply(3.1, 290)]
    assert shape(build_stages(job(), events, now=at(40))) == [("decision", "decision", "ok"), ("reply", "chat_reply", "ok")]


def test_the_same_agent_chosen_twice_is_two_stages():
    events = [
        *decision(3, 2500, "web_search_agent"),
        agent_call(5, 1500, "web_search_agent", ["web_search"]),
        tool(6, 700, "web_search_agent", "web_search"),
        agent_call(8, 1500, "web_search_agent", []),
        *decision(12, 4000, "web_search_agent"),
        agent_call(14, 1500, "web_search_agent", []),
        *reply(18, 3000),
    ]
    names = [s["name"] for s in build_stages(job(), events, now=at(40))]
    assert names == ["decision", "web_search_agent", "decision", "web_search_agent", "chat_reply"]


def test_an_agent_that_answered_goes_straight_to_the_reply():
    # No second decision: the agent said it answered (orchestrator.py).
    events = [
        *decision(4.8, 4600, "github_agent"),
        agent_call(7.9, 3000, "github_agent", ["list_branches"]),
        tool(8.4, 390, "github_agent", "list_branches"),
        agent_call(14.6, 5900, "github_agent", []),
        *reply(18.3, 3500),
    ]
    assert [s["kind"] for s in build_stages(job(), events, now=at(40))] == ["decision", "agent", "reply"]


def test_while_running_the_last_stage_runs_to_now():
    events = [
        *decision(3, 2500, "web_search_agent"),
        agent_call(5, 1500, "web_search_agent", ["web_search"]),
        tool(6, 700, "web_search_agent", "web_search"),
    ]
    stages = build_stages(job("running", None), events, now=at(9))
    assert shape(stages)[-1] == ("agent", "web_search_agent", "running")
    assert stages[-1]["start_ms"] + stages[-1]["ms"] == 9000


def test_while_running_what_a_decision_chose_is_under_way_before_its_events():
    to_agent = build_stages(job("running", None), decision(3, 2500, "github_agent"), now=at(4))
    assert shape(to_agent)[-1] == ("agent", "github_agent", "running")
    assert (to_agent[-1]["start_ms"], to_agent[-1]["ms"]) == (3000, 1000)
    to_reply = build_stages(job("running", None), decision(3, 2500, "ask_user"), now=at(4))
    assert shape(to_reply)[-1] == ("reply", "chat_reply", "running")
    # Still deciding: the decision's llm.call hasn't landed, so there's nothing yet.
    assert build_stages(job("running", None), [], now=at(1)) == []


def test_a_failed_decision_and_a_failed_reply_say_so():
    events = [
        ev("llm.call", 3, name="decision", status="error", total_ms=2000, error="Connection refused"),
        ev("decision.failed", 3, error="Connection refused"),
        ev("llm.call", 4, name="chat_reply", status="error", error="Connection refused"),
    ]
    stages = build_stages(job("error"), events, now=at(5))
    assert shape(stages) == [("decision", "decision", "error"), ("reply", "chat_reply", "error")]
    assert stages[0]["failed"] == 1
    # The form didn't parse: the call worked, the decision didn't.
    unparsed = [ev("llm.call", 3, name="decision", status="ok", total_ms=2000), ev("decision.failed", 3, error_type="ValidationError")]
    assert shape(build_stages(job(), unparsed, now=at(5))) == [("decision", "decision", "error")]


def test_stopping_mid_reply_is_cancelled_and_mid_agent_ends_as_the_job_did():
    stopped = [*decision(2, 1500, None), ev("llm.first_token", 3, name="chat_reply"), ev("reply.cut_short", 5, length=300, why="stopped")]
    assert shape(build_stages(job("cancelled"), stopped, now=at(9)))[-1] == ("reply", "chat_reply", "cancelled")
    mid_agent = [*decision(2, 1500, "github_agent"), agent_call(4, 1500, "github_agent", ["get_file"])]
    assert shape(build_stages(job("cancelled"), mid_agent, now=at(9)))[-1] == ("agent", "github_agent", "cancelled")
    restarted = [*decision(2, 1500, "github_agent"), agent_call(4, 1500, "github_agent", ["get_file"])]
    assert shape(build_stages(job("error"), restarted, now=at(9)))[-1] == ("agent", "github_agent", "error")


def test_summarizing_is_its_own_stage():
    events = [
        ev("llm.call", 4, name="summarize", status="ok", total_ms=3500, messages=12),
        *decision(7, 2500, None),
        *reply(9, 1500),
    ]
    assert [s["kind"] for s in build_stages(job(), events, now=at(40))] == ["summary", "decision", "reply"]


def test_the_turns_list_carries_slim_stages_with_where_calls_failed():
    events = [
        *decision(3, 2500, "web_search_agent"),
        agent_call(5, 1500, "web_search_agent", ["fetch_page"]),
        tool(6, 500, "web_search_agent", "fetch_page", ok=False, error="WebError: The page answered 404"),
        agent_call(8, 1500, "web_search_agent", []),
        *reply(12, 3000),
    ]
    turn = summarize_turn(job(finished=12.1), None, None, [], events, now=at(20))
    assert [(s["name"], s["fail_ms"]) for s in turn["stages"]] == [
        ("decision", []),
        ("web_search_agent", [6000]),
        ("chat_reply", []),
    ]
    assert "items" not in turn["stages"][0]
    assert [s["tool_calls"] for s in turn["stages"]] == [0, 1, 0]
    assert turn["ttft_ms"] == 1276
