"""What the reply's prompt is told after the orchestrator loop, and how an agent
that runs out of steps hands back its findings. No model, no database."""

import asyncio
from types import SimpleNamespace

from app.agents import base
from app.agents.base import Agent, Findings, ToolCall
from app.agents.orchestrator import Evidence
from app.events import emit_sse
from app.tools.base import ToolResult


# ---- ask_user reaches the reply (Bugs and Issues B8) ----


def test_no_evidence_is_empty():
    assert Evidence().text() == ""


def test_ask_user_tells_the_reply_to_ask():
    text = Evidence(ask_user=["Which service?", "Since when?"]).text()
    assert "Ask them" in text
    assert "- Which service?" in text and "- Since when?" in text
    assert "Evidence gathered" not in text


def test_ask_user_with_nothing_listed_still_asks():
    text = Evidence(ask_user=[]).text()
    assert "Ask them" in text and "What's missing" not in text


# ---- an empty wrap-up isn't a fixed agent's findings (B2) ----


class _Steps:
    user_id = conversation_id = None

    async def save(self, step, ms):
        pass


def _wrap_up(turn):
    agent = Agent(name="test_agent", description="", tools=[], instructions="x", max_steps=0)

    async def fake_ask(*args):
        return turn

    async def run():
        base_ask, base._ask = base._ask, fake_ask
        try:
            results = [(ToolCall("t"), ToolResult(ok=True, content={"big": "x" * 1000}))]
            items = [item async for item in base._model_loop(agent, {}, "q", _Steps(), results)]
        finally:
            base._ask = base_ask
        return items[-1]

    return asyncio.run(run())


def _turn(text):
    return SimpleNamespace(text=text, calls=[], message={}, truncated=False, ms=5)


def test_empty_wrap_up_is_unfinished():
    findings = _wrap_up(_turn("   "))
    assert isinstance(findings, Findings)
    assert findings.text is not None and "stopped early" in findings.text
    assert not findings.complete
    assert "x" * 1000 not in Evidence(findings=[findings]).text()


def test_failed_wrap_up_is_unfinished():
    findings = _wrap_up(None)
    assert findings.text is not None and "stopped early" in findings.text
    assert not findings.complete


# ---- SSE with values JSON can't hold (B7) ----


def test_sse_serializes_non_json_values():
    from uuid import uuid4

    out = emit_sse(1, {"type": "tool_call", "id": uuid4()})
    assert out.startswith("id: 1")
