"""stage_target: what a turn's tool calls would put on the stage (Core Model §5.2)."""

from app.agents.base import MAX_RESULT_CHARS, trim
from app.stage_targets import KINDS, stage_target


def tool(name, result=None, ok=True, **args):
    """A tool step as decision_log saves it."""
    return {"kind": "tool", "agent": "diagrams_agent", "name": name, "args": args, "ok": ok, "result": result, "error": None}


def event(name, result=None, ok=True, **args):
    """The same step as its tool_call event."""
    return {"type": "tool_call", "agent": "diagrams_agent", "name": name, "args": args, "ok": ok, "result": result,
            "error": None, "latency_ms": 5}


def diagram(ref):
    return {"ref": ref, "title": "Homelab", "notes": None, "mermaid": "flowchart LR", "version": 1}


def test_a_read_diagram_is_the_target():
    assert stage_target([tool("read_diagram", diagram("D-2"), diagram="D-2")]) == {"ref": "D-2"}


def test_tool_call_events_work_the_same():
    assert stage_target([event("read_diagram", diagram("D-2"), diagram="2")]) == {"ref": "D-2"}


def test_no_tool_calls_no_target():
    assert stage_target([]) is None


def test_a_failed_call_does_not_count():
    assert stage_target([tool("read_diagram", None, ok=False, diagram="D-99")]) is None


def test_a_made_diagram_beats_what_was_read_before_and_after():
    steps = [
        tool("list_diagrams", {"diagrams": [{"ref": "D-1"}]}),
        tool("read_diagram", diagram("D-1"), diagram="D-1"),
        tool("create_diagram", diagram("D-8"), title="Backups"),
        tool("read_diagram", diagram("D-1"), diagram="D-1"),
    ]
    assert stage_target(steps) == {"ref": "D-8"}


def test_the_latest_read_wins():
    steps = [tool("read_diagram", diagram("D-2")), tool("read_diagram", diagram("D-5"))]
    assert stage_target(steps) == {"ref": "D-5"}


def test_the_latest_write_wins():
    steps = [tool("create_diagram", diagram("D-8")), tool("edit_diagram", {**diagram("D-3"), "changed": []})]
    assert stage_target(steps) == {"ref": "D-3"}


def test_a_failed_write_leaves_the_read():
    steps = [tool("read_diagram", diagram("D-2")), tool("edit_diagram", None, ok=False, diagram="D-2")]
    assert stage_target(steps) == {"ref": "D-2"}


def test_listing_diagrams_opens_nothing():
    assert stage_target([tool("list_diagrams", {"diagrams": [{"ref": "D-1"}, {"ref": "D-2"}]})]) is None


def test_other_agents_tools_are_skipped():
    steps = [
        tool("web_search", {"results": [{"ref": "D-4"}]}),
        tool("read_file", {"ref": "D-4", "content": "..."}),
        tool("read_diagram", diagram("D-2")),
    ]
    assert stage_target(steps) == {"ref": "D-2"}


def test_task_kinds_are_not_offered_until_the_stage_renders_them():
    steps = [
        tool("get_task", {"ref": "T-12"}, task="T-12"),
        tool("update_task", {"ref": "T-12"}, task="T-12", status="done"),
        tool("list_tasks", {"tasks": []}, project="Virgil"),
    ]
    assert stage_target(steps) is None
    # A task write in the same turn doesn't hide the diagram that was read.
    assert stage_target([tool("read_diagram", diagram("D-2")), *steps]) == {"ref": "D-2"}


def test_the_ref_comes_from_the_result_and_must_be_well_formed():
    assert stage_target([tool("read_diagram", {"title": "no ref"}, diagram="D-2")]) is None
    assert stage_target([tool("read_diagram", {"ref": "T-2"}, diagram="D-2")]) is None
    assert stage_target([tool("read_diagram", {"ref": "D-2; drop"}, diagram="D-2")]) is None
    assert stage_target([tool("read_diagram", {"ref": 2}, diagram="D-2")]) is None
    assert stage_target([tool("read_diagram", "D-2", diagram="D-2")]) is None
    assert stage_target([tool("read_diagram", None, diagram="D-2")]) is None


def test_decision_rows_are_skipped():
    steps = [
        {"kind": "decision", "next_action": "diagrams_agent", "query": "q", "show": True, "name": "read_diagram",
         "ok": True, "result": {"ref": "D-9"}},
        tool("read_diagram", diagram("D-2")),
    ]
    assert stage_target(steps) == {"ref": "D-2"}


def test_a_big_diagram_keeps_its_ref_when_trimmed():
    big = {**diagram("D-2"), "mermaid": "x" * (MAX_RESULT_CHARS + 1)}
    kept = trim(big)
    assert kept["truncated"] is True and kept["ref"] == "D-2"
    assert stage_target([tool("read_diagram", kept)]) == {"ref": "D-2"}


def test_task_targets_once_renderable(monkeypatch):
    """What T-75 turns on: one task made, or a list with its filters."""
    from app import stage_targets

    sources = {name: s for kind in KINDS.values() for name, s in kind.tools.items()}
    monkeypatch.setattr(stage_targets, "_SOURCES", sources)

    made = {"tasks": [{"ref": "T-40", "title": "x", "result": "created"}]}
    assert stage_target([tool("create_tasks", made)]) == {"ref": "T-40"}
    several = {"tasks": [{"ref": "T-40"}, {"ref": "T-41"}]}
    assert stage_target([tool("create_tasks", several)]) is None
    listed = tool("list_tasks", {"tasks": []}, project="Virgil", status=["todo"], text="ignored")
    assert stage_target([listed]) == {"list": "tasks", "project": "Virgil", "status": ["todo"]}
    assert stage_target([tool("list_tasks", {"tasks": []})]) == {"list": "tasks"}


# On reload: each reply's target from its turn's saved rows (app/api/conversations.py).

from datetime import datetime, timezone
from types import SimpleNamespace
import uuid

from app.api.conversations import _attach_decisions
from app.schemas import MessageOut


def _message(id, role):
    return MessageOut(id=id, role=role, content="", model=None, stopped=False, truncated=False,
                      created_at=datetime.now(timezone.utc))


def _row(question, job, decision):
    return SimpleNamespace(message_id=question, job_id=job, decision=decision, latency_ms=5)


_SHOWN = {"kind": "decision", "next_action": "diagrams_agent", "query": "q", "show": True}


def test_a_reloaded_reply_carries_its_target():
    question, reply = _message(1, "user"), _message(2, "assistant")
    job = uuid.uuid4()
    _attach_decisions([question, reply], [_row(1, job, _SHOWN), _row(1, job, tool("read_diagram", diagram("D-2")))])
    assert reply.stage_target == {"ref": "D-2"}
    assert question.stage_target is None


def test_a_regenerated_reply_takes_its_newest_turn():
    question, reply = _message(1, "user"), _message(2, "assistant")
    old, new = uuid.uuid4(), uuid.uuid4()
    rows = [_row(1, old, tool("read_diagram", diagram("D-2"))), _row(1, new, tool("read_diagram", diagram("D-5")))]
    _attach_decisions([question, reply], rows)
    assert reply.stage_target == {"ref": "D-5"}


def test_a_reply_without_tool_calls_has_no_target():
    question, reply = _message(1, "user"), _message(2, "assistant")
    _attach_decisions([question, reply], [_row(1, uuid.uuid4(), {**_SHOWN, "next_action": None})])
    assert reply.stage_target is None
