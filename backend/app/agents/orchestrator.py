"""The orchestrator: decide what the turn needs, send agents to find it out,
and hand the evidence to the reply.

Each decision is one model call that fills in a form. If the form names an
agent, the agent runs and its findings become evidence for the next decision
and for the reply. See docs/specs/"Agent Loop.md" §3-§4 and
docs/specs/Orchestrator.md §2-§5.

Little that goes wrong here can cost the reply: `decide` handles its own
failures and returns DecisionFailed, a tool failure is evidence, and a lost row
is only logged. The exception is a first decision that fails: with nothing
found, the turn ends with RoutingFailed instead of a reply that could read as
if the work was done (Bugs and Issues B17).
"""

import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Literal
from uuid import UUID

import httpx
import openai
from pydantic import ValidationError

from app import llm
from app.context import append_text
from app.config import get_settings
from app.agents import AGENTS, Agent, Findings, run_agent
from app.agents.diagrams import diagrams_agent_read_only
from app.agents.tasks import tasks_agent_read_only
from app.agents.citations import citations_block
from app.agents.excerpts import evidence_block
from app.agents.steps import Steps
from app.event_log import record_event
from app.events import Event, decision_event, status_event
from app.schemas import Decision

logger = logging.getLogger("virgil.decision")

# A form that hits this comes back as cut-off JSON, which fails validation.
# 800, not 400: Qwen4 writes longer `query` fields and 11% of its decisions hit
# 400 in the model-swap eval (evals/model_swap/REPORT.md). Qwen3.6's forms are
# shorter and only use what they need, so the higher cap costs it nothing.
MAX_TOKENS = 800

# Low, so the same message routes the same way. At the server's default (1.0)
# identical messages went to different agents (GitHub Agent §8, step 4).
TEMPERATURE = 0.2

# Decision calls per turn. At about 2 s each, more would hold up the reply for
# little gain while there's one agent (Agent Loop §4.2).
MAX_DECISIONS = 3

# What the model may choose: a registered agent, ask_user, or null.
ACTIONS = (*AGENTS, "ask_user")


class _Form(Decision):
    """The form as the model fills it in. Its JSON schema becomes llama-server's
    grammar, so next_action can only be a real agent: adding one to the registry
    is all it takes to make it choosable."""

    next_action: Literal[ACTIONS] | None
    # No default, so the schema requires it: the model always fills it in, with
    # null when there's no agent.
    query: str | None
    show: bool


# One line per registered agent: the orchestrator chooses from its description.
AGENT_LIST = "\n".join(f"- {agent.name}: {agent.description}" for agent in AGENTS.values())

# Goes at the end of the latest message, after any evidence, so the decision and
# reply prompts match up to there and the reply can reuse the prompt cache
# (Orchestrator §3.2). The agent list only changes on restart, so it doesn't
# break the cache between turns.
INSTRUCTIONS = f"""

---
Today is {{date}}. Decide the next step for this turn. Don't answer the user here.

Agents you can send work to:
{AGENT_LIST}

Fill in:
- objective: what the user wants, in one line.
- known: facts the user stated or tools returned. Not your general
  knowledge, not who you are, and not a restatement of the request.
- unknown: facts you'd have to ask for or look up to answer well. If you
  already know it, it isn't unknown. Don't list things that wouldn't
  change the answer, or questions about your own abilities.
- next_action: an agent's name if you need something it can find out.
  "ask_user" only if you can't give a useful answer without something
  only the user can tell you. Otherwise null.
- query: when next_action is an agent, what to ask it, as one standalone
  request. The agent can't see this conversation: name the repo (as
  owner/name), branch, file, function, service or date range, and say what
  you need. Otherwise null.
- confidence: 0 to 1, how sure you are that you can answer well with what
  you have now. Use under 0.7 if the request is ambiguous or you're
  missing something you need.
- show: true only if the user asked to see or open something ("show me
  D-2", "open my tasks", "draw a diagram of X"). Asking about it isn't
  asking to see it: "what's in D-2?" is false. Otherwise false.

Rules:
- Current state (is it up, is it running, what's loaded) always needs an
  agent. Never answer that from memory or from earlier in the conversation.
- If the evidence above already answers it, choose null: don't send an
  agent for something it has already found out this turn.
- How Virgil itself works (a feature, a file, how something is built) is
  a question about its code, in the repo {{owner}}/virgil: ask
  github_agent. Never answer it from memory or from earlier in the
  conversation; the code changes.
- What Virgil itself did or what went wrong (its logs, errors,
  tracebacks, a past turn: which agent it chose and why, what failed,
  why it was slow) needs observability_agent. In the query, say which
  turn ("the turn before this one", "the last turn that failed") or
  which time range. Whether a service is up right now is
  services_agent's; how the code works is github_agent's.
- A detail of an image the user sent (text, a number, a label, a model,
  a date, something in it), when the image is marked "not shown" and
  neither the conversation nor what's Known about it says it: ask
  vision_agent, naming the image's id (img_…). The image is the source,
  so this comes before the web rule below: a version, model or date
  printed on the user's image is read from the image, not looked up.
  When the question compares or covers two images, name both ids in the
  one query.
- Anything that may have changed since you were trained (news, releases,
  versions, prices, current docs) needs web_search_agent. Never answer it
  from memory.
- General knowledge questions need no agent."""


@dataclass
class Evidence:
    """What the turn's agents found. Lives only for the turn: the tool rows in
    decision_log hold the same results."""

    findings: list[Findings] = field(default_factory=list)
    # The decision cap was reached while an agent was still wanted.
    incomplete: bool = False
    # All decision calls together: how long the reply waited to start.
    decision_ms: int = 0
    # Set when a decision chose ask_user: what it still needs from the user.
    ask_user: list[str] | None = None
    # Cited excerpts left out of the reply's prompt for room (fit_evidence).
    # The user still sees them under the reply.
    excerpts_left_out: int = 0
    # A decision after the first failed: the reply has the findings so far,
    # and nothing more was done (gather_evidence).
    stopped_early: bool = False

    def text(self) -> str:
        """The evidence as the model reads it, or "" if there is none."""
        if not self.findings and self.ask_user is None:
            return ""
        lines = ["", "", "---"]
        if self.findings:
            lines.append("Evidence gathered this turn, live from Virgil's tools:")
        for findings in self.findings:
            if findings.text is not None:
                # A model-loop agent summarized its own results: its findings
                # are the evidence, not the raw results (those stay in the tool
                # rows), with the exact code they cite (excerpts.py).
                note = "" if findings.complete else " (incomplete)"
                if findings.outcome == "partial":
                    note += " (only part of the question)"
                elif findings.outcome == "not_found":
                    note += " (didn't find what was asked for)"
                lines.append(f"- {findings.agent} found{note}:\n{findings.text}")
                if block := evidence_block(findings.excerpts):
                    lines.append(block)
                if block := citations_block(findings.citations):
                    lines.append(block)
                continue
            for call, result in findings.results:
                if result.ok:
                    lines.append(f"- {findings.agent} ran {call.name}: {json.dumps(result.content, default=str)}")
                else:
                    lines.append(f"- {findings.agent} ran {call.name}, which failed: {result.error}")
        if self.excerpts_left_out:
            lines.append(
                f"{self.excerpts_left_out} more cited code excerpt(s) are shown to the user under your "
                "reply but left out here for room: refer to them by path and line numbers only."
            )
        if self.incomplete:
            lines.append("The step limit was reached before the work was finished. Say so if it matters.")
        if self.stopped_early:
            lines.append(
                "Virgil stopped after the steps above: the next step failed, so nothing more was "
                "looked up or changed. Say what was done and what wasn't."
            )
        if self.ask_user is not None:
            # Without this the reply never learns it was meant to ask (Bugs and Issues B8).
            lines.append("You need more from the user to answer this well. Ask them, briefly and specifically.")
            if self.ask_user:
                lines.append("What's missing:")
                lines.extend(f"- {item}" for item in self.ask_user)
        return "\n".join(lines)


def with_evidence(prompt: list[dict], evidence: Evidence) -> list[dict]:
    """The prompt with the evidence at the end of the latest message. `prompt`
    isn't changed."""
    text = evidence.text()
    if not text:
        return prompt
    # The latest message may carry images (a list of parts): append_text puts
    # the evidence in its text part.
    return [*prompt[:-1], append_text(prompt[-1], text)]


@dataclass
class Fitted:
    """The reply's prompt with the evidence, made to fit (fit_evidence)."""

    prompt: list[dict]
    # Its exact size, or None if it couldn't be counted.
    tokens: int | None
    excerpts_cut: int = 0
    messages_dropped: int = 0


async def fit_evidence(prompt: list[dict], evidence: Evidence, think: bool, n_ctx: int) -> Fitted:
    """`prompt` with the evidence, kept under n_ctx less thinking_answer_allowance
    so the reply has room to answer (Bugs and Issues: evidence past n_ctx).

    The history was already kept under the cap before the agents ran; the
    evidence can take the rest. When it takes too much, cited code excerpts go
    first, largest first: the user still sees them, and the findings name their
    paths and lines. Then, as a last resort, the oldest messages, as drop_oldest
    does. The findings text is never cut. Cutting at the end keeps the prompt
    cache the decision calls built. Uncounted (llama-server unreachable): as is.
    """
    limit = n_ctx - get_settings().thinking_answer_allowance
    full = with_evidence(prompt, evidence)
    try:
        tokens = await llm.count_prompt(full, think)
        if tokens <= limit:
            return Fitted(full, tokens)

        # Each excerpt by its size, largest first. Sized one at a time, so an
        # estimate; the prompt itself is always counted exactly.
        sized = []
        for i, findings in enumerate(evidence.findings):
            for j, excerpt in enumerate(findings.excerpts):
                sized.append((await llm.count_text(evidence_block([excerpt])), i, j))
        sized.sort(key=lambda s: s[0], reverse=True)
        cut: set[tuple[int, int]] = set()
        while tokens > limit and sized:
            over = tokens - limit
            while sized and over > 0:
                size, i, j = sized.pop(0)
                cut.add((i, j))
                over -= size
            evidence = _without(evidence, cut)
            full = with_evidence(prompt, evidence)
            tokens = await llm.count_prompt(full, think)

        dropped = 0
        while tokens > limit and len(prompt) > 2:
            prompt = [prompt[0], *prompt[2:]]
            dropped += 1
            full = with_evidence(prompt, evidence)
            tokens = await llm.count_prompt(full, think)
    except httpx.HTTPError:
        logger.warning("couldn't count the prompt with evidence", exc_info=True)
        return Fitted(with_evidence(prompt, evidence), None)
    return Fitted(full, tokens, len(cut), dropped)


def _without(evidence: Evidence, cut: set[tuple[int, int]]) -> Evidence:
    """The evidence less these excerpts, by (findings index, excerpt index)."""
    findings = [
        replace(f, excerpts=[e for j, e in enumerate(f.excerpts) if (i, j) not in cut])
        for i, f in enumerate(evidence.findings)
    ]
    return replace(evidence, findings=findings, excerpts_left_out=len(cut))


async def gather_evidence(
    prompt: list[dict],
    evidence: Evidence,
    *,
    job_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
    message_id: int,
) -> AsyncIterator[Event]:
    """The orchestrator loop: decide, run the chosen agent, decide again with what
    it found, until a decision chooses no agent or MAX_DECISIONS is reached.

    Fills in `evidence` as it goes and yields the turn's events. Each step is
    saved as it happens, the decision before its agent runs (Agent Loop §5),
    so a hung tool still leaves a record of what was chosen.
    """
    steps = Steps(job_id, user_id, conversation_id, message_id)
    # Agents run so far this turn, for agent_for.
    ran: list[str] = []
    for n in range(1, MAX_DECISIONS + 1):
        yield status_event("Deciding…")
        decided = await decide(with_evidence(prompt, evidence), user_id=user_id, conversation_id=conversation_id)
        if isinstance(decided, DecisionFailed):
            if not ran:
                # Nothing to reply from: an error can't be read as "done".
                raise RoutingFailed(decided.reason)
            # An agent already ran, maybe changing something: the reply has its
            # findings, where an error would hide the change.
            evidence.stopped_early = True
            return
        evidence.decision_ms += decided.latency_ms
        await steps.save({"kind": "decision", **decided.decision.model_dump()}, decided.latency_ms)
        yield decision_event(decided.decision, decided.latency_ms)

        action = decided.decision.next_action
        if action == "ask_user":
            evidence.ask_user = decided.decision.unknown
            return
        if action is None:
            return
        yield status_event(f"{action} running…")
        # The objective stands in if the model left query empty.
        query = decided.decision.query or decided.decision.objective
        agent = agent_for(action, ran)
        ran.append(action)
        async for item in run_agent(agent, query, steps):
            if isinstance(item, Findings):
                evidence.findings.append(item)
            else:
                # A tool_call event: straight to the stream.
                yield item
        if evidence.findings[-1].answered:
            # The agent finished and says it answered: deciding again almost
            # always chose null, at 2-4 s (GitHub Agent §5.2). Partial, not
            # found or unfinished still get a decision, where trying something
            # else or ask_user helps.
            return
        if n == MAX_DECISIONS:
            # Its agent ran, but no decision will look at the result.
            evidence.incomplete = True


def agent_for(action: str, ran: list[str]) -> Agent:
    """The agent to run for this decision. An agent that can write loses its
    write tools once any other agent has run in the turn: what that agent
    brought in (a page, a file, an image) mustn't lead to a change in the same
    turn (agents/"Tasks Agent.md" §5, rule 2; agents/"Diagrams Agent.md")."""
    read_only = _READ_ONLY.get(action)
    if read_only is not None and any(name != action for name in ran):
        return read_only
    return AGENTS[action]


# Each agent that can write, and the same agent with only its read tools.
_READ_ONLY = {"tasks_agent": tasks_agent_read_only, "diagrams_agent": diagrams_agent_read_only}


@dataclass
class Decided:
    decision: Decision
    latency_ms: int


@dataclass
class DecisionFailed:
    """Why a decision call gave no decision, in plain words: the user may see it."""

    reason: str


class RoutingFailed(Exception):
    """The first decision failed, before any agent ran. run_turn ends the turn
    with an error instead of a reply: a reply with nothing to go on read as if
    the work was done (Bugs and Issues B17)."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


async def decide(prompt: list[dict], *, user_id: UUID, conversation_id: UUID) -> Decided | DecisionFailed:
    """Fill in the form for this prompt, which already carries any evidence.
    `prompt` isn't changed. DecisionFailed if the call failed or the form
    didn't parse.
    Saving it is the caller's job.

    Stop, the deadline and shutdown still pass through: cancellation isn't an
    Exception, and it cuts the turn short here like anywhere else.
    """
    ids = {"user_id": user_id, "conversation_id": conversation_id}
    last = prompt[-1]
    # The date, so "latest" and "this week" aren't read as the training cutoff.
    instructions = INSTRUCTIONS.replace("{date}", date.today().isoformat()).replace(
        "{owner}", get_settings().github_default_owner
    )
    messages = [*prompt[:-1], append_text(last, instructions)]

    start = time.perf_counter()
    try:
        raw, timings = await llm.complete_json(messages, _Form.model_json_schema(), MAX_TOKENS, TEMPERATURE)
    except openai.APIError as exc:
        logger.warning("decision call failed: %s", exc)
        error = {"error_type": type(exc).__name__, "error": str(exc)}
        record_event("llm.call", "error", **ids, name="decision", status="error", total_ms=_ms_since(start), **error)
        record_event("decision.failed", "warning", **ids, **error)
        return DecisionFailed("the model server didn't answer")
    latency_ms = _ms_since(start)
    timings = timings or {}
    logger.info("decision form=%s", raw)
    record_event(
        "llm.call",
        **ids,
        name="decision",
        status="ok",
        total_ms=latency_ms,
        prompt_n=timings.get("prompt_n"),
        cache_n=timings.get("cache_n"),
        gen_tokens=timings.get("predicted_n"),
    )

    try:
        decision = _Form.model_validate_json(raw)
    except ValidationError as exc:
        # Output that reached the cap stops mid-field, so the JSON is cut off.
        cut_off = (timings.get("predicted_n") or 0) >= MAX_TOKENS
        logger.warning("decision form didn't parse: %s", exc)
        record_event(
            "decision.failed", "warning", **ids,
            error_type="ValidationError", error=str(exc), raw=raw[:500], cut_off=cut_off,
        )
        return DecisionFailed(
            "the request was too long to route in one go" if cut_off else "the routing answer wasn't valid"
        )

    record_event(
        "decision.made", **ids, next_action=decision.next_action, confidence=decision.confidence, latency_ms=latency_ms
    )
    return Decided(decision, latency_ms)


def _ms_since(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
