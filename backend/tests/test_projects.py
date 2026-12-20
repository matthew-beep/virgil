"""app/projects.py and /api/projects, against virgil_test."""

import asyncio
import uuid

import httpx
import pytest
from fastapi import FastAPI

from app import db, projects, tasks
from app.api import projects as projects_api
from app.auth import current_user_id
from app.errors import NotFound, RequestError
from tests.task_db import run_db


async def _make(db_, name, user=None):
    made = await projects.create_project(db_.session, user or db_.user_id, name)
    return uuid.UUID(made["id"])


def test_names_are_tidied_and_checked():
    async def body(db_):
        for name in ("None", "NONE", "General", "general", "T-5", "t-12", "T5", " T-5 ", "", "   ", "x" * 61):
            with pytest.raises(RequestError):
                await _make(db_, name)
        made = await projects.create_project(db_.session, db_.user_id, "  Home   Lab ")
        assert made["name"] == "Home Lab" and made["archived"] is False
        with pytest.raises(RequestError, match="already a project called 'Home Lab'"):
            await _make(db_, "home lab")
        # Names are per user.
        await _make(db_, "Home Lab", user=db_.other_user_id)

    run_db(body)


def test_two_creates_at_once_make_one():
    async def body(db_):
        results = await asyncio.gather(*(_make(db_, "Virgil") for _ in range(4)), return_exceptions=True)
        assert sum(isinstance(r, uuid.UUID) for r in results) == 1
        assert all(isinstance(r, (uuid.UUID, RequestError)) for r in results)

    run_db(body)


def test_rename_shows_on_its_tasks():
    async def body(db_):
        pid = await _make(db_, "virgil")
        await _make(db_, "Homelab")
        await tasks.create_tasks(db_.session, db_.user_id, [{"title": "One", "project": "virgil"}], source="web")
        # A change of case isn't a clash with itself.
        assert (await projects.update_project(db_.session, db_.user_id, pid, name="Virgil"))["name"] == "Virgil"
        assert (await tasks.get_task(db_.session, db_.user_id, "T-1"))["project"] == "Virgil"
        with pytest.raises(RequestError, match="already a project"):
            await projects.update_project(db_.session, db_.user_id, pid, name="HOMELAB")

    run_db(body)


def test_archiving_keeps_tasks_but_takes_no_new_ones():
    async def body(db_):
        pid = await _make(db_, "Garden")
        add = lambda title, **f: tasks.create_tasks(db_.session, db_.user_id, [{"title": title, **f}], source="web")
        await add("Dig", project="Garden")
        await add("Loose")
        await projects.update_project(db_.session, db_.user_id, pid, archived=True)

        listed = await tasks.list_tasks(db_.session, db_.user_id, project="Garden")
        assert [t["title"] for t in listed["tasks"]] == ["Dig"] and listed["projects"] == []
        with pytest.raises(RequestError, match="archived"):
            await add("Plant", project="Garden")
        with pytest.raises(RequestError, match="archived"):
            await tasks.update_task(db_.session, db_.user_id, "T-2", {"project": "Garden"}, source="web")
        with pytest.raises(RequestError, match="restore it instead"):
            await _make(db_, "garden")

        await projects.update_project(db_.session, db_.user_id, pid, archived=False)
        await add("Plant", project="Garden")

    run_db(body)


def test_list_counts_open_top_level_tasks():
    async def body(db_):
        await _make(db_, "Virgil")
        await _make(db_, "Empty")
        await tasks.create_tasks(
            db_.session, db_.user_id, [{"title": t, "project": "Virgil"} for t in ("A", "B", "C")], source="web"
        )
        await tasks.create_tasks(db_.session, db_.user_id, [{"title": "Sub", "parent": "T-1"}], source="web")
        await tasks.update_task(db_.session, db_.user_id, "T-2", {"status": "done"}, source="web")
        await tasks.update_task(db_.session, db_.user_id, "T-3", {"status": "in_progress"}, source="web")
        listed = (await projects.list_projects(db_.session, db_.user_id))["projects"]
        assert [(p["name"], p["open_tasks"]) for p in listed] == [("Empty", 0), ("Virgil", 2)]
        assert (await projects.list_projects(db_.session, db_.other_user_id))["projects"] == []

    run_db(body)


def test_another_users_project_is_not_found():
    async def body(db_):
        theirs = await _make(db_, "Theirs", user=db_.other_user_id)
        with pytest.raises(NotFound):
            await projects.update_project(db_.session, db_.user_id, theirs, archived=True)

    run_db(body)


def test_api(monkeypatch):
    async def body(db_):
        monkeypatch.setattr(db, "get_sessionmaker", lambda: db_.session)
        app = FastAPI()
        app.include_router(projects_api.router, prefix="/api")
        app.dependency_overrides[current_user_id] = lambda: db_.user_id
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            made = await c.post("/api/projects", json={"name": "Virgil"})
            assert made.status_code == 201
            url = f"/api/projects/{made.json()['id']}"
            assert (await c.post("/api/projects", json={"name": "virgil"})).status_code == 422
            assert (await c.patch(url, json={"name": "Virgil 2"})).json()["name"] == "Virgil 2"
            # Archiving leaves the name alone.
            assert (await c.patch(url, json={"archived": True})).json() == {**made.json(), "name": "Virgil 2", "archived": True}
            assert (await c.get("/api/projects")).json()["projects"][0]["open_tasks"] == 0
            assert (await c.patch(f"/api/projects/{uuid.uuid4()}", json={"archived": True})).status_code == 404

    run_db(body)
