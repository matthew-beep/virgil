"""Every agent the orchestrator can choose, by name. To add one, define it in its
own file and list it here."""

from app.agents.base import Agent, Findings, ToolCall, run_agent
from app.agents.diagrams import diagrams_agent
from app.agents.github import github_agent
from app.agents.observability import observability_agent
from app.agents.services import services_agent
from app.agents.tasks import tasks_agent
from app.agents.vision import vision_agent
from app.agents.web import web_search_agent

AGENTS: dict[str, Agent] = {agent.name: agent for agent in [services_agent, github_agent, web_search_agent, vision_agent, tasks_agent, diagrams_agent, observability_agent]}

__all__ = ["AGENTS", "Agent", "Findings", "ToolCall", "run_agent"]
