"""How reliably does the Playground pipeline end in a working preview?

Runs a fixed set of prompts against the real model, with the real build and
run checks, and prints one line per case plus a total.

    cd backend && .venv/bin/python -m scripts.playground_eval            # all cases
    cd backend && .venv/bin/python -m scripts.playground_eval dashboard  # cases whose name contains "dashboard"
"""

from __future__ import annotations

import asyncio
import sys
import time

from app import llm
from app.agents.playground_pipeline import run_playground

CASES: list[tuple[str, str]] = [
    ("counter", "A simple counter with increment, decrement and reset buttons."),
    (
        "dashboard",
        "A sales analytics dashboard: 4 KPI cards, a line chart of monthly revenue, a bar chart by region, "
        "and a sortable table of top products.",
    ),
    (
        "multifile-kanban",
        "A kanban board with To do / Doing / Done columns, add and delete cards, and move cards between columns. "
        "Put the sample data and the card component in their own files.",
    ),
    (
        "icons-settings",
        "A settings page with a sidebar of sections (each with a lucide icon), toggles, a dark mode switch, "
        "and a save button that shows a toast.",
    ),
    (
        "cdn-request",
        "Make a landing page using <script src=\"https://cdn.tailwindcss.com\"></script> and lucide icons from "
        "unpkg, with a hero, 3 feature cards and a pricing table.",
    ),
    ("html-game", "A tic-tac-toe game as a single plain HTML file with inline CSS and JS, with a winner banner."),
]

FOLLOWUP = (
    "followup-todo",
    "A todo list where you can add, complete and delete items.",
    "Add a filter bar (All / Active / Completed) and show a count of remaining items.",
)

BROKEN = {
    "App.tsx": (
        "import { useState } from \"react\";\n"
        "export default function App() {\n"
        "  const [items] = useState([{ name: \"a\" }]);\n"
        "  return <ul>{items.map((i) => <li key={i.name}>{i.label.toUpperCase()}</li>)}</ul>;\n"
        "}\n"
    )
}


async def run_case(prompt: str, files: dict[str, str] | None = None, fix_error: str | None = None) -> dict:
    done: dict = {}
    async for ev in run_playground(prompt, files, fix_error=fix_error):
        if ev["type"] == "done":
            done = ev
    return done


def line(name: str, done: dict, secs: float) -> str:
    ok = done.get("build_ok") and done.get("run_ok")
    mark = "PASS" if ok else "FAIL"
    files = ",".join(sorted(done.get("files", {})))
    detail = "" if ok else f"  — {(done.get('problem') or '').splitlines()[0][:120] if done.get('problem') else ''}"
    return f"{mark}  {name:<18} repairs={done.get('repairs', 0)}  {secs:5.1f}s  [{files}]{detail}"


async def main(filter_: str | None) -> None:
    results: list[bool] = []

    async def record(name: str, coro) -> dict:
        t0 = time.perf_counter()
        done = await coro
        ok = bool(done.get("build_ok") and done.get("run_ok"))
        results.append(ok)
        print(line(name, done, time.perf_counter() - t0), flush=True)
        if not ok and done.get("problem"):
            print("      " + done["problem"].replace("\n", "\n      ")[:800], flush=True)
        return done

    for name, prompt in CASES:
        if filter_ and filter_ not in name:
            continue
        await record(name, run_case(prompt))

    name, first, second = FOLLOWUP
    if not filter_ or filter_ in name:
        base = await record(name + " (1)", run_case(first))
        if base.get("files"):
            await record(name + " (2)", run_case(second, base["files"]))

    if not filter_ or filter_ in "fix-runtime":
        await record(
            "fix-runtime",
            run_case("", BROKEN, fix_error="Cannot read properties of undefined (reading 'toUpperCase')"),
        )

    await llm.close()
    print(f"\n{sum(results)}/{len(results)} ended in a working preview")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None))
