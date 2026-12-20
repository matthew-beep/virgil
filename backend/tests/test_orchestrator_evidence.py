"""What the reply's prompt is told after the orchestrator loop, how an agent
that runs out of steps hands back its findings, and what a failed decision does
to the turn. No model, no database."""

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from app import turns
from app.agents import base, orchestrator
from app.agents.base import Agent, Findings, ToolCall
from app.agents.orchestrator import Decided, DecisionFailed, Evidence, RoutingFailed, gather_evidence
from app.agents.steps import Steps
from app.schemas import Decision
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


# ---- evidence kept inside the window (fit_evidence) ----

from app.agents import orchestrator
from app.config import get_settings


def _chars(prompt):
    """A fake token count: one token per character of text."""
    total = 0
    for m in prompt:
        content = m["content"]
        parts = [content] if isinstance(content, str) else [p.get("text", "") for p in content]
        total += sum(len(p) for p in parts)
    return total


@pytest.fixture
def counted(monkeypatch):
    async def count_prompt(prompt, think):
        return _chars(prompt)

    async def count_text(text):
        return len(text)

    monkeypatch.setattr(orchestrator.llm, "count_prompt", count_prompt)
    monkeypatch.setattr(orchestrator.llm, "count_text", count_text)


def _excerpt(path, lines):
    return {"repo": "o/r", "path": path, "ref": "main", "start": 1, "end": lines, "code": "\n".join(["x" * 40] * lines), "cut": False}


def _evidence():
    findings = Findings(
        agent="github_agent",
        results=[],
        text="FINDINGS: see small.py:1 and big.py:1-50",
        outcome="answered",
        excerpts=[_excerpt("small.py", 2), _excerpt("big.py", 50)],
    )
    return Evidence(findings=[findings])


def _prompt(*history):
    return [{"role": "system", "content": "sys"}, *({"role": "user", "content": h} for h in history)]


def _fit(prompt, evidence, limit):
    n_ctx = limit + get_settings().thinking_answer_allowance
    return asyncio.run(orchestrator.fit_evidence(prompt, evidence, False, n_ctx))


def test_evidence_that_fits_is_unchanged(counted):
    prompt, evidence = _prompt("question"), _evidence()
    fitted = _fit(prompt, evidence, 100_000)
    assert fitted.prompt == orchestrator.with_evidence(prompt, evidence)
    assert (fitted.excerpts_cut, fitted.messages_dropped) == (0, 0)


def test_largest_excerpt_goes_first(counted):
    prompt, evidence = _prompt("question"), _evidence()
    full = _chars(orchestrator.with_evidence(prompt, evidence))
    # Over by a little: cutting big.py (~2,000 characters) is enough.
    fitted = _fit(prompt, evidence, full - 100)
    text = fitted.prompt[-1]["content"]
    assert fitted.excerpts_cut == 1 and fitted.messages_dropped == 0
    assert "big.py:1-50]" not in text and "small.py:1-2]" in text
    assert "1 more cited code excerpt(s)" in text
    assert "FINDINGS: see small.py:1" in text
    assert fitted.tokens <= full - 100


def test_findings_text_stays_and_history_goes_last(counted):
    prompt, evidence = _prompt("old " * 500, "question"), _evidence()
    no_code = _chars(_prompt("question")) + len(evidence.findings[0].text) + 600
    fitted = _fit(prompt, evidence, no_code)
    text = fitted.prompt[-1]["content"]
    assert fitted.excerpts_cut == 2 and fitted.messages_dropped == 1
    assert [m["content"] for m in fitted.prompt[:-1]] == ["sys"]
    assert text.startswith("question") and "FINDINGS: see small.py:1" in text
    assert fitted.tokens <= no_code


def test_uncounted_prompt_goes_as_is(monkeypatch):
    async def fail(*args):
        raise orchestrator.httpx.ConnectError("down")

    monkeypatch.setattr(orchestrator.llm, "count_prompt", fail)
    prompt, evidence = _prompt("question"), _evidence()
    fitted = _fit(prompt, evidence, 10)
    assert fitted.prompt == orchestrator.with_evidence(prompt, evidence) and fitted.tokens is None


# ---- a failed decision is never silent (B17) ----

_IDS = {"job_id": uuid.uuid4(), "user_id": uuid.uuid4(), "conversation_id": uuid.uuid4(), "message_id": 1}
_PROMPT = [{"role": "user", "content": "yes"}]


@pytest.fixture
def quiet(monkeypatch):
    """No database and no event log: steps and events go nowhere."""

    async def no_save(self, step, ms):
        pass

    monkeypatch.setattr(Steps, "save", no_save)
    monkeypatch.setattr(orchestrator, "record_event", lambda *a, **k: None)


def _decided(action):
    decision = Decision.model_validate(
        {"objective": "o", "known": [], "unknown": [], "next_action": action, "query": "q", "confidence": 0.9}
    )
    return Decided(decision, 5)


def _gather(evidence):
    async def run():
        return [e async for e in gather_evidence(_PROMPT, evidence, **_IDS)]

    return asyncio.run(run())


def test_cut_off_form_says_too_long(quiet, monkeypatch):
    async def cut_off(*args):
        return '{"objective": "Add notes", "query": "T-2: ... T-15', {"predicted_n": orchestrator.MAX_TOKENS}

    monkeypatch.setattr(orchestrator.llm, "complete_json", cut_off)
    got = asyncio.run(orchestrator.decide(_PROMPT, user_id=_IDS["user_id"], conversation_id=_IDS["conversation_id"]))
    assert isinstance(got, DecisionFailed) and "too long" in got.reason


def test_bad_form_under_the_cap_isnt_called_too_long(quiet, monkeypatch):
    async def bad(*args):
        return "{not json", {"predicted_n": 12}

    monkeypatch.setattr(orchestrator.llm, "complete_json", bad)
    got = asyncio.run(orchestrator.decide(_PROMPT, user_id=_IDS["user_id"], conversation_id=_IDS["conversation_id"]))
    assert isinstance(got, DecisionFailed) and "too long" not in got.reason


def test_first_decision_failing_raises_before_any_agent(quiet, monkeypatch):
    async def fail(*args, **kwargs):
        return DecisionFailed("the request was too long to route in one go")

    async def no_agent(*args):
        raise AssertionError("no agent may run")
        yield

    monkeypatch.setattr(orchestrator, "decide", fail)
    monkeypatch.setattr(orchestrator, "run_agent", no_agent)
    with pytest.raises(RoutingFailed, match="too long"):
        _gather(Evidence())


def test_later_decision_failing_replies_with_what_was_found(quiet, monkeypatch):
    answers = iter([_decided("tasks_agent"), DecisionFailed("the model server didn't answer")])

    async def decide(*args, **kwargs):
        return next(answers)

    async def partial(agent, query, steps):
        yield Findings(agent="tasks_agent", results=[], text="PARTIAL: T-5 status todo → done", outcome="partial")

    monkeypatch.setattr(orchestrator, "decide", decide)
    monkeypatch.setattr(orchestrator, "run_agent", partial)
    evidence = Evidence()
    _gather(evidence)
    assert evidence.stopped_early
    text = evidence.text()
    assert "T-5 status todo → done" in text and "nothing more was looked up or changed" in text


def test_routing_failed_ends_the_turn_with_an_error(monkeypatch):
    async def load_prompt(conversation_id):
        return list(_PROMPT)

    async def no_count(*args):
        return None

    async def fail(*args, **kwargs):
        raise RoutingFailed("the request was too long to route in one go")
        yield

    def no_reply(*args):
        raise AssertionError("the reply model may not be called")

    async def no_keep(*args, **kwargs):
        raise AssertionError("nothing to keep")

    monkeypatch.setattr(turns.context, "load_prompt", load_prompt)
    monkeypatch.setattr(turns, "_count_prompt", no_count)
    monkeypatch.setattr(turns, "gather_evidence", fail)
    monkeypatch.setattr(turns.llm, "stream_chat", no_reply)
    monkeypatch.setattr(turns, "_keep_cut_short", no_keep)
    turn = turns.Turn(
        job_id=_IDS["job_id"], user_id=_IDS["user_id"], conversation_id=_IDS["conversation_id"],
        is_first_reply=False, message_id=1, question="yes", think=False,
    )

    async def run():
        return [e async for e in turns.run_turn(turn)]

    events = asyncio.run(run())
    assert events == [
        {
            "type": "error",
            "message": "Virgil couldn't work out how to handle this message: the request was too long "
            "to route in one go. Nothing was looked up or changed.",
        }
    ]
