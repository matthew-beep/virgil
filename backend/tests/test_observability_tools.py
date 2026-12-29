"""The log tools (app/tools/observability.py; agents/"Observability Agent.md" §3–5).

The shaping is tested without a database. The rest runs against virgil_test:
the user comes from request_context, the caller's own job never shows,
"previous" works in a turn and fails clearly without one (MCP), short ids
resolve, and another user's job is "Not found". Server lines are faked: the
reading itself is tested in test_monitor.py.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app import db, request_context
from app import observability as obs
from app.agents.base import MAX_RESULT_CHARS
from app.models import Conversation, DecisionLog, Job, LogEvent, Message
from app.tools import observability as tools
from app.tools.base import run_tool
from tests.task_db import run_db

TOOLS = {t.name: t for t in tools.TOOLS}
T0 = datetime(2026, 12, 27, 18, 0, 0, tzinfo=UTC)
LA = ZoneInfo("America/Los_Angeles")


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    monkeypatch.setattr(tools, "local_zone", lambda: LA)


@pytest.fixture
def lines(monkeypatch):
    """Fake server lines: set `lines.items`, read back by every tool."""

    class Lines:
        items: list[dict] = []

    async def read(**filters):
        return _filter(Lines.items, **filters)

    monkeypatch.setattr(obs, "read_server_lines", read)
    monkeypatch.setattr(obs, "earliest_line_at", lambda: datetime.fromisoformat(Lines.items[0]["at"]) if Lines.items else None)
    return Lines


def _filter(items, *, last_n=None, since=None, until=None, job_id=None, request_id=None, **_):
    found = [
        line for line in items
        if (since is None or datetime.fromisoformat(line["at"]) >= since)
        and (until is None or datetime.fromisoformat(line["at"]) < until)
        and (not (job_id or request_id) or (job_id and (line.get("job_id") or "").startswith(job_id.replace("-", "")[:8]))
             or (request_id and line.get("request_id") == request_id))
    ]
    return found[-last_n:] if last_n else found


def line(seconds, message, *, job=None, req=None, level="INFO", exc=None):
    return {
        "at": (T0 + timedelta(seconds=seconds)).isoformat(), "level": level, "logger": "virgil.test",
        "message": message, "exc": exc, "job_id": job.hex if job else None, "request_id": req,
    }


TRACEBACK = "Traceback (most recent call last):\n" + "\n".join(f'  File "app/x.py", line {n}, in f{n}' for n in range(200)) + "\nValueError: the cause"


# ---- Shaping, no database ----


def test_a_traceback_keeps_its_last_lines():
    cut = tools._tb(TRACEBACK)
    assert cut.splitlines()[0].strip() == "… (earlier lines cut)"
    assert len(cut.splitlines()) == tools.TRACEBACK_LINES + 1
    assert cut.splitlines()[-1].strip() == "ValueError: the cause"


def test_a_traceback_loses_its_markers_and_long_paths():
    from app.config import REPO_ROOT

    raw = (
        "Traceback (most recent call last):\n"
        f'  File "{REPO_ROOT}/backend/app/tools/base.py", line 63, in run_tool\n'
        "    return ToolResult(ok=True, content=await tool.run(**args))\n"
        "                                       ^^^^^^^^^^^^^^^^^^^^^^\n"
        f'  File "{REPO_ROOT}/backend/.venv/lib/python3.14/site-packages/sqlalchemy/engine/base.py", line 9, in f\n'
        "    ~~~~~~~^^^^\n"
        '  File "/Library/Frameworks/Python.framework/Versions/3.14/lib/python3.14/asyncio/tasks.py", line 1, in g\n'
        "OSError: Connect call failed"
    )
    assert [line.strip() for line in tools._tb(raw).splitlines()] == [
        "Traceback (most recent call last):",
        'File "app/tools/base.py", line 63, in run_tool',
        "return ToolResult(ok=True, content=await tool.run(**args))",
        'File "sqlalchemy/engine/base.py", line 9, in f',
        'File "asyncio/tasks.py", line 1, in g',
        "OSError: Connect call failed",
    ]


def test_an_llm_call_reads_as_one_line_in_local_time():
    e = LogEvent(id=uuid.uuid7(), at=T0, kind="llm.call", level="info", job_id=uuid.uuid4(),
                 data={"name": "chat_reply", "status": "ok", "total_ms": 4210, "ttft_ms": 380, "gen_per_sec": 31.2})
    text = tools.event_line(e)
    assert text.startswith("Dec 27 10:00:00 info    llm.call job=")
    assert text.endswith("chat_reply ok 4210ms ttft 380ms 31.2 tok/s")


def test_a_time_without_an_offset_is_the_users():
    assert tools._parse_time("2026-12-27T10:00", "since") == T0
    assert tools._parse_time("2026-12-27T18:00+00:00", "since") == T0
    with pytest.raises(ValueError, match="isn't an ISO time"):
        tools._parse_time("yesterday", "since")


def test_fitting_cuts_and_says_so():
    many = [f"line {n} " + "x" * 200 for n in range(200)]
    kept, more = tools.fit(many)
    assert more and kept[0].startswith("line 0 ")
    assert len(json.dumps(kept)) <= tools.RESULT_CHARS
    newest, more = tools.fit_newest(many)
    assert more and newest[-1].startswith("line 199 ")


def test_a_long_timeline_keeps_its_start_and_its_end():
    many = [f"entry {n} " + "x" * 200 for n in range(200)]
    kept, left_out = tools.fit_ends(many)
    assert kept[0].startswith("entry 0 ") and kept[-1].startswith("entry 199 ")
    assert left_out > 0 and f"{left_out} entries left out" in "".join(kept)
    assert len(json.dumps(kept)) <= tools.RESULT_CHARS


def test_timeline_entries_say_what_each_step_did():
    tool = {"source": "step", "at": T0, "kind": "tool", "level": "info", "latency_ms": 700,
            "data": {"agent": "web_search_agent", "name": "web_search", "args": {"q": "qwen 4"}, "ok": False,
                     "error": "TimeoutError: ", "result": {"huge": "x" * 5000}}}
    text = tools.timeline_line(tool)
    assert 'tool web_search_agent.web_search({"q": "qwen 4"}) 700ms FAILED: TimeoutError:' in text
    assert "huge" not in text  # tool results are left out: the trace has them
    decision = {"source": "step", "at": T0, "kind": "decision", "level": "info", "latency_ms": 900,
                "data": {"kind": "decision", "next_action": "github_agent", "query": "how does stage.tsx work"}}
    assert tools.timeline_line(decision).endswith('decision 900ms  → github_agent query="how does stage.tsx work"')


# ---- Against virgil_test ----


@pytest.fixture
def as_test_db(monkeypatch):
    def use(db_):
        monkeypatch.setattr(db, "get_sessionmaker", lambda: db_.session)

    return use


async def _call(name, user_id, *, job=None, request=None, conversation=None, **args):
    """Call as `user_id`; inside a chat turn when `job` is given, else as over MCP."""
    tokens = [
        (request_context.user_id, request_context.user_id.set(user_id)),
        (request_context.job_id, request_context.job_id.set(job.hex if job else None)),
        (request_context.request_id, request_context.request_id.set(request)),
        (request_context.conversation_id, request_context.conversation_id.set(conversation)),
    ]
    try:
        return await run_tool(TOOLS[name], args)
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


async def _conversation(db_, user_id, *questions):
    """A conversation with one finished job per question, a second apart; the
    last one still running. Returns (conversation id, job ids)."""
    async with db_.session() as s, s.begin():
        conv = Conversation(user_id=user_id, title="Qwen 4")
        s.add(conv)
        await s.flush()
        jobs = []
        for n, question in enumerate(questions):
            at = T0 + timedelta(minutes=n)
            s.add(Message(conversation_id=conv.id, role="user", content=question, created_at=at))
            last = n == len(questions) - 1
            job = Job(user_id=user_id, type="chat_reply", conversation_id=conv.id, created_at=at + timedelta(seconds=1),
                      status="running" if last else "done", finished_at=None if last else at + timedelta(seconds=5))
            s.add(job)
            await s.flush()
            jobs.append(job.id)
    return conv.id, jobs


async def _events(db_, user_id, job, n, *, kind="llm.call", level="info", request=None, **data):
    async with db_.session() as s, s.begin():
        for i in range(n):
            s.add(LogEvent(id=uuid.uuid7(), at=T0 + timedelta(seconds=i), kind=kind, level=level, user_id=user_id,
                           job_id=job, request_id=request, data=data))


def test_the_current_turn_never_shows_and_doesnt_use_up_the_limit(as_test_db, lines):
    async def body(db_):
        as_test_db(db_)
        conv, (earlier, current) = await _conversation(db_, db_.user_id, "first", "anything fail today?")
        await _events(db_, db_.user_id, earlier, 3, name="earlier")
        await _events(db_, db_.user_id, current, 10, name="mine")
        await _events(db_, db_.user_id, None, 2, kind="message.sent", request="req-current")
        lines.items = [line(1, "earlier line", job=earlier), line(2, "my line", job=current), line(3, "my request", req="req-current")]
        turn = {"job": current, "request": "req-current", "conversation": conv}

        found = await _call("search_events", db_.user_id, limit=3, **turn)
        assert found.ok, found.error
        assert len(found.content["events"]) == 3
        assert all("earlier" in e for e in found.content["events"])

        turns = await _call("recent_turns", db_.user_id, **turn)
        assert [t.split()[3] for t in turns.content["turns"]] == [tools._short(earlier)]
        assert '"first"' in turns.content["turns"][0]

        said = await _call("server_lines", db_.user_id, **turn)
        assert [s.rsplit("  ", 1)[1] for s in said.content["lines"]] == ["earlier line"]

        itself = await _call("turn_timeline", db_.user_id, turn=tools._short(current), **turn)
        assert not itself.ok and "this turn itself" in itself.error

    run_db(body)


def test_previous_works_in_a_turn_and_says_why_not_over_mcp(as_test_db, lines):
    async def body(db_):
        as_test_db(db_)
        conv, (first, second, current) = await _conversation(db_, db_.user_id, "one", "two", "what happened last turn?")
        async with db_.session() as s, s.begin():
            s.add(DecisionLog(job_id=second, round=1, user_id=db_.user_id, conversation_id=conv, latency_ms=900,
                              decision={"kind": "decision", "next_action": "github_agent", "query": "two"}))
        await _events(db_, db_.user_id, second, 1, kind="job.error", level="error", message="boom", cause="exception", traceback=TRACEBACK)
        lines.items = []

        in_turn = await _call("turn_timeline", db_.user_id, job=current, conversation=conv, turn="previous")
        assert in_turn.ok, in_turn.error
        assert in_turn.content["turn"].startswith(f"job {tools._short(second)} (chat_reply) done")
        text = "\n".join(in_turn.content["entries"])
        assert "→ github_agent" in text and "message=boom" in text
        assert "\n    ValueError: the cause" in text

        over_mcp = await _call("turn_timeline", db_.user_id, turn="previous")
        assert not over_mcp.ok and '"previous" only works inside a chat turn' in over_mcp.error

    run_db(body)


def test_short_ids_resolve_and_another_users_job_is_not_found(as_test_db, lines):
    async def body(db_):
        as_test_db(db_)
        _, (mine, _running) = await _conversation(db_, db_.user_id, "mine", "now")
        _, (theirs, _) = await _conversation(db_, db_.other_user_id, "theirs", "now")
        lines.items = []

        by_short = await _call("turn_timeline", db_.user_id, turn=tools._short(mine))
        assert by_short.ok, by_short.error
        dashed = await _call("turn_timeline", db_.user_id, turn=str(mine))
        assert dashed.ok, dashed.error

        other = await _call("turn_timeline", db_.user_id, turn=tools._short(theirs))
        assert not other.ok and other.error.startswith("ValueError: Not found")
        nothing = await _call("turn_timeline", db_.user_id, turn="00000000")
        assert not nothing.ok and nothing.error.startswith("ValueError: Not found")

    run_db(body)


def test_last_error_finds_the_most_recent_failed_turn(as_test_db, lines):
    async def body(db_):
        as_test_db(db_)
        _, jobs = await _conversation(db_, db_.user_id, "a", "b", "c")
        async with db_.session() as s, s.begin():
            for job in jobs[:2]:
                (await s.get(Job, job)).status = "error"
                (await s.get(Job, job)).error = f"failed {job.hex[:8]}"
        lines.items = []
        found = await _call("turn_timeline", db_.user_id, turn="last_error")
        assert found.ok, found.error
        assert found.content["turn"].startswith(f"job {tools._short(jobs[1])}")
        assert f"error: failed {jobs[1].hex[:8]}" in found.content["turn"]

    run_db(body)


def test_a_big_log_stays_under_the_agent_loops_cut(as_test_db, lines):
    async def body(db_):
        as_test_db(db_)
        conv, jobs = await _conversation(db_, db_.user_id, *[f"question {n} " + "q" * 300 for n in range(40)])
        await _events(db_, db_.user_id, jobs[0], 150, kind="job.error", level="error",
                      message="m" * 500, cause="exception", traceback=TRACEBACK)
        async with db_.session() as s, s.begin():
            for n in range(80):
                s.add(DecisionLog(job_id=jobs[0], round=n + 1, user_id=db_.user_id, conversation_id=conv, latency_ms=10,
                                  decision={"kind": "tool", "agent": "a", "name": "t", "args": {"x": "y" * 1000}, "ok": True}))
        lines.items = [line(n, "z" * 2000, job=jobs[0], level="ERROR", exc=TRACEBACK) for n in range(300)]

        for name, args in [
            ("search_events", {"limit": 100}),
            ("recent_turns", {"limit": 30}),
            ("turn_timeline", {"turn": tools._short(jobs[0])}),
            ("server_lines", {"last_n": 200}),
        ]:
            result = await _call(name, db_.user_id, **args)
            assert result.ok, (name, result.error)
            assert len(json.dumps(result.content, default=str)) < MAX_RESULT_CHARS, name
            assert result.content["more"] is True, name

    run_db(body)
