"""Tasks: the shared logic behind the MCP task tools now and the /tasks page later.

See docs/specs/tasks-handoff.md (slice 1). Everything here is per user: another
user's task, project or parent is "not found", never "not yours".

Each public function is one transaction, so a call either fully happens or
doesn't. Every write also adds one `task_changes` row per task it changed, with
the old and new values of the changed fields only; that's what makes a bad edit
recoverable by hand. Nothing here deletes.

Results are plain dicts, ready to send as JSON. Problems raise TaskError with a
message meant to be read by a person or by Claude.
"""

import re
import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.models import Project, Task, TaskChange

Sessions = async_sessionmaker[AsyncSession]

STATUSES = ("todo", "in_progress", "done", "dropped")
OPEN_STATUSES = ("todo", "in_progress")
CLOSED_STATUSES = ("done", "dropped")
SOURCES = ("mcp", "web", "script", "agent")
MAX_CREATE = 50
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
# `list_tasks(project="none")` means tasks without a project.
NO_PROJECT = "none"

CREATE_FIELDS = {"title", "project", "notes", "parent", "spec_path", "spec_section", "external_ref"}
UPDATE_FIELDS = {"title", "notes", "status", "project", "spec_path", "spec_section", "move_after"}

_REF = re.compile(r"^\s*(?:t-)?(\d+)\s*$", re.IGNORECASE)
_REF_LIKE = re.compile(r"^\s*t-?\d+\s*$", re.IGNORECASE)
# Names that would read as something else: "None" is how list_tasks names tasks
# without a project, "General" is what the app calls them.
_RESERVED_NAMES = {"none", "general"}


class TaskError(Exception):
    """A request that can't be done as asked. The message says why."""


class NotFound(TaskError):
    pass


# --- refs and small checks ----------------------------------------------------


def parse_ref(ref: Any) -> int:
    """'T-42', 't-42', '42' or 42 -> 42."""
    if isinstance(ref, int) and not isinstance(ref, bool) and ref > 0:
        return ref
    match = _REF.match(ref) if isinstance(ref, str) else None
    if not match or int(match[1]) == 0:
        raise TaskError(f"{ref!r} isn't a task ref. Use one like T-42.")
    return int(match[1])


def format_ref(number: int) -> str:
    return f"T-{number}"


def _check_source(source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, not {source!r}")


def _title(value: Any, where: str = "") -> str:
    if not isinstance(value, str) or not value.strip():
        raise TaskError(f"{where}A task needs a title.")
    return " ".join(value.split())


def _optional_text(value: Any, field: str, where: str = "") -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TaskError(f"{where}{field} must be text.")
    return value.strip() or None


def check_project_name(name: Any) -> str:
    """The name a new project may have, tidied, or TaskError."""
    if not isinstance(name, str) or not name.strip():
        raise TaskError("A project needs a name.")
    name = " ".join(name.split())
    if name.lower() in _RESERVED_NAMES or _REF_LIKE.match(name):
        raise TaskError(f"{name!r} can't be a project name: it would read as {'a task ref' if _REF_LIKE.match(name) else 'no project'}.")
    return name


# --- loading ------------------------------------------------------------------


async def _projects(s: AsyncSession, user_id: uuid.UUID) -> dict[str, Project]:
    """The user's projects by lowercased name."""
    rows = await s.scalars(select(Project).where(Project.user_id == user_id))
    return {p.name.lower(): p for p in rows}


def _active_names(projects: dict[str, Project]) -> list[str]:
    return sorted((p.name for p in projects.values() if p.archived_at is None), key=str.lower)


def _resolve_project(projects: dict[str, Project], name: Any, where: str = "") -> Project:
    if not isinstance(name, str) or name.lower().strip() not in projects:
        names = _active_names(projects)
        known = ", ".join(names) if names else "none yet"
        raise TaskError(f"{where}There's no project called {name!r}. Projects: {known}.")
    return projects[name.lower().strip()]


async def _task(s: AsyncSession, user_id: uuid.UUID, ref: Any, *, lock: bool = False) -> Task:
    number = parse_ref(ref)
    query = select(Task).where(Task.user_id == user_id, Task.number == number)
    if lock:
        query = query.with_for_update()
    task = await s.scalar(query)
    if task is None:
        raise NotFound(f"{format_ref(number)} not found.")
    return task


def _row_view(task: Task, project: Project | None, parent_number: int | None) -> dict:
    return {
        "ref": format_ref(task.number),
        "title": task.title,
        "status": task.status,
        "project": project.name if project else None,
        "parent": format_ref(parent_number) if parent_number else None,
        "spec_path": task.spec_path,
        "spec_section": task.spec_section,
    }


async def _full_view(s: AsyncSession, user_id: uuid.UUID, number: int) -> dict:
    """Everything on one task, read fresh from the database."""
    parent = aliased(Task)
    row = (
        await s.execute(
            select(Task, Project, parent.number)
            .outerjoin(Project, Task.project_id == Project.id)
            .outerjoin(parent, Task.parent_id == parent.id)
            .where(Task.user_id == user_id, Task.number == number)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if row is None:
        raise NotFound(f"{format_ref(number)} not found.")
    task, project, parent_number = row
    subtasks = await s.scalars(
        select(Task)
        .where(Task.parent_id == task.id)
        .order_by(Task.position, Task.number)
        .execution_options(populate_existing=True)
    )
    return {
        **_row_view(task, project, parent_number),
        "notes": task.notes,
        "external_ref": task.external_ref,
        "subtasks": [{"ref": format_ref(x.number), "title": x.title, "status": x.status} for x in subtasks],
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
        "done_at": task.done_at.isoformat() if task.done_at else None,
    }


# --- reading ------------------------------------------------------------------


async def list_tasks(
    sessions: Sessions,
    user_id: uuid.UUID,
    *,
    project: str | None = None,
    status: str | list[str] | None = None,
    text: str | None = None,
    limit: int | None = None,
) -> dict:
    """Tasks in the one order, each subtask straight after its parent.

    project: a name, NO_PROJECT for tasks without one, or None for all.
    status: one status or a list; default the open ones.
    text: matched against titles and notes, case ignored.
    """
    statuses = [status] if isinstance(status, str) else list(status or OPEN_STATUSES)
    bad = [x for x in statuses if x not in STATUSES]
    if bad:
        raise TaskError(f"Unknown status {bad[0]!r}. Use {', '.join(STATUSES)}.")
    if limit is None:
        limit = DEFAULT_LIMIT
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise TaskError("limit must be a whole number, 1 or more.")
    limit = min(limit, MAX_LIMIT)

    async with sessions() as s:
        projects = await _projects(s, user_id)
        parent = aliased(Task)
        query = (
            select(Task, Project, parent.number)
            .outerjoin(Project, Task.project_id == Project.id)
            .outerjoin(parent, Task.parent_id == parent.id)
            .where(Task.user_id == user_id, Task.status.in_(statuses))
        )
        if project is not None:
            if project.strip().lower() == NO_PROJECT:
                query = query.where(Task.project_id.is_(None))
            else:
                query = query.where(Task.project_id == _resolve_project(projects, project).id)
        if text and text.strip():
            pattern = "%" + re.sub(r"([\\%_])", r"\\\1", text.strip()) + "%"
            query = query.where(or_(Task.title.ilike(pattern, escape="\\"), Task.notes.ilike(pattern, escape="\\")))
        # Top-level tasks by their position; a subtask sorts under its parent's
        # position, then by its own.
        query = query.order_by(
            func.coalesce(parent.position, Task.position),
            func.coalesce(parent.number, Task.number),
            Task.parent_id.is_not(None),
            Task.position,
            Task.number,
        ).limit(limit + 1)
        rows = (await s.execute(query)).all()

    return {
        "tasks": [_row_view(t, p, n) for t, p, n in rows[:limit]],
        "more": len(rows) > limit,
        "projects": _active_names(projects),
    }


async def get_task(sessions: Sessions, user_id: uuid.UUID, ref: Any) -> dict:
    async with sessions() as s:
        return await _full_view(s, user_id, parse_ref(ref))


# --- writing ------------------------------------------------------------------


def _change(user_id: uuid.UUID, task_id: uuid.UUID, source: str, before: dict, after: dict) -> TaskChange:
    return TaskChange(user_id=user_id, task_id=task_id, source=source, before=before, after=after)


async def _last_position(s: AsyncSession, user_id: uuid.UUID, parent_id: uuid.UUID | None) -> int:
    level = Task.parent_id.is_(None) if parent_id is None else Task.parent_id == parent_id
    return await s.scalar(select(func.coalesce(func.max(Task.position), -1)).where(Task.user_id == user_id, level))


async def create_tasks(sessions: Sessions, user_id: uuid.UUID, items: list[dict], *, source: str) -> dict:
    """Add up to MAX_CREATE tasks, all or none.

    Each item: title, and optionally project, notes, parent (a ref), spec_path,
    spec_section, external_ref. Every item is checked before anything is saved.
    An item whose external_ref is already stored comes back as "existed".
    """
    _check_source(source)
    if not isinstance(items, list) or not items:
        raise TaskError("Give at least one task.")
    if len(items) > MAX_CREATE:
        raise TaskError(f"At most {MAX_CREATE} tasks at a time; got {len(items)}.")

    async with sessions() as s, s.begin():
        projects = await _projects(s, user_id)
        planned = []
        seen_refs: dict[str, int] = {}
        for i, item in enumerate(items, 1):
            where = f"Item {i}: "
            if not isinstance(item, dict):
                raise TaskError(f"{where}each task must be an object with a title.")
            unknown = set(item) - CREATE_FIELDS
            if unknown:
                raise TaskError(f"{where}unknown field {sorted(unknown)[0]!r}.")
            title = _title(item.get("title"), where)
            where = f"Item {i} ({title!r}): "
            project = _resolve_project(projects, item["project"], where) if item.get("project") is not None else None
            parent = None
            if item.get("parent") is not None:
                try:
                    parent = await _task(s, user_id, item["parent"])
                except NotFound as exc:
                    raise NotFound(f"{where}parent {exc}") from None
                if parent.parent_id is not None:
                    raise TaskError(f"{where}{format_ref(parent.number)} is already a subtask; subtasks go one level deep.")
                if project is not None and project.id != parent.project_id:
                    raise TaskError(f"{where}a subtask takes its parent's project; leave project out.")
            external_ref = _optional_text(item.get("external_ref"), "external_ref", where)
            if external_ref:
                if external_ref in seen_refs:
                    raise TaskError(f"{where}external_ref {external_ref!r} is also on item {seen_refs[external_ref]}.")
                seen_refs[external_ref] = i
            planned.append(
                {
                    "title": title,
                    "project_id": parent.project_id if parent else (project.id if project else None),
                    "parent": parent,
                    "notes": _notes(item.get("notes"), where),
                    "spec_path": _optional_text(item.get("spec_path"), "spec_path", where),
                    "spec_section": _optional_text(item.get("spec_section"), "spec_section", where),
                    "external_ref": external_ref,
                }
            )

        existing = {}
        if seen_refs:
            rows = await s.execute(
                select(Task.external_ref, Task.number).where(Task.user_id == user_id, Task.external_ref.in_(list(seen_refs)))
            )
            existing = dict(rows.all())

        names = {p.id: p.name for p in projects.values()}
        next_position: dict[uuid.UUID | None, int] = {}
        results = []
        for plan in planned:
            if plan["external_ref"] in existing:
                results.append({"ref": format_ref(existing[plan["external_ref"]]), "title": plan["title"], "result": "existed"})
                continue
            parent = plan["parent"]
            level = parent.id if parent else None
            if level not in next_position:
                next_position[level] = await _last_position(s, user_id, level) + 1
            values = {
                "user_id": user_id,
                "project_id": plan["project_id"],
                "parent_id": level,
                "title": plan["title"],
                "notes": plan["notes"],
                "status": "todo",
                "position": next_position[level],
                "spec_path": plan["spec_path"],
                "spec_section": plan["spec_section"],
                "external_ref": plan["external_ref"],
            }
            # A create running at the same moment may have stored the same
            # external_ref since the check above: then this one adds nothing.
            row = (
                await s.execute(
                    insert(Task)
                    .values(**values)
                    .on_conflict_do_nothing(constraint="uq_tasks_user_id_external_ref")
                    .returning(Task.id, Task.number)
                )
            ).one_or_none()
            if row is None:
                number = await s.scalar(
                    select(Task.number).where(Task.user_id == user_id, Task.external_ref == plan["external_ref"])
                )
                results.append({"ref": format_ref(number), "title": plan["title"], "result": "existed"})
                continue
            next_position[level] += 1
            after = {
                "title": plan["title"],
                "status": "todo",
                "project": names.get(plan["project_id"]),
                "parent": format_ref(parent.number) if parent else None,
                "notes": plan["notes"],
                "spec_path": plan["spec_path"],
                "spec_section": plan["spec_section"],
                "external_ref": plan["external_ref"],
            }
            s.add(_change(user_id, row.id, source, {}, {k: v for k, v in after.items() if v not in (None, "")}))
            results.append({"ref": format_ref(row.number), "title": plan["title"], "result": "created"})
    return {"tasks": results}


def _notes(value: Any, where: str = "") -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TaskError(f"{where}notes must be text.")
    return value


async def update_task(sessions: Sessions, user_id: uuid.UUID, ref: Any, changes: dict, *, source: str) -> dict:
    """Change only the fields given. A key that's present with None clears it
    (project, spec_path, spec_section); a key that's absent is left alone.

    move_after: a ref, or "top". It stays on one level: a task moves among
    top-level tasks, a subtask among its parent's subtasks.

    Returns the task after the change, plus `open_subtasks` when it was just
    finished or dropped while some subtasks are still open.
    """
    _check_source(source)
    if not isinstance(changes, dict) or not changes:
        raise TaskError("Nothing to change.")
    unknown = set(changes) - UPDATE_FIELDS
    if unknown:
        raise TaskError(f"Unknown field {sorted(unknown)[0]!r}.")

    async with sessions() as s, s.begin():
        task = await _task(s, user_id, ref, lock=True)
        projects = await _projects(s, user_id)
        names = {p.id: p.name for p in projects.values()}
        before: dict[str, Any] = {}
        after: dict[str, Any] = {}

        def note(field, old, new):
            if old != new:
                before[field], after[field] = old, new

        if "title" in changes:
            title = _title(changes["title"])
            note("title", task.title, title)
            task.title = title
        if "notes" in changes:
            notes = _notes(changes["notes"])
            note("notes", task.notes, notes)
            task.notes = notes
        for field in ("spec_path", "spec_section"):
            if field in changes:
                value = _optional_text(changes[field], field)
                note(field, getattr(task, field), value)
                setattr(task, field, value)

        finished = False
        if "status" in changes:
            status = changes["status"]
            if status not in STATUSES:
                raise TaskError(f"Unknown status {status!r}. Use {', '.join(STATUSES)}.")
            if status != task.status:
                note("status", task.status, status)
                finished = status in CLOSED_STATUSES
                task.done_at = func.now() if status == "done" else None
                task.status = status

        moved_subtasks: list[Task] = []
        if "project" in changes:
            wanted = changes["project"]
            project_id = None if wanted is None else _resolve_project(projects, wanted).id
            if project_id != task.project_id:
                if task.parent_id is not None:
                    parent_number = await s.scalar(select(Task.number).where(Task.id == task.parent_id))
                    raise TaskError(
                        f"{format_ref(task.number)} is a subtask, so it stays in its parent's project. "
                        f"Move {format_ref(parent_number)} instead."
                    )
                note("project", names.get(task.project_id), names.get(project_id))
                moved_subtasks = list(
                    await s.scalars(select(Task).where(Task.parent_id == task.id).with_for_update())
                )
                for sub in moved_subtasks:
                    if sub.project_id != project_id:
                        s.add(
                            _change(
                                user_id, sub.id, source,
                                {"project": names.get(sub.project_id)},
                                {"project": names.get(project_id), "moved_with": format_ref(task.number)},
                            )
                        )
                        sub.project_id = project_id
                        sub.updated_at = func.now()
                task.project_id = project_id

        if "move_after" in changes:
            old, new = await _move(s, user_id, task, changes["move_after"])
            note("position", old, new)

        if before:
            task.updated_at = func.now()
            s.add(_change(user_id, task.id, source, before, after))

        open_subtasks = []
        if finished:
            open_subtasks = [
                {"ref": format_ref(x.number), "title": x.title, "status": x.status}
                for x in await s.scalars(
                    select(Task)
                    .where(Task.parent_id == task.id, Task.status.in_(OPEN_STATUSES))
                    .order_by(Task.position, Task.number)
                )
            ]
        await s.flush()
        view = await _full_view(s, user_id, task.number)

    view["changed"] = sorted(after)
    if open_subtasks:
        view["open_subtasks"] = open_subtasks
    return view


async def _move(s: AsyncSession, user_id: uuid.UUID, task: Task, target: Any) -> tuple[int, int]:
    """Put `task` right after `target` ("top" for first) among its siblings, and
    renumber the siblings 0, 1, 2... Returns the task's old and new position.

    Only the moved task gets a task_changes row; the others just make room.
    """
    level = Task.parent_id.is_(None) if task.parent_id is None else Task.parent_id == task.parent_id
    siblings = list(
        await s.scalars(
            select(Task).where(Task.user_id == user_id, level).order_by(Task.position, Task.number).with_for_update()
        )
    )
    old = task.position
    rest = [x for x in siblings if x.id != task.id]
    if isinstance(target, str) and target.strip().lower() == "top":
        index = 0
    else:
        try:
            other = await _task(s, user_id, target)
        except NotFound as exc:
            raise NotFound(f"move_after: {exc}") from None
        if other.id == task.id:
            raise TaskError("A task can't move after itself.")
        if other.parent_id != task.parent_id:
            if task.parent_id is None:
                raise TaskError(f"{format_ref(other.number)} is a subtask; a task moves after another top-level task.")
            raise TaskError(f"{format_ref(other.number)} isn't a subtask of the same parent; a subtask moves among its siblings.")
        index = next(i for i, x in enumerate(rest) if x.id == other.id) + 1
    rest.insert(index, task)
    for position, sibling in enumerate(rest):
        # Only position changes on the siblings, so their updated_at stays put.
        if sibling.position != position:
            sibling.position = position
    return old, index


# --- projects -----------------------------------------------------------------


async def create_project(sessions: Sessions, user_id: uuid.UUID, name: str) -> dict:
    """For app/scripts/create_project.py. Claude can't make projects."""
    name = check_project_name(name)
    async with sessions() as s, s.begin():
        projects = await _projects(s, user_id)
        if name.lower() in projects:
            raise TaskError(f"There's already a project called {projects[name.lower()].name!r}.")
        project = Project(user_id=user_id, name=name)
        s.add(project)
        await s.flush()
        return {"id": str(project.id), "name": project.name}
