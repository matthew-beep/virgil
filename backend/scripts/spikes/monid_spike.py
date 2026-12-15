"""Monid spike: what do the free Reddit, TikTok and YouTube endpoints take and return?

Milestone 1 of docs/specs/research-sources.md. Standalone on purpose: it imports
nothing from app/, so it runs before any app code changes.

    cd backend && .venv/bin/python -m scripts.spikes.monid_spike --plan   # discover + inspect only, no runs
    cd backend && .venv/bin/python -m scripts.spikes.monid_spike          # the full spike
    cd backend && .venv/bin/python -m scripts.spikes.monid_spike --ids ids.json

The key comes from MONID_API_KEY, or else the MONID_API_KEY line in the repo-root
.env.local. It never reaches stdout or a file: every write is scrubbed for it.

Spending rules (spec §Milestone 1): every run has maxCost 0, tag "spike" and an
idempotency key of sha256(provider + endpoint + canonical input), so a second run
replays the first instead of making new calls. An endpoint whose inspect price is
not exactly $0 is never run. Runs go one at a time, 2 s apart, at most 20.

--ids is a JSON file for when the search output has no usable ID or URL:
    {"reddit": {"id": "1abcde", "url": "https://www.reddit.com/r/BBallShoes/comments/1abcde/..."},
     "tiktok": {"url": "https://www.tiktok.com/@x/video/123"}, "youtube": {"id": "dQw4w9WgXcQ"}}
--inputs is a JSON file that sets an endpoint's whole input, bypassing the guesswork:
    {"reddit_comments": {"queryParams": {"postId": "1abcde"}}}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import httpx

BASE_URL = "https://api.monid.ai"
REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = Path(__file__).resolve().parent / "out" / "monid"

DISCOVER_QUERY = "free reddit tiktok youtube social"
SEARCH_QUERY = "best outdoor basketball shoes"
CLAIMED_SLUG = "sft"  # Unverified (spec §Monid API reference); the fallback if discover can't tell us.

PINNED: dict[str, list[str]] = {
    "reddit": ["search", "post", "comments"],
    "tiktok": ["search", "video", "transcript", "comments"],
    "youtube": ["search", "video", "transcript", "comments"],
}
CLAIMED_COMMENT_CAP = {"reddit": 25, "tiktok": 20, "youtube": 20}  # Unverified.

TAG = "spike"
MAX_RUN_CALLS = 20
RUN_GAP_S = 2.0
POLL_EVERY_S = 2.0
POLL_FOR_S = 60.0
TERMINAL = {"COMPLETED", "FAILED", "BLOCKED", "STOPPED", "TIMED_OUT"}

QUERY_NAMES = ("query", "keyword", "search", "term", "q")
ID_KEYS = ("id", "postid", "post_id", "videoid", "video_id", "aweme_id", "awemeid", "itemid")
URL_KEYS = ("permalink", "url", "posturl", "videourl", "webvideourl", "shareurl", "link")
CURSOR_KEYS = ("cursor", "nextcursor", "next_cursor", "next", "after", "pagetoken", "nextpagetoken",
               "continuation", "hasmore", "has_more", "page", "offset")
KNOB_WORDS = ("sort", "order", "limit", "count", "max", "cursor", "page", "offset", "time", "range")
TIMESTAMP_KEYS = ("start", "offset", "startms", "start_ms", "timestamp", "time", "begin", "from")


class Stop(Exception):
    """Something the spike must not push past: report it and end."""


# ---------------------------------------------------------------- key and files


def load_key() -> str:
    key = os.environ.get("MONID_API_KEY", "").strip()
    if not key:
        env = REPO_ROOT / ".env.local"
        if env.exists():
            for line in env.read_text().splitlines():
                name, _, value = line.partition("=")
                if name.strip() == "MONID_API_KEY":
                    key = value.strip().strip("'\"")
    if not key:
        raise Stop("MONID_API_KEY is not set (env or repo-root .env.local).")
    return key


class Writer:
    """Every byte the spike writes or prints goes through here, so the key can't leak."""

    def __init__(self, key: str) -> None:
        self.key = key

    def scrub(self, text: str) -> str:
        return text.replace(self.key, "[REDACTED]")

    def say(self, text: str) -> None:
        print(self.scrub(text), flush=True)

    def json(self, name: str, data: Any) -> Path:
        path = OUT_DIR / name
        path.write_text(self.scrub(json.dumps(data, indent=2, ensure_ascii=False, default=str)) + "\n")
        return path

    def text(self, name: str, body: str) -> Path:
        path = OUT_DIR / name
        path.write_text(self.scrub(body))
        return path


# ---------------------------------------------------------------- HTTP


class Monid:
    def __init__(self, key: str, out: Writer) -> None:
        self.http = httpx.Client(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            timeout=httpx.Timeout(90.0, connect=10.0),
        )
        self.out = out
        self.run_calls = 0
        self.honored_429 = False
        self.last_run_at = 0.0

    def _send(self, method: str, path: str, **kw: Any) -> httpx.Response:
        """One request; a 429 waits out Retry-After once for the whole spike, then stops."""
        while True:
            resp = self.http.request(method, path, **kw)
            if resp.status_code != 429:
                return resp
            retry_after = resp.headers.get("Retry-After", "?")
            if self.honored_429:
                raise Stop(f"second 429 on {method} {path} (Retry-After {retry_after}); stopping as specced.")
            self.honored_429 = True
            wait = float(retry_after) if retry_after.replace(".", "", 1).isdigit() else 30.0
            self.out.say(f"  429 on {method} {path}: waiting {wait:.0f}s once, as Retry-After says")
            time.sleep(wait)

    def discover(self, query: str) -> dict:
        resp = self._send("POST", "/v1/discover", json={"query": query, "limit": 40, "minScore": 0})
        return {"http_status": resp.status_code, "body": _body(resp)}

    def inspect(self, provider: str, endpoint: str) -> dict:
        resp = self._send("POST", "/v1/inspect", json={"provider": provider, "endpoint": endpoint})
        return {"http_status": resp.status_code, "body": _body(resp)}

    def run(self, provider: str, endpoint: str, run_input: dict) -> dict:
        if self.run_calls >= MAX_RUN_CALLS:
            raise Stop(f"hit the hard stop of {MAX_RUN_CALLS} run calls.")
        gap = RUN_GAP_S - (time.monotonic() - self.last_run_at)
        if gap > 0:
            time.sleep(gap)
        key = idempotency_key(provider, endpoint, run_input)
        request = {"provider": provider, "endpoint": endpoint, "input": run_input, "maxCost": 0, "tag": TAG}
        self.run_calls += 1
        started = time.monotonic()
        resp = self._send("POST", "/v1/run", json=request, headers={"idempotency-key": key})
        http_status = resp.status_code
        body = _body(resp)
        polls = 0
        if http_status == 202 and isinstance(body, dict) and body.get("runId"):
            body, polls = self._poll(body["runId"], body)
        self.last_run_at = time.monotonic()
        return {
            "request": request,
            "idempotency_key": key,
            "http_status": http_status,
            "mode": "async" if http_status == 202 else "sync",
            "polls": polls,
            "latency_ms": round((time.monotonic() - started) * 1000),
            "server_ms": server_ms(body),
            "status": body.get("status") if isinstance(body, dict) else None,
            "run_id": body.get("runId") if isinstance(body, dict) else None,
            "provider_http_status": _dig(body, "providerResponse", "httpStatus"),
            "billing": _dig(body, "billing") or _dig(body, "cost"),
            "error_code": body.get("errorCode") if isinstance(body, dict) else None,
            "response": body,
        }

    def _poll(self, run_id: str, accepted: dict) -> tuple[dict, int]:
        deadline = time.monotonic() + POLL_FOR_S
        body: dict = accepted
        polls = 0
        while time.monotonic() < deadline:
            time.sleep(POLL_EVERY_S)
            polls += 1
            resp = self._send("GET", f"/v1/runs/{run_id}")
            got = _body(resp)
            if isinstance(got, dict):
                body = got
                if got.get("status") in TERMINAL:
                    break
        return body, polls


def _body(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return {"_non_json": resp.text[:2000]}


def _dig(data: Any, *path: str) -> Any:
    for part in path:
        if not isinstance(data, dict):
            return None
        data = data.get(part)
    return data


def server_ms(body: Any) -> int | None:
    """How long Monid says the run took (createdAt → completedAt). Unlike wall-clock
    latency, a replay reports the original run's time."""
    from datetime import datetime

    start, end = _dig(body, "createdAt"), _dig(body, "completedAt")
    if not (isinstance(start, str) and isinstance(end, str)):
        return None
    parse = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00"))  # noqa: E731
    return round((parse(end) - parse(start)).total_seconds() * 1000)


def idempotency_key(provider: str, endpoint: str, run_input: dict) -> str:
    canonical = json.dumps(run_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(f"{provider}{endpoint}{canonical}".encode()).hexdigest()


# ---------------------------------------------------------------- endpoint resolution


def resolve_free_endpoints(discover_body: Any) -> tuple[str | None, dict[str, str]]:
    """From discover's results (and any alternatives), the provider slug that serves
    /free/<platform>/... and the paths it found."""
    found: dict[str, tuple[str, str]] = {}
    results = discover_body.get("results", []) if isinstance(discover_body, dict) else []
    for result in results:
        if not isinstance(result, dict):
            continue
        rows = [result] + [{**alt, "provider": alt.get("provider", result.get("provider"))}
                           for alt in result.get("alternatives") or [] if isinstance(alt, dict)]
        for row in rows:
            m = re.fullmatch(r"/free/(reddit|tiktok|youtube)/([\w-]+)", str(row.get("endpoint", "")))
            if m:
                found[f"{m[1]}_{m[2]}"] = (str(row.get("provider")), str(row["endpoint"]))
    slugs = {provider for provider, _ in found.values()}
    slug = slugs.pop() if len(slugs) == 1 else None
    return slug, {name: endpoint for name, (_, endpoint) in found.items()}


def price_value(inspect_body: Any) -> float | None:
    value = _dig(inspect_body, "price", "amount", "value")
    return float(value) if isinstance(value, (int, float)) else None


def schema_fields(inspect_body: Any) -> list[dict]:
    """Every input field: location, name, type, required, and the schema details worth seeing."""
    fields = []
    schema_input = _dig(inspect_body, "input") or {}
    for location in ("pathParams", "queryParams", "body"):
        schema = schema_input.get(location)
        if not isinstance(schema, dict):
            continue
        required = set(schema.get("required") or [])
        for name, prop in (schema.get("properties") or {}).items():
            prop = prop if isinstance(prop, dict) else {}
            fields.append({
                "location": location,
                "name": name,
                "type": prop.get("type"),
                "required": name in required,
                "description": prop.get("description"),
                **{k: prop[k] for k in ("enum", "default", "minimum", "maximum", "maxItems") if k in prop},
            })
    return fields


def build_input(fields: list[dict], fill: dict[str, str]) -> tuple[dict | None, str | None]:
    """An input from the schema: required fields (else every field) filled from `fill`
    by kind. Returns (input, None) or (None, why it couldn't)."""
    wanted = [f for f in fields if f["required"]] or fields
    if not wanted:
        return None, "the inspect schema lists no input fields"
    run_input: dict[str, dict] = {}
    for field in wanted:
        kind = field_kind(field)
        value = fill.get(kind) if kind else None
        if value is None:
            if field["required"]:
                return None, f"can't fill required {field['location']}.{field['name']} (kind: {kind or 'unknown'})"
            continue
        run_input.setdefault(field["location"], {})[field["name"]] = value
    return (run_input, None) if run_input else (None, "no field could be filled")


def field_kind(field: dict) -> str | None:
    name = field["name"].lower()
    desc = (field.get("description") or "").lower()
    if any(word == name or word in name for word in QUERY_NAMES if word != "q") or name == "q":
        return "query"
    if "url" in name or "link" in name or "permalink" in name:
        return "url"
    if name == "id" or name.endswith("id") or name.endswith("_id"):
        return "id"
    if "url" in desc:
        return "url"
    if re.search(r"\bid\b", desc):
        return "id"
    return None


def items_of(output: Any) -> tuple[str | None, list[dict]]:
    """The list of records in an output: the output itself, or its first list of
    dicts, looking two levels down."""
    if isinstance(output, list):
        return "(top level)", [x for x in output if isinstance(x, dict)]
    if isinstance(output, dict):
        for key, value in output.items():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return key, value
        for key, value in output.items():
            if isinstance(value, dict):
                inner_key, inner = items_of(value)
                if inner:
                    return f"{key}.{inner_key}", inner
    return None, []


def pick_target(output: Any) -> dict[str, str]:
    """The first search result's ID and URL, by field name only."""
    _, items = items_of(output)
    for item in items:
        flat = {k.lower(): v for k, v in item.items() if isinstance(v, (str, int))}
        got: dict[str, str] = {}
        for key in ID_KEYS:
            if key in flat and str(flat[key]).strip():
                got["id"] = str(flat[key])
                break
        for key in URL_KEYS:
            if key in flat and str(flat[key]).strip():
                value = str(flat[key])
                got["url"] = f"https://www.reddit.com{value}" if value.startswith("/r/") else value
                break
        if got:
            return got
    return {}


# ---------------------------------------------------------------- summary


def describe_output(output: Any) -> dict:
    items_key, items = items_of(output)
    item_keys = sorted({k for item in items for k in item})
    top_keys = sorted(output) if isinstance(output, dict) else (["(list)"] if isinstance(output, list) else [])
    cursor = sorted({k for k in top_keys if k.lower() in CURSOR_KEYS}
                    | {f"{k}.{kk}" for k in top_keys if isinstance(output, dict) and isinstance(output[k], dict)
                       for kk in output[k] if kk.lower() in CURSOR_KEYS})
    return {"top_keys": top_keys, "items_key": items_key, "item_keys": item_keys,
            "count": len(items), "cursor": cursor, "type": type(output).__name__}


def describe_transcript(output: Any) -> dict:
    """Timestamps present? Total text length in characters?"""
    if isinstance(output, str):
        return {"timestamps": False, "chars": len(output)}
    _, items = items_of(output)
    timestamped = any(k.lower() in TIMESTAMP_KEYS for item in items for k in item)
    text_parts = [str(item.get(k)) for item in items for k in item if k.lower() in ("text", "content", "caption")]
    if not text_parts and isinstance(output, dict):
        text_parts = [v for k, v in output.items() if isinstance(v, str) and k.lower() in ("text", "transcript", "content")]
    return {"timestamps": timestamped, "chars": sum(len(t) for t in text_parts), "segments": len(items)}


def render_summary(state: dict) -> str:
    lines = ["# Monid spike summary", "",
             f"Provider slug used: `{state['slug']}` ({state['slug_source']}). "
             f"Run calls this pass: {state['run_calls']} of {MAX_RUN_CALLS}.", ""]
    if state.get("stopped"):
        lines += [f"**Stopped early:** {state['stopped']}", ""]

    for name, ep in state["endpoints"].items():
        lines += [f"## {name} (`{ep['endpoint']}`)", ""]
        inspect = ep.get("inspect_body")
        price = price_value(inspect)
        lines.append(f"- Inspect: HTTP {ep.get('inspect_status')}; price {price if price is not None else 'not listed'}"
                     + (f" ({_dig(inspect, 'price', 'type')})" if _dig(inspect, "price", "type") else ""))
        notes = (_dig(inspect, "price", "notes") or []) + (_dig(inspect, "notes") or [])
        for note in notes:
            lines.append(f"  - note: {note}")
        fields = schema_fields(inspect)
        if fields:
            lines.append("- Input fields:")
            for f in fields:
                extra = ", ".join(f"{k} {f[k]}" for k in ("enum", "default", "minimum", "maximum", "maxItems") if k in f)
                lines.append(f"  - `{f['location']}.{f['name']}` {f['type'] or '?'}"
                             f"{' **required**' if f['required'] else ''}{f' ({extra})' if extra else ''}")
            knobs = [f"`{f['name']}`" for f in fields if any(w in f["name"].lower() for w in KNOB_WORDS)]
            lines.append(f"- Sort/limit/paging inputs: {', '.join(knobs) or 'none'}")
        run = ep.get("run")
        if not run:
            lines += [f"- Not run: {ep.get('skipped', 'n/a')}", ""]
            continue
        lines.append(f"- Input sent: `{json.dumps(run['request']['input'], ensure_ascii=False)}`")
        lines.append(f"- HTTP {run['http_status']} ({run['mode']}{', polled ' + str(run['polls']) + 'x' if run['polls'] else ''}), "
                     f"status {run['status']}, provider HTTP {run['provider_http_status']}, "
                     f"{run['latency_ms'] / 1000:.1f}s wall"
                     + (f" ({run['server_ms'] / 1000:.1f}s run time per Monid)" if run.get("server_ms") is not None else "")
                     + f", billing `{json.dumps(run['billing'])}`"
                     + (f", errorCode {run['error_code']}" if run["error_code"] else ""))
        lines.append(f"- Run ID {run['run_id']}: {ep.get('replay', 'first capture')}")
        output = _dig(run["response"], "output")
        shape = describe_output(output)
        lines.append(f"- Output: {shape['type']}; top-level keys {shape['top_keys'] or '—'}")
        if shape["items_key"]:
            lines.append(f"- Items under `{shape['items_key']}`: {shape['count']}; item keys {shape['item_keys']}")
        lines.append(f"- Pagination cursor: {', '.join(shape['cursor']) or 'none seen'}")
        if name.endswith("_comments"):
            platform = name.split("_")[0]
            cap = next((f.get("maximum") for f in fields if f.get("maximum") is not None
                        and any(w in f["name"].lower() for w in ("limit", "count", "max"))), None)
            lines.append(f"- Comments returned: {shape['count']}; schema cap: {cap if cap is not None else 'none listed'} "
                         f"(claimed {CLAIMED_COMMENT_CAP[platform]})")
        if name.endswith("_transcript"):
            t = describe_transcript(output)
            lines.append(f"- Transcript: timestamps {'yes' if t['timestamps'] else 'no'}; {t['chars']} chars"
                         + (f" in {t['segments']} segments" if t.get("segments") else ""))
        lines.append("")

    lines += ["## Unverified claims", ""] + verdicts(state)
    return "\n".join(lines) + "\n"


def verdicts(state: dict) -> list[str]:
    out = []
    slug = state["slug"]
    if state["slug_source"] == "discover":
        out.append(f"- Provider slug `sft`: **{'confirmed' if slug == CLAIMED_SLUG else 'wrong'}** (discover says `{slug}`)")
    elif state.get("slug_inspect_ok"):
        out.append(f"- Provider slug `sft`: **confirmed by inspect only** (discover didn't list /free/ paths) — slug `{slug}`")
    else:
        out.append(f"- Provider slug `sft`: **unknown** (discover found no /free/ endpoints; inspect with `{slug}` failed)")

    for platform, claimed in CLAIMED_COMMENT_CAP.items():
        ep = state["endpoints"].get(f"{platform}_comments", {})
        run = ep.get("run")
        fields = schema_fields(ep.get("inspect_body"))
        cap = next((f.get("maximum") for f in fields if f.get("maximum") is not None
                    and any(w in f["name"].lower() for w in ("limit", "count", "max"))), None)
        if cap is not None:
            out.append(f"- {platform} comment cap {claimed}: **{'confirmed' if cap == claimed else 'wrong'}** (schema maximum {cap})")
        elif run:
            n = describe_output(_dig(run["response"], "output"))["count"]
            verdict = "wrong" if n > claimed else ("consistent, not proven" if n == claimed else "unknown")
            out.append(f"- {platform} comment cap {claimed}: **{verdict}** (returned {n}, no cap in schema)")
        else:
            out.append(f"- {platform} comment cap {claimed}: **unknown** (not run)")

    runs = [ep["run"] for ep in state["endpoints"].values() if ep.get("run") and ep["run"]["status"]]
    if runs:
        asynchronous = [r for r in runs if r["mode"] == "async"]
        secs = [r["server_ms"] / 1000 for r in runs if r.get("server_ms") is not None]
        span = f"{min(secs):.1f}–{max(secs):.1f}s run time per Monid" if secs else "n/a"
        sync_ok = not asynchronous
        fast_ok = bool(secs) and all(3 <= s <= 7 for s in secs)
        verdict = "confirmed" if sync_ok and fast_ok else ("wrong" if not sync_ok else "partly: sync yes, timing differs")
        out.append(f"- Free runs synchronous, 3–7 s: **{verdict}** ({len(asynchronous)} async of {len(runs)}; latency {span})")
    else:
        out.append("- Free runs synchronous, 3–7 s: **unknown** (no runs)")

    inspects = [ep.get("inspect_body") for ep in state["endpoints"].values() if isinstance(ep.get("inspect_body"), dict)]
    if inspects:
        shape_keys = {"output", "outputschema", "response", "responseschema", "outputs"}
        has = any(k.lower() in shape_keys for body in inspects for k in body)
        out.append(f"- Inspect shows output shapes: **{'confirmed' if has else 'wrong'}** "
                   f"(inspect keys: {sorted({k for body in inspects for k in body})})")
    else:
        out.append("- Inspect shows output shapes: **unknown** (no inspect responses)")
    return out


# ---------------------------------------------------------------- the spike


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plan", action="store_true", help="discover and inspect only; make no run calls")
    parser.add_argument("--ids", type=Path, help="JSON: per-platform {id, url} for the detail endpoints")
    parser.add_argument("--inputs", type=Path, help="JSON: per-endpoint full input, e.g. reddit_post")
    parser.add_argument("--provider", help="provider slug, if discover can't find it")
    args = parser.parse_args()

    try:
        key = load_key()
    except Stop as exc:
        print(f"stop: {exc}")
        return 2
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = Writer(key)
    client = Monid(key, out)
    ids = json.loads(args.ids.read_text()) if args.ids else {}
    inputs = json.loads(args.inputs.read_text()) if args.inputs else {}

    state: dict = {"slug": None, "slug_source": None, "endpoints": {}, "run_calls": 0, "stopped": None}
    try:
        spike(client, out, state, args, ids, inputs)
    except Stop as exc:
        state["stopped"] = str(exc)
        out.say(f"stop: {exc}")
    except httpx.HTTPError as exc:
        state["stopped"] = f"network error: {type(exc).__name__}"
        out.say(f"stop: network error {type(exc).__name__}")
    finally:
        state["run_calls"] = client.run_calls
        out.text("SUMMARY.md", render_summary(state))
        out.say(f"\n{client.run_calls} run calls. Wrote {OUT_DIR}/SUMMARY.md")
    return 1 if state["stopped"] else 0


def spike(client: Monid, out: Writer, state: dict, args: argparse.Namespace, ids: dict, inputs: dict) -> None:
    # 1. Discover the slug.
    out.say(f"discover: {DISCOVER_QUERY!r}")
    discovered = client.discover(DISCOVER_QUERY)
    out.json("discover.json", discovered)
    slug, paths = resolve_free_endpoints(discovered["body"])
    if args.provider:
        state["slug"], state["slug_source"] = args.provider, "--provider"
    elif slug:
        state["slug"], state["slug_source"] = slug, "discover"
    else:
        state["slug"], state["slug_source"] = CLAIMED_SLUG, "unverified fallback"
    out.say(f"  slug {state['slug']} ({state['slug_source']}); /free/ paths in discover: {sorted(paths) or 'none'}")

    # 2. Inspect all eleven. Free.
    for platform, endpoints in PINNED.items():
        for ep in endpoints:
            name = f"{platform}_{ep}"
            endpoint = paths.get(name, f"/free/{platform}/{ep}")
            got = client.inspect(state["slug"], endpoint)
            out.json(f"{name}.inspect.json", got)
            state["endpoints"][name] = {"endpoint": endpoint, "inspect_status": got["http_status"],
                                        "inspect_body": got["body"]}
            out.say(f"inspect {name}: HTTP {got['http_status']}, price {price_value(got['body'])}")
    state["slug_inspect_ok"] = any(ep["inspect_status"] == 200 for ep in state["endpoints"].values())
    if not state["slug_inspect_ok"]:
        raise Stop(f"no endpoint inspected OK with slug {state['slug']!r}; pass --provider once you know it.")

    # 3. Searches, then 4–5. details per platform.
    for platform, endpoints in PINNED.items():
        fill = {"query": SEARCH_QUERY}
        search_out = run_one(client, out, state, f"{platform}_search", fill, inputs, args.plan)
        target = {**pick_target(search_out), **ids.get(platform, {})} if search_out is not None else dict(ids.get(platform, {}))
        if not args.plan:
            out.say(f"  {platform} target: {target or 'none found; pass --ids'}")
        for ep in endpoints[1:]:
            name = f"{platform}_{ep}"
            if not target and name not in inputs:
                state["endpoints"][name]["skipped"] = "no ID or URL in search output; pass --ids"
                continue
            run_one(client, out, state, name, target, inputs, args.plan)


def run_one(client: Monid, out: Writer, state: dict, name: str, fill: dict, inputs: dict, plan: bool) -> Any:
    """Run one endpoint if it is $0 and its input can be built. Returns its output."""
    ep = state["endpoints"][name]
    if ep["inspect_status"] != 200:
        ep["skipped"] = f"inspect failed (HTTP {ep['inspect_status']})"
        return None
    price = price_value(ep["inspect_body"])
    if price != 0:
        ep["skipped"] = f"inspect price is {price}, not $0: never run"
        out.say(f"skip {name}: price {price}")
        return None
    if name in inputs:
        run_input, why = inputs[name], None
    else:
        run_input, why = build_input(schema_fields(ep["inspect_body"]), fill)
        # Reddit search needs every keyword in the post and defaults to the past month:
        # the first pass came back 404 "nothing found". Search all time instead.
        if run_input is not None and name == "reddit_search":
            run_input.setdefault("body", {})["postedWithin"] = "all-time"
        # Comments: ask for the schema's most, so the run shows whether the cap holds.
        limit = next((f for f in schema_fields(ep["inspect_body"]) if f["name"] == "limit" and "maximum" in f), None)
        if run_input is not None and name.endswith("_comments") and limit:
            run_input.setdefault(limit["location"], {})["limit"] = limit["maximum"]
    if run_input is None:
        ep["skipped"] = f"{why}; pass --inputs or --ids"
        out.say(f"skip {name}: {why}")
        return None
    if plan:
        ep["skipped"] = f"--plan: would send {json.dumps(run_input)}"
        out.say(f"plan {name}: {json.dumps(run_input)}")
        return None

    previous = OUT_DIR / f"{name}.run.json"
    previous_id = None
    if previous.exists():
        try:
            previous_id = json.loads(previous.read_text()).get("run_id")
        except ValueError:
            pass
    run = client.run(state["slug"], ep["endpoint"], run_input)
    if previous_id:
        run["replayed"] = run["run_id"] == previous_id
        ep["replay"] = ("replay: same run ID as last pass, no new call" if run["replayed"]
                        else f"NEW run (last pass was {previous_id})")
    out.json(f"{name}.run.json", run)
    ep["run"] = run
    out.say(f"run {name}: HTTP {run['http_status']} {run['status']} provider {run['provider_http_status']} "
            f"{run['latency_ms']}ms {ep.get('replay', '')}")
    if run["http_status"] == 400 and run["error_code"] == "MAX_COST_EXCEEDED":
        raise Stop(f"{name} isn't free (MAX_COST_EXCEEDED, nothing charged).")
    return _dig(run["response"], "output")


if __name__ == "__main__":
    sys.exit(main())
