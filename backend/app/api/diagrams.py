"""/api/diagrams — the user's diagrams, for the /diagrams pages.

A thin layer over app/diagrams.py, which the MCP diagram tools use too, so the
page shows exactly what Claude Code drew. Read-only for now: the page
watches, and edits come over MCP. See docs/specs/Diagrams.md §8 and §10.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Query, status

from app import db
from app import diagrams as diagram_logic
from app.api.errors import http_error
from app.auth import CurrentUserId

router = APIRouter(prefix="/diagrams", tags=["diagrams"])

_NOT_FOUND = {status.HTTP_404_NOT_FOUND: {"description": "No such diagram, or not yours"}}


@router.get("")
async def list_diagrams(
    user_id: CurrentUserId,
    text: str | None = None,
    limit: Annotated[int, Query(ge=1, le=diagram_logic.MAX_LIMIT)] = diagram_logic.DEFAULT_LIMIT,
) -> dict[str, Any]:
    """The user's diagrams, most recently changed first."""
    try:
        return await diagram_logic.list_diagrams(db.get_sessionmaker(), user_id, text=text, limit=limit)
    except diagram_logic.DiagramError as exc:
        raise http_error(exc) from None


@router.get("/{ref}", responses=_NOT_FOUND)
async def get_diagram(ref: str, user_id: CurrentUserId) -> dict[str, Any]:
    """One diagram: its nodes and edges, its version, and what the last change touched."""
    try:
        return await diagram_logic.read_diagram(db.get_sessionmaker(), user_id, ref)
    except diagram_logic.DiagramError as exc:
        raise http_error(exc) from None
