"""/api/tokens — the user's API tokens, for the Settings page.

The same operations as app/scripts/api_tokens.py, for the current user only.
Until login (Phase 6b) the current user is the dev user, so this is as open as
the rest of the API: anything on the tailnet that can reach it can make a
token. See docs/specs/"MCP Server.md" §6.
"""

from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app import api_tokens, db
from app.auth import CurrentUserId
from app.schemas import ApiTokenCreate, ApiTokenCreated, ApiTokenOut

router = APIRouter(prefix="/tokens", tags=["tokens"])


@router.get("")
async def list_tokens(user_id: CurrentUserId) -> list[ApiTokenOut]:
    """The user's active tokens, oldest first."""
    rows = await api_tokens.list_tokens(db.get_sessionmaker(), user_id, include_revoked=False)
    return [ApiTokenOut(**r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_token(body: ApiTokenCreate, user_id: CurrentUserId) -> ApiTokenCreated:
    """A new token, returned this once. Any active token with the same name is
    revoked, so this is also Regenerate."""
    try:
        token, row = await api_tokens.create_token(db.get_sessionmaker(), user_id, body.name, replace=True)
    except api_tokens.TokenError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    return ApiTokenCreated(token=token, **row)


@router.delete(
    "/{token_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={status.HTTP_404_NOT_FOUND: {"description": "Token not found, or not yours"}},
)
async def revoke_token(token_id: UUID, user_id: CurrentUserId) -> None:
    if await api_tokens.revoke_token_by_id(db.get_sessionmaker(), user_id, token_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Token not found")
