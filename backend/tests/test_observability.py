"""The shared queries' pure parts: merging a turn's timeline, summarizing a turn,
describing agents. No database; the SQL is exercised against a running backend.
See docs/specs/Monitor.md §9–11."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.agents import AGENTS
from app.api.agents import agent_out
from app.models import DecisionLog, Job, LogEvent
from app.observability import merge_timeline, step_kind, summarize_turn
from app.schemas import MarkSeen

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


def test_a_finished_turn_is_unseen_until_marked_and_a_running_one_never_is():
    def seen(status: str, seen_at: datetime | None) -> bool:
        job = Job(id=JOB, type="chat_reply", status=status, created_at=at(0), finished_at=at(1), seen_at=seen_at)
        return summarize_turn(job, None, None, [], [])["seen"]

    assert seen("running", None) is True
    assert seen("done", None) is False
    assert seen("error", None) is False
    assert seen("done", at(2)) is True


def test_mark_seen_takes_exactly_one_target():
    assert MarkSeen(job_ids=[JOB]).job_ids == [JOB]
    assert MarkSeen(conversation_id=JOB).conversation_id == JOB
    assert MarkSeen(all=True).all
    for bad in ({}, {"all": False}, {"job_ids": [JOB], "all": True}, {"job_ids": []}):
        with pytest.raises(ValidationError):
            MarkSeen(**bad)


def test_agents_describe_their_kind_and_tools():
    by_name = {a.name: agent_out(a) for a in AGENTS.values()}
    assert by_name["services_agent"].kind == "fixed"
    assert by_name["github_agent"].kind == "model_loop"
    tools = {t.name: t for t in by_name["web_search_agent"].tools}
    assert tools["web_search"].mutating is False
    assert tools["web_search"].provenance


# ---- Server lines: the log file (Monitor §6) ----

import json  # noqa: E402
import logging  # noqa: E402
from collections import deque  # noqa: E402

import pytest  # noqa: E402

from app import monitor  # noqa: E402
from app.observability import earliest_line_at, server_lines  # noqa: E402

JOB_HEX = "9c1e44b2" + "0" * 24
REQ_HEX = "3f2a91c0" + "1" * 24


def a_line(at_: str, message: str, *, level="INFO", logger="virgil.http", job=None, req=None, exc=None) -> dict:
    return {"type": "log", "at": at_, "level": level, "logger": logger, "request_id": req, "job_id": job,
            "message": message, "exc": exc}


@pytest.fixture
def log_dir(tmp_path, monkeypatch):
    """Three days of files: two rotated, and today's."""
    files = {
        "server.jsonl.2026-11-19": [a_line("2026-11-19T10:00:00.000+00:00", "tuesday")],
        "server.jsonl.2026-11-20": [
            a_line("2026-11-20T09:00:00.000+00:00", "wednesday morning"),
            a_line("2026-11-20T23:59:59.000+00:00", "a crash", level="ERROR", logger="virgil.jobs", exc="Traceback…\nValueError: boom"),
        ],
        "server.jsonl": [
            a_line("2026-11-21T08:00:00.000+00:00", "POST /api/chat 202", req=REQ_HEX),
            a_line("2026-11-21T08:00:01.000+00:00", "HTTP Request: POST …/v1/chat", logger="httpx", job=JOB_HEX, req=REQ_HEX),
            a_line("2026-11-21T08:00:02.000+00:00", "Application startup complete.", logger="uvicorn.error"),
        ],
    }
    for name, lines in files.items():
        (tmp_path / name).write_text("".join(json.dumps(line) + "\n" for line in lines) + ('{"cut sh' if name == "server.jsonl" else ""))
    # Not a day: ignored.
    (tmp_path / "server.jsonl.bak").write_text(json.dumps(a_line("2026-01-01T00:00:00+00:00", "junk")) + "\n")
    monkeypatch.setattr(monitor, "_log_dir", tmp_path)
    return tmp_path


def messages(lines: list[dict]) -> list[str]:
    return [line["message"] for line in lines]


def test_lines_come_oldest_first_across_files_and_skip_broken_ones(log_dir):
    assert messages(server_lines()) == [
        "tuesday", "wednesday morning", "a crash",
        "POST /api/chat 202", "HTTP Request: POST …/v1/chat", "Application startup complete.",
    ]


def test_last_n_keeps_the_newest(log_dir):
    assert messages(server_lines(last_n=2)) == ["HTTP Request: POST …/v1/chat", "Application startup complete."]


def test_a_time_range(log_dir):
    lines = server_lines(since=datetime(2026, 11, 20, 12, tzinfo=UTC), until=datetime(2026, 11, 21, 8, 0, 1, tzinfo=UTC))
    assert messages(lines) == ["a crash", "POST /api/chat 202"]


def test_files_named_for_days_before_since_are_not_read(log_dir):
    (log_dir / "server.jsonl.2026-11-19").write_text("this would fail to parse if read\n")
    assert messages(server_lines(since=datetime(2026, 11, 20, tzinfo=UTC)))[0] == "wednesday morning"


def test_level_logger_and_text(log_dir):
    assert messages(server_lines(level="warning")) == ["a crash"]
    assert messages(server_lines(logger="virgil")) == ["tuesday", "wednesday morning", "a crash", "POST /api/chat 202"]
    assert messages(server_lines(logger="virgil.jobs")) == ["a crash"]
    assert messages(server_lines(logger="uvicorn")) == ["Application startup complete."]
    # A prefix of the logger's name, not of any string: "virgil.h" isn't "virgil.http".
    assert server_lines(logger="virgil.h") == []
    assert messages(server_lines(text="valueerror")) == ["a crash"]  # in the traceback


def test_ids_match_short_and_either(log_dir):
    assert messages(server_lines(job_id="9c1e44b2")) == ["HTTP Request: POST …/v1/chat"]
    dashed = str(uuid.UUID(JOB_HEX))
    assert messages(server_lines(job_id=dashed)) == ["HTTP Request: POST …/v1/chat"]
    # A turn's lines: the request's, and the job's.
    assert messages(server_lines(job_id=JOB_HEX, request_id=REQ_HEX)) == [
        "POST /api/chat 202", "HTTP Request: POST …/v1/chat",
    ]


def test_earliest_line(log_dir):
    assert earliest_line_at() == datetime(2026, 11, 19, 10, tzinfo=UTC)


def test_without_a_file_lines_come_from_the_buffer(monkeypatch):
    monkeypatch.setattr(monitor, "_log_dir", None)
    monkeypatch.setattr(monitor, "_buffer", deque([a_line("2026-11-21T08:00:00+00:00", "buffered", logger="httpx")]))
    assert messages(server_lines(logger="httpx")) == ["buffered"]


def test_the_handler_writes_each_line_to_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "_loop", None)  # no hub: the file only
    monitor.close_log_file()
    monitor.open_log_file(tmp_path)
    try:
        log = logging.getLogger("virgil.test_file")
        log.propagate = False
        # Tests configure no logging, so the root's WARNING would drop INFO first.
        log.setLevel(logging.INFO)
        log.addHandler(handler := monitor.MonitorHandler(logging.INFO))
        log.info("to the %s", "file")
        log.removeHandler(handler)
    finally:
        monitor.close_log_file()  # stops the writer thread, flushing what's queued
    written = [json.loads(raw) for raw in (tmp_path / "server.jsonl").read_text().splitlines()]
    assert [(w["logger"], w["message"], w["level"]) for w in written] == [("virgil.test_file", "to the file", "INFO")]
