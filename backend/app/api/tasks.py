"""/api/tasks — the user's task list, for the /tasks page.

A thin layer over app/tasks.py, which the MCP task tools use too, so the page
and Claude Code see and change the same thing by the same rules. Every write
here is recorded in task_changes with source "web". There's no delete: a task
that won't happen is marked dropped. See docs/specs/Tasks.md §5.1, step 7.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app import db
from app import tasks as task_logic
from app.auth import CurrentUserId
from app.schemas import TaskCreate, TaskDetail, TaskList, TaskStatus, TaskUpdate

router = APIRouter(prefix="/tasks", tags=["tasks"])

_NOT_FOUND = {status.HTTP_404_NOT_FOUND: {"description": "No such task, or not yours"}}


def _http_error(exc: task_logic.TaskError) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if isinstance(exc, task_logic.NotFound) else status.HTTP_422_UNPROCESSABLE_CONTENT
    return HTTPException(code, str(exc))


@router.get("")
async def list_tasks(
    user_id: CurrentUserId,
    project: str | None = None,
    task_status: Annotated[list[TaskStatus] | None, Query(alias="status")] = None,
    text: str | None = None,
    limit: Annotated[int, Query(ge=1, le=task_logic.MAX_LIMIT)] = task_logic.MAX_LIMIT,
) -> TaskList:
    """Tasks in their one order, each subtask after its parent.

    project: a name, "none" for General tasks, or left out for all.
    status: repeat it for several; left out means the open ones.
    """
    try:
        result = await task_logic.list_tasks(
            db.get_sessionmaker(), user_id, project=project, status=task_status, text=text, limit=limit
        )
    except task_logic.TaskError as exc:
        raise _http_error(exc) from None
    return TaskList(**result)


@router.get("/{ref}", responses=_NOT_FOUND)
async def get_task(ref: str, user_id: CurrentUserId) -> TaskDetail:
    try:
        return TaskDetail(**await task_logic.get_task(db.get_sessionmaker(), user_id, ref))
    except task_logic.TaskError as exc:
        raise _http_error(exc) from None


@router.post("", status_code=status.HTTP_201_CREATED, responses=_NOT_FOUND)
async def create_task(body: TaskCreate, user_id: CurrentUserId) -> TaskDetail:
    """Quick add: one task at the end of its level. 404 if `parent` isn't found."""
    sessions = db.get_sessionmaker()
    try:
        created = await task_logic.create_tasks(sessions, user_id, [body.model_dump(exclude_none=True)], source="web")
        return TaskDetail(**await task_logic.get_task(sessions, user_id, created["tasks"][0]["ref"]))
    except task_logic.TaskError as exc:
        raise _http_error(exc) from None


@router.patch("/{ref}", responses=_NOT_FOUND)
async def update_task(ref: str, body: TaskUpdate, user_id: CurrentUserId) -> TaskDetail:
    """Change the fields sent: check off, rename, move to a project, reorder."""
    changes = body.model_dump(exclude_unset=True)
    # Only `project` may be cleared; null elsewhere means nothing to change.
    changes = {k: v for k, v in changes.items() if v is not None or k == "project"}
    try:
        return TaskDetail(**await task_logic.update_task(db.get_sessionmaker(), user_id, ref, changes, source="web"))
    except task_logic.TaskError as exc:
        raise _http_error(exc) from None
