"""Stream event protocol between the backend and its clients.

GET /api/jobs/{id}/stream is SSE (`emit_sse`). Each event dict has a "type",
sent as the SSE event name; the rest is the data. A chat reply's stream is:
zero or more `status` / `decision` / `agent_decision` / `tool_call` / `thinking` / `token` events, then exactly one `done`,
`error` or `cancelled`, then `end`. See docs/specs/"Job Execution.md" §6.

`done` means the reply is saved: unlock send and refetch it. `end` comes after
any follow-up work (a new conversation's title): refetch the conversation list
and stop reading.

`decision`, `agent_decision` and `tool_call` are the turn's steps as they happen, the same as its
decision_log rows: a client renders both the same way (docs/specs/"Agent Loop.md"
§3.7).
"""

import json
from typing import Any, Literal, Required, TypedDict

from app.schemas import Decision


class StatusEvent(TypedDict):
    # What the job is doing besides generating, e.g. "Summarizing conversation…".
    # Shown until the next status, the reply's first chunk, or the terminal event.
    type: Literal["status"]
    message: str


class DecisionEvent(TypedDict):
    # The form from the turn's decision call, also saved in decision_log. After a
    # reload it comes from there instead (MessageOut.decisions).
    type: Literal["decision"]
    decision: Decision
    latency_ms: int


class AgentDecisionEvent(TypedDict):
    # A model-loop agent's own decision, as its decision_log row: `calls` it asked
    # for, or its `findings` with `outcome` and the `excerpts` and `citations` it
    # cites. After a reload it comes from there instead (MessageOut.decisions).
    type: Literal["agent_decision"]
    decision: dict[str, Any]
    latency_ms: int


class ToolCallEvent(TypedDict):
    # A tool an agent ran, sent once it finished: the same step as its decision_log
    # row (kind "tool"). After a reload it comes from there instead.
    type: Literal["tool_call"]
    agent: str
    name: str
    args: dict[str, Any]
    # The tool ran; not whether what it checked is healthy (app/tools/base.py).
    ok: bool
    result: dict[str, Any] | None
    error: str | None
    latency_ms: int


class ThinkingEvent(TypedDict):
    # A chunk of the model's reasoning (thinking mode only). Not part of the answer.
    type: Literal["thinking"]
    content: str


class TokenEvent(TypedDict):
    # A chunk of the answer itself.
    type: Literal["token"]
    content: str


class DoneEvent(TypedDict, total=False):
    # Always last on success. Stats come from llama-server's `timings` block;
    # any field can be missing if the server didn't report it — except `type`.
    type: Required[Literal["done"]]
    finish_reason: str  # "stop" = natural end, "length" = ran out of context
    ctx_used: int  # tokens now occupying the context window (history + reply)
    ctx_max: int  # the server's context size (-c)
    ttft_ms: int  # request start -> first thinking/token chunk
    total_ms: int  # the reply call only; the decision call is decision_ms
    decision_ms: int  # the turn's decision call. Absent if it failed
    prompt_tokens: int  # prompt tokens actually processed (cache hits excluded)
    prompt_per_sec: float
    gen_tokens: int
    gen_per_sec: float
    # Oldest messages left out of the prompt because summarizing failed. Absent
    # when none were.
    dropped_messages: int


class ErrorEvent(TypedDict):
    # Terminal: the stream ends after this. `message` is safe to show the user.
    type: Literal["error"]
    message: str


class CancelledEvent(TypedDict):
    # Terminal: the job was stopped on request (roadmap 1b step 4).
    type: Literal["cancelled"]


class EndEvent(TypedDict):
    # Always last, after the terminal event and any follow-up work. No id.
    type: Literal["end"]


Event = (
    StatusEvent
    | DecisionEvent
    | AgentDecisionEvent
    | ToolCallEvent
    | ThinkingEvent
    | TokenEvent
    | DoneEvent
    | ErrorEvent
    | CancelledEvent
    | EndEvent
)


def emit_sse(event_id: int | None, event: dict) -> str:
    """Serialize one watched event as an SSE message.

    The id is the log position a reconnect resumes from (Last-Event-ID); `end`
    has none. A keepalive is an SSE comment, which clients ignore.
    """
    if event["type"] == "ping":
        return ": ping\n\n"
    lines = [] if event_id is None else [f"id: {event_id}"]
    lines.append(f"event: {event['type']}")
    lines.append(f"data: {json.dumps({k: v for k, v in event.items() if k != 'type'}, default=str)}")
    return "\n".join(lines) + "\n\n"


def status_event(message: str) -> StatusEvent:
    return {"type": "status", "message": message}


def decision_event(decision: Decision, latency_ms: int) -> DecisionEvent:
    # The dump is what goes in the job's log and out as JSON.
    return {"type": "decision", "decision": decision.model_dump(), "latency_ms": latency_ms}


def agent_decision_event(step: dict[str, Any], latency_ms: int) -> AgentDecisionEvent:
    return {"type": "agent_decision", "decision": step, "latency_ms": latency_ms}


def tool_call_event(step: dict[str, Any], latency_ms: int) -> ToolCallEvent:
    # `step` is the tool row as saved; the event carries the same fields.
    return {
        "type": "tool_call",
        "agent": step["agent"],
        "name": step["name"],
        "args": step["args"],
        "ok": step["ok"],
        "result": step["result"],
        "error": step["error"],
        "latency_ms": latency_ms,
    }


def thinking_event(content: str) -> ThinkingEvent:
    return {"type": "thinking", "content": content}


def token_event(content: str) -> TokenEvent:
    return {"type": "token", "content": content}


def error_event(message: str) -> ErrorEvent:
    return {"type": "error", "message": message}
