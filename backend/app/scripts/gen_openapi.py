"""Write frontend/lib/api/openapi.json — the API contract the frontend's types
are generated from. Run from backend/:

    python -m app.scripts.gen_openapi

then, from frontend/:  npm run gen:api

Builds the spec from the app's routes without starting it — no database or
llama-server needed. FastAPI's spec covers request and response bodies; the
SSE stream events (`events.py`) aren't part of any endpoint's schema, so
they're added here as `ChatEvent` and its members, along with the agents' and
tools' names (`AgentName`, `ToolArgs`). Commit the output with the backend
change that caused it.
"""

import copy
import json
from pathlib import Path

from pydantic import TypeAdapter

from app.agents import AGENTS
from app.events import Event
from app.main import app

OUT = Path(__file__).resolve().parents[3] / "frontend" / "lib" / "api" / "openapi.json"


def build() -> dict:
    # app.openapi() caches its result on the app; don't modify the cached copy.
    spec = copy.deepcopy(app.openapi())
    events = TypeAdapter(Event).json_schema(ref_template="#/components/schemas/{model}")
    schemas = spec.setdefault("components", {}).setdefault("schemas", {})
    schemas.update(events.pop("$defs"))
    schemas["ChatEvent"] = events
    # The agents and their tools, with each tool's argument schema, so the
    # frontend's labels for them (TurnTrace.tsx) are type-checked against the
    # real names: a rename breaks the build instead of the label.
    schemas["AgentName"] = {"type": "string", "enum": list(AGENTS)}
    tools = {tool.name: tool.args_schema for agent in AGENTS.values() for tool in agent.tools}
    schemas["ToolArgs"] = {"type": "object", "properties": tools, "required": list(tools)}
    return spec


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), indent=2) + "\n")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
