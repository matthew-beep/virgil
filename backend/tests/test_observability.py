"""The shared queries' pure parts: merging a turn's timeline, summarizing a turn,
describing agents. No database; the SQL is exercised against a running backend.
See docs/specs/Monitor.md §9–11."""

import uuid
from datetime import UTC, datetime, timedelta

from app.agents import AGENTS
from app.api.agents import agent_out
from app.models import DecisionLog, Job, LogEvent
from app.observability import merge_timeline, step_kind, summarize_turn

T0 = datetime(2026, 11, 21, 18, 0, 0, tzinfo=UTC)
JOB = uuid.uuid4()


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def event(kind: str, seconds: float, **data) -> LogEvent:
    return LogEvent(id=uuid.uuid7(), at=at(seconds), kind=kind, level="info", job_id=JOB, data=data)


def step(round_: int, seconds: float, decision: dict, latency_ms: int = 100) -> DecisionLog:
    return DecisionLog(job_id=JOB, round=round_, decision=decision, latency_ms=latency_ms, created_at=at(seconds))


def test_a_turn_merges_in_time_order_with_the_request_before_the_job():
    events = [event("message.sent", 0), event("job.started", 0.1), event("job.finished", 5)]
    steps = [step(1, 2, {"kind": "decision", "next_action": "github_agent"}), step(2, 3, {"kind": "tool", "name": "get_file"})]
    lines = [{"at": at(1).isoformat(), "level": "INFO", "logger": "httpx", "message": "HTTP Request: POST …", "exc": None}]
    entries = merge_timeline(events, steps, lines)
    assert [(e["source"], e["kind"]) for e in entries] == [
        ("event", "message.sent"),
        ("event", "job.started"),
        ("line", "httpx"),
        ("step", "decision"),
        ("step", "tool"),
        ("event", "job.finished"),
    ]
    line = entries[2]
    assert line["level"] == "info"
    assert line["data"] == {"message": "HTTP Request: POST …", "exc": None}
    assert entries[3]["latency_ms"] == 100


def test_steps_keep_their_round_order_on_a_tie():
    # Parallel tool runs can save in the same millisecond.
    steps = [step(n, 2, {"kind": "tool", "name": f"t{n}"}) for n in (1, 2, 3)]
    entries = merge_timeline([event("x", 2)], steps, [])
    assert [e["data"].get("name") for e in entries if e["source"] == "step"] == ["t1", "t2", "t3"]


def test_step_kinds_tell_the_orchestrator_from_an_agent():
    assert step_kind({"kind": "decision", "next_action": "web_search_agent"}) == "decision"
    assert step_kind({"kind": "decision", "agent": "web_search_agent", "calls": []}) == "agent_decision"
    assert step_kind({"kind": "tool", "agent": "web_search_agent"}) == "tool"
    # Rows saved before `kind` existed.
    assert step_kind({"next_action": None}) == "decision"


def test_a_turn_summary_says_what_ran_and_how_long():
    job = Job(id=JOB, type="chat_reply", status="done", error=None, created_at=at(0), finished_at=at(4.25))
    steps = [
        step(1, 1, {"kind": "decision", "next_action": "web_search_agent"}),
        step(2, 2, {"kind": "decision", "agent": "web_search_agent", "next_action": "ignored", "calls": []}),
        step(3, 3, {"kind": "tool", "agent": "web_search_agent", "name": "web_search", "ok": True}, 700),
        step(4, 3, {"kind": "tool", "agent": "web_search_agent", "name": "fetch_page", "ok": False}, 90),
        # Chosen again: listed once.
        step(5, 4, {"kind": "decision", "next_action": "web_search_agent"}),
    ]
    calls = [event("llm.call", 4, name="chat_reply", ttft_ms=240, gen_per_sec=61.5)]
    turn = summarize_turn(job, "Qwen 4", "when is qwen 4 out?", steps, calls)
    assert turn["agents"] == ["web_search_agent"]
    assert [(t["name"], t["ok"], t["latency_ms"]) for t in turn["tools"]] == [
        ("web_search", True, 700),
        ("fetch_page", False, 90),
    ]
    assert turn["duration_ms"] == 4250
    assert (turn["ttft_ms"], turn["gen_per_sec"]) == (240, 61.5)
    assert turn["conversation_title"] == "Qwen 4"


def test_a_running_turn_has_no_duration_or_timings():
    job = Job(id=JOB, type="chat_reply", status="running", error=None, created_at=at(0), finished_at=None)
    turn = summarize_turn(job, None, None, [], [])
    assert turn["duration_ms"] is None
    assert turn["ttft_ms"] is None
    assert turn["agents"] == [] and turn["tools"] == []


def test_agents_describe_their_kind_and_tools():
    by_name = {a.name: agent_out(a) for a in AGENTS.values()}
    assert by_name["services_agent"].kind == "fixed"
    assert by_name["github_agent"].kind == "model_loop"
    tools = {t.name: t for t in by_name["web_search_agent"].tools}
    assert tools["web_search"].mutating is False
    assert tools["web_search"].provenance
