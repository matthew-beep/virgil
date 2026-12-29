"""The tool and agent registries agree with each other, so adding a tool or an
agent can't half-register it. Same idea as the agents repo's test_registry.py."""

from app.agents import AGENTS
from app.tools import TOOLS


def test_every_agent_tool_is_registered():
    for agent in AGENTS.values():
        for tool in agent.tools:
            assert TOOLS.get(tool.name) is tool, f"{agent.name} lists {tool.name}, which isn't in TOOLS"


def test_tool_schemas_are_objects_with_known_required_args():
    for tool in TOOLS.values():
        schema = tool.args_schema
        assert schema["type"] == "object", tool.name
        assert set(schema.get("required", [])) <= set(schema.get("properties", {})), tool.name
        assert tool.openai_schema()["function"]["name"] == tool.name


def test_the_only_writes_are_the_task_and_diagram_tools_each_on_its_own_agent():
    # Adding a tool that changes something, or giving one to another agent, is
    # a deliberate change to this test (agents/"Tasks Agent.md" §5).
    allowed = {"tasks_agent": {"create_tasks", "update_task"}, "diagrams_agent": {"create_diagram", "edit_diagram"}}
    assert {t.name for t in TOOLS.values() if t.mutating} == set().union(*allowed.values())
    for agent in AGENTS.values():
        writes = {t.name for t in agent.tools if t.mutating}
        assert writes == allowed.get(agent.name, set()), agent.name


def test_outcome_word_is_read_and_removed():
    from app.agents.base import split_outcome

    assert split_outcome("ANSWERED: 7b61613 adds the spec") == ("answered", "7b61613 adds the spec")
    assert split_outcome("**PARTIAL:** found it but not its callers") == ("partial", "found it but not its callers")
    assert split_outcome("NOT FOUND: no repo named homelab") == ("not_found", "no repo named homelab")
    assert split_outcome("Not_found - nothing") == ("not_found", "nothing")
    assert split_outcome("The commit adds a spec") == (None, "The commit adds a spec")
