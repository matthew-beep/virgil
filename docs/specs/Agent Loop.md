# Agent Loop

Nov 4, 2026 · @Matthew Herradura

Status: draft, nothing built. The first tool in §3 is a recommendation and isn't confirmed. Open items are in §7.
Roadmap: the loop from Phase 4, built with Phase 3's tools ahead of Phase 2. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: [Orchestrator](Orchestrator.md) (the form, `decision_log`, and the direction in §7), [Job Execution](Job%20Execution.md)
Related: [RAG](RAG.md), the `agents` repo (`docs/REGISTRY.md`)

The build plan for the first time a decision changes what a turn does. Orchestrator §7 holds the long-term direction; this doc is the smallest path to it.

## 1. Why this comes before RAG

Today the decision step costs about 5 s per message and can't change the reply. Making it act only needs one tool, and that tool doesn't have to be document search. A live tool needs no tables, embedding model or ingestion, so the loop can be proven on its own. [RAG](RAG.md) is planned in parallel and plugs in as another tool.

This reverses the roadmap's order. Phase 2 came first because it wraps working code, which was about low risk rather than a hard dependency.

## 2. The constraint: the backend runs on the Mac

The backend runs on a dev machine and reaches central over Tailscale ([Dev Machine Setup](../ops/Dev%20Machine%20Setup.md)). So `psutil` or `pynvml` inside a tool would report the Mac, not central, and Docker has no safe equivalent yet. Real infrastructure tools need something running on central (§5), which is why they're the second slice.

## 3. Slice 1: the loop, with one tool

**First tool: `get_service_health` (recommended).** It wraps the checks `GET /api/health` already runs for llama-server, Postgres and Qdrant (`app/api/health.py`), plus the model name and context size. It's live data the model can't guess, takes no arguments, and needs nothing deployed. It can't usefully report llama-server being down, since the decision call fails first, but Postgres and Qdrant work for testing.

```
"is qdrant up?"
  → round 1: form, next_action: get_service_health     row 1
  → the tool runs                                      tool.call event
  → round 2: form sees the result, next_action: null   row 2
  → reply: the same prompt, plus the result
```

### 3.1 What gets built

| Piece | Change |
|---|---|
| Tool registry | A plain dict: name, description, function. New `app/tools/`. No decorator yet (Orchestrator §9) |
| The form | `next_action` allows `ask_user`, null, or a tool name, with the schema built from the registry |
| Instructions | The Orchestrator §3.3 text, plus the tool list and the rule that current state always needs a tool (§7.4 there) |
| `decide()` | Takes the round number instead of writing `round=1`, and takes the evidence so far |
| The loop | In `run_turn`: decide, run the tool, decide again, then reply |
| Evidence | Tool results go at the end of the latest message, in both the decision and reply calls, to protect the prompt cache |
| Stream events | A new `tool_call` event, then regenerate the API types |
| The dropdown | Each step shows through the existing `decisions` list, plus the tool steps |

**No migration.** Each round is one row, and `job_id` with `round` is already unique. The tool choice is in the form's JSON.

**The form names the tool directly.** That's Orchestrator §7.5's option C, and with one tool and no arguments, options A, B and C barely differ. This slice adds no agent and no native tool calling. It doesn't settle §7.5, which is compared in §6 once a tool has arguments.

### 3.2 When the loop stops

| What happens | Result |
|---|---|
| `next_action` is null or `ask_user` | Reply |
| Round cap reached (3 for this slice; the spec's 6 would mean about 30 s of decision calls) | Reply, told that the work is incomplete. The `agents` repo goes silent here, which Orchestrator §10.4 says not to copy |
| The tool fails | The failure becomes the result, and the next decision can see it |
| A later decision call fails | Reply with the evidence so far |
| Stop is pressed | Cancelled like the rest of the job |

### 3.3 Simpler than Orchestrator §7.3, for now

- Round 2 sees the same prompt plus the evidence, not only the objective and evidence, and thinking stays off.
- No stall detection. The small cap covers it for one tool.
- No provenance tag. `get_service_health` would be `observed`, and the tag can arrive with the second kind of tool.

### 3.4 Exit check

"Is Qdrant up?" triggers the tool and gets an answer from its result, leaving 2 rows and a `tool.call` event. "What's the difference between TCP and UDP?" calls no tool and leaves 1 row. With Qdrant stopped, the reply says it's down.

## 4. Logging

Follows Orchestrator §7.6: a row is written before the tool runs, so a hung tool still leaves a record of what was chosen. The outcome (status, duration, error) goes in a `tool.call` event. `decision_log` says what the model chose, and the event log says what happened.

Where a full tool result is kept is still open (§7). `get_service_health`'s result is small enough not to force the answer.

## 5. Slice 2: real infrastructure on central

Adds `get_container_stats` and `get_host_metrics` from Phase 3, and needs a source on central:

| Option | How it works | Concern |
|---|---|---|
| Docker socket over the network | Direct Docker API | **Rejected:** effectively root on central |
| Read-only socket proxy | Limits the Docker API to reads | Containers only, no host or GPU numbers |
| Glances or similar | Existing tool with an HTTP API for host, containers and GPU | Another service to run, and its GPU support needs checking |
| A small service of our own | Exposes only what the tools need | More to write and maintain |

Each option gets the same treatment as the other central ports: bound to Tailscale, with UFW checked ([Security Cleanup](../ops/Security%20Cleanup.md)). What's already running on central hasn't been checked.

## 6. After that

Once a tool has real arguments, such as `get_container_stats(service)`, run the Orchestrator §7.5 comparison on these tools rather than `search_docs`. Agents only earn their place if the comparison or multi-step work like GitHub calls for them.

## 7. Open questions

- **First tool:** confirm `get_service_health`.
- **`ask_user`:** still only shown (Orchestrator §9). This slice doesn't change that.
- **Tool results:** where full results live, and the size limit (Orchestrator §7.6).
- **Delay:** a tool turn makes at least 3 model calls before the reply finishes. The dropdown needs to show progress while it runs.
- **Source on central:** §5.
