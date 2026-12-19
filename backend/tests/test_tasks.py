"""app/tasks.py against a real Postgres (virgil_test, via tests/task_db.py).

The handoff's database tests (tasks-handoff.md, Tests), plus a few its rules imply.
"""

import asyncio

import pytest
from sqlalchemy import select

from app import tasks
from app.models import Task, TaskChange
from app.tasks import NotFound, TaskError
from tests.task_db import run_db


async def _projects(db, *names, user=None):
    for name in names:
        await tasks.create_project(db.session, user or db.user_id, name)


async def _create(db, *items, user=None, source="mcp"):
    items = [{"title": x} if isinstance(x, str) else x for x in items]
    return [t["ref"] for t in (await tasks.create_tasks(db.session, user or db.user_id, items, source=source))["tasks"]]


async def _titles(db, **filters):
    return [t["title"] for t in (await tasks.list_tasks(db.session, db.user_id, **filters))["tasks"]]


async def _changes(db, ref):
    task = await tasks.get_task(db.session, db.user_id, ref)
    async with db.session() as s:
        task_id = await s.scalar(select(Task.id).where(Task.number == tasks.parse_ref(task["ref"])))
        return [(c.source, c.before, c.after) for c in await s.scalars(select(TaskChange).where(TaskChange.task_id == task_id).order_by(TaskChange.id))]


# --- refs ------------------------------------------------------------------------


def test_refs_parse_in_any_usual_form():
    assert tasks.parse_ref("T-42") == tasks.parse_ref("t-42") == tasks.parse_ref(" 42 ") == tasks.parse_ref(42) == 42
    for bad in ("T42x", "", "T-0", None, True, "-3"):
        with pytest.raises(TaskError):
            tasks.parse_ref(bad)


# --- creating --------------------------------------------------------------------


def test_overlapping_creates_get_different_numbers():
    async def body(db):
        batches = await asyncio.gather(*(_create(db, f"a{i}", f"b{i}") for i in range(4)))
        refs = [r for batch in batches for r in batch]
        assert len(set(refs)) == 8

    run_db(body)


def test_rerunning_a_create_with_the_same_external_refs_adds_nothing():
    async def body(db):
        items = [{"title": "B5", "external_ref": "bugs:B5"}, {"title": "B6", "external_ref": "bugs:B6"}]
        first = await tasks.create_tasks(db.session, db.user_id, items, source="script")
        again = await tasks.create_tasks(db.session, db.user_id, items + [{"title": "B7", "external_ref": "bugs:B7"}], source="script")
        assert [t["result"] for t in first["tasks"]] == ["created", "created"]
        assert [t["result"] for t in again["tasks"]] == ["existed", "existed", "created"]
        assert [t["ref"] for t in again["tasks"][:2]] == [t["ref"] for t in first["tasks"]]
        assert await _titles(db) == ["B5", "B6", "B7"]

    run_db(body)


def test_overlapping_imports_of_the_same_item_store_it_once():
    async def body(db):
        item = [{"title": "B5", "external_ref": "bugs:B5"}]
        await asyncio.gather(*(tasks.create_tasks(db.session, db.user_id, item, source="script") for _ in range(4)))
        assert await _titles(db) == ["B5"]

    run_db(body)


def test_one_bad_item_saves_none_and_names_it():
    async def body(db):
        await _projects(db, "Virgil")
        with pytest.raises(TaskError, match=r"Item 2 \('second'\).*no project called 'Virgli'"):
            await _create(db, "first", {"title": "second", "project": "Virgli"}, "third")
        with pytest.raises(TaskError, match="Item 2: A task needs a title"):
            await _create(db, "first", {"title": "  "})
        assert await _titles(db) == []

    run_db(body)


def test_an_unknown_project_lists_the_real_ones():
    async def body(db):
        await _projects(db, "Virgil", "Homelab")
        with pytest.raises(TaskError, match="Projects: Homelab, Virgil"):
            await _create(db, {"title": "x", "project": "Nope"})

    run_db(body)


def test_new_tasks_go_last_in_the_order_given():
    async def body(db):
        await _create(db, "one", "two")
        await _create(db, "three", "four")
        assert await _titles(db) == ["one", "two", "three", "four"]

    run_db(body)


# --- other users -------------------------------------------------------------------


def test_another_users_task_project_or_parent_is_not_found():
    async def body(db):
        await _projects(db, "Theirs", user=db.other_user_id)
        [theirs] = await _create(db, "their task", user=db.other_user_id)
        with pytest.raises(NotFound):
            await tasks.get_task(db.session, db.user_id, theirs)
        with pytest.raises(NotFound):
            await tasks.update_task(db.session, db.user_id, theirs, {"status": "done"}, source="mcp")
        with pytest.raises(NotFound):
            await _create(db, {"title": "sub", "parent": theirs})
        with pytest.raises(TaskError, match="no project called 'Theirs'"):
            await _create(db, {"title": "x", "project": "Theirs"})
        assert (await tasks.list_tasks(db.session, db.user_id))["tasks"] == []

    run_db(body)


# --- subtasks ------------------------------------------------------------------------


def test_subtasks_go_one_level_deep_and_take_the_parents_project():
    async def body(db):
        await _projects(db, "Virgil", "Homelab")
        [parent] = await _create(db, {"title": "parent", "project": "Virgil"})
        [child] = await _create(db, {"title": "child", "parent": parent})
        assert (await tasks.get_task(db.session, db.user_id, child))["project"] == "Virgil"
        with pytest.raises(TaskError, match="one level deep"):
            await _create(db, {"title": "grandchild", "parent": child})
        with pytest.raises(TaskError, match="parent's project"):
            await _create(db, {"title": "odd", "parent": parent, "project": "Homelab"})

    run_db(body)


def test_subtasks_move_with_their_parent_and_not_alone():
    async def body(db):
        await _projects(db, "Virgil", "Homelab")
        [parent] = await _create(db, {"title": "parent", "project": "Virgil"})
        [child] = await _create(db, {"title": "child", "parent": parent})
        await tasks.update_task(db.session, db.user_id, parent, {"project": "Homelab"}, source="web")
        assert (await tasks.get_task(db.session, db.user_id, child))["project"] == "Homelab"
        assert (await _changes(db, child))[-1] == ("web", {"project": "Virgil"}, {"project": "Homelab", "moved_with": parent})
        with pytest.raises(TaskError, match="is a subtask"):
            await tasks.update_task(db.session, db.user_id, child, {"project": "Virgil"}, source="web")

    run_db(body)


def test_subtasks_list_straight_after_their_parent():
    async def body(db):
        [a, b] = await _create(db, "a", "b")
        await _create(db, {"title": "a.1", "parent": a}, {"title": "a.2", "parent": a})
        assert await _titles(db) == ["a", "a.1", "a.2", "b"]
        assert [s["title"] for s in (await tasks.get_task(db.session, db.user_id, a))["subtasks"]] == ["a.1", "a.2"]

    run_db(body)


# --- history ---------------------------------------------------------------------------


def test_every_write_leaves_one_change_row_with_the_old_values():
    async def body(db):
        [ref] = await _create(db, {"title": "first", "notes": "n"}, source="script")
        await tasks.update_task(db.session, db.user_id, ref, {"title": "second", "status": "in_progress"}, source="mcp")
        await tasks.update_task(db.session, db.user_id, ref, {"title": "second"}, source="mcp")  # no change: no row
        assert await _changes(db, ref) == [
            ("script", {}, {"title": "first", "status": "todo", "notes": "n"}),
            ("mcp", {"title": "first", "status": "todo"}, {"title": "second", "status": "in_progress"}),
        ]

    run_db(body)


# --- status -----------------------------------------------------------------------------


def test_done_at_is_set_and_cleared_with_status():
    async def body(db):
        [ref] = await _create(db, "t")
        done = await tasks.update_task(db.session, db.user_id, ref, {"status": "done"}, source="mcp")
        assert done["done_at"] is not None
        reopened = await tasks.update_task(db.session, db.user_id, ref, {"status": "todo"}, source="mcp")
        assert reopened["done_at"] is None
        with pytest.raises(TaskError, match="Unknown status 'doing'"):
            await tasks.update_task(db.session, db.user_id, ref, {"status": "doing"}, source="mcp")

    run_db(body)


def test_finishing_a_parent_leaves_subtasks_alone_and_lists_the_open_ones():
    async def body(db):
        [parent] = await _create(db, "parent")
        [s1, s2] = await _create(db, {"title": "s1", "parent": parent}, {"title": "s2", "parent": parent})
        await tasks.update_task(db.session, db.user_id, s1, {"status": "done"}, source="mcp")
        result = await tasks.update_task(db.session, db.user_id, parent, {"status": "done"}, source="mcp")
        assert result["open_subtasks"] == [{"ref": s2, "title": "s2", "status": "todo"}]
        assert (await tasks.get_task(db.session, db.user_id, s2))["status"] == "todo"

    run_db(body)


def test_list_shows_open_tasks_by_default():
    async def body(db):
        [a, b, c] = await _create(db, "a", "b", "c")
        await tasks.update_task(db.session, db.user_id, b, {"status": "done"}, source="mcp")
        await tasks.update_task(db.session, db.user_id, c, {"status": "in_progress"}, source="mcp")
        assert await _titles(db) == ["a", "c"]
        assert await _titles(db, status="done") == ["b"]

    run_db(body)


# --- order and projects ------------------------------------------------------------------


def test_filtering_by_project_keeps_the_order_and_moving_keeps_the_place():
    async def body(db):
        await _projects(db, "Virgil", "Homelab")
        await _create(db, {"title": "v1", "project": "Virgil"}, {"title": "h1", "project": "Homelab"}, "loose", {"title": "v2", "project": "Virgil"})
        assert await _titles(db, project="virgil") == ["v1", "v2"]
        assert await _titles(db, project="none") == ["loose"]
        [h1] = [t["ref"] for t in (await tasks.list_tasks(db.session, db.user_id, project="Homelab"))["tasks"]]
        await tasks.update_task(db.session, db.user_id, h1, {"project": "Virgil"}, source="web")
        assert await _titles(db, project="Virgil") == ["v1", "h1", "v2"]
        assert await _titles(db) == ["v1", "h1", "loose", "v2"]

    run_db(body)


def test_move_after_reorders_on_one_level():
    async def body(db):
        [a, b, c] = await _create(db, "a", "b", "c")
        [a1, a2] = await _create(db, {"title": "a1", "parent": a}, {"title": "a2", "parent": a})
        await tasks.update_task(db.session, db.user_id, c, {"move_after": "top"}, source="web")
        assert await _titles(db) == ["c", "a", "a1", "a2", "b"]
        await tasks.update_task(db.session, db.user_id, c, {"move_after": b}, source="web")
        assert await _titles(db) == ["a", "a1", "a2", "b", "c"]
        await tasks.update_task(db.session, db.user_id, a1, {"move_after": a2}, source="web")
        assert await _titles(db) == ["a", "a2", "a1", "b", "c"]
        with pytest.raises(TaskError, match="is a subtask"):
            await tasks.update_task(db.session, db.user_id, b, {"move_after": a1}, source="web")
        with pytest.raises(TaskError, match="same parent"):
            await tasks.update_task(db.session, db.user_id, a1, {"move_after": b}, source="web")
        with pytest.raises(TaskError, match="after itself"):
            await tasks.update_task(db.session, db.user_id, b, {"move_after": b}, source="web")

    run_db(body)


def test_a_missing_project_is_left_alone_and_null_removes_it():
    async def body(db):
        await _projects(db, "Virgil")
        [ref] = await _create(db, {"title": "t", "project": "Virgil"})
        kept = await tasks.update_task(db.session, db.user_id, ref, {"title": "renamed"}, source="mcp")
        assert kept["project"] == "Virgil"
        removed = await tasks.update_task(db.session, db.user_id, ref, {"project": None}, source="mcp")
        assert removed["project"] is None

    run_db(body)


def test_notes_are_replaced_whole():
    async def body(db):
        [ref] = await _create(db, {"title": "t", "notes": "old line\nsecond line"})
        result = await tasks.update_task(db.session, db.user_id, ref, {"notes": "new"}, source="mcp")
        assert result["notes"] == "new"

    run_db(body)


# --- search ---------------------------------------------------------------------------------


def test_search_matches_titles_and_notes_ignoring_case():
    async def body(db):
        await _create(db, {"title": "Add the auth check", "notes": "Wrong MCP_TOKEN is 401."}, "Unrelated", "100% done")
        assert await _titles(db, text="mcp_token") == ["Add the auth check"]
        assert await _titles(db, text="AUTH") == ["Add the auth check"]
        assert await _titles(db, text="100%") == ["100% done"]

    run_db(body)


def test_list_is_cut_at_the_limit_and_says_so():
    async def body(db):
        await _create(db, *[f"t{i}" for i in range(5)])
        result = await tasks.list_tasks(db.session, db.user_id, limit=3)
        assert [t["title"] for t in result["tasks"]] == ["t0", "t1", "t2"] and result["more"] is True
        assert (await tasks.list_tasks(db.session, db.user_id, limit=5))["more"] is False

    run_db(body)


# --- project names -----------------------------------------------------------------------------


def test_ambiguous_project_names_are_refused_in_any_case():
    async def body(db):
        for name in ("None", "NONE", "General", "general", "T-5", "t-12", "T5"):
            with pytest.raises(TaskError, match="can't be a project name"):
                await tasks.create_project(db.session, db.user_id, name)
        await tasks.create_project(db.session, db.user_id, "Virgil")
        with pytest.raises(TaskError, match="already a project"):
            await tasks.create_project(db.session, db.user_id, "virgil")
        assert (await tasks.list_tasks(db.session, db.user_id))["projects"] == ["Virgil"]

    run_db(body)
