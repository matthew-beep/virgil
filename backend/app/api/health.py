"""GET /api/health — is the backend up, and can it reach what it depends on?

Checks llama-server, Postgres (a real row round-trip), and Qdrant (an
authenticated request), concurrently.
"""

import asyncio

from fastapi import APIRouter, Response

from app import db, llm, qdrant

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(response: Response) -> dict[str, str]:
    llm_status, postgres_status, qdrant_status = await asyncio.gather(
        llm.check_health(), db.check_health(), qdrant.check_health()
    )
    statuses = {"llm": llm_status, "postgres": postgres_status, "qdrant": qdrant_status}
    # 503 lets scripts and uptime checks tell "backend up, a dependency down" apart
    # without parsing the body.
    if any(status != "ok" for status in statuses.values()):
        response.status_code = 503
    return statuses
