"""GET /api/agents — the agents the orchestrator can choose, and their tools.
For the Monitor's agents view. See docs/specs/Monitor.md §11."""

from fastapi import APIRouter

from app.agents import AGENTS, Agent
from app.schemas import AgentOut, AgentToolOut

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("")
async def list_agents() -> list[AgentOut]:
    return [agent_out(agent) for agent in AGENTS.values()]


def agent_out(agent: Agent) -> AgentOut:
    return AgentOut(
        name=agent.name,
        description=agent.description,
        kind="model_loop" if agent.instructions is not None else "fixed",
        max_steps=agent.max_steps,
        tools=[
            AgentToolOut(name=t.name, description=t.description, mutating=t.mutating, provenance=t.provenance)
            for t in agent.tools
        ],
    )
