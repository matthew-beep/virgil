"""/api/projects — the user's projects, for every page that shows or picks one.

Over app/projects.py. There's no delete: a finished project is archived. See
docs/specs/Projects.md.
"""

import uuid

from fastapi import APIRouter, status

from app import db
from app import projects as project_logic
from app.api.errors import http_error
from app.auth import CurrentUserId
from app.errors import RequestError
from app.schemas import ProjectCreate, ProjectList, ProjectRow, ProjectUpdate

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("")
async def list_projects(user_id: CurrentUserId) -> ProjectList:
    """All of them by name, archived ones included."""
    return ProjectList(**await project_logic.list_projects(db.get_sessionmaker(), user_id))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, user_id: CurrentUserId) -> ProjectRow:
    try:
        return ProjectRow(**await project_logic.create_project(db.get_sessionmaker(), user_id, body.name))
    except RequestError as exc:
        raise http_error(exc) from None


@router.patch(
    "/{project_id}", responses={status.HTTP_404_NOT_FOUND: {"description": "No such project, or not yours"}}
)
async def update_project(project_id: uuid.UUID, body: ProjectUpdate, user_id: CurrentUserId) -> ProjectRow:
    """Rename, archive or restore. Only the fields sent change."""
    changes = body.model_dump(exclude_none=True)
    try:
        return ProjectRow(**await project_logic.update_project(db.get_sessionmaker(), user_id, project_id, **changes))
    except RequestError as exc:
        raise http_error(exc) from None
