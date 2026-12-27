"""Routing test: each message through the real decision step a few times, to
check which agent it chooses. Calls the live model, so it isn't part of pytest.
Run from backend/ with the venv active, after changing an agent's description
or the orchestrator's instructions:

    python -m app.scripts.decision_test          # 3 runs per message
    python -m app.scripts.decision_test 1        # 1 run, quicker

The GitHub Agent's original 51 messages weren't saved; these cover every route
and the near misses between them (Web Search Agent §7).
"""

import asyncio
import logging
import sys
import uuid
from collections import Counter
from types import SimpleNamespace

from app.agents.orchestrator import DecisionFailed, decide
from app.context import build_prompt

# (message, the agent it should go to, or None for no agent). Cases about
# something the stage can show also give the expected `show` (Core Model §5.2);
# for the rest it's printed but not scored.
CASES = [
    # web
    ("What's the latest stable Postgres version?", "web_search_agent"),
    ("What's new in the latest Next.js release?", "web_search_agent"),
    ("Is GitHub having an outage right now?", "web_search_agent"),
    ("How do I enable the JSON API in SearXNG?", "web_search_agent"),
    ("Compare Brave's and Tavily's search API pricing", "web_search_agent"),
    ("Any news about the Rust 2027 edition?", "web_search_agent"),
    ("What's the current price of an RTX 5090?", "web_search_agent"),
    ("What happened in AI news this week?", "web_search_agent"),
    ("search the web for info about qwen 4", "web_search_agent"),
    # near misses
    ("What's Postgres?", None),
    ("Is Postgres up?", "services_agent"),
    # observability (agents/"Observability Agent.md" §1) and its near misses
    ("Show me the last 50 lines of the server log", "observability_agent"),
    ("Any errors since yesterday?", "observability_agent"),
    ("Why did you pick github_agent on the last turn?", "observability_agent"),
    ("Why was your reply before this one so slow?", "observability_agent"),
    ("What failed today?", "observability_agent"),
    ("Why did Qdrant fail earlier?", "observability_agent"),
    ("Is Qdrant OK?", "services_agent"),
    ("How does the event log work in virgil?", "github_agent"),
    ("Show me the Postgres setup in virgil", "github_agent"),
    ("What changed in virgil this week?", "github_agent"),
    ("How does step away work in virgil?", "github_agent"),
    ("Is the model server running?", "services_agent"),
    ("What's the difference between TCP and UDP?", None),
    ("Write me a haiku about autumn", None),
    ("What's the latest commit in my homelab repo?", "github_agent"),
    # show: seeing it, or only hearing about it
    ("show me D-2", "diagrams_agent", True),
    ("open the homelab network diagram", "diagrams_agent", True),
    ("What's in D-2?", "diagrams_agent", False),
    ("What connects to Postgres in D-2?", "diagrams_agent", False),
    ("Make a diagram: Caddy → Next.js → FastAPI → Postgres", "diagrams_agent", True),
    ("Add a Redis node to D-2", "diagrams_agent", False),
    ("Show me my tasks for Homelab", "tasks_agent", True),
    ("What's next on my task list?", "tasks_agent", False),
    ("Mark T-12 done", "tasks_agent", False),
]


async def main(runs: int) -> None:
    ids = {"user_id": uuid.uuid4(), "conversation_id": uuid.uuid4()}
    passed = 0
    for text, expected, *rest in CASES:
        want_show = rest[0] if rest else None
        prompt = build_prompt(None, [SimpleNamespace(id=0, role="user", content=text)])
        got = []
        for _ in range(runs):
            decided = await decide(prompt, **ids)
            if isinstance(decided, DecisionFailed):
                got.append(("FAILED", None, None))
            else:
                d = decided.decision
                got.append((d.next_action, d.show, d.query))
        ok = sum(action == expected and want_show in (None, show) for action, show, _ in got)
        passed += ok
        mark = "ok  " if ok == runs else "MISS"
        routes = dict(Counter(a for a, _, _ in got))
        shows = dict(Counter(s for _, s, _ in got))
        want = "" if want_show is None else f" (want {want_show})"
        print(f"{mark} {ok}/{runs} {text!r} → {routes}  show: {shows}{want}  query: {got[0][2]!r}")
    print(f"\n{passed}/{len(CASES) * runs}")


if __name__ == "__main__":
    # The decision step logs every form and event; only the table matters here.
    logging.disable(logging.CRITICAL)
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 3))
