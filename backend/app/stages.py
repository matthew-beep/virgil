"""A turn as stages: each decision, each agent run, the reply, in order, with
the model and tool calls that belong to each. Built from the turn's events
alone (`llm.call`, `tool.call`, `decision.*`, `reply.*`), which say who made
every call and how long it took. See docs/specs/Monitor.md §9.1.

Pure: no database. The callers load the events.
"""

from datetime import datetime
from typing import Any

from app.models import Job, LogEvent

# llm.call names that aren't an agent's.
DECISION = "decision"
REPLY = "chat_reply"
SUMMARY = "summarize"
# After the turn, and not part of answering it.
SKIPPED_CALLS = frozenset({"title"})
# The reply's own events, besides its llm.call. Any of them ends the reply.
REPLY_ENDS = frozenset({"reply.saved", "reply.empty", "reply.cut_short", "reply.save_failed"})
# A tool call the agent asked for but that wasn't run: more calls in one step
# than allowed (app/agents/base.py). The agent is told to ask again; not a failure.
REFUSED = "Not run:"


def build_stages(job: Job, events: list[LogEvent], now: datetime) -> list[dict[str, Any]]:
    """The job's stages, oldest first. `events` may include ones without the
    job's id (the starting request's); they're ignored. Times are ms from the
    job's start. `now` sizes a stage still running."""
    zero = job.created_at

    def ms(at: datetime) -> int:
        return max(0, round((at - zero).total_seconds() * 1000))

    stages: list[dict[str, Any]] = []

    def last(kind: str | None = None, name: str | None = None) -> dict[str, Any] | None:
        if not stages:
            return None
        stage = stages[-1]
        if (kind and stage["kind"] != kind) or (name and stage["name"] != name):
            return None
        return stage

    def open_stage(kind: str, name: str, start: int) -> dict[str, Any]:
        stage = {
            "kind": kind, "name": name, "start_ms": start, "end_ms": start, "status": "ok", "done": False,
            "next_action": None, "confidence": None, "items": [],
        }
        stages.append(stage)
        return stage

    def previous_end() -> int:
        return stages[-1]["end_ms"] if stages else 0

    for event in sorted(events, key=lambda e: (e.at, e.id)):
        if event.job_id != job.id:
            continue
        data = event.data or {}
        end = ms(event.at)
        kind = event.kind

        if kind == "llm.call":
            name = data.get("name") or ""
            if name in SKIPPED_CALLS:
                continue
            took = data.get("total_ms")
            start = end - took if isinstance(took, int) else previous_end()
            ok = data.get("status") != "error"
            item = {
                "kind": "llm", "name": name, "end_ms": end, "ms": took if isinstance(took, int) else None,
                "status": "ok" if ok else "error", "error": data.get("error"), "data": data,
            }
            if name == DECISION:
                stage = open_stage("decision", DECISION, start)
                if not ok:
                    stage["status"], stage["done"] = "error", True
            elif name == REPLY:
                stage = last("reply") or open_stage("reply", REPLY, start)
                stage["start_ms"] = min(stage["start_ms"], start)
                if not ok:
                    stage["status"], stage["done"] = "error", True
            elif name == SUMMARY:
                stage = open_stage("summary", SUMMARY, start)
                stage["done"] = True
                if not ok:
                    stage["status"] = "error"
            else:
                # An agent's model call. A new run of it after anything else is a new stage.
                stage = last("agent", name)
                if stage is None or stage["done"]:
                    stage = open_stage("agent", name, start)
                # No tools asked for: the agent has written its findings.
                if not ok or not data.get("tool_calls"):
                    stage["done"] = True
                if not ok:
                    stage["status"] = "error"
            _add(stage, item)

        elif kind == "tool.call":
            agent = data.get("agent") or ""
            stage = last("agent", agent) or open_stage("agent", agent, end - (data.get("latency_ms") or 0))
            error = data.get("error")
            refused = not data.get("ok") and isinstance(error, str) and error.startswith(REFUSED)
            _add(stage, {
                "kind": "tool", "name": data.get("name") or "", "end_ms": end, "ms": data.get("latency_ms"),
                "status": "ok" if data.get("ok") else ("skipped" if refused else "error"),
                "error": error, "data": data,
            })

        elif kind == "decision.made":
            stage = last("decision")
            if stage is not None:
                stage["next_action"] = data.get("next_action")
                stage["confidence"] = data.get("confidence")
                stage["done"] = True

        elif kind == "decision.failed":
            stage = last("decision")
            if stage is not None:
                stage["status"], stage["done"] = "error", True

        elif kind == "llm.first_token" and data.get("name") == REPLY:
            stage = last("reply") or open_stage("reply", REPLY, previous_end())
            stage["end_ms"] = max(stage["end_ms"], end)

        elif kind in REPLY_ENDS:
            stage = last("reply") or open_stage("reply", REPLY, previous_end())
            _add(stage, {
                "kind": "event", "name": kind, "end_ms": end, "ms": None,
                "status": "ok" if kind == "reply.saved" else "error", "error": data.get("error"), "data": data,
            })
            stage["done"] = True
            if kind == "reply.cut_short" and data.get("why") == "stopped":
                # You pressed stop: the part that arrived was kept.
                stage["status"] = "cancelled"
            elif kind != "reply.saved":
                stage["status"] = "error"

    # While running: after a decision, what it chose is under way before any of
    # its events arrive. After a failed one, the reply goes ahead with what was found.
    if job.status == "running" and (stage := last("decision")) and stage["done"]:
        action = stage["next_action"] if stage["status"] == "ok" else None
        if action in (None, "ask_user"):
            open_stage("reply", REPLY, stage["end_ms"])
        else:
            open_stage("agent", action, stage["end_ms"])

    # The last stage, if it never finished, ended the way the job did.
    if stages and not stages[-1]["done"]:
        stage = stages[-1]
        if job.status == "running":
            stage["status"] = "running"
            stage["end_ms"] = max(stage["end_ms"], ms(now))
        elif job.status in ("cancelled", "error"):
            stage["status"] = job.status

    return [_finish(n, stage) for n, stage in enumerate(stages, 1)]


def _add(stage: dict[str, Any], item: dict[str, Any]) -> None:
    stage["items"].append(item)
    stage["end_ms"] = max(stage["end_ms"], item["end_ms"])


def _finish(n: int, stage: dict[str, Any]) -> dict[str, Any]:
    items = stage["items"]
    return {
        "n": n,
        "kind": stage["kind"],
        "name": stage["name"],
        "start_ms": stage["start_ms"],
        "ms": stage["end_ms"] - stage["start_ms"],
        "status": stage["status"],
        "next_action": stage["next_action"],
        "confidence": stage["confidence"],
        "llm_calls": sum(1 for i in items if i["kind"] == "llm"),
        "tool_calls": sum(1 for i in items if i["kind"] == "tool" and i["status"] != "skipped"),
        "failed": sum(1 for i in items if i["kind"] in ("llm", "tool") and i["status"] == "error"),
        "skipped": sum(1 for i in items if i["status"] == "skipped"),
        "items": items,
    }


def slim(stage: dict[str, Any]) -> dict[str, Any]:
    """A stage for a list of turns: enough to draw its bar, with where its
    calls failed."""
    return {
        "kind": stage["kind"],
        "name": stage["name"],
        "start_ms": stage["start_ms"],
        "ms": stage["ms"],
        "status": stage["status"],
        "next_action": stage["next_action"],
        "tool_calls": stage["tool_calls"],
        "fail_ms": [i["end_ms"] for i in stage["items"] if i["kind"] in ("llm", "tool") and i["status"] == "error"],
    }
