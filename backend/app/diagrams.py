"""Diagrams: the shared logic behind the diagram tools and /api/diagrams.

See docs/specs/Diagrams.md. A diagram is a `diagrams` row (who owns it, its
number) and its versions: every create and edit inserts a `diagram_versions`
row holding the whole graph, and the latest one is the diagram (§3). Nothing
updates or deletes a version, so any earlier state can be put back.

A diagram's graph is plain dicts, the same shapes the frontend uses
(frontend/components/graph/types.ts):
  {"title", "notes", "direction": "right"|"down", "nodes": [...], "edges": [...]}
  node: {"key", "label", "kind", "group"?, "notes"?}
  edge: {"from", "to", "style", "label"?}

Everything is per user: another user's diagram is "not found". Problems raise
DiagramError with a message meant for a person or a model.
"""

import copy
import re
import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import NotFound
from app.errors import RequestError as DiagramError
from app.models import Diagram, DiagramVersion

Sessions = async_sessionmaker[AsyncSession]

KINDS = ("service", "database", "queue", "cache", "client", "external", "storage", "note", "group")
STYLES = ("sync", "async", "data")
DIRECTIONS = ("right", "down")
SOURCES = ("mcp", "web", "agent", "script")
OPS = ("add_node", "update_node", "remove_node", "connect", "update_edge", "disconnect", "set_title")
MAX_OPS = 50
DEFAULT_LIMIT = 50
MAX_LIMIT = 200

KEY = re.compile(r"^[a-z][a-z0-9_]*$")
_REF = re.compile(r"^\s*(?:d-)?(\d+)\s*$", re.IGNORECASE)


# --- refs ----------------------------------------------------------------------


def parse_ref(ref: Any) -> int:
    """'D-7', 'd-7', '7' or 7 -> 7."""
    if isinstance(ref, int) and not isinstance(ref, bool) and ref > 0:
        return ref
    match = _REF.match(ref) if isinstance(ref, str) else None
    if not match or int(match[1]) == 0:
        raise DiagramError(f"{ref!r} isn't a diagram ref. Use one like D-7.")
    return int(match[1])


def format_ref(number: int) -> str:
    return f"D-{number}"


def edge_id(e: dict) -> str:
    """The same id the frontend uses (edgeId in types.ts), so `touched` matches."""
    return f"{e['from']}->{e['to']}:{e.get('label') or ''}"


# --- operations ----------------------------------------------------------------


def apply_ops(start: dict, ops: list[dict]) -> tuple[dict, set[str], dict]:
    """Apply ops in order, all or nothing: the first bad one raises DiagramError
    naming it. Returns the new graph, the node keys and edge ids that were added
    or changed, and any set_title fields ({"title"?, "notes"?})."""
    if not isinstance(ops, list) or not ops:
        raise DiagramError("ops must be a non-empty list")
    if len(ops) > MAX_OPS:
        raise DiagramError(f"at most {MAX_OPS} ops in one call")
    d = copy.deepcopy(start)
    nodes, edges = d["nodes"], d["edges"]
    touched: set[str] = set()
    meta: dict[str, str] = {}

    def find(key):
        return next((n for n in nodes if n["key"] == key), None)

    def need(key, i):
        if not isinstance(key, str) or not find(key):
            keys = ", ".join(n["key"] for n in nodes) or "none yet"
            raise DiagramError(f'op {i}: no node "{key}". Keys: {keys}')

    def need_group(key, i):
        need(key, i)
        if find(key)["kind"] != "group":
            raise DiagramError(f'op {i}: "{key}" is not a group')

    def need_kind(kind, i):
        if kind not in KINDS:
            raise DiagramError(f"op {i}: kind must be one of {', '.join(KINDS)}")

    def need_style(style, i):
        if style not in STYLES:
            raise DiagramError(f"op {i}: style must be one of {', '.join(STYLES)}")

    for i, o in enumerate(ops, 1):
        if not isinstance(o, dict):
            raise DiagramError(f"op {i}: not an object")
        op = o.get("op")
        if op == "add_node":
            key, label, kind = o.get("key"), o.get("label"), o.get("kind")
            if not isinstance(key, str) or not KEY.match(key):
                raise DiagramError(f"op {i}: key must be lowercase letters, digits and _, starting with a letter: {key!r}")
            if find(key):
                raise DiagramError(f'op {i}: "{key}" already exists')
            if not label:
                raise DiagramError(f"op {i}: add_node needs a label")
            need_kind(kind, i)
            if o.get("group"):
                if kind == "group":
                    raise DiagramError(f"op {i}: groups are one level deep, so a group can't be in a group")
                need_group(o["group"], i)
            n = {"key": key, "label": label, "kind": kind}
            if o.get("group"):
                n["group"] = o["group"]
            if o.get("notes"):
                n["notes"] = o["notes"]
            nodes.append(n)
            touched.add(key)
        elif op == "update_node":
            need(o.get("key"), i)
            n = find(o["key"])
            if "kind" in o:
                need_kind(o["kind"], i)
                if n["kind"] == "group" and o["kind"] != "group" and any(m.get("group") == n["key"] for m in nodes):
                    raise DiagramError(f'op {i}: "{n["key"]}" still has nodes in it')
            if o.get("group"):
                need_group(o["group"], i)
                if (o.get("kind") or n["kind"]) == "group":
                    raise DiagramError(f"op {i}: groups are one level deep, so a group can't be in a group")
            for f in ("label", "kind"):
                if o.get(f):
                    n[f] = o[f]
            if "notes" in o:
                if o["notes"]:
                    n["notes"] = o["notes"]
                else:
                    n.pop("notes", None)
            if "group" in o:
                if o["group"]:
                    n["group"] = o["group"]
                else:
                    n.pop("group", None)
            touched.add(n["key"])
        elif op == "remove_node":
            need(o.get("key"), i)
            key = o["key"]
            nodes[:] = [n for n in nodes if n["key"] != key]
            for n in nodes:
                if n.get("group") == key:
                    n.pop("group")
                    touched.add(n["key"])
            edges[:] = [e for e in edges if key not in (e["from"], e["to"])]
        elif op == "connect":
            need(o.get("from"), i)
            need(o.get("to"), i)
            style = o.get("style") or "sync"
            need_style(style, i)
            e = {"from": o["from"], "to": o["to"], "style": style}
            if o.get("label"):
                e["label"] = o["label"]
            if any(edge_id(x) == edge_id(e) for x in edges):
                raise DiagramError(f"op {i}: edge {o['from']} -> {o['to']} already exists")
            edges.append(e)
            touched.add(edge_id(e))
        elif op == "update_edge":
            match = [e for e in edges if e["from"] == o.get("from") and e["to"] == o.get("to")]
            if not match:
                raise DiagramError(f"op {i}: no edge {o.get('from')} -> {o.get('to')}")
            e = match[0]
            if o.get("style"):
                need_style(o["style"], i)
                e["style"] = o["style"]
            if "label" in o:
                if o["label"]:
                    e["label"] = o["label"]
                else:
                    e.pop("label", None)
            touched.add(edge_id(e))
        elif op == "disconnect":
            before = len(edges)
            label = o.get("label")
            edges[:] = [
                e for e in edges
                if not (e["from"] == o.get("from") and e["to"] == o.get("to") and (not label or e.get("label") == label))
            ]
            if len(edges) == before:
                raise DiagramError(f"op {i}: no edge {o.get('from')} -> {o.get('to')}")
        elif op == "set_title":
            if not o.get("title") and "notes" not in o:
                raise DiagramError(f"op {i}: set_title needs a title or notes")
            if o.get("title"):
                meta["title"] = o["title"]
            if "notes" in o:
                meta["notes"] = o["notes"] or ""
        else:
            raise DiagramError(f"op {i}: unknown op {op!r}. Ops: {', '.join(OPS)}")
    return d, touched, meta


# --- Mermaid out ---------------------------------------------------------------

_SHAPES = {
    "database": ("[(", ")]"),
    "storage": ("[(", ")]"),
    "queue": ("[/", "/]"),
    "client": ("([", "])"),
    "external": ("{{", "}}"),
    "note": (">", "]"),
}


def _quote(label: str) -> str:
    return label if re.fullmatch(r"[\w .-]+", label) else '"' + label.replace('"', "#quot;") + '"'


def _node_line(n: dict) -> str:
    o, c = _SHAPES.get(n["kind"], ("[", "]"))
    return f"{n['key']}{o}{_quote(n['label'])}{c}:::{n['kind']}"


def to_mermaid(d: dict) -> str:
    """The text form models read (Diagrams.md §5.2). Notes follow as %% lines."""
    lines = [f"flowchart {'TD' if d['direction'] == 'down' else 'LR'}"]
    for g in (n for n in d["nodes"] if n["kind"] == "group"):
        lines.append(f"  subgraph {g['key']} [{_quote(g['label'])}]")
        lines += [f"    {_node_line(n)}" for n in d["nodes"] if n.get("group") == g["key"]]
        lines.append("  end")
    lines += [f"  {_node_line(n)}" for n in d["nodes"] if n["kind"] != "group" and not n.get("group")]
    for e in d["edges"]:
        arrow = {"async": "-.->", "data": "==>"}.get(e.get("style") or "sync", "-->")
        label = f"|{_quote(e['label'])}|" if e.get("label") else ""
        lines.append(f"  {e['from']} {arrow}{label} {e['to']}")
    for n in d["nodes"]:
        if n.get("notes"):
            lines.append(f"  %% {n['key']} notes: {n['notes']}")
    return "\n".join(lines)


# --- Mermaid in: the subset of §5.2 ---------------------------------------------

_OPENERS = [("[(", ")]", "database"), ("([", "])", "client"), ("[[", "]]", "service"), ("[/", "/]", "queue"),
            ("{{", "}}", "external"), ("((", "))", "service"), ("[", "]", "service"), ("(", ")", "service"),
            (">", "]", "note"), ("{", "}", "service")]
_ID = r"[A-Za-z_][\w-]*"
_ARROW = re.compile(r"\s*(-\.->|==>|-->|---|-\.-|===)\s*(?:\|([^|]*)\|)?\s*")
_EDGE_TEXT = re.compile(r"\s*--\s+([^->]+?)\s+-->\s*")


def _strip_label(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] == '"':
        s = s[1:-1]
    return s.replace("#quot;", '"')


def _node_token(text: str, pos: int, line_no: int):
    """A node reference at pos: (key, label|None, shape_kind|None, class|None, end)."""
    m = re.compile(_ID).match(text, pos)
    if not m:
        raise DiagramError(f"mermaid line {line_no}: expected a node at {text[pos:pos + 30]!r}")
    key, i = m.group(0), m.end()
    label = shape_kind = None
    for o, c, kind in _OPENERS:
        if text.startswith(o, i):
            j = text.find(c, i + len(o))
            if j < 0:
                raise DiagramError(f"mermaid line {line_no}: unclosed {o} after {key}")
            label, shape_kind, i = _strip_label(text[i + len(o):j]), kind, j + len(c)
            break
    cls = None
    m = re.compile(r":::(\w+)").match(text, i)
    if m:
        cls, i = m.group(1), m.end()
    return key, label, shape_kind, cls, i


def parse_mermaid(text: str) -> dict:
    """A flowchart in the §5.2 subset -> a graph. Errors name the line."""
    if not isinstance(text, str):
        raise DiagramError("mermaid must be text")
    numbered = [(n, ln.strip()) for n, ln in enumerate(text.strip().splitlines(), 1)]
    numbered = [(n, ln) for n, ln in numbered if ln and not ln.startswith("%%") and not ln.startswith("```")]
    if not numbered or not re.match(r"^(flowchart|graph)\s+(LR|RL|TD|TB|BT)\b", numbered[0][1]):
        raise DiagramError("mermaid: the first line must be 'flowchart LR' or 'flowchart TD'")
    direction = "down" if re.match(r"^\S+\s+(TD|TB|BT)", numbered[0][1]) else "right"
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    group = None

    def touch(key, label, shape_kind, cls):
        n = nodes.setdefault(key, {"key": key, "label": key, "kind": "service"})
        if label:
            n["label"] = label
        if cls in KINDS:
            n["kind"] = cls
        elif shape_kind and label:
            n["kind"] = shape_kind
        if group and key != group and "group" not in n:
            n["group"] = group

    for line_no, ln in numbered[1:]:
        if ln.startswith(("classDef", "class ", "style ", "linkStyle")):
            continue
        m = re.match(rf"^subgraph\s+({_ID})\s*(?:\[\s*(.*?)\s*\])?\s*$", ln)
        if m:
            if group:
                raise DiagramError(f"mermaid line {line_no}: subgraphs may be one level deep")
            group = m.group(1)
            nodes[group] = {"key": group, "label": _strip_label(m.group(2)) if m.group(2) else group, "kind": "group"}
            continue
        if ln == "end":
            if not group:
                raise DiagramError(f"mermaid line {line_no}: 'end' without a subgraph")
            group = None
            continue
        key, label, shape, cls, i = _node_token(ln, 0, line_no)
        touch(key, label, shape, cls)
        prev = key
        while i < len(ln):
            rest = ln[i:]
            m = _ARROW.match(rest) or _EDGE_TEXT.match(rest)
            if not m:
                raise DiagramError(f"mermaid line {line_no}: can't read {ln!r}")
            if m.re is _EDGE_TEXT:
                style, elabel = "sync", m.group(1)
            else:
                style = {"-.->": "async", "-.-": "async", "==>": "data", "===": "data"}.get(m.group(1), "sync")
                elabel = m.group(2)
            key, label, shape, cls, j = _node_token(ln, i + m.end(), line_no)
            touch(key, label, shape, cls)
            e = {"from": prev, "to": key, "style": style}
            if elabel and elabel.strip():
                e["label"] = _strip_label(elabel)
            edges.append(e)
            prev, i = key, j
            i += len(ln[i:]) - len(ln[i:].lstrip())
    if group:
        raise DiagramError("mermaid: a subgraph is missing its 'end'")
    return {"direction": direction, "nodes": list(nodes.values()), "edges": edges}


def _ops_from_graph(g: dict) -> list[dict]:
    """A parsed graph as ops on an empty diagram, so it passes the same checks
    (keys, kinds, duplicate edges) an edit would. Groups go first."""
    ops = [{"op": "add_node", **n} for n in g["nodes"] if n["kind"] == "group"]
    ops += [{"op": "add_node", **n} for n in g["nodes"] if n["kind"] != "group"]
    ops += [{"op": "connect", **e} for e in g["edges"]]
    return ops


# --- the store -------------------------------------------------------------------


def _check_source(source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}")


def changed(before: dict | None, after: dict) -> list[str]:
    """Node keys and edge ids added or changed from one graph to the next:
    what the page makes glow. Removals aren't in it; there's nothing to light."""
    before = before or {"nodes": [], "edges": []}
    old_nodes = {n["key"]: n for n in before["nodes"]}
    old_edges = {edge_id(e): e for e in before["edges"]}
    keys = [n["key"] for n in after["nodes"] if old_nodes.get(n["key"]) != n]
    keys += [edge_id(e) for e in after["edges"] if old_edges.get(edge_id(e)) != e]
    return sorted(keys)


async def _diagram(s: AsyncSession, user_id: uuid.UUID, ref: Any, *, lock: bool = False) -> Diagram:
    number = parse_ref(ref)
    query = select(Diagram).where(Diagram.user_id == user_id, Diagram.number == number)
    if lock:
        # Two edits at once: the second waits here, then builds on the first's version.
        query = query.with_for_update()
    d = await s.scalar(query)
    if d is None:
        raise NotFound(f"No diagram {format_ref(number)}.")
    return d


async def _latest(s: AsyncSession, diagram_id: uuid.UUID) -> tuple[DiagramVersion, dict | None]:
    """The diagram's latest version, and the graph before it (None for the first)."""
    rows = (
        await s.scalars(
            select(DiagramVersion).where(DiagramVersion.diagram_id == diagram_id).order_by(DiagramVersion.id.desc()).limit(2)
        )
    ).all()
    return rows[0], (rows[1].graph if len(rows) > 1 else None)


def _view(d: Diagram, v: DiagramVersion, before: dict | None) -> dict:
    """Everything about one diagram: what the page draws and the model reads."""
    g = v.graph
    return {
        "ref": format_ref(d.number),
        "title": g["title"],
        "notes": g["notes"],
        "direction": g["direction"],
        "nodes": g["nodes"],
        "edges": g["edges"],
        "mermaid": to_mermaid(g),
        "version": v.id,
        "last_change": {"version": v.id, "source": v.source, "touched": changed(before, g), "at": v.at.isoformat()},
        "created_at": d.created_at.isoformat(),
        "updated_at": v.at.isoformat(),
    }


# --- the public functions ----------------------------------------------------------


async def list_diagrams(sessions: Sessions, user_id: uuid.UUID, *, text: str | None = None, limit: int | None = None) -> dict:
    """Unarchived diagrams, the most recently changed first."""
    limit = limit or DEFAULT_LIMIT
    if not 1 <= limit <= MAX_LIMIT:
        raise DiagramError(f"limit must be 1 to {MAX_LIMIT}")
    latest = (
        select(func.max(DiagramVersion.id).label("id"))
        .join(Diagram, Diagram.id == DiagramVersion.diagram_id)
        .where(Diagram.user_id == user_id, Diagram.archived_at.is_(None))
        .group_by(DiagramVersion.diagram_id)
        .subquery()
    )
    query = (
        select(Diagram, DiagramVersion)
        .join(DiagramVersion, DiagramVersion.diagram_id == Diagram.id)
        .where(DiagramVersion.id.in_(select(latest.c.id)))
        .order_by(DiagramVersion.id.desc())
        .limit(limit)
    )
    if text and text.strip():
        t = text.strip().lower()
        query = query.where(
            or_(
                func.strpos(func.lower(DiagramVersion.graph["title"].astext), t) > 0,
                func.strpos(func.lower(DiagramVersion.graph["notes"].astext), t) > 0,
            )
        )
    async with sessions() as s:
        rows = (await s.execute(query)).all()
    return {
        "diagrams": [
            {
                "ref": format_ref(d.number),
                "title": v.graph["title"],
                "nodes": sum(1 for n in v.graph["nodes"] if n["kind"] != "group"),
                "version": v.id,
                "updated_at": v.at.isoformat(),
            }
            for d, v in rows
        ]
    }


async def read_diagram(sessions: Sessions, user_id: uuid.UUID, ref: Any) -> dict:
    async with sessions() as s:
        d = await _diagram(s, user_id, ref)
        latest, before = await _latest(s, d.id)
    return _view(d, latest, before)


async def create_diagram(
    sessions: Sessions,
    user_id: uuid.UUID,
    *,
    title: str,
    source: str,
    notes: str | None = None,
    direction: str | None = None,
    mermaid: str | None = None,
) -> dict:
    _check_source(source)
    if not isinstance(title, str) or not title.strip():
        raise DiagramError("A diagram needs a title.")
    if direction is not None and direction not in DIRECTIONS:
        raise DiagramError(f"direction must be one of {', '.join(DIRECTIONS)}")
    graph = {"title": title.strip(), "notes": (notes or "").strip(), "direction": direction or "right", "nodes": [], "edges": []}
    if mermaid and mermaid.strip():
        parsed = parse_mermaid(mermaid)
        ops = _ops_from_graph(parsed)
        if ops:
            try:
                graph, _, _ = apply_ops(graph, ops)
            except DiagramError as exc:
                raise DiagramError(f"mermaid: {exc} (ops are counted groups first, then nodes, then edges)") from None
        # An explicit direction wins over the flowchart's.
        graph["direction"] = direction or parsed["direction"]
    async with sessions() as s, s.begin():
        d = Diagram(user_id=user_id)
        s.add(d)
        await s.flush()
        v = DiagramVersion(diagram_id=d.id, source=source, ops=None, graph=graph)
        s.add(v)
        await s.flush()
    return _view(d, v, None)


async def edit_diagram(sessions: Sessions, user_id: uuid.UUID, ref: Any, ops: list[dict], *, source: str) -> dict:
    _check_source(source)
    async with sessions() as s, s.begin():
        d = await _diagram(s, user_id, ref, lock=True)
        latest, _ = await _latest(s, d.id)
        graph, _, meta = apply_ops(latest.graph, ops)
        if "title" in meta:
            graph["title"] = meta["title"].strip()
        if "notes" in meta:
            graph["notes"] = meta["notes"].strip()
        v = DiagramVersion(diagram_id=d.id, source=source, ops=ops, graph=graph)
        s.add(v)
        await s.flush()
    return _view(d, v, latest.graph)
