"""Postgres access.

Just a health check for now — the connection pool and schema arrive with Phase 1a.
"""

import asyncpg

from app.config import get_settings


async def check_health() -> str:
    """'ok' if a row round-trips through Postgres, otherwise a short reason.

    Uses a temp table so the check really writes and reads back, but leaves
    nothing behind — it's dropped when the connection closes.
    """
    try:
        conn = await asyncpg.connect(get_settings().database_url, timeout=5)
    except (OSError, TimeoutError) as exc:
        return f"unreachable: {type(exc).__name__}"
    except asyncpg.PostgresError as exc:
        # Reached the server but it refused us — e.g. InvalidPasswordError.
        return f"rejected: {type(exc).__name__}"
    try:
        await conn.execute("CREATE TEMP TABLE health_check (value int)")
        await conn.execute("INSERT INTO health_check VALUES (1)")
        value = await conn.fetchval("SELECT value FROM health_check")
    except asyncpg.PostgresError as exc:
        return f"error: {type(exc).__name__}"
    finally:
        await conn.close()
    return "ok" if value == 1 else "error: round-trip mismatch"
