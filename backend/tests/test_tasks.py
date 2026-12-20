"""app/tasks.py against a real Postgres (virgil_test, via tests/task_db.py).

The handoff's database tests (tasks-handoff.md, Tests), plus a few its rules imply.
"""

import asyncio

import pytest
from sqlalchemy import select

from app import projects, tasks
from app.models import Task, TaskChange
from app.tasks import NotFound, TaskError
from tests.task_db import run_db


async def _projects(db, *names, user=None):
    for name in names:
        await projects.create_project(db.session, user or db.user_id, name)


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


# --- moving under a parent and back out ---------------------------------------------------


def test_a_task_moves_under_a_parent_and_back_out():
    async def body(db):
        await _projects(db, "Virgil")
        [a, b, c] = await _create(db, {"title": "a", "project": "Virgil"}, "b", "c")
        await _create(db, {"title": "a1", "parent": a})

        under = await tasks.update_task(db.session, db.user_id, b, {"parent": a}, source="web")
        assert under["parent"] == a and under["project"] == "Virgil"
        assert await _titles(db) == ["a", "a1", "b", "c"]
        async with db.session() as s:
            change = (await s.scalars(select(TaskChange).order_by(TaskChange.at.desc()).limit(1))).one()
        assert change.before["parent"] is None and change.after["parent"] == a
        assert change.before["project"] is None and change.after["project"] == "Virgil"

        # Out again: last in line, keeping the project.
        out = await tasks.update_task(db.session, db.user_id, b, {"parent": None}, source="web")
        assert out["parent"] is None and out["project"] == "Virgil"
        assert await _titles(db) == ["a", "a1", "c", "b"]

        # Everything at once, as an undo does.
        await tasks.update_task(db.session, db.user_id, b, {"parent": a, "move_after": "top"}, source="web")
        assert await _titles(db) == ["a", "b", "a1", "c"]
        back = await tasks.update_task(
            db.session, db.user_id, b, {"parent": None, "project": None, "move_after": a}, source="web"
        )
        assert back["project"] is None
        assert await _titles(db) == ["a", "a1", "b", "c"]
        # Already there: nothing to record.
        assert (await tasks.update_task(db.session, db.user_id, b, {"parent": None}, source="web"))["changed"] == []

    run_db(body)


def test_moves_that_would_nest_twice_are_refused():
    async def body(db):
        [a, b] = await _create(db, "a", "b")
        [a1] = await _create(db, {"title": "a1", "parent": a})
        for ref, parent, why in ((a, a, "its own subtask"), (b, a1, "already a subtask"), (a, b, "subtasks of its own")):
            with pytest.raises(TaskError, match=why):
                await tasks.update_task(db.session, db.user_id, ref, {"parent": parent}, source="web")
        with pytest.raises(NotFound):
            await tasks.update_task(db.session, db.user_id, a, {"parent": "T-999"}, source="web")
        [theirs] = [
            t["ref"] for t in (await tasks.create_tasks(db.session, db.other_user_id, [{"title": "x"}], source="web"))["tasks"]
        ]
        with pytest.raises(NotFound):
            await tasks.update_task(db.session, db.user_id, b, {"parent": theirs}, source="web")

    run_db(body)


def test_two_tasks_moved_under_each_other_at_once_dont_loop():
    async def body(db):
        [a, b] = await _create(db, "a", "b")
        results = await asyncio.gather(
            tasks.update_task(db.session, db.user_id, a, {"parent": b}, source="web"),
            tasks.update_task(db.session, db.user_id, b, {"parent": a}, source="web"),
            return_exceptions=True,
        )
        assert sorted(isinstance(r, TaskError) for r in results) == [False, True]

    run_db(body)


# --- priority and due date ----------------------------------------------------------------


def test_priority_then_due_date_then_own_order():
    async def body(db):
        [plain, low, late, soon, high] = await _create(
            db,
            "plain",
            {"title": "low", "priority": "low", "due_date": "2026-01-01"},
            {"title": "late", "due_date": "2026-03-01"},
            {"title": "soon", "due_date": "2026-02-01"},
            {"title": "high", "priority": "high"},
        )
        assert await _titles(db) == ["high", "soon", "late", "plain", "low"]
        # Subtasks stay with their parent, whatever their own values, and sort among themselves.
        await _create(
            db,
            {"title": "p1", "parent": plain},
            {"title": "p2", "parent": plain, "due_date": "2025-01-01"},
            {"title": "p3", "parent": plain, "priority": "high"},
            {"title": "s1", "parent": soon, "priority": "low"},
        )
        assert await _titles(db) == ["high", "soon", "s1", "late", "plain", "p3", "p2", "p1", "low"]
        assert [x["title"] for x in (await tasks.get_task(db.session, db.user_id, plain))["subtasks"]] == ["p3", "p2", "p1"]
        # On or before the day, and nothing without a date.
        assert await _titles(db, due_by="2026-02-01") == ["soon", "p2", "low"]

    run_db(body)


def test_setting_and_clearing_priority_and_due_date_is_recorded():
    async def body(db):
        [a] = await _create(db, "a")
        row = await tasks.get_task(db.session, db.user_id, a)
        assert row["priority"] == "normal" and row["due_date"] is None
        row = await tasks.update_task(db.session, db.user_id, a, {"priority": "high", "due_date": "2026-12-31"}, source="web")
        assert row["priority"] == "high" and row["due_date"] == "2026-12-31" and row["changed"] == ["due_date", "priority"]
        row = await tasks.update_task(db.session, db.user_id, a, {"due_date": None}, source="web")
        assert row["due_date"] is None and row["priority"] == "high"
        async with db.session() as s:
            changes = list(await s.scalars(select(TaskChange).order_by(TaskChange.at)))
        assert changes[0].after == {"title": "a", "status": "todo"}
        assert changes[1].before == {"priority": "normal", "due_date": None}
        assert changes[2].before == {"due_date": "2026-12-31"}

    run_db(body)


def test_bad_priorities_and_dates_are_refused():
    async def body(db):
        [a] = await _create(db, "a")
        for change in ({"priority": "urgent"}, {"priority": 3}, {"priority": None}, {"due_date": "Friday"}, {"due_date": "2026-02-30"}, {"due_date": 5}):
            with pytest.raises(TaskError, match="priority|due_date"):
                await tasks.update_task(db.session, db.user_id, a, change, source="web")
        with pytest.raises(TaskError, match="Item 1"):
            await tasks.create_tasks(db.session, db.user_id, [{"title": "x", "due_date": "soon"}], source="web")
        with pytest.raises(TaskError, match="due_by"):
            await tasks.list_tasks(db.session, db.user_id, due_by="soon")

    run_db(body)
