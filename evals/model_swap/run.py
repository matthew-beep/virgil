"""Replay the frozen cases against one model, each arm, N runs. Appends raw
records to data/runs-<model>.jsonl and skips (case, arm, run) already there,
so a run cut short by a test window resumes where it stopped.

    python evals/model_swap/run.py q36 --arms off_t02 --runs 3
    python evals/model_swap/run.py q4 --arms off_t02,low_t02 --sources routing,hand,real --runs 3
"""

import argparse
import json
import sys
import time

import httpx

from common import DATA, MODEL_ARMS, chat, load_jsonl


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model", choices=list(MODEL_ARMS))
    ap.add_argument("--arms", default="all", help="comma-separated, or 'all' for the model's arms")
    ap.add_argument("--sources", default="all", help="comma-separated case sources, or 'all'")
    ap.add_argument("--kinds", default="all")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0, help="first N matching cases only (timing)")
    ap.add_argument("--decision-cap", type=int, default=0,
                    help="max_tokens for decision cases (Virgil's MAX_TOKENS: 400 until Dec 6, 800 since)")
    a = ap.parse_args()

    arms = MODEL_ARMS[a.model] if a.arms == "all" else a.arms.split(",")
    bad = [x for x in arms if x not in MODEL_ARMS[a.model]]
    if bad:
        sys.exit(f"{a.model} has no arm {bad}")
    cases = load_jsonl(DATA / "cases.jsonl")
    if a.sources != "all":
        cases = [c for c in cases if c["source"] in a.sources.split(",")]
    if a.kinds != "all":
        cases = [c for c in cases if c["kind"] in a.kinds.split(",")]
    if a.limit:
        cases = cases[: a.limit]

    out = DATA / f"runs-{a.model}.jsonl"
    done = {(r["case"], r["arm"], r["run"]) for r in load_jsonl(out)}
    todo = [(arm, run, c) for arm in arms for run in range(1, a.runs + 1) for c in cases if (c["id"], arm, run) not in done]
    print(f"{a.model}: {len(todo)} calls to make ({len(done)} already done)", flush=True)

    # The longest call is a thinking one: ~4.5k tokens at ~50 tok/s is ~90 s.
    http = httpx.Client(timeout=httpx.Timeout(connect=5, read=240, write=30, pool=5))
    start = time.time()
    with out.open("a") as f:
        for i, (arm, run, c) in enumerate(todo, 1):
            cap = a.decision_cap if (a.decision_cap and c["kind"] == "decision") else c["max_tokens"]
            rec = chat(http, a.model, arm, c["messages"], max_tokens=cap,
                       tools=c.get("tools"), response_format=c.get("response_format"))
            rec.update(case=c["id"], kind=c["kind"], source=c["source"], run=run, at=time.time(), max_tokens=cap)
            f.write(json.dumps(rec) + "\n")
            f.flush()
            if i % 25 == 0 or i == len(todo):
                el = time.time() - start
                print(f"  {i}/{len(todo)}  {el/60:.1f} min, ~{el/i*(len(todo)-i)/60:.0f} min left", flush=True)


if __name__ == "__main__":
    main()
