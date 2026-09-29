"""Qdrant access.

Just a health check for now — the client wrapper migrates from athena in Phase 2.
"""

import httpx

from app.config import get_settings


async def check_health() -> str:
    """'ok' if Qdrant answers an authenticated request, otherwise a short reason.

    Lists collections rather than hitting an unauthenticated endpoint, so a wrong
    QDRANT_API_KEY shows up here instead of on the first real query.
    """
    settings = get_settings()
    headers = {"api-key": settings.qdrant_api_key} if settings.qdrant_api_key else {}
    try:
        async with httpx.AsyncClient(timeout=5.0) as http:
            resp = await http.get(f"{settings.qdrant_url.rstrip('/')}/collections", headers=headers)
    except httpx.HTTPError as exc:
        return f"unreachable: {type(exc).__name__}"
    return "ok" if resp.status_code == 200 else f"HTTP {resp.status_code}"
