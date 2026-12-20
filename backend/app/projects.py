"""Projects: an optional umbrella over tasks, and later chats, pages and jobs.

See docs/specs/Projects.md. Everything is per user. Nothing here deletes:
archiving hides a project from pickers and leaves what's in it alone.
"""

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import NotFound, RequestError
from app.models import Project, Task

Sessions = async_sessionmaker[AsyncSession]

MAX_NAME = 60
# Names that would read as something else: "None" is how list_tasks names tasks
# without a project, "General" is what the app calls them, T-5 is a task.
_RESERVED = {"none", "general"}
_TASK_REF = re.compile(r"^t-?\d+$", re.IGNORECASE)


def check_name(name: Any) -> str:
    """The name a project may have, tidied, or RequestError."""
    if not isinstance(name, str) or not name.strip():
        raise RequestError("A project needs a name.")
    name = " ".join(name.split())
    if len(name) > MAX_NAME:
        raise RequestError(f"A project name can be at most {MAX_NAME} characters.")
    if _TASK_REF.match(name):
        raise RequestError(f"{name!r} can't be a project name: it would read as a task ref.")
    if name.lower() in _RESERVED:
        raise RequestError(f"{name!r} can't be a project name: it would read as no project.")
    return name


# --- lookups, inside the caller's transaction ---------------------------------


async def by_name(s: AsyncSession, user_id: uuid.UUID) -> dict[str, Project]:
    """The user's projects by lowercased name, archived ones included."""
    rows = await s.scalars(select(Project).where(Project.user_id == user_id))
    return {p.name.lower(): p for p in rows}


def active_names(projects: dict[str, Project]) -> list[str]:
    return sorted((p.name for p in projects.values() if p.archived_at is None), key=str.lower)


def resolve(projects: dict[str, Project], name: Any, where: str = "") -> Project:
    """The project called `name`, archived or not."""
    project = projects.get(name.strip().lower()) if isinstance(name, str) else None
    if project is None:
        known = ", ".join(active_names(projects)) or "none yet"
        raise RequestError(f"{where}There's no project called {name!r}. Projects: {known}.")
    return project


def resolve_active(projects: dict[str, Project], name: Any, where: str = "") -> Project:
    """The same, for putting something in it."""
    project = resolve(projects, name, where)
    if project.archived_at is not None:
        raise RequestError(f"{where}{project.name!r} is archived. Restore it first.")
    return project


# --- what the API and the script call -----------------------------------------


async def list_projects(sessions: Sessions, user_id: uuid.UUID) -> dict:
    """Every project by name, with its open tasks (subtasks not counted)."""
    async with sessions() as s:
        projects = await by_name(s, user_id)
        rows = await s.execute(
            select(Task.project_id, func.count())
            .where(
                Task.user_id == user_id,
                Task.project_id.is_not(None),
                Task.parent_id.is_(None),
                Task.status.in_(("todo", "in_progress")),
            )
            .group_by(Task.project_id)
        )
        counts = {project_id: n for project_id, n in rows}
    return {"projects": [{**_view(p), "open_tasks": counts.get(p.id, 0)} for _, p in sorted(projects.items())]}


async def create_project(sessions: Sessions, user_id: uuid.UUID, name: str) -> dict:
    name = check_name(name)
    try:
        async with sessions() as s, s.begin():
            _check_free(await by_name(s, user_id), name)
            project = Project(user_id=user_id, name=name)
            s.add(project)
            await s.flush()
            return _view(project)
    except IntegrityError:  # two at once: the unique index decides
        raise RequestError(f"There's already a project called {name!r}.") from None


async def update_project(
    sessions: Sessions,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    *,
    name: str | None = None,
    archived: bool | None = None,
) -> dict:
    """Rename, archive or restore. What's in the project stays as it is."""
    if name is not None:
        name = check_name(name)
    try:
        async with sessions() as s, s.begin():
            projects = await by_name(s, user_id)
            project = next((p for p in projects.values() if p.id == project_id), None)
            if project is None:
                raise NotFound("Project not found.")
            if name is not None:
                _check_free(projects, name, but=project)
                project.name = name
            if archived is not None and archived != (project.archived_at is not None):
                project.archived_at = datetime.now(UTC) if archived else None
            await s.flush()
            return _view(project)
    except IntegrityError:
        raise RequestError(f"There's already a project called {name!r}.") from None


def _view(p: Project) -> dict:
    return {"id": str(p.id), "name": p.name, "archived": p.archived_at is not None}


def _check_free(projects: dict[str, Project], name: str, *, but: Project | None = None) -> None:
    # `but`: the project being renamed, so "virgil" -> "Virgil" is allowed.
    taken = projects.get(name.lower())
    if taken is not None and taken is not but:
        hint = " It's archived; restore it instead." if taken.archived_at else ""
        raise RequestError(f"There's already a project called {taken.name!r}.{hint}")
