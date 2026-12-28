"""run_turn sends ui_action after the agents and before the reply (Core Model §5.2)."""

import asyncio
import uuid

import pytest

from app import turns

_IDS = {"job_id": uuid.uuid4(), "user_id": uuid.uuid4(), "conversation_id": uuid.uuid4()}


def _decision(show):
    return {
        "type": "decision", "latency_ms": 5,
        "decision": {"objective": "o", "known": [], "unknown": [], "next_action": "diagrams_agent",
                     "query": "q", "confidence": 0.9, "show": show},
    }


def _tool_call(name, result, ok=True):
    return {"type": "tool_call", "agent": "diagrams_agent", "name": name, "args": {}, "ok": ok,
            "result": result, "error": None, "latency_ms": 5}


def _events_before_reply(monkeypatch, gathered):
    """The turn's events up to the reply's first token."""

    async def load_prompt(conversation_id):
        return [{"role": "user", "content": "q"}]

    async def no_count(*args):
        return None

    async def gather(*args, **kwargs):
        for event in gathered:
            yield event

    async def reply(*args):
        yield {"type": "token", "content": "Here"}

    async def no_keep(*args, **kwargs):
        pass

    monkeypatch.setattr(turns.context, "load_prompt", load_prompt)
    monkeypatch.setattr(turns, "_count_prompt", no_count)
    monkeypatch.setattr(turns, "gather_evidence", gather)
    monkeypatch.setattr(turns.llm, "stream_chat", reply)
    monkeypatch.setattr(turns, "_keep_cut_short", no_keep)
    monkeypatch.setattr(turns, "record_event", lambda *a, **k: None)
    turn = turns.Turn(**_IDS, is_first_reply=False, message_id=1, question="q", think=False)

    async def run():
        events, stream = [], turns.run_turn(turn)
        async for event in stream:
            events.append(event)
            if event["type"] == "token":
                break
        await stream.aclose()
        return events

    return [e["type"] if e["type"] != "ui_action" else e for e in asyncio.run(run())]


@pytest.mark.parametrize(("show", "action"), [(True, "open"), (False, "offer")])
def test_a_diagram_read_is_opened_or_offered(monkeypatch, show, action):
    events = _events_before_reply(
        monkeypatch, [_decision(show), _tool_call("read_diagram", {"ref": "D-2", "title": "t"})]
    )
    assert events == [
        "decision", "tool_call", {"type": "ui_action", "action": action, "target": {"ref": "D-2"}}, "token",
    ]


def test_any_decision_saying_show_counts(monkeypatch):
    events = _events_before_reply(
        monkeypatch,
        [_decision(True), _tool_call("read_diagram", {"ref": "D-2"}), _decision(False)],
    )
    assert {"type": "ui_action", "action": "open", "target": {"ref": "D-2"}} in events


def test_nothing_renderable_sends_no_ui_action(monkeypatch):
    events = _events_before_reply(
        monkeypatch,
        [_decision(True), _tool_call("read_diagram", None, ok=False), _tool_call("web_search", {"ref": "D-3"})],
    )
    assert events == ["decision", "tool_call", "tool_call", "token"]


def test_no_agent_no_ui_action(monkeypatch):
    assert _events_before_reply(monkeypatch, [_decision(False)]) == ["decision", "token"]
