"""Run real model-loop agents end to end: Virgil's own loop (app/agents/base.py)
with its real, read-only tools (GitHub API, SearXNG, fetch), the model calls
pointed at one endpoint and arm. Nothing is written to Postgres: steps are
kept in memory and events only logged. Appends to data/live-<model>.jsonl.

    cd backend && PYTHONPATH=. .venv/bin/python ../evals/model_swap/live.py q4 --arms off_t02,low_t02 --runs 2
"""

import argparse
import asyncio
import json
import sys
import time
import uuid
from pathlib import Path

import httpx
import openai

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ARMS, DATA, ENDPOINTS, MODEL_ARMS, THINK_EXTRA_TOKENS, load_jsonl, thinking_kwargs  # noqa: E402

from app import llm  # noqa: E402
from app.agents import AGENTS, Findings, run_agent  # noqa: E402
from app.agents.steps import Steps  # noqa: E402

# Five queries per model-loop agent, from the real ones (build_cases.py).
PER_AGENT = 5


class MemorySteps(Steps):
    """Steps that keep the trace in memory instead of decision_log."""

    def __init__(self) -> None:
        super().__init__(job_id=uuid.uuid4(), user_id=uuid.uuid4(), conversation_id=uuid.uuid4(), message_id=0)
        self.trace: list[dict] = []

    async def save(self, step, latency_ms):
        self._round += 1
        self.trace.append({**step, "ms": latency_ms})


def patch_llm(model: str, arm: str, usage: list) -> None:
    """Point app.llm.complete_with_tools at this endpoint and arm."""
    spec = ARMS[arm]
    # Virgil's own key: the live server (q4p) requires it, the test servers ignore it.
    client = httpx.AsyncClient(timeout=httpx.Timeout(connect=5, read=240, write=30, pool=5), headers=llm._auth_headers())

    async def complete_with_tools(messages, tools, max_tokens, temperature=None):
        body = {
            "model": "default", "messages": messages, "tools": tools or None,
            "max_tokens": max_tokens + (THINK_EXTRA_TOKENS if spec["think"] != "off" else 0),
            "chat_template_kwargs": thinking_kwargs(model, spec["think"]), **spec["sampling"],
        }
        resp = await client.post(f"{ENDPOINTS[model]}/v1/chat/completions", json={k: v for k, v in body.items() if v is not None})
        if resp.status_code != 200:
            # What base._ask catches: the loop reports it as a failed step, as in Virgil.
            raise openai.APIError(f"HTTP {resp.status_code}: {resp.text[:500]}", request=resp.request, body=None)
        data = resp.json()
        choice = data["choices"][0]
        msg = choice["message"]
        t = data.get("timings") or {"prompt_n": (data.get("usage") or {}).get("prompt_tokens"),
                                    "predicted_n": (data.get("usage") or {}).get("completion_tokens")}
        usage.append({"prompt_n": t.get("prompt_n"), "cache_n": t.get("cache_n"), "predicted_n": t.get("predicted_n"),
                      "reasoning_chars": len(msg.get("reasoning_content") or "")})
        calls = [llm.ModelCall(id=c["id"], name=c["function"]["name"], arguments=c["function"].get("arguments") or "{}")
                 for c in (msg.get("tool_calls") or [])]
        text = msg.get("content") or ""
        message = {"role": "assistant", "content": text}
        if calls:
            message["tool_calls"] = [{"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}} for c in calls]
        return llm.ToolTurn(text=text, calls=calls, message=message, truncated=choice.get("finish_reason") == "length", timings=t)

    llm.complete_with_tools = complete_with_tools


async def one(agent_name: str, query: str) -> dict:
    steps = MemorySteps()
    start = time.perf_counter()
    findings = None
    async for item in run_agent(AGENTS[agent_name], query, steps):
        if isinstance(item, Findings):
            findings = item
    ms = int((time.perf_counter() - start) * 1000)
    tools = [s for s in steps.trace if s.get("kind") == "tool"]
    final = next((s for s in reversed(steps.trace) if "findings" in s), {})
    return {
        "ms": ms,
        "model_calls": sum(1 for s in steps.trace if s.get("kind") == "decision"),
        "tool_calls": len(tools),
        "tool_errors": [f"{t['name']}: {t.get('error')}"[:200] for t in tools if not t.get("ok")],
        "complete": findings.complete if findings else False,
        "outcome": findings.outcome if findings else None,
        "answered": findings.answered if findings else False,
        "findings": (findings.text or "")[:1500] if findings else None,
        "citations": len(final.get("citations") or []),
        "excerpts": len(final.get("excerpts") or []),
        "unchecked": len(final.get("unchecked") or []) + len(final.get("unchecked_citations") or []),
        "trace": [{k: v for k, v in s.items() if k in ("kind", "name", "args", "ok", "error", "calls", "ms", "outcome", "incomplete")} for s in steps.trace],
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model", choices=list(MODEL_ARMS))
    ap.add_argument("--arms", default="off_t02")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--agents", default="github_agent,web_search_agent")
    a = ap.parse_args()
    cases = load_jsonl(DATA / "cases.jsonl")
    picks = []
    for agent in a.agents.split(","):
        qs = [c for c in cases if c["source"] == "real_query" and c["agent"] == agent and c.get("logged_first_tool")]
        picks += [(agent, c["id"], c["messages"][1]["content"]) for c in qs[:PER_AGENT]]
    out = DATA / f"live-{a.model}.jsonl"
    done = {(r["case"], r["arm"], r["run"]) for r in load_jsonl(out)}
    for arm in a.arms.split(","):
        usage: list = []
        patch_llm(a.model, arm, usage)
        for run in range(1, a.runs + 1):
            for agent, cid, query in picks:
                if (cid, arm, run) in done:
                    continue
                usage.clear()
                try:
                    rec = await one(agent, query)
                except Exception as exc:  # a crash is a result too
                    rec = {"crash": f"{type(exc).__name__}: {exc}"[:500]}
                rec.update(model=a.model, arm=arm, run=run, case=cid, agent=agent, usage=list(usage))
                with out.open("a") as f:
                    f.write(json.dumps(rec, default=str) + "\n")
                print(f"{arm} run {run} {cid} {agent}: {rec.get('outcome')} calls={rec.get('tool_calls')} "
                      f"errors={len(rec.get('tool_errors', []))} {rec.get('ms', 0)/1000:.0f}s {rec.get('crash', '')}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
