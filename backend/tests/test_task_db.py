"""Checks on the virgil_test setup itself (tests/task_db.py), and on the parts of
the task schema Postgres enforces. The rules in app/tasks.py get their own tests."""

import asyncio

import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.models import Project, Task, TaskChange
from tests.task_db import TEST_DATABASE, run_db, task_db_url


def test_url_is_always_the_test_database():
    assert make_url(task_db_url()).database == TEST_DATABASE


def test_connected_to_the_test_database():
    async def body(db):
        async with db.session() as s:
            assert await s.scalar(text("SELECT current_database()")) == TEST_DATABASE

    run_db(body)


def test_tasks_number_themselves_and_overlapping_inserts_differ():
    async def body(db):
        async def add(title):
            async with db.session() as s, s.begin():
                task = Task(user_id=db.user_id, title=title, position=0)
                s.add(task)
                await s.flush()
                return task.number

        numbers = await asyncio.gather(*(add(f"t{i}") for i in range(5)))
        assert sorted(numbers) == [1, 2, 3, 4, 5]

    run_db(body)


def test_project_names_are_unique_per_user_ignoring_case():
    async def body(db):
        async with db.session() as s, s.begin():
            s.add_all([Project(user_id=db.user_id, name="Virgil"), Project(user_id=db.other_user_id, name="virgil")])
        with pytest.raises(IntegrityError):
            async with db.session() as s, s.begin():
                s.add(Project(user_id=db.user_id, name="VIRGIL"))

    run_db(body)


def test_status_outside_the_four_is_refused():
    async def body(db):
        with pytest.raises(IntegrityError):
            async with db.session() as s, s.begin():
                s.add(Task(user_id=db.user_id, title="x", position=0, status="doing"))

    run_db(body)


def test_deleting_a_task_removes_its_history_and_subtasks():
    async def body(db):
        async with db.session() as s, s.begin():
            parent = Task(user_id=db.user_id, title="parent", position=0)
            s.add(parent)
            await s.flush()
            child = Task(user_id=db.user_id, title="child", position=0, parent_id=parent.id)
            s.add(child)
            await s.flush()
            s.add_all(
                [
                    TaskChange(user_id=db.user_id, task_id=t.id, source="script", before={}, after={"title": t.title})
                    for t in (parent, child)
                ]
            )
        async with db.session() as s, s.begin():
            await s.execute(text("DELETE FROM tasks WHERE id = :id"), {"id": parent.id})
        async with db.session() as s:
            assert (await s.scalars(select(Task))).all() == []
            assert (await s.scalars(select(TaskChange))).all() == []

    run_db(body)
