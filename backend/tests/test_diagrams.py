"""Diagrams (app/diagrams.py, docs/specs/Diagrams.md) and their tools, against virgil_test.

Each test starts from empty tables (tests/task_db.py), so the first diagram is
D-1. Versions are numbered across all diagrams, so the tests compare them
rather than expect exact numbers.
"""

import asyncio
import uuid

import pytest
from sqlalchemy import func, select

from app import db, request_context
from app import diagrams as d
from app.errors import NotFound
from app.models import Diagram, DiagramVersion
from app.tools import diagrams as diagram_tools
from app.tools.base import run_tool
from tests.task_db import run_db

TOOLS = {t.name: t for t in diagram_tools.TOOLS}

SEED = """flowchart LR
  subgraph backend [Backend]
    api[API]:::service
    db[(Postgres)]:::database
  end
  web([Web app]):::client
  web -->|HTTPS| api
  api --> db
"""


@pytest.fixture
def as_test_db(monkeypatch):
    """Point the tools' db.get_sessionmaker at the test database for one body."""

    def use(db_):
        monkeypatch.setattr(db, "get_sessionmaker", lambda: db_.session)

    return use


async def _call(name, user_id, *, in_turn=False, **args):
    token = request_context.user_id.set(user_id)
    turn = request_context.conversation_id.set(uuid.uuid4() if in_turn else None)
    try:
        return await run_tool(TOOLS[name], args)
    finally:
        request_context.conversation_id.reset(turn)
        request_context.user_id.reset(token)


def _keys(view):
    return [n["key"] for n in view["nodes"]]


async def _versions(db_, number):
    async with db_.session() as s:
        return await s.scalar(
            select(func.count()).select_from(DiagramVersion).where(
                DiagramVersion.diagram_id == select(Diagram.id).where(Diagram.number == number).scalar_subquery()
            )
        )


def test_create_from_mermaid_reads_back_the_same_graph():
    async def body(db_):
        made = await d.create_diagram(db_.session, db_.user_id, title="Virgil", mermaid=SEED, source="mcp")
        assert made["ref"] == "D-1"
        assert _keys(made) == ["backend", "api", "db", "web"]
        assert {n["key"]: n["kind"] for n in made["nodes"]}["db"] == "database"
        assert {n["key"]: n.get("group") for n in made["nodes"]}["api"] == "backend"
        assert [d.edge_id(e) for e in made["edges"]] == ["web->api:HTTPS", "api->db:"]
        # The text form parses back to the same graph.
        again = d.parse_mermaid(made["mermaid"])
        assert again["nodes"] == made["nodes"] and again["edges"] == made["edges"]
        assert made["last_change"]["source"] == "mcp"
        # Read back from the database, not just what create returned.
        read = await d.read_diagram(db_.session, db_.user_id, "D-1")
        assert read["nodes"] == made["nodes"] and read["version"] == made["version"]

    run_db(body)


def test_insert_between_is_one_version_and_touched_names_the_new_parts():
    async def body(db_):
        made = await d.create_diagram(db_.session, db_.user_id, title="Virgil", mermaid=SEED, source="mcp")
        after = await d.edit_diagram(db_.session, db_.user_id, "D-1", [
            {"op": "add_node", "key": "cache", "label": "Redis", "kind": "cache", "group": "backend"},
            {"op": "disconnect", "from": "api", "to": "db"},
            {"op": "connect", "from": "api", "to": "cache"},
            {"op": "connect", "from": "cache", "to": "db"},
        ], source="mcp")
        assert [d.edge_id(e) for e in after["edges"]] == ["web->api:HTTPS", "api->cache:", "cache->db:"]
        assert after["version"] > made["version"]
        assert await _versions(db_, 1) == 2
        assert set(after["last_change"]["touched"]) == {"cache", "api->cache:", "cache->db:"}
        # A read works out the same glow from the last two versions.
        read = await d.read_diagram(db_.session, db_.user_id, "D-1")
        assert read["last_change"] == after["last_change"]

    run_db(body)


def test_a_bad_op_saves_nothing_and_names_the_keys():
    async def body(db_):
        made = await d.create_diagram(db_.session, db_.user_id, title="Virgil", mermaid=SEED, source="mcp")
        with pytest.raises(d.DiagramError, match=r'op 2: no node "redis". Keys: backend, api, db, web'):
            await d.edit_diagram(db_.session, db_.user_id, "D-1", [
                {"op": "update_node", "key": "api", "label": "Gateway"},
                {"op": "connect", "from": "api", "to": "redis"},
            ], source="mcp")
        view = await d.read_diagram(db_.session, db_.user_id, "D-1")
        assert {n["key"]: n["label"] for n in view["nodes"]}["api"] == "API"
        assert view["version"] == made["version"]
        assert await _versions(db_, 1) == 1

    run_db(body)


def test_remove_node_takes_its_edges_and_frees_its_group():
    async def body(db_):
        await d.create_diagram(db_.session, db_.user_id, title="Virgil", mermaid=SEED, source="mcp")
        after = await d.edit_diagram(db_.session, db_.user_id, "d-1", [{"op": "remove_node", "key": "backend"}], source="web")
        assert "group" not in {n["key"]: n for n in after["nodes"]}["api"]
        after = await d.edit_diagram(db_.session, db_.user_id, 1, [{"op": "remove_node", "key": "api"}], source="web")
        assert after["edges"] == []

    run_db(body)


def test_rules_reject_nested_groups_unknown_kinds_and_duplicate_edges():
    async def body(db_):
        await d.create_diagram(db_.session, db_.user_id, title="Virgil", mermaid=SEED, source="mcp")
        for ops, msg in [
            ([{"op": "add_node", "key": "inner", "label": "Inner", "kind": "group", "group": "backend"}], "one level deep"),
            ([{"op": "add_node", "key": "x", "label": "X", "kind": "lambda"}], "kind must be one of"),
            ([{"op": "add_node", "key": "Bad-Key", "label": "X", "kind": "service"}], "lowercase"),
            ([{"op": "connect", "from": "api", "to": "db"}], "already exists"),
            ([{"op": "explode"}], "unknown op"),
        ]:
            with pytest.raises(d.DiagramError, match=msg):
                await d.edit_diagram(db_.session, db_.user_id, "D-1", ops, source="mcp")

    run_db(body)


def test_set_title_is_versioned_with_the_graph():
    async def body(db_):
        await d.create_diagram(db_.session, db_.user_id, title="Draft", source="mcp")
        after = await d.edit_diagram(
            db_.session, db_.user_id, "D-1", [{"op": "set_title", "title": "Chat turn", "notes": "How a turn runs"}], source="mcp"
        )
        assert after["title"] == "Chat turn" and after["notes"] == "How a turn runs"
        async with db_.session() as s:
            graphs = (await s.scalars(select(DiagramVersion.graph).order_by(DiagramVersion.id))).all()
        assert [g["title"] for g in graphs] == ["Draft", "Chat turn"]

    run_db(body)


def test_versions_keep_every_state_and_the_ops_that_made_it():
    async def body(db_):
        await d.create_diagram(db_.session, db_.user_id, title="X", source="mcp")
        for i in range(3):
            await d.edit_diagram(
                db_.session, db_.user_id, "D-1", [{"op": "add_node", "key": f"n{i}", "label": "N", "kind": "service"}], source="mcp"
            )
        async with db_.session() as s:
            rows = (await s.scalars(select(DiagramVersion).order_by(DiagramVersion.id))).all()
        assert [len(v.graph["nodes"]) for v in rows] == [0, 1, 2, 3]
        assert rows[0].ops is None
        assert rows[3].ops == [{"op": "add_node", "key": "n2", "label": "N", "kind": "service"}]

    run_db(body)


def test_edits_at_the_same_time_both_land():
    async def body(db_):
        await d.create_diagram(db_.session, db_.user_id, title="X", source="mcp")

        async def add(key):
            return await d.edit_diagram(
                db_.session, db_.user_id, "D-1", [{"op": "add_node", "key": key, "label": key, "kind": "service"}], source="mcp"
            )

        await asyncio.gather(*(add(f"n{i}") for i in range(5)))
        view = await d.read_diagram(db_.session, db_.user_id, "D-1")
        # Each edit built on the one before it, so none was lost.
        assert sorted(_keys(view)) == ["n0", "n1", "n2", "n3", "n4"]
        assert await _versions(db_, 1) == 6

    run_db(body)


def test_bad_mermaid_names_the_line_and_saves_nothing():
    async def body(db_):
        with pytest.raises(d.DiagramError, match="line 3"):
            await d.create_diagram(db_.session, db_.user_id, title="X", mermaid="flowchart LR\n  a[A]\n  a ~~> b\n", source="mcp")
        with pytest.raises(d.DiagramError, match="first line"):
            await d.create_diagram(db_.session, db_.user_id, title="X", mermaid="sequenceDiagram\n  a->>b: hi", source="mcp")
        assert (await d.list_diagrams(db_.session, db_.user_id))["diagrams"] == []

    run_db(body)


def test_each_user_sees_only_their_own():
    async def body(db_):
        await d.create_diagram(db_.session, db_.user_id, title="Alice's", source="mcp")
        assert (await d.list_diagrams(db_.session, db_.other_user_id))["diagrams"] == []
        with pytest.raises(NotFound):
            await d.read_diagram(db_.session, db_.other_user_id, "D-1")
        with pytest.raises(NotFound):
            await d.edit_diagram(
                db_.session, db_.other_user_id, "D-1", [{"op": "set_title", "title": "Mine now"}], source="mcp"
            )
        # Refs are numbered across users, like tasks.
        bobs = await d.create_diagram(db_.session, db_.other_user_id, title="Bob's", source="mcp")
        assert bobs["ref"] == "D-2"

    run_db(body)


def test_list_is_newest_change_first_and_filters_by_text():
    async def body(db_):
        await d.create_diagram(db_.session, db_.user_id, title="Chat turn", source="mcp")
        await d.create_diagram(db_.session, db_.user_id, title="MCP", source="mcp")
        await d.edit_diagram(
            db_.session, db_.user_id, "D-1", [{"op": "add_node", "key": "a", "label": "A", "kind": "service"}], source="mcp"
        )
        listed = (await d.list_diagrams(db_.session, db_.user_id))["diagrams"]
        assert [x["ref"] for x in listed] == ["D-1", "D-2"]
        assert listed[0]["nodes"] == 1 and listed[0]["title"] == "Chat turn"
        found = await d.list_diagrams(db_.session, db_.user_id, text="mcp")
        assert [x["ref"] for x in found["diagrams"]] == ["D-2"]

    run_db(body)


def test_tools_use_the_caller_and_record_the_source(as_test_db):
    async def body(db_):
        as_test_db(db_)
        made = await _call("create_diagram", db_.user_id, title="Virgil", mermaid=SEED)
        assert made.ok, made.error
        # The model gets the text form, not the lists.
        assert set(made.content) == {"ref", "title", "notes", "mermaid", "version"}
        edited = await _call(
            "edit_diagram", db_.user_id, in_turn=True, diagram="D-1", ops=[{"op": "update_node", "key": "db", "label": "PG"}]
        )
        assert edited.ok, edited.error
        assert edited.content["changed"] == ["db"]
        view = await d.read_diagram(db_.session, db_.user_id, "D-1")
        assert view["last_change"]["source"] == "agent"
        # Another caller can't reach it.
        other = await _call("read_diagram", db_.other_user_id, diagram="D-1")
        assert not other.ok and "No diagram D-1" in other.error

    run_db(body)


def test_changed_ignores_removals_and_unchanged_parts():
    before = {"nodes": [{"key": "a", "label": "A", "kind": "service"}, {"key": "b", "label": "B", "kind": "service"}],
              "edges": [{"from": "a", "to": "b", "style": "sync"}]}
    after = {"nodes": [{"key": "a", "label": "A2", "kind": "service"}],
             "edges": [{"from": "a", "to": "a", "style": "async"}]}
    assert d.changed(before, after) == ["a", "a->a:"]
    assert d.changed(None, before) == ["a", "a->b:", "b"]
