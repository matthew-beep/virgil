"""The page rules (app/pages.py, docs/specs/Page Format.md). Pure: no database."""

import copy

import pytest

from app import pages as p
from app.errors import RequestError

LOG = {"key": "log", "name": "Lifting log", "fields": [
    {"key": "date", "name": "Date", "kind": "date"},
    {"key": "exercise", "name": "Exercise", "kind": "text"},
    {"key": "weight", "name": "Weight", "kind": "number", "unit": "lb"},
    {"key": "reps", "name": "Reps", "kind": "number"},
]}
PLAN = {"key": "plan", "name": "Plan", "fields": [
    {"key": "day", "name": "Day", "kind": "choice", "options": ["Push", "Pull", "Legs"]},
    {"key": "exercise", "name": "Exercise", "kind": "text"},
    {"key": "done", "name": "Done", "kind": "yes_no"},
]}
TABLES = [LOG, PLAN]

# The page in Page Format §2, plus a group, a table and a checklist.
LIFTING = {
    "version": 1,
    "title": "Lifting",
    "style": {"background": "jdm", "accent": "#E8863A"},
    "blocks": [
        {"key": "left", "type": "group", "width": "half"},
        {"key": "log_form", "type": "form", "table": "log", "prefill": {"table": "plan"}, "in": "left"},
        {"key": "plan_list", "type": "checklist", "table": "plan", "done": "done", "where": {"day": "Pull"}, "in": "left"},
        {"key": "best_bench", "type": "component", "use": "big_number", "width": "half",
         "props": {"label": "Best bench",
                   "value": {"bind": {"table": "log", "field": "weight",
                                      "where": {"exercise": "Bench press"}, "pick": "max"}}}},
        {"key": "bench_chart", "type": "chart", "width": "half", "table": "log",
         "x": "date", "y": "weight", "where": {"exercise": "Bench press", "last_days": 90}},
        {"key": "log_table", "type": "table", "table": "log", "columns": ["date", "exercise", "weight"],
         "sort": {"field": "date", "dir": "desc"}, "limit": 20},
        {"key": "notes", "type": "text", "text": "Pull day on **Tuesday**."},
        {"key": "turn", "type": "diagram", "ref": "D-7", "show_on": "wide"},
    ],
}


def page(**changes):
    d = copy.deepcopy(LIFTING)
    d.update(changes)
    return d


def with_block(block):
    d = copy.deepcopy(LIFTING)
    d["blocks"].append(block)
    return d


def one_error(errors):
    assert len(errors) == 1, errors
    return errors[0]


def test_a_good_page_has_no_errors():
    assert p.check_page(LIFTING, TABLES) == []
    p.require_page(LIFTING, TABLES)


def test_an_empty_page_is_fine():
    assert p.check_page({"version": 1, "title": "Untitled", "blocks": []}) == []


@pytest.mark.parametrize(("change", "says"), [
    ({"version": 2}, "version must be 1"),
    ({"title": "  "}, "needs a title"),
    ({"blocks": {}}, "blocks must be a list"),
    ({"layout": "grid"}, "unknown page settings layout"),
    ({"style": {"accent": "orange"}}, "accent must be a color"),
    ({"style": {"font": "Inter"}}, "unknown style settings font"),
    ({"style": {"art_opacity": 2}}, "art_opacity must be a number from 0 to 1"),
])
def test_page_settings(change, says):
    assert says in one_error(p.check_page(page(**change), TABLES))


def test_a_missing_table_names_the_ones_there_are():
    error = one_error(p.check_page(with_block({"key": "f2", "type": "form", "table": "lgo"}), TABLES))
    assert error == 'f2: no table "lgo". Tables: log, plan'


def test_a_missing_field_names_the_ones_there_are():
    error = one_error(p.check_page(with_block(
        {"key": "c2", "type": "chart", "table": "log", "x": "date", "y": "wieght"}), TABLES))
    assert error == 'c2: y "wieght" isn\'t a field of log. Fields: date, exercise, weight, reps'


def test_every_error_comes_back_at_once():
    bad = page(title="", blocks=[
        {"key": "Bad Key", "type": "text", "text": "hi"},
        {"key": "x", "type": "carousel"},
        {"key": "y", "type": "table", "table": "nope"},
    ])
    errors = p.check_page(bad, TABLES)
    assert len(errors) == 4, errors
    with pytest.raises(RequestError) as e:
        p.require_page(bad, TABLES)
    assert "carousel" in str(e.value) and "nope" in str(e.value)


@pytest.mark.parametrize(("block", "says"), [
    ({"key": "notes", "type": "text", "text": "again"}, '"notes" is used by another block'),
    ({"key": "t", "type": "text"}, "a text block needs text"),
    ({"key": "t", "type": "text", "text": "x", "table": "log"}, "a text block has no table"),
    ({"key": "t", "type": "text", "text": "x", "width": "quarter"}, "width must be 1 to 12 columns"),
    ({"key": "t", "type": "text", "text": "x", "width": 0}, "width must be 1 to 12 columns"),
    ({"key": "t", "type": "text", "text": "x", "width": 13}, "width must be 1 to 12 columns"),
    ({"key": "t", "type": "text", "text": "x", "width": 4.5}, "width must be 1 to 12 columns"),
    ({"key": "t", "type": "text", "text": "x", "width": True}, "width must be 1 to 12 columns"),
    ({"key": "t", "type": "text", "text": "x", "show_on": "tablet"}, "show_on must be one of"),
    ({"key": "t", "type": "text", "text": "x", "density": "tight"}, "density must be one of"),
    ({"key": "t", "type": "text", "text": "x", "in": "right"}, 'no group "right". Groups: left'),
    ({"key": "g", "type": "group", "in": "left"}, "groups don't go inside groups"),
    ({"key": "g", "type": "group", "direction": "grid"}, "direction must be one of"),
    ({"key": "d", "type": "diagram", "ref": "7"}, "ref must look like D-7"),
    ({"key": "w", "type": "code", "ref": "D-7"}, "ref must look like W-12"),
    ({"key": "tb", "type": "table", "table": "log", "limit": 0}, "limit must be a whole number"),
    ({"key": "tb", "type": "table", "table": "log", "sort": "date"}, "sort must be like"),
    ({"key": "tb", "type": "table", "table": "log", "columns": ["date", "sets"]}, 'column "sets" isn\'t a field'),
    ({"key": "fm", "type": "form", "table": "log", "prefill": {"table": "plans"}}, 'prefill: no table "plans"'),
    ({"key": "cl", "type": "checklist", "table": "plan", "done": "day"}, "done must be a yes_no field"),
    ({"key": "ch", "type": "chart", "table": "log", "x": "date", "y": "exercise"}, "y must be a number field"),
])
def test_block_rules(block, says):
    assert says in one_error(p.check_page(with_block(block), TABLES))


@pytest.mark.parametrize(("where", "says"), [
    ({"exercise": 5}, "isn't text"),
    ({"weight": "heavy"}, "isn't a number"),
    ({"sets": 3}, 'where "sets" isn\'t a field of log'),
    ({"last_days": 0}, "last_days must be a whole number"),
    ({"date": "Dec 30"}, "isn't a date"),
    ({}, "where must be like"),
])
def test_where(where, says):
    block = {"key": "tb", "type": "table", "table": "log", "where": where}
    assert says in one_error(p.check_page(with_block(block), TABLES))


def test_where_on_a_choice_must_be_an_option():
    block = {"key": "cl", "type": "checklist", "table": "plan", "done": "done", "where": {"day": "Arms"}}
    assert "isn't one of Push, Pull, Legs" in one_error(p.check_page(with_block(block), TABLES))


@pytest.mark.parametrize(("bind", "says"), [
    ({"table": "log", "field": "weight", "pick": "biggest"}, "pick must be one of"),
    ({"table": "log", "field": "exercise", "pick": "average"}, "average needs a number field"),
    ({"table": "log", "field": "exercise", "pick": "max"}, "max needs a number or date field"),
    ({"table": "logs", "field": "weight", "pick": "max"}, 'no table "logs"'),
    ({"table": "log", "field": "kg", "pick": "max"}, 'field "kg" isn\'t a field of log'),
    ({"table": "log", "field": "weight", "pick": "max", "group_by": "date"}, "a binding has no group_by"),
])
def test_bindings(bind, says):
    block = {"key": "n", "type": "component", "use": "big_number", "props": {"value": {"bind": bind}}}
    assert says in one_error(p.check_page(with_block(block), TABLES))


def test_count_needs_no_field():
    block = {"key": "n", "type": "component", "use": "big_number",
             "props": {"label": "Sessions", "value": {"bind": {"table": "log", "pick": "count"}}}}
    assert p.check_page(with_block(block), TABLES) == []


def test_latest_works_on_any_field():
    block = {"key": "n", "type": "component", "use": "big_number",
             "props": {"value": {"bind": {"table": "log", "field": "exercise", "pick": "latest"}}}}
    assert p.check_page(with_block(block), TABLES) == []


# --- tables ---------------------------------------------------------------------


def test_good_tables_have_no_errors():
    assert p.check_table(LOG) == []
    assert p.check_table(PLAN) == []


@pytest.mark.parametrize(("table", "says"), [
    ({"key": "Log", "name": "Log", "fields": [{"key": "d", "name": "D", "kind": "date"}]}, "key must be lowercase"),
    ({"key": "log", "name": "", "fields": [{"key": "d", "name": "D", "kind": "date"}]}, "needs a name"),
    ({"key": "log", "name": "Log", "fields": []}, "needs a list of fields"),
    ({"key": "log", "name": "Log", "fields": [{"key": "d", "name": "D", "kind": "money"}]}, "kind must be one of"),
    ({"key": "log", "name": "Log", "fields": [{"key": "d", "name": "D", "kind": "date"},
                                            {"key": "d", "name": "E", "kind": "text"}]}, '"d" is used twice'),
    ({"key": "log", "name": "Log", "fields": [{"key": "f", "name": "F", "kind": "choice", "options": ["Good"]}]},
     "a choice needs options"),
    ({"key": "log", "name": "Log", "fields": [{"key": "f", "name": "F", "kind": "text", "unit": "lb"}]},
     "unknown settings unit"),
    ({"key": "log", "name": "Log", "rows": [], "fields": [{"key": "d", "name": "D", "kind": "date"}]},
     "unknown settings rows"),
])
def test_table_rules(table, says):
    assert says in one_error(p.check_table(table))


def test_a_bad_table_is_reported_with_the_page():
    bad = copy.deepcopy(PLAN)
    bad["fields"][0]["options"] = ["Push"]
    errors = p.check_page(LIFTING, [LOG, bad])
    assert any("table \"plan\", field 1 (day): a choice needs options" in e for e in errors), errors


def test_two_tables_with_one_key():
    assert 'table "log": used twice' in one_error(p.check_page(LIFTING, [LOG, PLAN, LOG]))


# --- POST /api/pages/check --------------------------------------------------------


async def _check(body):
    import uuid

    import httpx
    from fastapi import FastAPI

    from app.api import pages as pages_api
    from app.auth import current_user_id

    app = FastAPI()
    app.include_router(pages_api.router, prefix="/api")
    app.dependency_overrides[current_user_id] = lambda: uuid.uuid4()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        return await c.post("/api/pages/check", json=body)


def test_the_check_endpoint():
    import asyncio

    ok = asyncio.run(_check({"page": LIFTING, "tables": TABLES}))
    assert ok.status_code == 200 and ok.json() == {"ok": True, "errors": []}

    bad = asyncio.run(_check({"page": with_block({"key": "f2", "type": "form", "table": "lgo"}), "tables": TABLES}))
    assert bad.status_code == 200
    assert bad.json() == {"ok": False, "errors": ['f2: no table "lgo". Tables: log, plan']}

    # Not even an object: still a list of problems, not a 422.
    odd = asyncio.run(_check({"page": "hello"}))
    assert odd.json() == {"ok": False, "errors": ["a page must be an object"]}


@pytest.mark.parametrize("width", [1, 3, 5, 12, "third", "full"])
def test_widths_take_columns_or_names(width):
    page = {"version": 1, "title": "x", "blocks": [{"key": "t", "type": "text", "text": "x", "width": width}]}
    assert p.check_page(page, []) == []
