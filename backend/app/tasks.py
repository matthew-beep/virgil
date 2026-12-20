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
from datetime import date
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app import projects as project_logic
from app.errors import NotFound
# Tasks raise the shared error under this module's name for it.
from app.errors import RequestError as TaskError
from app.models import Project, Task, TaskChange

Sessions = async_sessionmaker[AsyncSession]

STATUSES = ("todo", "in_progress", "done", "dropped")
OPEN_STATUSES = ("todo", "in_progress")
CLOSED_STATUSES = ("done", "dropped")
SOURCES = ("mcp", "web", "script", "agent")
# Stored as the number, so it sorts; people, the API and the model use the word.
# Higher matters more, so a level above high is 4.
PRIORITIES = {"low": 1, "normal": 2, "high": 3}
PRIORITY_NAMES = {number: name for name, number in PRIORITIES.items()}
MAX_CREATE = 50
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
# `list_tasks(project="none")` means tasks without a project.
NO_PROJECT = "none"

CREATE_FIELDS = {"title", "project", "priority", "due_date", "notes", "parent", "spec_path", "spec_section", "external_ref"}
UPDATE_FIELDS = {"title", "notes", "status", "priority", "due_date", "project", "parent", "spec_path", "spec_section", "move_after"}

_REF = re.compile(r"^\s*(?:t-)?(\d+)\s*$", re.IGNORECASE)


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


def _priority(value: Any, where: str = "") -> int:
    if not isinstance(value, str) or value not in PRIORITIES:
        raise TaskError(f"{where}Unknown priority {value!r}. Use {', '.join(PRIORITIES)}.")
    return PRIORITIES[value]


def _day(value: Any, field: str, where: str = "") -> date | None:
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise TaskError(f"{where}{field} must be a date like 2026-12-31, not {value!r}.") from None


def _iso(day: date | None) -> str | None:
    return day.isoformat() if day else None


# --- loading ------------------------------------------------------------------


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
        "priority": PRIORITY_NAMES[task.priority],
        "due_date": _iso(task.due_date),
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
        .order_by(Task.priority.desc(), Task.due_date.nulls_last(), Task.position, Task.number)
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
    due_by: str | date | None = None,
    limit: int | None = None,
) -> dict:
    """Tasks by priority, then due date (none last), then the user's own order,
    each subtask straight after its parent.

    project: a name, NO_PROJECT for tasks without one, or None for all.
    status: one status or a list; default the open ones.
    text: matched against titles and notes, case ignored.
    due_by: only tasks due on or before this day, so overdue ones too.
    """
    last_day = _day(due_by, "due_by")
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
        projects = await project_logic.by_name(s, user_id)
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
                query = query.where(Task.project_id == project_logic.resolve(projects, project).id)
        if text and text.strip():
            pattern = "%" + re.sub(r"([\\%_])", r"\\\1", text.strip()) + "%"
            query = query.where(or_(Task.title.ilike(pattern, escape="\\"), Task.notes.ilike(pattern, escape="\\")))
        if last_day is not None:
            query = query.where(Task.due_date <= last_day)
        # A subtask sorts under its parent's values, then by its own. The due
        # date can't be a coalesce: a parent without one would lend its
        # subtasks' and be split from them.
        query = query.order_by(
            func.coalesce(parent.priority, Task.priority).desc(),
            case((Task.parent_id.is_(None), Task.due_date), else_=parent.due_date).nulls_last(),
            func.coalesce(parent.position, Task.position),
            func.coalesce(parent.number, Task.number),
            Task.parent_id.is_not(None),
            Task.priority.desc(),
            Task.due_date.nulls_last(),
            Task.position,
            Task.number,
        ).limit(limit + 1)
        rows = (await s.execute(query)).all()

    return {
        "tasks": [_row_view(t, p, n) for t, p, n in rows[:limit]],
        "more": len(rows) > limit,
        # For the list_tasks tool; pages use /api/projects.
        "projects": project_logic.active_names(projects),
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

    Each item: title, and optionally project, priority, due_date, notes, parent
    (a ref), spec_path, spec_section, external_ref. Every item is checked before anything is saved.
    An item whose external_ref is already stored comes back as "existed".
    """
    _check_source(source)
    if not isinstance(items, list) or not items:
        raise TaskError("Give at least one task.")
    if len(items) > MAX_CREATE:
        raise TaskError(f"At most {MAX_CREATE} tasks at a time; got {len(items)}.")

    async with sessions() as s, s.begin():
        projects = await project_logic.by_name(s, user_id)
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
            project = project_logic.resolve_active(projects, item["project"], where) if item.get("project") is not None else None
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
                    "priority": _priority(item["priority"], where) if item.get("priority") is not None else PRIORITIES["normal"],
                    "due_date": _day(item.get("due_date"), "due_date", where),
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
                "priority": plan["priority"],
                "due_date": plan["due_date"],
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
                "priority": PRIORITY_NAMES[plan["priority"]] if plan["priority"] != PRIORITIES["normal"] else None,
                "due_date": _iso(plan["due_date"]),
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
    (project, parent, due_date, spec_path, spec_section); a key that's absent is left alone.

    parent: a ref makes it that task's subtask, last in line and in its project;
    None makes it a top-level task again, last in line, keeping its project.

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
        if changes.get("parent") is not None:
            # Both rows, in one order, so two moves at once (A under B, B under
            # A) wait for each other instead of deadlocking.
            numbers = [parse_ref(ref), parse_ref(changes["parent"])]
            await s.scalars(
                select(Task)
                .where(Task.user_id == user_id, Task.number.in_(numbers))
                .order_by(Task.number)
                .with_for_update()
            )
        task = await _task(s, user_id, ref, lock=True)
        old_position = task.position
        projects = await project_logic.by_name(s, user_id)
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

        if "priority" in changes:
            priority = _priority(changes["priority"])
            note("priority", PRIORITY_NAMES[task.priority], changes["priority"])
            task.priority = priority
        if "due_date" in changes:
            due = _day(changes["due_date"], "due_date")
            note("due_date", _iso(task.due_date), _iso(due))
            task.due_date = due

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

        # Before project, so a subtask can be taken out and given a project at once.
        if "parent" in changes:
            old_parent = await s.get(Task, task.parent_id) if task.parent_id else None
            new_parent = None if changes["parent"] is None else await _new_parent(s, user_id, task, changes["parent"])
            if new_parent is not old_parent:
                note(
                    "parent",
                    format_ref(old_parent.number) if old_parent else None,
                    format_ref(new_parent.number) if new_parent else None,
                )
                level = new_parent.id if new_parent else None
                position = await _last_position(s, user_id, level) + 1
                note("position", old_position, position)
                task.parent_id, task.position = level, position
                if new_parent:
                    note("project", names.get(task.project_id), names.get(new_parent.project_id))
                    task.project_id = new_parent.project_id

        moved_subtasks: list[Task] = []
        if "project" in changes:
            wanted = changes["project"]
            project_id = None if wanted is None else project_logic.resolve_active(projects, wanted).id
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
            note("position", old_position, await _move(s, user_id, task, changes["move_after"]))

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


async def _new_parent(s: AsyncSession, user_id: uuid.UUID, task: Task, ref: Any) -> Task:
    """The task `ref`, if `task` may become its subtask. Subtasks go one level deep."""
    try:
        parent = await _task(s, user_id, ref)
    except NotFound as exc:
        raise NotFound(f"parent: {exc}") from None
    if parent.id == task.id:
        raise TaskError("A task can't be its own subtask.")
    if parent.parent_id is not None:
        raise TaskError(f"{format_ref(parent.number)} is already a subtask; subtasks go one level deep.")
    if await s.scalar(select(Task.id).where(Task.parent_id == task.id).limit(1)):
        raise TaskError(f"{format_ref(task.number)} has subtasks of its own; subtasks go one level deep.")
    return parent


async def _move(s: AsyncSession, user_id: uuid.UUID, task: Task, target: Any) -> int:
    """Put `task` right after `target` ("top" for first) among its siblings, and
    renumber the siblings 0, 1, 2... Returns the task's new position.

    Only the moved task gets a task_changes row; the others just make room.
    """
    level = Task.parent_id.is_(None) if task.parent_id is None else Task.parent_id == task.parent_id
    siblings = list(
        await s.scalars(
            select(Task).where(Task.user_id == user_id, level).order_by(Task.position, Task.number).with_for_update()
        )
    )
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
    return index
