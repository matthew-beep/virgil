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


def test_only_read_tools_so_far():
    # Nothing that changes anything exists yet (Agent Loop §6). Adding one is a
    # deliberate change to this test, not a side effect.
    assert not [t.name for t in TOOLS.values() if t.mutating]
