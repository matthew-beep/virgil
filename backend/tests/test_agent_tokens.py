"""How long a model-loop agent's answers may be: each agent's own max_tokens,
passed to every model call in its loop. See app/agents/base.py."""

import asyncio
import uuid

from app import llm
from app.agents import base
from app.agents.base import AGENT_MAX_TOKENS, Agent
from app.agents.steps import Steps


def steps() -> Steps:
    return Steps(job_id=uuid.uuid4(), user_id=uuid.uuid4(), conversation_id=uuid.uuid4(), message_id=1)


def ask_with(monkeypatch, agent: Agent) -> int:
    """The max_tokens one model call in `agent`'s loop asks for."""
    asked = {}

    async def complete_with_tools(messages, tools, max_tokens, temperature=None, think=False):
        asked["max_tokens"] = max_tokens
        return llm.ToolTurn(text="ANSWERED: done", calls=[], message={}, truncated=False, timings=None)

    monkeypatch.setattr(base.llm, "complete_with_tools", complete_with_tools)
    monkeypatch.setattr(base, "record_event", lambda *a, **kw: None)
    asyncio.run(base._ask(agent, [], [], steps()))
    return asked["max_tokens"]


def test_an_agent_asks_for_the_default_unless_it_says_otherwise(monkeypatch):
    agent = Agent(name="a", description="", tools=[], instructions="x")
    assert agent.max_tokens == AGENT_MAX_TOKENS
    assert ask_with(monkeypatch, agent) == AGENT_MAX_TOKENS


def test_an_agent_with_its_own_limit_asks_for_it(monkeypatch):
    agent = Agent(name="a", description="", tools=[], instructions="x", max_tokens=2048)
    assert ask_with(monkeypatch, agent) == 2048
