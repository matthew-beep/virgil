"""API tokens: how a program (Claude Code over MCP, for now) proves which user it acts for.

See docs/specs/"MCP Server.md" §6. A token is `vgl_` plus 32 random bytes,
shown once when it's made. Only its SHA-256 is stored, with its first
characters as `prefix` so tokens can be told apart. Tokens are made, listed and
revoked from the command line (app/scripts/api_tokens.py); a Settings page
comes with login.
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import ApiToken, User

Sessions = async_sessionmaker[AsyncSession]

TOKEN_START = "vgl_"
# "vgl_" and 8 more characters: plenty to tell a user's tokens apart.
PREFIX_LENGTH = 12
# last_used_at is written at most this often, so a busy session doesn't write on every call.
TOUCH_EVERY = timedelta(minutes=1)


class TokenError(Exception):
    """A request that can't be done as asked. The message says why."""


def new_token() -> str:
    return TOKEN_START + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _user_id(s: AsyncSession, username: str) -> uuid.UUID:
    user_id = await s.scalar(select(User.id).where(User.username == username))
    if user_id is None:
        raise TokenError(f"No user called {username!r}.")
    return user_id


async def create_token(sessions: Sessions, username: str, name: str) -> tuple[str, dict]:
    """A new token for `username`. Returns the token, which is never shown again, and its row."""
    name = " ".join((name or "").split())
    if not name:
        raise TokenError('Give the token a name, such as "MacBook Claude Code".')
    token = new_token()
    async with sessions() as s, s.begin():
        row = ApiToken(
            user_id=await _user_id(s, username),
            name=name,
            prefix=token[:PREFIX_LENGTH],
            token_hash=hash_token(token),
        )
        s.add(row)
        await s.flush()
        return token, {"prefix": row.prefix, "name": row.name}


async def list_tokens(sessions: Sessions, username: str) -> list[dict]:
    async with sessions() as s:
        rows = await s.scalars(
            select(ApiToken).where(ApiToken.user_id == await _user_id(s, username)).order_by(ApiToken.created_at)
        )
        return [
            {
                "prefix": r.prefix,
                "name": r.name,
                "created_at": r.created_at,
                "last_used_at": r.last_used_at,
                "revoked_at": r.revoked_at,
            }
            for r in rows
        ]


async def revoke_token(sessions: Sessions, prefix: str) -> dict:
    """Revoke the one active token starting with `prefix`."""
    prefix = (prefix or "").strip()
    if len(prefix) < len(TOKEN_START) + 4:
        raise TokenError(f"Give at least the first {len(TOKEN_START) + 4} characters, such as vgl_3f9c.")
    async with sessions() as s, s.begin():
        rows = list(
            await s.scalars(
                select(ApiToken)
                .where(ApiToken.prefix.startswith(prefix, autoescape=True), ApiToken.revoked_at.is_(None))
                .with_for_update()
            )
        )
        if not rows:
            raise TokenError(f"No active token starts with {prefix!r}.")
        if len(rows) > 1:
            raise TokenError(f"{len(rows)} active tokens start with {prefix!r}; give more characters.")
        rows[0].revoked_at = func.now()
        return {"prefix": rows[0].prefix, "name": rows[0].name}


async def user_for_token(sessions: Sessions, token: str) -> uuid.UUID | None:
    """The user an active token belongs to, or None for an unknown or revoked one."""
    if not token.startswith(TOKEN_START):
        return None
    digest = hash_token(token)
    async with sessions() as s, s.begin():
        row = (
            await s.execute(
                select(ApiToken.id, ApiToken.user_id, ApiToken.last_used_at).where(
                    ApiToken.token_hash == digest, ApiToken.revoked_at.is_(None)
                )
            )
        ).one_or_none()
        if row is None:
            return None
        if row.last_used_at is None or datetime.now(timezone.utc) - row.last_used_at >= TOUCH_EVERY:
            await s.execute(update(ApiToken).where(ApiToken.id == row.id).values(last_used_at=func.now()))
        return row.user_id
