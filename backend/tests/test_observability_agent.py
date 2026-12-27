"""observability_agent (agents/"Observability Agent.md" §6) and the {time} its
instructions need. Which agent a question goes to is checked against the live
model by app/scripts/decision_test.py, not here."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.agents import AGENTS
from app.agents import base as agent_base
from app.agents.observability import observability_agent
from app.agents.orchestrator import AGENT_LIST, INSTRUCTIONS, agent_for
from app.tools import observability as log_tools


def test_registered_and_read_only_with_the_four_log_tools():
    assert AGENTS["observability_agent"] is observability_agent
    assert {t.name for t in observability_agent.tools} == {t.name for t in log_tools.TOOLS}
    assert not any(t.mutating for t in observability_agent.tools)
    # No read-only variant needed: it never writes, after any agent.
    assert agent_for("observability_agent", ["web_search_agent"]) is observability_agent


def test_the_orchestrator_sees_it_and_a_rule_for_it():
    assert "- observability_agent: What Virgil itself did" in AGENT_LIST
    assert "needs observability_agent" in INSTRUCTIONS


def test_date_and_time_are_filled_in_the_users_zone(monkeypatch):
    monkeypatch.setattr(agent_base, "local_zone", lambda: ZoneInfo("America/Los_Angeles"))
    now = datetime(2026, 12, 27, 22, 5, tzinfo=UTC)
    filled = agent_base.fill_instructions(observability_agent.instructions, now)
    assert filled.startswith("Today is Sunday, 2026-12-27 and the time is 14:05 (UTC-08:00).")
    assert "{date}" not in filled and "{time}" not in filled


def test_the_date_is_the_users_not_the_servers(monkeypatch):
    # 02:00 UTC on the 28th is still the 27th in Los Angeles.
    monkeypatch.setattr(agent_base, "local_zone", lambda: ZoneInfo("America/Los_Angeles"))
    filled = agent_base.fill_instructions("{date}", datetime(2026, 12, 28, 2, 0, tzinfo=UTC))
    assert filled == "Sunday, 2026-12-27"


def test_every_agents_instructions_fill_without_leftovers():
    for agent in AGENTS.values():
        if agent.instructions:
            filled = agent_base.fill_instructions(agent.instructions)
            assert "{date}" not in filled and "{time}" not in filled, agent.name
