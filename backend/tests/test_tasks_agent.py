"""tasks_agent and the orchestrator's rule that holds its writes back once
another agent has run in the turn (agents/"Tasks Agent.md" §5, rule 2)."""

from app.agents import AGENTS
from app.agents.orchestrator import agent_for
from app.agents.tasks import tasks_agent, tasks_agent_read_only


def _writes(agent):
    return {t.name for t in agent.tools if t.mutating}


def test_tasks_agent_is_registered_with_its_write_tools():
    assert AGENTS["tasks_agent"] is tasks_agent
    assert _writes(tasks_agent) == {"create_tasks", "update_task"}


def test_the_read_only_variant_can_only_read():
    assert tasks_agent_read_only.name == "tasks_agent"
    assert _writes(tasks_agent_read_only) == set()
    assert {t.name for t in tasks_agent_read_only.tools} == {"list_tasks", "get_task"}
    assert "can only read" in tasks_agent_read_only.instructions


def test_first_in_the_turn_it_can_write():
    assert agent_for("tasks_agent", []) is tasks_agent
    # Its own earlier run brought in nothing from outside.
    assert agent_for("tasks_agent", ["tasks_agent"]) is tasks_agent


def test_after_another_agent_it_can_only_read():
    for other in ("web_search_agent", "github_agent", "vision_agent", "services_agent"):
        assert agent_for("tasks_agent", [other]) is tasks_agent_read_only
        assert agent_for("tasks_agent", ["tasks_agent", other]) is tasks_agent_read_only


def test_other_agents_are_unchanged():
    assert agent_for("web_search_agent", ["tasks_agent"]) is AGENTS["web_search_agent"]
