"""Diagrams (app/diagrams.py, docs/specs/Diagrams.md) and their tools.

Slice 0 keeps diagrams in memory, so no database: each test starts empty.
"""

import asyncio
import uuid

import pytest

from app import diagrams as d
from app import request_context
from app.errors import NotFound
from app.tools import diagrams as diagram_tools
from app.tools.base import run_tool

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


@pytest.fixture(autouse=True)
def empty_store():
    d.reset()
    yield
    d.reset()


def run(coro):
    return asyncio.run(coro)


def _call(name, user_id, *, in_turn=False, **args):
    async def go():
        token = request_context.user_id.set(user_id)
        turn = request_context.conversation_id.set(uuid.uuid4() if in_turn else None)
        try:
            return await run_tool(TOOLS[name], args)
        finally:
            request_context.conversation_id.reset(turn)
            request_context.user_id.reset(token)

    return run(go())


def _keys(view):
    return [n["key"] for n in view["nodes"]]


def test_create_from_mermaid_reads_back_the_same_graph():
    user = uuid.uuid4()
    made = run(d.create_diagram(user, title="Virgil", mermaid=SEED, source="mcp"))
    assert made["ref"] == "D-1"
    assert _keys(made) == ["backend", "api", "db", "web"]
    assert {n["key"]: n["kind"] for n in made["nodes"]}["db"] == "database"
    assert {n["key"]: n.get("group") for n in made["nodes"]}["api"] == "backend"
    assert [d.edge_id(e) for e in made["edges"]] == ["web->api:HTTPS", "api->db:"]
    # The text form parses back to the same graph.
    again = d.parse_mermaid(made["mermaid"])
    assert again["nodes"] == made["nodes"] and again["edges"] == made["edges"]
    assert made["version"] == 1 and made["last_change"]["source"] == "mcp"


def test_insert_between_is_one_batch_and_touched_names_the_new_parts():
    user = uuid.uuid4()
    run(d.create_diagram(user, title="Virgil", mermaid=SEED, source="mcp"))
    after = run(d.edit_diagram(user, "D-1", [
        {"op": "add_node", "key": "cache", "label": "Redis", "kind": "cache", "group": "backend"},
        {"op": "disconnect", "from": "api", "to": "db"},
        {"op": "connect", "from": "api", "to": "cache"},
        {"op": "connect", "from": "cache", "to": "db"},
    ], source="mcp"))
    assert [d.edge_id(e) for e in after["edges"]] == ["web->api:HTTPS", "api->cache:", "cache->db:"]
    assert after["version"] == 2
    assert set(after["last_change"]["touched"]) == {"cache", "api->cache:", "cache->db:"}


def test_a_bad_op_applies_nothing_and_names_the_keys():
    user = uuid.uuid4()
    run(d.create_diagram(user, title="Virgil", mermaid=SEED, source="mcp"))
    with pytest.raises(d.DiagramError, match=r'op 2: no node "redis". Keys: backend, api, db, web'):
        run(d.edit_diagram(user, "D-1", [
            {"op": "update_node", "key": "api", "label": "Gateway"},
            {"op": "connect", "from": "api", "to": "redis"},
        ], source="mcp"))
    view = run(d.read_diagram(user, "D-1"))
    assert {n["key"]: n["label"] for n in view["nodes"]}["api"] == "API"
    assert view["version"] == 1


def test_remove_node_takes_its_edges_and_frees_its_group():
    user = uuid.uuid4()
    run(d.create_diagram(user, title="Virgil", mermaid=SEED, source="mcp"))
    after = run(d.edit_diagram(user, "d-1", [{"op": "remove_node", "key": "backend"}], source="web"))
    assert "group" not in {n["key"]: n for n in after["nodes"]}["api"]
    after = run(d.edit_diagram(user, 1, [{"op": "remove_node", "key": "api"}], source="web"))
    assert after["edges"] == []


def test_rules_reject_nested_groups_unknown_kinds_and_duplicate_edges():
    user = uuid.uuid4()
    run(d.create_diagram(user, title="Virgil", mermaid=SEED, source="mcp"))
    for ops, msg in [
        ([{"op": "add_node", "key": "inner", "label": "Inner", "kind": "group", "group": "backend"}], "one level deep"),
        ([{"op": "add_node", "key": "x", "label": "X", "kind": "lambda"}], "kind must be one of"),
        ([{"op": "add_node", "key": "Bad-Key", "label": "X", "kind": "service"}], "lowercase"),
        ([{"op": "connect", "from": "api", "to": "db"}], "already exists"),
        ([{"op": "explode"}], "unknown op"),
    ]:
        with pytest.raises(d.DiagramError, match=msg):
            run(d.edit_diagram(user, "D-1", ops, source="mcp"))


def test_set_title_changes_the_diagram_itself():
    user = uuid.uuid4()
    run(d.create_diagram(user, title="Draft", source="mcp"))
    after = run(d.edit_diagram(user, "D-1", [{"op": "set_title", "title": "Chat turn", "notes": "How a turn runs"}], source="mcp"))
    assert after["title"] == "Chat turn" and after["notes"] == "How a turn runs"


def test_bad_mermaid_names_the_line():
    with pytest.raises(d.DiagramError, match="line 3"):
        run(d.create_diagram(uuid.uuid4(), title="X", mermaid="flowchart LR\n  a[A]\n  a ~~> b\n", source="mcp"))
    with pytest.raises(d.DiagramError, match="first line"):
        run(d.create_diagram(uuid.uuid4(), title="X", mermaid="sequenceDiagram\n  a->>b: hi", source="mcp"))


def test_each_user_sees_only_their_own():
    alice, bob = uuid.uuid4(), uuid.uuid4()
    run(d.create_diagram(alice, title="Alice's", source="mcp"))
    assert run(d.list_diagrams(bob))["diagrams"] == []
    with pytest.raises(NotFound):
        run(d.read_diagram(bob, "D-1"))
    # Refs count per user.
    assert run(d.create_diagram(bob, title="Bob's", source="mcp"))["ref"] == "D-1"


def test_list_is_newest_change_first_and_filters_by_text():
    user = uuid.uuid4()
    run(d.create_diagram(user, title="Chat turn", source="mcp"))
    run(d.create_diagram(user, title="MCP", source="mcp"))
    run(d.edit_diagram(user, "D-1", [{"op": "add_node", "key": "a", "label": "A", "kind": "service"}], source="mcp"))
    listed = run(d.list_diagrams(user))["diagrams"]
    assert [x["ref"] for x in listed] == ["D-1", "D-2"]
    assert listed[0]["nodes"] == 1
    assert [x["ref"] for x in run(d.list_diagrams(user, text="mcp"))["diagrams"]] == ["D-2"]


def test_tools_use_the_caller_and_record_the_source():
    user = uuid.uuid4()
    made = _call("create_diagram", user, title="Virgil", mermaid=SEED)
    assert made.ok, made.error
    # The model gets the text form, not the lists.
    assert set(made.content) == {"ref", "title", "notes", "mermaid", "version"}
    edited = _call("edit_diagram", user, in_turn=True, diagram="D-1", ops=[{"op": "update_node", "key": "db", "label": "PG"}])
    assert edited.ok, edited.error
    assert edited.content["changed"] == ["db"]
    view = run(d.read_diagram(user, "D-1"))
    assert view["last_change"]["source"] == "agent"
    # Another caller can't reach it.
    other = _call("read_diagram", uuid.uuid4(), diagram="D-1")
    assert not other.ok and "No diagram D-1" in other.error


def test_a_change_history_is_kept_and_capped():
    user = uuid.uuid4()
    run(d.create_diagram(user, title="X", source="mcp"))
    for i in range(d.MAX_CHANGES + 5):
        run(d.edit_diagram(user, "D-1", [{"op": "add_node", "key": f"n{i}", "label": "N", "kind": "service"}], source="mcp"))
    stored = d._diagrams[user][1]
    assert len(stored.changes) == d.MAX_CHANGES
    assert stored.changes[-1]["version"] == d.MAX_CHANGES + 6
