"""services_agent: the status of Virgil's own services. Fixed: it always runs the
same check, so no model call."""

from app.agents.base import Agent, ToolCall
from app.tools import TOOLS

services_agent = Agent(
    name="services_agent",
    description=(
        "Whether Virgil's own services are up right now: the model server, Postgres "
        "and Qdrant, plus the loaded model and its context size. Only their live status, "
        "not how Virgil or its features work."
    ),
    tools=[TOOLS["get_service_health"]],
    choose=lambda query: [ToolCall("get_service_health")],
)
