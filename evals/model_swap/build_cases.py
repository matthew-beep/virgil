"""Freeze the eval's test set into data/cases.jsonl, so both models see the
exact same requests. Reads Postgres read-only; writes nothing to it.

    cd backend && PYTHONPATH=. .venv/bin/python ../evals/model_swap/build_cases.py

Case kinds (docs/ops/"Qwen4 Evaluation.md" §7.1):
- decision        the orchestrator's form, as decide() sends it (JSON schema grammar)
- agent_step      one step of a model-loop agent: tools offered, a call or findings expected
- json            structured output without a grammar: the prompt alone asks for JSON
- reply           a plain reply, checked for a string (the image case)

Sources: real user turns rebuilt with build_prompt (decision), real later
rounds with the evidence their agents logged (decision), every distinct query
the orchestrator sent an agent (agent_step, first step), real agent
trajectories replayed to their second step (agent_step), the routing cases
from app/scripts/decision_test.py, and the hand-written cases below.
"""

import asyncio
import base64
import io
import json
import sys
from collections import defaultdict
from datetime import date

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select, text

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from common import DATA  # noqa: E402

from app import attachments, vision  # noqa: E402
from app.agents import AGENTS, Findings, ToolCall  # noqa: E402
from app.agents.orchestrator import INSTRUCTIONS, Evidence, _Form, with_evidence  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.context import append_text, build_prompt  # noqa: E402
from app.db import get_sessionmaker  # noqa: E402
from app.models import Message  # noqa: E402
from app.scripts.decision_test import CASES as ROUTING  # noqa: E402
from app.tools import ToolResult  # noqa: E402

OWNER = get_settings().github_default_owner
DECISION_SCHEMA = {"type": "json_schema", "json_schema": {"name": "decision", "schema": _Form.model_json_schema()}}
DECISION_MAX_TOKENS = 400  # orchestrator.MAX_TOKENS
AGENT_MAX_TOKENS = 1024  # base.AGENT_MAX_TOKENS

# Expected next_action for each real user message, by message id: the set of
# acceptable choices, or None where the turn is ambiguous (scored for parsing
# and schema only). Labeled by Claude from the message and the orchestrator's
# rules, Dec 5, 2026: review before trusting the routing numbers.
WEB, GH, SVC, ASK = "web_search_agent", "github_agent", "services_agent", "ask_user"
LABELS: dict[int, set | None] = {
    203: {SVC}, 205: {None}, 217: {SVC}, 219: {SVC}, 221: {GH}, 225: {SVC}, 235: {GH}, 237: {GH},
    239: {SVC}, 241: {None}, 245: {GH}, 267: {None, WEB}, 269: {WEB}, 271: {GH}, 273: {None, GH},
    285: {WEB}, 287: {WEB}, 303: {WEB}, 305: {WEB}, 307: {WEB}, 309: {GH}, 315: {WEB}, 319: {WEB, None},
    321: {GH, None}, 335: None, 339: {GH}, 341: None, 343: {WEB}, 345: {WEB}, 347: {WEB}, 349: {WEB, GH},
    351: {WEB, None, GH}, 353: {GH, WEB}, 355: {WEB, None, GH}, 357: {None}, 359: {WEB}, 361: None, 380: None,
    382: None, 384: None, 385: {WEB}, 387: {None}, 389: {None, WEB}, 391: {SVC},
}


def decision_messages(prompt: list[dict], day: date) -> list[dict]:
    """decide()'s messages for this prompt, with the date the turn happened."""
    instructions = INSTRUCTIONS.replace("{date}", day.isoformat()).replace("{owner}", OWNER)
    return [*prompt[:-1], append_text(prompt[-1], instructions)]


def decision_case(cid, source, messages, expect, **extra):
    return {
        "id": cid, "kind": "decision", "source": source, "messages": messages,
        "response_format": DECISION_SCHEMA, "max_tokens": DECISION_MAX_TOKENS,
        "expect_action": None if expect is None else sorted(expect, key=str), **extra,
    }


def agent_case(cid, source, agent, messages, **expect):
    return {
        "id": cid, "kind": "agent_step", "source": source, "agent": agent, "messages": messages,
        "tools": [t.openai_schema() for t in AGENTS[agent].tools], "max_tokens": AGENT_MAX_TOKENS, **expect,
    }


def agent_system(agent: str, day: date) -> dict:
    return {"role": "system", "content": AGENTS[agent].instructions.replace("{date}", day.isoformat())}


async def real_cases() -> list[dict]:
    cases = []
    async with get_sessionmaker()() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        # 1. Every real user turn, rebuilt as the decision call saw it (no summary: none were long enough).
        users = (await session.scalars(select(Message).where(Message.role == "user").order_by(Message.id))).all()
        for m in users:
            history = (
                await session.scalars(
                    select(Message).where(Message.conversation_id == m.conversation_id, Message.id <= m.id).order_by(Message.id)
                )
            ).all()
            attached = await attachments.for_messages(session, [h.id for h in history])
            images = await attachments.images_of(session, m.id) if attached.get(m.id) else {}
            prompt = build_prompt(None, history, attached, images)
            expect = LABELS.get(m.id)
            cases.append(decision_case(
                f"real-{m.id}", "real", decision_messages(prompt, m.created_at.date()),
                expect, scored=expect is not None, images=len(images), message_id=m.id,
            ))

        # 2. Later rounds: the same prompt plus the evidence the earlier round's agent logged.
        rows = (await session.execute(text("""
            select job_id, message_id, round, decision, created_at from decision_log
            where message_id is not null order by job_id, round"""))).all()
        by_job = defaultdict(list)
        for r in rows:
            by_job[r.job_id].append(r)
        users_by_id = {m.id: m for m in users}
        for job_id, steps in by_job.items():
            orch = [s for s in steps if s.decision.get("kind") == "decision" and not s.decision.get("agent")]
            for prev, nxt in zip(orch, orch[1:]):
                agent = prev.decision.get("next_action")
                if agent not in AGENTS:
                    continue
                between = [s for s in steps if prev.round < s.round < nxt.round]
                findings = _findings(agent, between)
                if findings is None:
                    continue
                m = users_by_id.get(prev.message_id)
                if m is None:
                    continue
                history = (
                    await session.scalars(
                        select(Message).where(Message.conversation_id == m.conversation_id, Message.id <= m.id).order_by(Message.id)
                    )
                ).all()
                attached = await attachments.for_messages(session, [h.id for h in history])
                prompt = with_evidence(build_prompt(None, history, attached), Evidence(findings=[findings]))
                # A fixed agent's results are the answer: nothing left to send anyone for.
                expect = {None} if agent == SVC else None
                cases.append(decision_case(
                    f"round-{m.id}-{nxt.round}", "real_later", decision_messages(prompt, m.created_at.date()),
                    expect, scored=expect is not None, after=agent, message_id=m.id,
                ))

        # 3. Every distinct query the orchestrator handed a model-loop agent, first step.
        # Includes deleted conversations: the query stands alone by design.
        rows = (await session.execute(text("""
            select job_id, round, decision, created_at from decision_log order by job_id, round"""))).all()
        by_job = defaultdict(list)
        for r in rows:
            by_job[r.job_id].append(r)
        seen = set()
        n_replay = 0
        for job_id, steps in by_job.items():
            for i, s in enumerate(steps):
                d = s.decision
                agent = d.get("next_action")
                if d.get("kind") != "decision" or d.get("agent") or agent not in (GH, WEB) or not d.get("query"):
                    continue
                query = d["query"].strip()
                day = s.created_at.date()
                trajectory = []  # [(calls, [(call, tool_row)])] for this agent run
                for t in steps[i + 1:]:
                    td = t.decision
                    if td.get("agent") != agent:
                        break
                    if td.get("kind") == "decision" and td.get("calls"):
                        trajectory.append((td["calls"], []))
                    elif td.get("kind") == "tool" and trajectory:
                        trajectory[-1][1].append(td)
                    elif td.get("kind") == "decision":
                        break
                logged_first = trajectory[0][0][0]["name"] if trajectory else None
                if (agent, query) not in seen:
                    seen.add((agent, query))
                    cases.append(agent_case(
                        f"agent1-{len(seen)}", "real_query", agent,
                        [agent_system(agent, day), {"role": "user", "content": query}],
                        logged_first_tool=logged_first, expect_call=True,
                    ))
                # 4. Replay to step 2: the first step's calls and real results, then what next?
                if trajectory and len(trajectory[0][1]) == len(trajectory[0][0]) and n_replay < 25:
                    calls, results = trajectory[0]
                    msgs = [agent_system(agent, day), {"role": "user", "content": query}]
                    tc = [
                        {"id": f"call_{k}", "type": "function",
                         "function": {"name": c["name"], "arguments": c["arguments"]
                                      if isinstance(c["arguments"], str) else json.dumps(c["arguments"])}}
                        for k, c in enumerate(calls)
                    ]
                    msgs.append({"role": "assistant", "content": "", "tool_calls": tc})
                    for k, r in enumerate(results):
                        content = json.dumps(r["result"] if r.get("ok") else {"error": r.get("error")}, default=str)
                        msgs.append({"role": "tool", "tool_call_id": f"call_{k}", "content": content})
                    if sum(len(json.dumps(x)) for x in msgs) < 40000:  # fits Qwen3.6's 16k window
                        n_replay += 1
                        cases.append(agent_case(f"replay2-{n_replay}", "real_replay", agent, msgs))
    return cases


def _findings(agent: str, between: list) -> Findings | None:
    """The Findings an agent run logged, rebuilt from its rows."""
    results = [
        (ToolCall(t.decision["name"], t.decision.get("args") or {}),
         ToolResult(ok=t.decision.get("ok", False), content=t.decision.get("result"), error=t.decision.get("error")))
        for t in between if t.decision.get("kind") == "tool"
    ]
    final = [t for t in between if t.decision.get("kind") == "decision" and "findings" in t.decision]
    if agent == SVC:
        return Findings(agent=agent, results=results, outcome="answered") if results else None
    if not final:
        return None
    f = final[-1].decision
    return Findings(
        agent=agent, results=results, text=f.get("findings"), complete=not f.get("incomplete"),
        outcome=f.get("outcome"), excerpts=f.get("excerpts") or [], citations=f.get("citations") or [],
    )


def routing_cases() -> list[dict]:
    day = date(2026, 12, 5)
    out = []
    for n, (msg, expected) in enumerate(ROUTING, 1):
        prompt = build_prompt(None, [Message(id=n, role="user", content=msg)])
        out.append(decision_case(f"routing-{n}", "routing", decision_messages(prompt, day), {expected}, scored=True))
    return out


def _screenshot() -> str:
    im = Image.new("RGB", (1100, 260), (30, 30, 30))
    d = ImageDraw.Draw(im)
    font = ImageFont.load_default(size=26)
    lines = [
        "$ docker compose up llama-server",
        "llama-server  | ggml_cuda_init: found 1 CUDA devices",
        "llama-server  | CUDA error: out of memory",
        "llama-server  |   current device: 0, in function alloc at ggml-cuda.cu:412",
        "llama-server exited with code 1",
    ]
    for i, line in enumerate(lines):
        d.text((20, 20 + i * 45), line, fill=(230, 230, 230) if "error" not in line else (255, 110, 110), font=font)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def hand_cases() -> list[dict]:
    day = date(2026, 12, 5)
    gh, web = (lambda q: [agent_system(GH, day), {"role": "user", "content": q}]), (lambda q: [agent_system(WEB, day), {"role": "user", "content": q}])
    cases = [
        # Single tool call, the obvious one.
        agent_case("hand-single-gh", "hand", GH, gh(f"Get the latest commit (hash and message) on the default branch of {OWNER}/virgil."),
                   expect_call=True, expect_tools=["list_commits"]),
        agent_case("hand-single-url", "hand", WEB, web("Read https://www.postgresql.org/about/news/ and say what the newest announcement is."),
                   expect_call=True, expect_tools=["fetch_page"]),
        # Parallel: two independent lookups the agent can ask for at once.
        agent_case("hand-parallel-gh", "hand", GH, gh(f"In {OWNER}/virgil, read lines 1-40 of backend/app/llm.py and lines 1-40 of backend/app/config.py."),
                   expect_call=True, expect_tools=["get_file"], expect_min_calls=2),
        agent_case("hand-parallel-web", "hand", WEB, web("What are the latest stable versions of PostgreSQL and of MySQL? Search for each."),
                   expect_call=True, expect_tools=["web_search"], expect_min_calls=2),
    ]
    # Multi-round with canned results: search found it → read it → findings that cite it.
    q = f"Where is MAX_DECISIONS defined in {OWNER}/virgil and what is it set to?"
    search = {"total_count": 1, "items": [{"path": "backend/app/agents/orchestrator.py", "matches": ["MAX_DECISIONS = 3"]}]}
    msgs2 = gh(q) + [
        {"role": "assistant", "content": "", "tool_calls": [{"id": "call_0", "type": "function", "function": {"name": "search_code", "arguments": json.dumps({"repo": f"{OWNER}/virgil", "query": "MAX_DECISIONS"})}}]},
        {"role": "tool", "tool_call_id": "call_0", "content": json.dumps(search)},
    ]
    cases.append(agent_case("hand-multi-2", "hand", GH, msgs2, expect_call=True, expect_tools=["get_file"]))
    file_lines = "\n".join(f"{n}: {line}" for n, line in enumerate([
        "# Decision calls per turn. At about 2 s each, more would hold up the reply for",
        "# little gain while there's one agent (Agent Loop §4.2).",
        "MAX_DECISIONS = 3", "", "# What the model may choose: a registered agent, ask_user, or null.",
        "ACTIONS = (*AGENTS, \"ask_user\")"], start=46))
    msgs3 = msgs2 + [
        {"role": "assistant", "content": "", "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "get_file", "arguments": json.dumps({"repo": f"{OWNER}/virgil", "path": "backend/app/agents/orchestrator.py", "start_line": 40, "end_line": 60})}}]},
        {"role": "tool", "tool_call_id": "call_1", "content": json.dumps({"path": "backend/app/agents/orchestrator.py", "start_line": 46, "end_line": 51, "content": file_lines})},
    ]
    cases.append(agent_case("hand-multi-3", "hand", GH, msgs3, expect_call=False, expect_outcome="answered", expect_contains=["[[backend/app/agents/orchestrator.py:"]))
    # No tool: the page already read answers it; write findings with [n].
    page = {"cite_as": 1, "url": "https://www.postgresql.org/about/news/", "title": "PostgreSQL News",
            "text": "2026-11-13 PostgreSQL 18.1, 17.7, 16.11, 15.15, 14.20 and 13.23 Released! The PostgreSQL Global Development Group has released an update to all supported versions..."}
    msgs_web = web("What is the latest PostgreSQL minor release and when did it come out?") + [
        {"role": "assistant", "content": "", "tool_calls": [{"id": "call_0", "type": "function", "function": {"name": "fetch_page", "arguments": json.dumps({"url": "https://www.postgresql.org/about/news/"})}}]},
        {"role": "tool", "tool_call_id": "call_0", "content": json.dumps(page)},
    ]
    cases.append(agent_case("hand-direct-web", "hand", WEB, msgs_web, expect_call=False, expect_outcome="answered", expect_contains=["[1]", "18.1"]))

    # Decisions: stop when the evidence already answers; ask when nothing can be done.
    health = Findings(agent=SVC, results=[(ToolCall("get_service_health"), ToolResult(ok=True, content={"checks": {"llm": "ok", "postgres": "ok", "qdrant": "ok"}, "model": "Qwen3.6-35B-A3B", "context_size": 16384}))], outcome="answered")
    p = with_evidence(build_prompt(None, [Message(id=1, role="user", content="is everything up?")]), Evidence(findings=[health]))
    cases.append(decision_case("hand-stop", "hand", decision_messages(p, day), {None}, scored=True))
    p = build_prompt(None, [Message(id=1, role="user", content="fix it")])
    cases.append(decision_case("hand-ask", "hand", decision_messages(p, day), {ASK}, scored=True))
    p = build_prompt(None, [Message(id=1, role="user", content="Is Postgres up, and what's new in the latest Postgres release?")])
    cases.append(decision_case("hand-two-needs", "hand", decision_messages(p, day), {SVC, WEB}, scored=True))

    # Structured output with no grammar: only the prompt asks for JSON.
    schema1 = {"type": "object", "additionalProperties": False, "required": ["service", "status", "port"],
               "properties": {"service": {"type": "string"}, "status": {"enum": ["up", "down", "unknown"]}, "port": {"type": "integer"}}}
    schema2 = {"type": "object", "additionalProperties": False, "required": ["tasks"], "properties": {"tasks": {"type": "array", "minItems": 3, "items": {
        "type": "object", "additionalProperties": False, "required": ["title", "priority", "tags"],
        "properties": {"title": {"type": "string"}, "priority": {"enum": ["low", "medium", "high"]}, "tags": {"type": "array", "items": {"type": "string"}}}}}}}
    for cid, schema, task in (
        ("hand-json-flat", schema1, "Seafile answered on port 8082 a minute ago but the health check timed out just now."),
        ("hand-json-nested", schema2, "This week: renew the TLS cert before Friday (urgent, security), clean up old Docker images (whenever, maintenance), "
                                      "and write the Qwen4 report (soon, docs, models)."),
    ):
        cases.append({
            "id": cid, "kind": "json", "source": "hand", "schema": schema, "max_tokens": 400,
            "messages": [
                {"role": "system", "content": "Reply with only a JSON object that matches this JSON schema, nothing else:\n" + json.dumps(schema)},
                {"role": "user", "content": task},
            ],
        })
    # Image: read the error out of a screenshot.
    img = {"role": "user", "content": [{"type": "text", "text": "What's the exact error in this screenshot? Quote it."}, {"type": "image_url", "image_url": {"url": _screenshot()}}]}
    cases.append({"id": "hand-image-reply", "kind": "reply", "source": "hand", "max_tokens": 300, "expect_contains": ["out of memory"],
                  "messages": [{"role": "system", "content": "You are Virgil, a helpful assistant for a homelab. Be concise and direct."}, img]})
    cases.append(decision_case("hand-image-decision", "hand", decision_messages([{"role": "system", "content": build_prompt(None, [])[0]["content"]}, img], day),
                               {None}, scored=True, images=1))
    return cases


async def main() -> None:
    DATA.mkdir(exist_ok=True)
    cases = await real_cases() + routing_cases() + hand_cases()
    out = DATA / "cases.jsonl"
    out.write_text("".join(json.dumps(c, default=str) + "\n" for c in cases))
    counts = defaultdict(int)
    for c in cases:
        counts[(c["kind"], c["source"])] += 1
    for k, v in sorted(counts.items()):
        print(f"{k[0]:11} {k[1]:12} {v}")
    print(f"{len(cases)} cases → {out}")


if __name__ == "__main__":
    asyncio.run(main())
