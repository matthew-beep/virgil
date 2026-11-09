"""Credentials for outside services, the one place tools ask for them.

For now each comes from the settings (.env.local). docs/specs/Connectors.md moves
them to a per-user, encrypted table; only this function changes then, not the
tools that call it.
"""

from app.config import get_settings


async def get_credential(provider: str) -> str | None:
    """The token for `provider`, or None if there isn't one. Async because the
    per-user version reads the database."""
    if provider == "github":
        return get_settings().github_token or None
    return None
