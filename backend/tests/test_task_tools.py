"""The task tools (app/tools/tasks.py, MCP Server.md §4.4) against virgil_test.

The rules themselves are tested in test_tasks.py; these check the wrapping: the
user comes from request_context, writes are recorded as from "mcp", and a field
left out of update_task is different from one sent as null.
"""

import uuid

import pytest
from sqlalchemy import select

from app import db, request_context
from app.models import Project, TaskChange
from app.tools import tasks as task_tools
from app.tools.base import run_tool
from tests.task_db import run_db

TOOLS = {t.name: t for t in task_tools.TOOLS}


@pytest.fixture
def as_test_db(monkeypatch):
    """Point the tools' db.get_sessionmaker at the test database for one body."""

    def use(db_):
        monkeypatch.setattr(db, "get_sessionmaker", lambda: db_.session)

    return use


async def _call(name, user_id, *, in_turn=False, **args):
    """Call a tool as `user_id`, over MCP, or inside a chat turn with in_turn."""
    token = request_context.user_id.set(user_id)
    turn = request_context.conversation_id.set(uuid.uuid4() if in_turn else None)
    try:
        return await run_tool(TOOLS[name], args)
    finally:
        request_context.conversation_id.reset(turn)
        request_context.user_id.reset(token)


async def _project(db_, user_id, name):
    async with db_.session() as s, s.begin():
        s.add(Project(user_id=user_id, name=name))


def test_create_list_and_finish_as_the_calling_user(as_test_db):
    async def body(db_):
        as_test_db(db_)
        await _project(db_, db_.user_id, "Virgil")
        made = await _call("create_tasks", db_.user_id, tasks=[{"title": "Add the MCP token check", "project": "Virgil"}])
        assert made.ok, made.error
        [created] = made.content["tasks"]
        assert created["result"] == "created"

        listed = await _call("list_tasks", db_.user_id, project="Virgil")
        assert [t["title"] for t in listed.content["tasks"]] == ["Add the MCP token check"]
        assert listed.content["projects"] == ["Virgil"]
        # Another user sees none of it.
        theirs = await _call("list_tasks", db_.other_user_id)
        assert theirs.content["tasks"] == []
        assert not (await _call("get_task", db_.other_user_id, task=created["ref"])).ok

        done = await _call("update_task", db_.user_id, task=created["ref"], status="done")
        assert done.ok, done.error
        assert done.content["status"] == "done" and done.content["done_at"]
        async with db_.session() as s:
            sources = list(await s.scalars(select(TaskChange.source)))
        assert sources == ["mcp", "mcp"]

    run_db(body)


def test_a_missing_field_is_left_and_null_removes_it(as_test_db):
    async def body(db_):
        as_test_db(db_)
        await _project(db_, db_.user_id, "Virgil")
        ref = (await _call("create_tasks", db_.user_id, tasks=[{"title": "t", "project": "Virgil"}])).content["tasks"][0]["ref"]
        kept = await _call("update_task", db_.user_id, task=ref, title="renamed")
        assert (kept.content["title"], kept.content["project"]) == ("renamed", "Virgil")
        cleared = await _call("update_task", db_.user_id, task=ref, project=None)
        assert cleared.content["project"] is None

    run_db(body)


def test_mistakes_come_back_as_tool_errors(as_test_db):
    async def body(db_):
        as_test_db(db_)
        unknown = await _call("create_tasks", db_.user_id, tasks=[{"title": "t", "project": "Nope"}])
        assert not unknown.ok and "Nope" in unknown.error
        nothing = await _call("update_task", db_.user_id, task="T-1")
        assert not nothing.ok

    run_db(body)


def test_no_caller_is_an_error():
    import asyncio

    result = asyncio.run(run_tool(TOOLS["list_tasks"], {}))
    assert not result.ok and "API token" in result.error


def test_writes_in_a_chat_turn_are_recorded_as_from_the_agent(as_test_db):
    async def body(db_):
        as_test_db(db_)
        made = await _call("create_tasks", db_.user_id, in_turn=True, tasks=[{"title": "Buy furnace filters"}])
        assert made.ok, made.error
        ref = made.content["tasks"][0]["ref"]
        assert (await _call("update_task", db_.user_id, in_turn=True, task=ref, status="done")).ok
        async with db_.session() as s:
            assert list(await s.scalars(select(TaskChange.source))) == ["agent", "agent"]

    run_db(body)
