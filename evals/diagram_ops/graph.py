"""Diagrams as plain dicts, for the eval: edit_diagram's operations, the
Mermaid text the model reads, and a parser for the Mermaid it writes back.

A first draft of the rules app/diagrams.py will hold (docs/specs/Diagrams.md
§3, §5). Mirrors frontend/components/graph/ops.ts and mermaid.ts.

A diagram: {"direction": "right"|"down", "nodes": [...], "edges": [...]}.
A node: {"key", "label", "kind", "group"?, "notes"?}. An edge: {"from", "to",
"label"?, "style"?}.
"""

import copy
import re

KINDS = ["service", "database", "queue", "cache", "client", "external", "storage", "note", "group"]
STYLES = ["sync", "async", "data"]
KEY = re.compile(r"^[a-z][a-z0-9_]*$")


class OpError(ValueError):
    pass


def edge_id(e: dict) -> tuple:
    return (e["from"], e["to"], e.get("label") or "")


def apply_ops(start: dict, ops: list[dict]) -> dict:
    """All or nothing: the first bad op raises OpError naming it."""
    d = copy.deepcopy(start)
    nodes, edges = d["nodes"], d["edges"]

    def find(key):
        return next((n for n in nodes if n["key"] == key), None)

    def need(key, i):
        if not find(key):
            raise OpError(f'op {i}: no node "{key}". Keys: {", ".join(n["key"] for n in nodes)}')

    def need_group(key, i):
        need(key, i)
        if find(key)["kind"] != "group":
            raise OpError(f'op {i}: "{key}" is not a group')

    for i, o in enumerate(ops, 1):
        if not isinstance(o, dict):
            raise OpError(f"op {i}: not an object")
        op = o.get("op")
        if op == "add_node":
            key, label, kind = o.get("key"), o.get("label"), o.get("kind")
            if not isinstance(key, str) or not KEY.match(key):
                raise OpError(f"op {i}: key must be lowercase letters, digits and _: {key!r}")
            if find(key):
                raise OpError(f'op {i}: "{key}" already exists')
            if not label:
                raise OpError(f"op {i}: add_node needs a label")
            if kind not in KINDS:
                raise OpError(f"op {i}: kind must be one of {', '.join(KINDS)}")
            if o.get("group"):
                need_group(o["group"], i)
            nodes.append({k: v for k, v in {"key": key, "label": label, "kind": kind, "group": o.get("group"), "notes": o.get("notes")}.items() if v})
        elif op == "update_node":
            need(o.get("key"), i)
            n = find(o["key"])
            if "kind" in o and o["kind"] not in KINDS:
                raise OpError(f"op {i}: kind must be one of {', '.join(KINDS)}")
            if o.get("group"):
                need_group(o["group"], i)
            for field in ("label", "kind", "notes"):
                if o.get(field):
                    n[field] = o[field]
            if "group" in o:
                if o["group"]:
                    n["group"] = o["group"]
                else:
                    n.pop("group", None)
        elif op == "remove_node":
            need(o.get("key"), i)
            key = o["key"]
            nodes[:] = [n for n in nodes if n["key"] != key]
            for n in nodes:
                if n.get("group") == key:
                    n.pop("group")
            edges[:] = [e for e in edges if key not in (e["from"], e["to"])]
        elif op == "connect":
            need(o.get("from"), i)
            need(o.get("to"), i)
            style = o.get("style") or "sync"
            if style not in STYLES:
                raise OpError(f"op {i}: style must be one of {', '.join(STYLES)}")
            e = {"from": o["from"], "to": o["to"], "style": style}
            if o.get("label"):
                e["label"] = o["label"]
            if any(edge_id(x) == edge_id(e) for x in edges):
                raise OpError(f"op {i}: edge {o['from']} -> {o['to']} already exists")
            edges.append(e)
        elif op == "update_edge":
            match = [e for e in edges if e["from"] == o.get("from") and e["to"] == o.get("to")]
            if not match:
                raise OpError(f"op {i}: no edge {o.get('from')} -> {o.get('to')}")
            for e in match[:1]:
                if o.get("style"):
                    if o["style"] not in STYLES:
                        raise OpError(f"op {i}: style must be one of {', '.join(STYLES)}")
                    e["style"] = o["style"]
                if "label" in o:
                    if o["label"]:
                        e["label"] = o["label"]
                    else:
                        e.pop("label", None)
        elif op == "disconnect":
            before = len(edges)
            edges[:] = [e for e in edges if not (e["from"] == o.get("from") and e["to"] == o.get("to"))]
            if len(edges) == before:
                raise OpError(f"op {i}: no edge {o.get('from')} -> {o.get('to')}")
        else:
            raise OpError(f"op {i}: unknown op {op!r}")
    return d


# Mermaid out

SHAPES = {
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
    o, c = SHAPES.get(n["kind"], ("[", "]"))
    return f"{n['key']}{o}{_quote(n['label'])}{c}:::{n['kind']}"


def to_mermaid(d: dict) -> str:
    lines = [f"flowchart {'TD' if d['direction'] == 'down' else 'LR'}"]
    groups = [n for n in d["nodes"] if n["kind"] == "group"]
    for g in groups:
        lines.append(f"  subgraph {g['key']} [{_quote(g['label'])}]")
        lines += [f"    {_node_line(n)}" for n in d["nodes"] if n.get("group") == g["key"]]
        lines.append("  end")
    lines += [f"  {_node_line(n)}" for n in d["nodes"] if n["kind"] != "group" and not n.get("group")]
    for e in d["edges"]:
        arrow = {"async": "-.->", "data": "==>"}.get(e.get("style") or "sync", "-->")
        label = f"|{_quote(e['label'])}|" if e.get("label") else ""
        lines.append(f"  {e['from']} {arrow}{label} {e['to']}")
    # Notes go after, as comments: read_diagram returns them beside the text.
    for n in d["nodes"]:
        if n.get("notes"):
            lines.append(f"  %% {n['key']} notes: {n['notes']}")
    return "\n".join(lines)


# Mermaid in: the subset of §5.2

class ParseError(ValueError):
    pass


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


def _node_token(text: str, pos: int):
    """A node reference at pos: (key, label|None, shape_kind|None, class|None, end)."""
    m = re.compile(_ID).match(text, pos)
    if not m:
        raise ParseError(f"expected a node at: {text[pos:pos + 30]!r}")
    key, i = m.group(0), m.end()
    label = shape_kind = None
    for o, c, kind in _OPENERS:
        if text.startswith(o, i):
            j = text.find(c, i + len(o))
            if j < 0:
                raise ParseError(f"unclosed {o} after {key}")
            label, shape_kind, i = _strip_label(text[i + len(o):j]), kind, j + len(c)
            break
    cls = None
    m = re.compile(r":::(\w+)").match(text, i)
    if m:
        cls, i = m.group(1), m.end()
    return key, label, shape_kind, cls, i


def parse_mermaid(text: str) -> dict:
    lines = [ln.strip() for ln in text.strip().splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("%%") and not ln.startswith("```")]
    if not lines or not re.match(r"^(flowchart|graph)\s+(LR|RL|TD|TB|BT)\b", lines[0]):
        raise ParseError("the first line must be 'flowchart LR' or 'flowchart TD'")
    direction = "down" if re.match(r"^\S+\s+(TD|TB|BT)", lines[0]) else "right"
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

    for ln in lines[1:]:
        if ln.startswith("classDef") or ln.startswith("class ") or ln.startswith("style ") or ln.startswith("linkStyle"):
            continue
        m = re.match(rf"^subgraph\s+({_ID})\s*(?:\[\s*(.*?)\s*\])?\s*$", ln)
        if m:
            if group:
                raise ParseError("subgraphs may be one level deep")
            group = m.group(1)
            nodes[group] = {"key": group, "label": _strip_label(m.group(2)) if m.group(2) else group, "kind": "group"}
            continue
        if ln == "end":
            if not group:
                raise ParseError("'end' without a subgraph")
            group = None
            continue
        key, label, shape, cls, i = _node_token(ln, 0)
        touch(key, label, shape, cls)
        prev = key
        while i < len(ln):
            rest = ln[i:]
            m = _ARROW.match(rest) or _EDGE_TEXT.match(rest)
            if not m:
                raise ParseError(f"can't read: {ln!r}")
            if m.re is _EDGE_TEXT:
                style, elabel = "sync", m.group(1)
            else:
                style = {"-.->": "async", "-.-": "async", "==>": "data", "===": "data"}.get(m.group(1), "sync")
                elabel = m.group(2)
            key, label, shape, cls, j = _node_token(ln, i + m.end())
            touch(key, label, shape, cls)
            e = {"from": prev, "to": key, "style": style}
            if elabel and elabel.strip():
                e["label"] = _strip_label(elabel)
            edges.append(e)
            prev, i = key, j
            i += len(ln[i:]) - len(ln[i:].lstrip())
    if group:
        raise ParseError("a subgraph is missing its 'end'")
    return {"direction": direction, "nodes": list(nodes.values()), "edges": edges}


def keep_notes(old: dict, new: dict) -> dict:
    """Notes aren't in the Mermaid the model writes back; keep them by key."""
    notes = {n["key"]: n["notes"] for n in old["nodes"] if n.get("notes")}
    for n in new["nodes"]:
        if n["key"] in notes:
            n.setdefault("notes", notes[n["key"]])
    return new
