# Agent Loop

Nov 4, 2026 · @Matthew Herradura

Status: draft, nothing built. The first tool is `get_service_health`, chosen Nov 4, 2026. Open items are in §8.
Roadmap: the loop from Phase 4, built with Phase 3's tools ahead of Phase 2. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: [Orchestrator](Orchestrator.md) (the form, `decision_log`, and the direction in §7), [Job Execution](Job%20Execution.md)
Related: [RAG](RAG.md), the `agents` repo (`docs/REGISTRY.md`)

The build plan for the first time a decision changes what a turn does. Orchestrator §7 holds the long-term direction; this doc is the smallest path to it.

## 1. Why this comes before RAG

Today the decision step costs about 5 s per message and can't change the reply. Making it act only needs one tool, and that tool doesn't have to be document search. A live tool needs no tables, embedding model or ingestion, so the loop can be proven on its own. [RAG](RAG.md) is planned in parallel and plugs in as another tool.

This reverses the roadmap's order. Phase 2 came first because it wraps working code, which was about low risk rather than a hard dependency.

## 2. The constraint: the backend runs on the Mac

The backend runs on a dev machine and reaches central over Tailscale ([Dev Machine Setup](../ops/Dev%20Machine%20Setup.md)). So `psutil` or `pynvml` inside a tool would report the Mac, not central, and Docker has no safe equivalent yet. Real infrastructure tools need something running on central (§6), which is why they're the second slice.

## 3. The general design

No framework, and none needed to have one design: **every agent runs through the same loop and writes the same kind of step, so whatever reads a turn never needs to know which agent ran.**

### 3.1 Definitions

```python
Tool:        name, description, args_schema, mutating, provenance, run(args) -> ToolResult
ToolResult:  ok, content, error
Agent:       name, description, instructions, tools, max_steps

run_agent(agent, input, turn) -> yields events, returns findings
```

```
run_agent:
  repeat up to max_steps:
    the model chooses   → save a step, yield an event
    nothing to run?     → return its findings
    run the tool        → save a step, yield an event, add the result to the evidence
  hit the cap           → return findings marked incomplete
```

- **The orchestrator is an agent**, and goes through `run_agent` like any other.
- **Sub-agents are optional.** An agent can be listed among another agent's tools, so moving from direct tools to two layers adds an entry, not new code.
- **A new capability is a new definition.** Adding one shouldn't touch the loop.
- **The reply stays separate.** `run_turn` runs the orchestrator, then streams the final reply from the evidence.

### 3.2 When an agent returns no tool call

This is how an agent normally finishes: no tool request means it's done, and its text is its findings. The same goes for the orchestrator's form with `next_action: null`. So it isn't an error, and it's saved as a `decision` step like any other.

It can also go wrong:

| Case | What happens |
|---|---|
| It should have called a tool, and answered from memory instead | Nothing can detect this in general. For a question about current state, findings with no tool step behind them are unverified, and shouldn't be presented as live data. The step log shows this after the fact |
| Empty output, or cut off by the token limit | Treated as a failed step. The caller sees the failure as evidence, and the turn goes on |

### 3.3 Steps

**One row in `decision_log` for each thing that happens in a turn.** Only two things can happen: a model call decides something, or a tool runs. The reply isn't a step, since it's already in `messages`.

No migration. The table stays as it is:

| Column | In a step |
|---|---|
| `job_id`, `user_id`, `conversation_id`, `message_id`, `created_at` | Which turn and conversation |
| `round` | The step's order within the turn. A tool run takes the next number too, so `job_id` with `round` stays unique |
| `decision` | The step itself, as JSON |
| `latency_ms` | How long it took |

Inside the JSON, `kind` says which kind of step it is:

```json
{ "kind": "decision", "objective": "check Qdrant", "known": [], "unknown": [], "next_action": "get_service_health", "confidence": 0.9 }
```
```json
{ "kind": "tool", "name": "get_service_health", "ok": true, "result": { "qdrant": "ok" } }
```

- **Our code adds `kind` when saving.** It isn't part of the form, so the model doesn't fill it in.
- **A missing `kind` means `decision`.** Rows from before this keep working, and don't need changing.
- **Agent rows** add `"agent": "infra_agent"` to the JSON. No `agent` means the orchestrator.
- **Tool results are trimmed** to a size limit before saving (§8).
- **Real columns can come later**, each in its own small migration, if something needs them. Renaming `round` and `decision` is only tidying, and can wait with them.

### 3.4 Reading a turn

The live stream and the saved rows use the same shape, so there's one renderer per `kind`, and an unknown `kind` is skipped rather than breaking the page. `GET /api/conversations/{id}` already returns a reply's rows from its newest turn, in order (Orchestrator §4.1). Debugging and later pattern mining read the same rows.

## 4. Slice 1: the loop, with one tool

**First tool: `get_service_health`.** It wraps the checks `GET /api/health` already runs for llama-server, Postgres and Qdrant (`app/api/health.py`), plus the model name and context size. It's live data the model can't guess, takes no arguments, and needs nothing deployed. It can't usefully report llama-server being down, since the decision call fails first, but Postgres and Qdrant work for testing.

```
"is qdrant up?"
  → form, next_action: get_service_health     row 1, kind decision
  → the tool runs                             row 2, kind tool
  → form sees the result, next_action: null   row 3, kind decision
  → reply: the same prompt, plus the result
```

### 4.1 What gets built

| Piece | Change |
|---|---|
| Tool registry | A plain dict: name, description, function. New `app/tools/`. No decorator yet (Orchestrator §9) |
| The form | `next_action` allows `ask_user`, null, or a tool name, with the schema built from the registry |
| Instructions | The Orchestrator §3.3 text, plus the tool list and the rule that current state always needs a tool (§7.4 there) |
| `decide()` | Takes the step number instead of writing `round=1`, takes the evidence so far, and saves `kind` |
| The loop | `run_agent`, called from `run_turn`, then the reply |
| Evidence | Tool results go at the end of the latest message, in both the decision and reply calls, to protect the prompt cache |
| Stream events | A new `tool_call` event, then regenerate the API types |
| The dropdown | Each step shows through the existing `decisions` list, rendered by `kind` |

**The form names the tool directly.** That's Orchestrator §7.5's option C, and with one tool and no arguments, options A, B and C barely differ. This slice adds no agent and no native tool calling. It doesn't settle §7.5, which is compared in §7 once a tool has arguments.

### 4.2 When the loop stops

| What happens | Result |
|---|---|
| `next_action` is null or `ask_user` | Reply |
| Round cap reached (3 for this slice; the spec's 6 would mean about 30 s of decision calls) | Reply, told that the work is incomplete. The `agents` repo goes silent here, which Orchestrator §10.4 says not to copy |
| The tool fails | The failure becomes the result, and the next decision can see it |
| A later decision call fails | Reply with the evidence so far |
| Stop is pressed | Cancelled like the rest of the job |

### 4.3 Simpler than Orchestrator §7.3, for now

- Round 2 sees the same prompt plus the evidence, not only the objective and evidence, and thinking stays off.
- No stall detection. The small cap covers it for one tool.
- No provenance tag. `get_service_health` would be `observed`, and the tag can arrive with the second kind of tool.

### 4.4 Exit check

"Is Qdrant up?" triggers the tool and gets an answer from its result, leaving 3 rows and a `tool.call` event. "What's the difference between TCP and UDP?" calls no tool and leaves 1 row. With Qdrant stopped, the reply says it's down.

## 5. Logging

Follows Orchestrator §7.6: the decision's row is written before the tool runs, so a hung tool still leaves a record of what was chosen. The tool's outcome then gets its own row (§3.3), because the dropdown reads it back and the event log is best-effort. A `tool.call` event is still recorded, like `llm.call`, for tracing.

## 6. Slice 2: real infrastructure on central

Adds `get_container_stats` and `get_host_metrics` from Phase 3, and needs a source on central:

| Option | How it works | Concern |
|---|---|---|
| Docker socket over the network | Direct Docker API | **Rejected:** effectively root on central |
| Read-only socket proxy | Limits the Docker API to reads | Containers only, no host or GPU numbers |
| Glances or similar | Existing tool with an HTTP API for host, containers and GPU | Another service to run, and its GPU support needs checking |
| A small service of our own | Exposes only what the tools need | More to write and maintain |

Each option gets the same treatment as the other central ports: bound to Tailscale, with UFW checked ([Security Cleanup](../ops/Security%20Cleanup.md)). What's already running on central hasn't been checked.

## 7. After that

Once a tool has real arguments, such as `get_container_stats(service)`, run the Orchestrator §7.5 comparison on these tools rather than `search_docs`. Agents only earn their place if the comparison or multi-step work like GitHub calls for them.

## 8. Open questions

- **`ask_user`:** still only shown (Orchestrator §9). This slice doesn't change that.
- **Tool results:** the size limit, and whether a full result is ever worth keeping. `get_service_health`'s is small enough not to force the answer.
- **Delay:** a tool turn makes at least 3 model calls before the reply finishes. The dropdown needs to show progress while it runs.
- **Source on central:** §6.
