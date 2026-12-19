"""API tokens: how a program (Claude Code over MCP, for now) proves which user it acts for.

See docs/specs/"MCP Server.md" §6. A token is `vgl_` plus 32 random bytes,
shown once when it's made. Only its SHA-256 is stored, with its first
characters as `prefix` so tokens can be told apart. Tokens are made, listed and
revoked from the command line (app/scripts/api_tokens.py) and from the Settings
page (app/api/tokens.py).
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


async def user_id_for(sessions: Sessions, username: str) -> uuid.UUID:
    """The id of the user called `username`, for the script, which names users."""
    async with sessions() as s:
        user_id = await s.scalar(select(User.id).where(User.username == username))
    if user_id is None:
        raise TokenError(f"No user called {username!r}.")
    return user_id


def _out(row: ApiToken) -> dict:
    return {
        "id": row.id,
        "prefix": row.prefix,
        "name": row.name,
        "created_at": row.created_at,
        "last_used_at": row.last_used_at,
        "revoked_at": row.revoked_at,
    }


async def create_token(sessions: Sessions, user_id: uuid.UUID, name: str, *, replace: bool = False) -> tuple[str, dict]:
    """A new token for the user. Returns the token, which is never shown again, and its row.

    With `replace`, the user's active tokens with the same name are revoked in
    the same transaction: running it again for "MacBook Claude Code" swaps that
    token for a new one instead of adding a second. The row's `replaced` says
    how many were revoked.
    """
    name = " ".join((name or "").split())
    if not name:
        raise TokenError('Give the token a name, such as "MacBook Claude Code".')
    token = new_token()
    async with sessions() as s, s.begin():
        replaced = 0
        if replace:
            result = await s.execute(
                update(ApiToken)
                .where(ApiToken.user_id == user_id, ApiToken.name == name, ApiToken.revoked_at.is_(None))
                .values(revoked_at=func.now())
            )
            replaced = result.rowcount
        row = ApiToken(user_id=user_id, name=name, prefix=token[:PREFIX_LENGTH], token_hash=hash_token(token))
        s.add(row)
        await s.flush()
        # created_at comes from the database.
        await s.refresh(row)
        return token, {**_out(row), "replaced": replaced}


async def list_tokens(sessions: Sessions, user_id: uuid.UUID, *, include_revoked: bool = True) -> list[dict]:
    query = select(ApiToken).where(ApiToken.user_id == user_id)
    if not include_revoked:
        query = query.where(ApiToken.revoked_at.is_(None))
    async with sessions() as s:
        return [_out(r) for r in await s.scalars(query.order_by(ApiToken.created_at, ApiToken.id))]


async def revoke_token_by_id(sessions: Sessions, user_id: uuid.UUID, token_id: uuid.UUID) -> dict | None:
    """Revoke one of the user's tokens. None if it isn't theirs or doesn't exist;
    an already revoked token is returned as it is."""
    async with sessions() as s, s.begin():
        row = await s.scalar(
            select(ApiToken).where(ApiToken.id == token_id, ApiToken.user_id == user_id).with_for_update()
        )
        if row is None:
            return None
        if row.revoked_at is None:
            row.revoked_at = func.now()
            await s.flush()
            await s.refresh(row)
        return _out(row)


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
