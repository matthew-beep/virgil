"""Score data/runs-*.jsonl against data/cases.jsonl and print markdown tables.

    python evals/model_swap/score.py            # summary tables
    python evals/model_swap/score.py --failures # also every failure with its raw output
"""

import argparse
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import jsonschema

from common import DATA, load_jsonl

# Same pattern as app/agents/base.py split_outcome.
OUTCOME = re.compile(r"^\W*(ANSWERED|PARTIAL|NOT[ _]FOUND)\b[\s*_:\-–—]+", re.IGNORECASE)
# Tool-call markup left in the text: the server didn't parse a call the model tried to make.
LEAKED_CALL = re.compile(r"<tool_call>|<function=|</tool_call>|\"name\"\s*:\s*\"[a-z_]+\"\s*,\s*\"arguments\"")
SCHEMA_FIELDS = ("objective", "known", "unknown", "next_action", "query", "confidence")


def score(case: dict, rec: dict) -> dict:
    """One record's checks: each is True / False, or absent when it doesn't apply."""
    s: dict = {}
    if rec.get("error"):
        s["ok"] = False
        s["why"] = "http: " + rec["error"][:300]
        return s
    if rec.get("finish_reason") == "length":
        s["truncated"] = True
    kind = case["kind"]
    content = rec.get("content") or ""
    if kind == "decision":
        try:
            form = json.loads(content)
            s["json"] = True
        except ValueError:
            s.update(json=False, ok=False, why="decision isn't JSON")
            return s
        try:
            jsonschema.validate(form, case["response_format"]["json_schema"]["schema"])
            s["schema"] = True
        except jsonschema.ValidationError as exc:
            s.update(schema=False, ok=False, why=f"schema: {exc.message[:200]}")
            return s
        s["action"] = form.get("next_action")
        if case.get("scored"):
            s["route"] = form.get("next_action") in case["expect_action"]
            if case.get("query_needed", True) and form.get("next_action") not in (None, "ask_user"):
                s["query_ok"] = bool((form.get("query") or "").strip())
        s["ok"] = s.get("route", True) and s.get("query_ok", True)
        if not s["ok"]:
            s["why"] = f"chose {form.get('next_action')!r}, expected {case['expect_action']}"
    elif kind == "agent_step":
        tools = {t["function"]["name"]: t["function"]["parameters"] for t in case["tools"]}
        calls = rec.get("tool_calls") or []
        s["leaked"] = bool(LEAKED_CALL.search(content))
        s["n_calls"] = len(calls)
        if calls:
            bad = []
            for c in calls:
                if c["name"] not in tools:
                    bad.append(f"unknown tool {c['name']}")
                    continue
                try:
                    args = json.loads(c["arguments"] or "{}")
                    if not isinstance(args, dict):
                        raise ValueError("not an object")
                    jsonschema.validate(args, tools[c["name"]])
                except (ValueError, jsonschema.ValidationError) as exc:
                    bad.append(f"{c['name']} args: {str(exc)[:150]}")
            s["args_valid"] = not bad
            if bad:
                s["why"] = "; ".join(bad)
        else:
            m = OUTCOME.match(content)
            s["outcome_word"] = bool(m)
            s["outcome"] = m.group(1).upper().replace(" ", "_") if m else None
        s["call_parsed"] = not s["leaked"]
        checks = [s["call_parsed"], s.get("args_valid", True)]
        if case.get("expect_call") is True:
            checks.append(bool(calls))
        if case.get("expect_call") is False:
            checks.append(not calls and s.get("outcome_word", False))
        if case.get("expect_tools") and calls:
            s["right_tool"] = all(c["name"] in case["expect_tools"] for c in calls)
            checks.append(s["right_tool"])
        if case.get("expect_min_calls"):
            s["parallel"] = len(calls) >= case["expect_min_calls"]
            checks.append(s["parallel"])
        if case.get("expect_outcome") and not calls:
            checks.append((s.get("outcome") or "").lower() == case["expect_outcome"].upper().lower())
        if case.get("expect_contains") and not calls:
            checks.append(all(x in content for x in case["expect_contains"]))
        if case.get("logged_first_tool") and calls:
            s["agrees_logged"] = calls[0]["name"] == case["logged_first_tool"]
        s["ok"] = all(checks)
        if not s["ok"] and "why" not in s:
            s["why"] = f"calls={[c['name'] for c in calls]} text={content[:120]!r}"
    elif kind == "json":
        text = content.strip()
        if text.startswith("```"):
            s["fenced"] = True
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
        try:
            obj = json.loads(text)
            s["json"] = True
            jsonschema.validate(obj, case["schema"])
            s["schema"] = True
            s["ok"] = not s.get("fenced")
            if s.get("fenced"):
                s["why"] = "valid, but wrapped in a code fence"
        except ValueError:
            s.update(json=False, ok=False, why="not JSON")
        except jsonschema.ValidationError as exc:
            s.update(schema=False, ok=False, why=f"schema: {exc.message[:200]}")
    elif kind == "reply":
        s["ok"] = all(x.lower() in content.lower() for x in case["expect_contains"])
        if not s["ok"]:
            s["why"] = f"missing {case['expect_contains']}"
    return s


def pct(xs):
    xs = [x for x in xs if x is not None]
    return f"{100 * sum(xs) / len(xs):.0f}%" if xs else "–"


def med(xs):
    xs = [x for x in xs if x is not None]
    return f"{statistics.median(xs) / 1000:.1f}" if xs else "–"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--failures", action="store_true")
    a = ap.parse_args()
    cases = {c["id"]: c for c in load_jsonl(DATA / "cases.jsonl")}
    rows = []
    for path in sorted(DATA.glob("runs-*.jsonl")):
        for rec in load_jsonl(path):
            case = cases.get(rec["case"])
            if case:
                rows.append((case, rec, score(case, rec)))
    if not rows:
        sys.exit("no runs yet")

    groups = defaultdict(list)
    for case, rec, s in rows:
        groups[(rec["model"], rec["arm"])].append((case, rec, s))

    print("## By model and arm\n")
    print("| model | arm | calls | errors | decision JSON+schema | routing | agent call parsed | args valid | agent ok | JSON (no grammar) | all ok | median s (decision) | median s (agent) | median tokens out | thinking tokens (median) |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for (model, arm), g in sorted(groups.items()):
        dec = [x for x in g if x[0]["kind"] == "decision"]
        ag = [x for x in g if x[0]["kind"] == "agent_step"]
        js = [x for x in g if x[0]["kind"] == "json"]
        print("| " + " | ".join([
            model, arm, str(len(g)),
            str(sum(1 for _, r, _ in g if r.get("error"))),
            pct([s.get("schema", False) if "json" in s else None for _, _, s in dec]),
            pct([s.get("route") for c, _, s in dec if c.get("scored")]),
            pct([s.get("call_parsed") for _, _, s in ag]),
            pct([s.get("args_valid") for _, _, s in ag]),
            pct([s.get("ok") for _, _, s in ag]),
            pct([s.get("ok") for _, _, s in js]),
            pct([s.get("ok") for _, _, s in g]),
            med([r.get("ms") for _, r, _ in dec]),
            med([r.get("ms") for _, r, _ in ag]),
            str(int(statistics.median([(r.get("timings") or {}).get("predicted_n", 0) for _, r, _ in g]))),
            str(int(statistics.median([len(r.get("reasoning") or "") // 4 for _, r, _ in g]))),
        ]) + " |")

    print("\n## Routing by source\n")
    print("| model | arm | real | real later | routing set | hand |")
    print("|---|---|---|---|---|---|")
    for (model, arm), g in sorted(groups.items()):
        cells = [pct([s.get("route") for c, _, s in g if c["kind"] == "decision" and c.get("scored") and c["source"] == src])
                 for src in ("real", "real_later", "routing", "hand")]
        print(f"| {model} | {arm} | " + " | ".join(cells) + " |")

    print("\n## Flakiness: cases whose result changed between runs of the same arm\n")
    print("| model | arm | cases run 2+ times | flaky |")
    print("|---|---|---|---|")
    for (model, arm), g in sorted(groups.items()):
        per = defaultdict(set)
        for c, r, s in g:
            per[c["id"]].add((s.get("ok"), s.get("action") if c["kind"] == "decision" else tuple(x["name"] for x in r.get("tool_calls") or [])))
        multi = [k for k in per if sum(1 for c, r, s in g if c["id"] == k) > 1]
        print(f"| {model} | {arm} | {len(multi)} | {sum(1 for k in multi if len(per[k]) > 1)} |")

    if a.failures:
        print("\n## Failures\n")
        for case, rec, s in rows:
            if s.get("ok") is False:
                raw = rec.get("error") or json.dumps({"content": rec.get("content"), "tool_calls": rec.get("tool_calls"), "finish": rec.get("finish_reason")})
                print(f"- **{rec['model']} {rec['arm']} run {rec['run']} `{case['id']}`** ({case['source']}): {s.get('why')}\n  raw: `{raw[:600]}`")


if __name__ == "__main__":
    main()
