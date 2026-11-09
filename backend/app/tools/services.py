"""Tools about Virgil's own services: can it reach what it depends on?"""

import asyncio
from typing import Any

from app import db, llm, qdrant
from app.tools.base import Tool


async def get_service_health() -> dict[str, Any]:
    """The same checks as GET /api/health, plus what the model server is running.

    Statuses go under `checks`, each "ok" or a short reason, so a reader (the
    model, the trace's green and red dots) can tell them from plain facts. The
    model fields are None if it's down."""
    llm_status, postgres, qdrant_status, model, context_size = await asyncio.gather(
        llm.check_health(),
        db.check_health(),
        qdrant.check_health(),
        llm.get_model_name(),
        llm.get_context_size(),
    )
    return {
        "checks": {"llm": llm_status, "postgres": postgres, "qdrant": qdrant_status},
        "model": model,
        "context_size": context_size,
    }


TOOLS = [
    Tool(
        name="get_service_health",
        description=(
            "Live status of Virgil's own services: the model server, Postgres and Qdrant, "
            "plus the loaded model and its context size."
        ),
        args_schema={"type": "object", "properties": {}, "additionalProperties": False},
        run=get_service_health,
        mutating=False,
        provenance="observed",
    ),
]
