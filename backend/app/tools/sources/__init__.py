"""Social sources for research: Reddit, TikTok and YouTube through Monid's free
endpoints. See docs/specs/research-sources.md.

monid.py talks to Monid, items.py holds the typed SourceItems, adapters.py turns
Monid's outputs into them, and fetch.py is the pipeline every tool calls them
through (cache, budget gate, client, ledger). One file per platform holds its
tools.
"""

from app.tools.sources import reddit, tiktok, youtube

TOOLS = [*reddit.TOOLS, *youtube.TOOLS, *tiktok.TOOLS]
