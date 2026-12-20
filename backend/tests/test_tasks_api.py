"""/api/tasks (app/api/tasks.py) against virgil_test.

The rules are tested in test_tasks.py; these check the wrapping: requests reach
the right user, writes are recorded as from "web", errors map to 404 and 422,
and a PATCH tells a field left out from one sent as null.
"""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app import db, projects
from app import tasks as task_logic
from app.api import tasks as tasks_api
from app.auth import current_user_id
from app.models import TaskChange
from tests.task_db import run_db


@pytest.fixture
def client_for(monkeypatch):
    """An HTTP client for the tasks router, as `user_id`, on the test database."""

    def make(db_, user_id):
        monkeypatch.setattr(db, "get_sessionmaker", lambda: db_.session)
        app = FastAPI()
        app.include_router(tasks_api.router, prefix="/api")
        app.dependency_overrides[current_user_id] = lambda: user_id
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    return make


def test_quick_add_then_list_by_project(client_for):
    async def body(db_):
        await projects.create_project(db_.session, db_.user_id, "Virgil")
        async with client_for(db_, db_.user_id) as c:
            r = await c.post("/api/tasks", json={"title": "  Write   the page ", "project": "virgil"})
            assert r.status_code == 201
            made = r.json()
            assert made["ref"] == "T-1" and made["title"] == "Write the page" and made["project"] == "Virgil"
            assert (await c.post("/api/tasks", json={"title": "Buy milk"})).status_code == 201
            sub = await c.post("/api/tasks", json={"title": "Endpoints", "parent": "T-1"})
            assert sub.json()["project"] == "Virgil"

            everything = (await c.get("/api/tasks")).json()
            assert [t["ref"] for t in everything["tasks"]] == ["T-1", "T-3", "T-2"]
            assert "projects" not in everything
            general = (await c.get("/api/tasks", params={"project": "none"})).json()
            assert [t["ref"] for t in general["tasks"]] == ["T-2"]

    run_db(body)


def test_check_off_is_recorded_as_web(client_for):
    async def body(db_):
        async with client_for(db_, db_.user_id) as c:
            await c.post("/api/tasks", json={"title": "One"})
            r = await c.patch("/api/tasks/T-1", json={"status": "done"})
            assert r.status_code == 200
            assert r.json()["status"] == "done" and r.json()["done_at"] and r.json()["changed"] == ["status"]
            # Done tasks leave the default (open) list, and show when asked for.
            assert (await c.get("/api/tasks")).json()["tasks"] == []
            done = (await c.get("/api/tasks", params=[("status", "done"), ("status", "dropped")])).json()
            assert [t["ref"] for t in done["tasks"]] == ["T-1"]
        async with db_.session() as s:
            sources = list(await s.scalars(select(TaskChange.source)))
        assert sources == ["web", "web"]

    run_db(body)


def test_patch_null_project_clears_it_and_absent_leaves_it(client_for):
    async def body(db_):
        await projects.create_project(db_.session, db_.user_id, "Home")
        async with client_for(db_, db_.user_id) as c:
            await c.post("/api/tasks", json={"title": "Fix tap", "project": "Home"})
            r = await c.patch("/api/tasks/T-1", json={"title": "Fix the tap"})
            assert r.json()["project"] == "Home"
            r = await c.patch("/api/tasks/T-1", json={"project": None})
            assert r.json()["project"] is None

    run_db(body)


def test_reorder(client_for):
    async def body(db_):
        async with client_for(db_, db_.user_id) as c:
            for title in ("A", "B", "C"):
                await c.post("/api/tasks", json={"title": title})
            await c.patch("/api/tasks/T-3", json={"move_after": "top"})
            await c.patch("/api/tasks/T-1", json={"move_after": "T-2"})
            titles = [t["title"] for t in (await c.get("/api/tasks")).json()["tasks"]]
            assert titles == ["C", "B", "A"]

    run_db(body)


def test_errors_and_other_users(client_for):
    async def body(db_):
        async with client_for(db_, db_.user_id) as c:
            await c.post("/api/tasks", json={"title": "Mine"})
            assert (await c.post("/api/tasks", json={"title": "X", "project": "Nope"})).status_code == 422
            assert (await c.patch("/api/tasks/T-1", json={"status": "later"})).status_code == 422
            assert (await c.patch("/api/tasks/T-1", json={})).status_code == 422
            assert (await c.patch("/api/tasks/T-99", json={"status": "done"})).status_code == 404
            assert (await c.post("/api/tasks", json={"title": "X", "parent": "T-99"})).status_code == 404
        async with client_for(db_, db_.other_user_id) as c:
            assert (await c.get("/api/tasks")).json()["tasks"] == []
            assert (await c.get("/api/tasks/T-1")).status_code == 404
            assert (await c.patch("/api/tasks/T-1", json={"status": "done"})).status_code == 404

    run_db(body)


def test_patch_parent_and_null_parent(client_for):
    async def body(db_):
        async with client_for(db_, db_.user_id) as c:
            for title in ("A", "B"):
                await c.post("/api/tasks", json={"title": title})
            assert (await c.patch("/api/tasks/T-2", json={"parent": "T-1"})).json()["parent"] == "T-1"
            assert (await c.patch("/api/tasks/T-2", json={"title": "B2"})).json()["parent"] == "T-1"
            assert (await c.patch("/api/tasks/T-2", json={"parent": None})).json()["parent"] is None
            assert (await c.patch("/api/tasks/T-1", json={"parent": "T-1"})).status_code == 422

    run_db(body)


def test_priority_and_due_date_over_http(client_for):
    async def body(db_):
        async with client_for(db_, db_.user_id) as c:
            made = (await c.post("/api/tasks", json={"title": "A", "priority": "high", "due_date": "2026-12-31"})).json()
            assert made["priority"] == "high" and made["due_date"] == "2026-12-31"
            assert (await c.patch("/api/tasks/T-1", json={"title": "B"})).json()["due_date"] == "2026-12-31"
            # A null priority means nothing to change; a null date clears it.
            r = (await c.patch("/api/tasks/T-1", json={"due_date": None, "priority": None})).json()
            assert r["due_date"] is None and r["priority"] == "high"
            assert (await c.patch("/api/tasks/T-1", json={"priority": "urgent"})).status_code == 422

    run_db(body)
