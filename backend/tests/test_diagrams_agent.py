"""diagrams_agent and the orchestrator's rule that holds its writes back once
another agent has run in the turn (agents/"Diagrams Agent.md")."""

from app.agents import AGENTS
from app.agents.diagrams import diagrams_agent, diagrams_agent_read_only
from app.agents.orchestrator import agent_for
from app.agents.tasks import tasks_agent_read_only


def _writes(agent):
    return {t.name for t in agent.tools if t.mutating}


def test_registered_with_its_write_tools():
    assert AGENTS["diagrams_agent"] is diagrams_agent
    assert _writes(diagrams_agent) == {"create_diagram", "edit_diagram"}


def test_the_read_only_variant_can_only_read():
    assert diagrams_agent_read_only.name == "diagrams_agent"
    assert _writes(diagrams_agent_read_only) == set()
    assert {t.name for t in diagrams_agent_read_only.tools} == {"list_diagrams", "read_diagram"}
    assert "can only read" in diagrams_agent_read_only.instructions


def test_first_in_the_turn_it_can_write():
    assert agent_for("diagrams_agent", []) is diagrams_agent
    assert agent_for("diagrams_agent", ["diagrams_agent"]) is diagrams_agent


def test_after_any_other_agent_it_can_only_read():
    for other in ("web_search_agent", "github_agent", "vision_agent", "services_agent", "tasks_agent"):
        assert agent_for("diagrams_agent", [other]) is diagrams_agent_read_only
    # And the other way round: a diagram's text can't lead to a task change.
    assert agent_for("tasks_agent", ["diagrams_agent"]) is tasks_agent_read_only


def test_instructions_format_with_only_the_date():
    assert "{" not in diagrams_agent.instructions.format(date="Monday, December 21, 2026")
