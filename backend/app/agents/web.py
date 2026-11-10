"""web_search_agent: the live web. For now fixed: one search on the query, the
results handed back as they are. Becomes a model loop that also reads pages
(fetch_page) in step 3 of docs/specs/agents/"Web Search Agent.md" §9."""

from app.agents.base import Agent, ToolCall
from app.tools import TOOLS

web_search_agent = Agent(
    name="web_search_agent",
    description=(
        "Searches the web: current events, recent releases, versions, prices, current docs, anything "
        "that may have changed since the model was trained. Returns result titles, links and short "
        "snippets. Not for Matthew's repos (github_agent) or Virgil's services (services_agent)."
    ),
    tools=[TOOLS["web_search"]],
    choose=lambda query: [ToolCall("web_search", {"query": query})],
)
