"""Pages: the rules a page and its tables must follow.

See docs/specs/Page Format.md. A page is JSON that lists blocks, and the app
draws what the list says (§1). This module is the one place that decides
whether a page is valid, for the /pages/try sandbox now, and later for every
save from the page, the API, Virgil or MCP (§9).

Shapes are plain dicts, the same ones the frontend uses
(frontend/components/page/types.ts):
  page:  {"version": 1, "title", "style"?, "blocks": [...]}
  block: {"key", "type", ...settings for its type (§3)}
  table: {"key", "name", "fields": [{"key", "name", "kind", ...}]}

check_page and check_table return every problem at once, each naming where it
is, so a person or a model can fix them all in one go. require_page raises
RequestError with the same messages.
"""

import re
from typing import Any

from app.errors import RequestError as PageError

VERSION = 1
MAX_BLOCKS = 60
MAX_FIELDS = 40
MAX_TITLE = 120

KEY = re.compile(r"^[a-z][a-z0-9_]*$")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
DIAGRAM_REF = re.compile(r"^D-[1-9]\d*$")
CODE_REF = re.compile(r"^W-[1-9]\d*$")
PAGE_REF = re.compile(r"^P-[1-9]\d*$")

KINDS = ("choice", "yes_no", "number", "text", "date")
PICKS = ("latest", "first", "max", "min", "sum", "average", "count")
# A width is a name or a number of the grid's 12 columns (§7.1). The names
# are shortcuts: third is 4, half 6, two_thirds 8, full 12.
WIDTHS = ("third", "half", "two_thirds", "full")
COLUMNS = 12
SHOW_ON = ("all", "phone", "wide")
DENSITIES = ("compact", "roomy")
DIRECTIONS = ("column", "row", "tabs")
GAPS = ("none", "sm", "md", "lg")
SORT_DIRS = ("asc", "desc")
STYLE_KEYS = ("background", "art_opacity", "card_fill", "accent")

# Settings every block may have (§3, §7.1).
COMMON = {"key", "type", "title", "density", "accent", "width", "in", "show_on"}

# Per type: the settings it needs, and the ones it may have (§3).
TYPES: dict[str, tuple[set[str], set[str]]] = {
    "text": ({"text"}, set()),
    "table": ({"table"}, {"columns", "limit", "sort", "where"}),
    "form": ({"table"}, {"prefill"}),
    "checklist": ({"table", "done"}, {"where"}),
    "chart": ({"table", "x", "y"}, {"where"}),
    "tasks": (set(), set()),
    "diagram": ({"ref"}, set()),
    "code": ({"ref"}, set()),
    "page": ({"ref"}, set()),
    "component": ({"use"}, {"props"}),
    "group": (set(), {"direction", "gap"}),
}

MAX_LIMIT = 500


def _names(items) -> str:
    return ", ".join(items) or "none yet"


def _one_of(value: Any, allowed: tuple[str, ...]) -> bool:
    return isinstance(value, str) and value in allowed


# --- tables (§4) ---------------------------------------------------------------


def check_table(table: Any) -> list[str]:
    """Every problem with one table's definition."""
    if not isinstance(table, dict):
        return ["a table must be an object"]
    key = table.get("key")
    where = f'table "{key}"' if isinstance(key, str) else "a table"
    errors: list[str] = []
    if not isinstance(key, str) or not KEY.match(key):
        errors.append(f"{where}: key must be lowercase letters, digits and _, starting with a letter: {key!r}")
    if not isinstance(table.get("name"), str) or not table["name"].strip():
        errors.append(f"{where}: needs a name")
    extra = set(table) - {"key", "name", "fields"}
    if extra:
        errors.append(f"{where}: unknown settings {_names(sorted(extra))}. A table has key, name and fields")
    fields = table.get("fields")
    if not isinstance(fields, list) or not fields:
        errors.append(f"{where}: needs a list of fields")
        return errors
    if len(fields) > MAX_FIELDS:
        errors.append(f"{where}: at most {MAX_FIELDS} fields")
    seen: set[str] = set()
    for i, f in enumerate(fields, 1):
        errors.extend(_check_field(f, f"{where}, field {i}", seen))
    return errors


def _check_field(f: Any, where: str, seen: set[str]) -> list[str]:
    if not isinstance(f, dict):
        return [f"{where}: not an object"]
    errors: list[str] = []
    key, kind = f.get("key"), f.get("kind")
    if isinstance(key, str):
        where = f"{where} ({key})"
    if not isinstance(key, str) or not KEY.match(key):
        errors.append(f"{where}: key must be lowercase letters, digits and _, starting with a letter: {key!r}")
    elif key in seen:
        errors.append(f'{where}: "{key}" is used twice')
    else:
        seen.add(key)
    if not isinstance(f.get("name"), str) or not f["name"].strip():
        errors.append(f"{where}: needs a name")
    if not _one_of(kind, KINDS):
        errors.append(f"{where}: kind must be one of {', '.join(KINDS)}")
    allowed = {"key", "name", "kind"}
    if kind == "choice":
        allowed.add("options")
        options = f.get("options")
        if (
            not isinstance(options, list)
            or len(options) < 2
            or not all(isinstance(o, str) and o.strip() for o in options)
            or len(set(options)) != len(options)
        ):
            errors.append(f"{where}: a choice needs options, a list of at least 2 different names")
    if kind == "number":
        allowed.add("unit")
        if "unit" in f and not isinstance(f["unit"], str):
            errors.append(f"{where}: unit must be text, such as lb")
    extra = set(f) - allowed
    if extra:
        errors.append(f"{where}: unknown settings {_names(sorted(extra))}")
    return errors


def _by_key(tables: list[Any]) -> dict[str, dict]:
    return {t["key"]: t for t in tables if isinstance(t, dict) and isinstance(t.get("key"), str)}


def _fields(table: dict) -> dict[str, dict]:
    fields = table.get("fields") if isinstance(table.get("fields"), list) else []
    return {f["key"]: f for f in fields if isinstance(f, dict) and isinstance(f.get("key"), str)}


# --- pages (§2, §3, §7, §8) ----------------------------------------------------


def check_page(page: Any, tables: list[Any] | None = None) -> list[str]:
    """Every problem with a page, given the tables it may use."""
    tables = tables or []
    if not isinstance(tables, list):
        return ["tables must be a list"]
    errors: list[str] = []
    seen_tables: set[str] = set()
    for t in tables:
        errors.extend(check_table(t))
        key = t.get("key") if isinstance(t, dict) else None
        if isinstance(key, str):
            if key in seen_tables:
                errors.append(f'table "{key}": used twice')
            seen_tables.add(key)
    known = _by_key(tables)

    if not isinstance(page, dict):
        return errors + ["a page must be an object"]
    if page.get("version") != VERSION:
        errors.append(f"version must be {VERSION}")
    title = page.get("title")
    if not isinstance(title, str) or not title.strip():
        errors.append("the page needs a title")
    elif len(title) > MAX_TITLE:
        errors.append(f"the title can be at most {MAX_TITLE} characters")
    extra = set(page) - {"version", "title", "style", "blocks"}
    if extra:
        errors.append(f"unknown page settings {_names(sorted(extra))}. A page has version, title, style and blocks")
    if "style" in page:
        errors.extend(_check_style(page["style"]))

    blocks = page.get("blocks")
    if not isinstance(blocks, list):
        return errors + ["blocks must be a list"]
    if len(blocks) > MAX_BLOCKS:
        errors.append(f"at most {MAX_BLOCKS} blocks on a page")

    keys: set[str] = set()
    groups = {
        b["key"] for b in blocks
        if isinstance(b, dict) and b.get("type") == "group" and isinstance(b.get("key"), str)
    }
    for i, b in enumerate(blocks, 1):
        errors.extend(_check_block(b, i, keys, groups, known))
    return errors


def require_page(page: Any, tables: list[Any] | None = None) -> None:
    """Raise PageError listing every problem, if there are any."""
    errors = check_page(page, tables)
    if errors:
        raise PageError("; ".join(errors))


def _check_style(style: Any) -> list[str]:
    if not isinstance(style, dict):
        return ["style must be an object"]
    errors: list[str] = []
    extra = set(style) - set(STYLE_KEYS)
    if extra:
        errors.append(f"unknown style settings {_names(sorted(extra))}. Style has {', '.join(STYLE_KEYS)}")
    if "background" in style and not isinstance(style["background"], str):
        errors.append("style background must be a background's id, or none")
    if "card_fill" in style and not isinstance(style["card_fill"], str):
        errors.append("style card_fill must be text")
    if "accent" in style and not (isinstance(style["accent"], str) and HEX.match(style["accent"])):
        errors.append(f"style accent must be a color like #E8863A: {style['accent']!r}")
    if "art_opacity" in style:
        v = style["art_opacity"]
        if isinstance(v, bool) or not isinstance(v, int | float) or not 0 <= v <= 1:
            errors.append("style art_opacity must be a number from 0 to 1")
    return errors


def _check_block(b: Any, i: int, keys: set[str], groups: set[str], tables: dict[str, dict]) -> list[str]:
    if not isinstance(b, dict):
        return [f"block {i}: not an object"]
    key, kind = b.get("key"), b.get("type")
    at = f"{key}" if isinstance(key, str) and key else f"block {i}"
    errors: list[str] = []

    if not isinstance(key, str) or not KEY.match(key):
        errors.append(f"{at}: key must be lowercase letters, digits and _, starting with a letter: {key!r}")
    elif key in keys:
        errors.append(f'{at}: "{key}" is used by another block')
    else:
        keys.add(key)

    if kind not in TYPES:
        return errors + [f"{at}: type must be one of {', '.join(TYPES)}: {kind!r}"]
    needs, may = TYPES[kind]
    missing = sorted(needs - set(b))
    if missing:
        errors.append(f"{at}: a {kind} block needs {_names(missing)}")
    extra = sorted(set(b) - COMMON - needs - may)
    if extra:
        allowed = sorted(needs | may)
        errors.append(f"{at}: a {kind} block has no {_names(extra)}. It can have {_names(allowed)}, plus {', '.join(sorted(COMMON - {'key', 'type'}))}")

    errors.extend(_check_common(b, at, kind, groups))

    table = None
    if "table" in b:
        name = b["table"]
        table = tables.get(name) if isinstance(name, str) else None
        if table is None:
            errors.append(f'{at}: no table "{name}". Tables: {_names(sorted(tables))}')

    if kind == "text" and "text" in b and not isinstance(b["text"], str):
        errors.append(f"{at}: text must be Markdown text")
    if table is not None:
        errors.extend(_check_table_use(b, at, kind, table, tables))
    if kind in ("diagram", "code", "page") and "ref" in b:
        pattern, example = {"diagram": (DIAGRAM_REF, "D-7"), "code": (CODE_REF, "W-12"), "page": (PAGE_REF, "P-12")}[kind]
        ref = b["ref"]
        if not (isinstance(ref, str) and (pattern.match(ref) or (kind == "page" and KEY.match(ref)))):
            errors.append(f"{at}: ref must look like {example}: {ref!r}")
    if kind == "component":
        errors.extend(_check_component_use(b, at, tables))
    if kind == "group":
        if "direction" in b and not _one_of(b["direction"], DIRECTIONS):
            errors.append(f"{at}: direction must be one of {', '.join(DIRECTIONS)}")
        if "gap" in b and not _one_of(b["gap"], GAPS):
            errors.append(f"{at}: gap must be one of {', '.join(GAPS)}")
    return errors


def _is_width(w: Any) -> bool:
    if isinstance(w, bool):
        return False
    if isinstance(w, int):
        return 1 <= w <= COLUMNS
    return _one_of(w, WIDTHS)


def _check_common(b: dict, at: str, kind: str, groups: set[str]) -> list[str]:
    errors: list[str] = []
    if "title" in b and not isinstance(b["title"], str):
        errors.append(f"{at}: title must be text")
    if "density" in b and not _one_of(b["density"], DENSITIES):
        errors.append(f"{at}: density must be one of {', '.join(DENSITIES)}")
    if "accent" in b and not (isinstance(b["accent"], str) and HEX.match(b["accent"])):
        errors.append(f"{at}: accent must be a color like #E8863A: {b['accent']!r}")
    if "width" in b and not _is_width(b["width"]):
        errors.append(f"{at}: width must be 1 to {COLUMNS} columns or one of {', '.join(WIDTHS)}: {b['width']!r}")
    if "show_on" in b and not _one_of(b["show_on"], SHOW_ON):
        errors.append(f"{at}: show_on must be one of {', '.join(SHOW_ON)}")
    if "in" in b:
        if kind == "group":
            errors.append(f"{at}: groups don't go inside groups")
        elif b["in"] not in groups:
            errors.append(f'{at}: no group "{b["in"]}". Groups: {_names(sorted(groups))}')
    return errors


def _check_table_use(b: dict, at: str, kind: str, table: dict, tables: dict[str, dict]) -> list[str]:
    errors: list[str] = []
    fields = _fields(table)
    tname = table["key"]

    def need_field(name: Any, setting: str) -> dict | None:
        if isinstance(name, str) and name in fields:
            return fields[name]
        errors.append(f'{at}: {setting} "{name}" isn\'t a field of {tname}. Fields: {_names(fields)}')
        return None

    if "where" in b:
        errors.extend(_check_where(b["where"], at, table))
    if kind == "table":
        if "columns" in b:
            cols = b["columns"]
            if not isinstance(cols, list) or not cols:
                errors.append(f"{at}: columns must be a list of field keys")
            else:
                for c in cols:
                    need_field(c, "column")
        if "limit" in b:
            n = b["limit"]
            if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_LIMIT:
                errors.append(f"{at}: limit must be a whole number from 1 to {MAX_LIMIT}")
        if "sort" in b:
            s = b["sort"]
            if not isinstance(s, dict) or set(s) - {"field", "dir"} or "field" not in s:
                errors.append(f'{at}: sort must be like {{"field": "date", "dir": "desc"}}')
            else:
                need_field(s["field"], "sort")
                if "dir" in s and not _one_of(s["dir"], SORT_DIRS):
                    errors.append(f"{at}: sort dir must be asc or desc")
    if kind == "form" and "prefill" in b:
        p = b["prefill"]
        if not isinstance(p, dict) or set(p) != {"table"}:
            errors.append(f'{at}: prefill must be like {{"table": "plan"}}')
        elif p["table"] not in tables:
            errors.append(f'{at}: prefill: no table "{p["table"]}". Tables: {_names(sorted(tables))}')
    if kind == "checklist" and "done" in b:
        f = need_field(b["done"], "done")
        if f is not None and f.get("kind") != "yes_no":
            errors.append(f'{at}: done must be a yes_no field, and "{b["done"]}" is {f.get("kind")}')
    if kind == "chart":
        if "x" in b:
            need_field(b["x"], "x")
        if "y" in b:
            f = need_field(b["y"], "y")
            if f is not None and f.get("kind") != "number":
                errors.append(f'{at}: y must be a number field, and "{b["y"]}" is {f.get("kind")}')
    return errors


def _check_where(where: Any, at: str, table: dict) -> list[str]:
    """`where` (§5): fields that must equal a value, plus last_days."""
    if not isinstance(where, dict) or not where:
        return [f'{at}: where must be like {{"exercise": "Bench press"}}']
    errors: list[str] = []
    fields = _fields(table)
    for name, value in where.items():
        if name == "last_days":
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                errors.append(f"{at}: where last_days must be a whole number of days, 1 or more")
            continue
        f = fields.get(name)
        if f is None:
            errors.append(f'{at}: where "{name}" isn\'t a field of {table["key"]}. Fields: {_names(fields)}')
            continue
        problem = _value_problem(f, value)
        if problem:
            errors.append(f'{at}: where "{name}": {problem}')
    return errors


def _value_problem(f: dict, value: Any) -> str | None:
    """Why `value` can't go in field `f`, or None."""
    kind = f.get("kind")
    if kind == "number":
        return None if isinstance(value, int | float) and not isinstance(value, bool) else f"{value!r} isn't a number"
    if kind == "yes_no":
        return None if isinstance(value, bool) else f"{value!r} isn't true or false"
    if kind == "choice":
        options = f.get("options") or []
        return None if value in options else f"{value!r} isn't one of {', '.join(map(str, options))}"
    if kind == "date":
        ok = isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", value)
        return None if ok else f"{value!r} isn't a date like 2026-12-30"
    return None if isinstance(value, str) else f"{value!r} isn't text"


def _check_component_use(b: dict, at: str, tables: dict[str, dict]) -> list[str]:
    errors: list[str] = []
    use = b.get("use")
    if "use" in b and not (isinstance(use, str) and KEY.match(use)):
        errors.append(f"{at}: use must be a component's key: {use!r}")
    props = b.get("props", {})
    if not isinstance(props, dict):
        return errors + [f"{at}: props must be an object"]
    for name, value in props.items():
        if isinstance(value, dict) and "bind" in value:
            errors.extend(_check_binding(value, f"{at}: prop {name}", tables))
    return errors


def _check_binding(value: dict, at: str, tables: dict[str, dict]) -> list[str]:
    """A binding (§5): reads one value out of a table."""
    bind = value.get("bind")
    if set(value) != {"bind"} or not isinstance(bind, dict):
        return [f'{at}: a binding is {{"bind": {{"table", "field", "where", "pick"}}}}']
    errors: list[str] = []
    extra = set(bind) - {"table", "field", "where", "pick"}
    if extra:
        errors.append(f"{at}: a binding has no {_names(sorted(extra))}")
    table = tables.get(bind.get("table")) if isinstance(bind.get("table"), str) else None
    if table is None:
        return errors + [f'{at}: no table "{bind.get("table")}". Tables: {_names(sorted(tables))}']
    pick = bind.get("pick")
    if not _one_of(pick, PICKS):
        errors.append(f"{at}: pick must be one of {', '.join(PICKS)}")
    fields = _fields(table)
    if pick != "count":
        name = bind.get("field")
        f = fields.get(name) if isinstance(name, str) else None
        if f is None:
            errors.append(f'{at}: field "{name}" isn\'t a field of {table["key"]}. Fields: {_names(fields)}')
        elif pick in ("sum", "average") and f.get("kind") != "number":
            errors.append(f'{at}: {pick} needs a number field, and "{name}" is {f.get("kind")}')
        elif pick in ("max", "min") and f.get("kind") not in ("number", "date"):
            errors.append(f'{at}: {pick} needs a number or date field, and "{name}" is {f.get("kind")}')
    if "where" in bind:
        errors.extend(_check_where(bind["where"], at, table))
    return errors
