# Agent Loop

Nov 4, 2026 · @Matthew Herradura

Status: slices 1–2 built. Slice 1 (§4: the loop, `services_agent`, `get_service_health`) Nov 6, 2026; slice 2, the first model-loop agent, is the [GitHub Agent](agents/GitHub%20Agent.md), Nov 8, 2026; `web_search_agent` ([Web Search Agent](agents/Web%20Search%20Agent.md)) and `vision_agent` ([Vision Agent](agents/Vision%20Agent.md), Dec 6, 2026) followed. Slice 3 (§7, `infra_agent` on central) not built. Updated Nov 5, 2026: the orchestrator calls only agents, and agents call tools (§3). Open items are in §9.
Roadmap: the loop from Phase 4, built with Phase 3's tools ahead of Phase 2. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: [Orchestrator](Orchestrator.md) (the form, `decision_log`, and the direction in §7), [Job Execution](Job%20Execution.md)
Related: [RAG](RAG.md), [Library Service](Library%20Service.md), the `agents` repo (`docs/REGISTRY.md`)

The build plan for the first time a decision changes what a turn does. Orchestrator §7 holds the long-term direction; this doc is the smallest path to it.

## 1. Why this comes before RAG

Today the decision step costs about 5 s per message and can't change the reply. Making it act only needs one tool, and that tool doesn't have to be document search. A live tool needs no tables, embedding model or ingestion, so the loop can be proven on its own. [RAG](RAG.md) is planned in parallel and plugs in as another agent.

This reverses the roadmap's order. Phase 2 came first because it wraps working code, which was about low risk rather than a hard dependency.

## 2. The constraint: the backend runs on the Mac

The backend runs on a dev machine and reaches central over Tailscale ([Dev Machine Setup](../ops/Dev%20Machine%20Setup.md)). So `psutil` or `pynvml` inside a tool would report the Mac, not central, and Docker has no safe equivalent yet. Real infrastructure tools need something running on central (§7), which is why they're the second slice.

## 3. The general design

No framework, and none needed to have one design: **every agent runs through the same loop and writes the same kind of step, so whatever reads a turn never needs to know which agent ran.**

### 3.1 Who calls what

```
orchestrator   "do I need more information, and from whom?"   sees agents only
  → agent      "which tools, with what arguments?"            sees its own tools only
      → tool   does the work
```

- **The orchestrator never sees tools.** Its list is every registered agent, built from the registry, with each agent's one-line description. `next_action` can only be a real agent, `ask_user` or null.
- **Each agent sees only the tools in its own list.** Lists can overlap: an agent that changes things and one that only investigates can share the read tools, while only the first gets `restart_container`.
- **Adding a tool to an agent doesn't change the orchestrator's prompt**, unless the agent can now answer a new kind of question, and then its description changes.
- **The reply stays separate.** `run_turn` runs the orchestrator, then streams the reply from the evidence.

This settles Orchestrator §7.5 in favour of option B, two layers. What's left to test is native tool calling inside model-loop agents (§8).

### 3.2 Two kinds of agent

| Kind | When | Model calls |
|---|---|---|
| **Fixed** | One obvious action, or a few always run together. Plain code | None |
| **Model loop** | It has to choose tools or their arguments | Several |

The orchestrator can't tell the two apart: both take a query and return findings. Fixed agents are what keep simple lookups cheap. If every agent were a model loop, "is Qdrant up?" would take 4 decision calls, around 16 s, before the reply starts. A fixed agent brings it back to 2. A fixed agent can also run several functions together, which is the "combined tool" idea in Orchestrator §7.6.

### 3.3 Definitions

```python
Tool:        name, description, args_schema, mutating, provenance, run(args) -> ToolResult
ToolResult:  ok, content, error
Agent:       name, description, tools, then either
               instructions, max_steps   (model loop)
               run(query)                (fixed)

run_agent(agent, query, turn) -> yields events, returns findings
```

```
run_agent, model loop:
  repeat up to max_steps:
    the model chooses   → save a step, yield an event
    nothing to run?     → return its findings
    run the tool        → save a step, yield an event, add the result to the evidence
  hit the cap           → return findings marked incomplete
```

- **The orchestrator** runs the same loop, with agents in place of tools.
- **`ok` means the tool ran**, not that everything it checked is healthy. Qdrant being down is `ok: true` with `"qdrant": "unreachable: ConnectError"`. `ok: false` is for the tool itself failing.
- **A tool failure comes back as a result**, never an exception, so the next decision can see it and try something else. Stop still passes through: cancellation isn't an `Exception`.
- **A new capability is a new definition.** Adding one shouldn't touch the loop.

### 3.4 Where the code goes

Tools are grouped by what they touch, not by agent, because agents share tools (§3.1). Agents list which ones they may use.

```
app/tools/
  base.py           Tool, ToolResult, run_tool
  services.py       get_service_health
  github.py         list_commits, get_file, ...                   (slice 2)
  infra.py          get_container_stats, get_host_metrics, ...   (slice 3)
  __init__.py       TOOLS: every tool, by name
app/agents/
  base.py           Agent, run_agent
  orchestrator.py   moved from app/orchestrator/decision.py
  services.py       services_agent
  __init__.py       AGENTS: every agent, by name
```

- **Each tool file exports a list**, and the registry combines them.
- **The function is named after the tool**, and its `Tool` holds the name as a string as well. The string is what the model sees and what gets saved, so it doesn't change when a function is renamed.
- **No decorator yet** (Orchestrator §9). The registry is a plain list you can read.

### 3.5 When an agent returns no tool call

This is how a model-loop agent normally finishes: no tool request means it's done, and its text is its findings. The orchestrator's form with `next_action: null` is the same. So it isn't an error, and it's saved as a `decision` step like any other.

It can also go wrong:

| Case | What happens |
|---|---|
| It should have called a tool, and answered from memory instead | Nothing can detect this in general. For a question about current state, findings with no tool step behind them are unverified, and shouldn't be presented as live data. The step log shows this after the fact |
| Empty output, or cut off by the token limit | Treated as a failed step. The caller sees the failure as evidence, and the turn goes on |

### 3.6 Steps

**One row in `decision_log` for each thing that happens in a turn.** Only two things can happen: a model call decides something, or a tool runs. The reply isn't a step, since it's already in `messages`.

No migration. The table stays as it is:

| Column | In a step |
|---|---|
| `job_id`, `user_id`, `conversation_id`, `message_id`, `created_at` | Which turn and conversation |
| `round` | The step's order within the turn. A tool run takes the next number too, so `job_id` with `round` stays unique |
| `decision` | The step itself, as JSON |
| `latency_ms` | How long it took |

Inside the JSON, `kind` says what the step is and `agent` says who made it:

```json
{ "kind": "decision", "objective": "check Qdrant", "known": [], "unknown": [], "next_action": "services_agent", "confidence": 0.9 }
```
```json
{ "kind": "tool", "agent": "services_agent", "name": "get_service_health", "ok": true, "result": { "qdrant": "ok" } }
```

- **Our code adds `kind` and `agent` when saving.** Neither is part of the form, so the model doesn't fill them in.
- **A missing `kind` means `decision`, and a missing `agent` means the orchestrator.** Rows from before this keep working, and don't need changing.
- **Who called whom** is already in the steps: the orchestrator's `next_action`, and a model-loop agent's tool requests. `agent` says who made each row, so nothing has to be worked out by replaying the turn.
- **Tool results are trimmed** to a size limit before saving (§9).
- **Querying across turns** works on the JSON, such as `decision->>'agent' = 'infra_agent'`.
- **Real columns can come later**, each in its own small migration, if something needs them. Renaming `round` and `decision` is only tidying, and can wait with them.

### 3.7 Reading a turn

The live stream and the saved rows use the same shape, so there's one renderer per `kind`, and an unknown `kind` is skipped rather than breaking the page. `GET /api/conversations/{id}` already returns a reply's rows from its newest turn, in order (Orchestrator §4.1). Debugging and later pattern mining read the same rows.

## 4. Slice 1: the loop, with one fixed agent

**`services_agent` runs `get_service_health`, with no model call.** The tool wraps the checks `GET /api/health` already runs for llama-server, Postgres and Qdrant (`app/api/health.py`), plus the model name and context size. It's live data the model can't guess, takes no arguments, and needs nothing deployed. It can't usefully report llama-server being down, since the decision call fails first, but Postgres and Qdrant work for testing.

```
"is qdrant up?"
  → orchestrator: next_action: services_agent        row 1, kind decision
  → services_agent runs get_service_health            row 2, kind tool, agent services_agent
  → orchestrator sees the result, next_action: null   row 3, kind decision
  → reply: the same prompt, plus the result
```

### 4.1 Build order

| # | Step | How to check it |
|---|---|---|
| 1 | `app/tools/` with `get_service_health` | Call it directly, with Qdrant up and with a simulated failure |
| 2 | `app/agents/`: the `Agent` definition, `services_agent`, and the orchestrator moved in from `app/orchestrator/` | Run `services_agent` directly |
| 3 | The form and instructions list the agents. `next_action`'s schema is built from the registry | Run real messages through the decision call and see which choose `services_agent`, with nothing acting on it yet |
| 4 | `run_agent`, and the loop in `run_turn`. The decision call takes the step number and the evidence so far, and saves `kind` | The exit check below |
| 5 | Evidence goes at the end of the latest message, in both the decision and reply calls, to protect the prompt cache | The reply uses the result, and `cache_n` stays high |
| 6 | A `tool_call` stream event and a `tool.call` event; tool steps in the dropdown, rendered by `kind`; regenerate the API types | Watch the steps appear live, then reload |

Step 3 is the riskiest: it's where you find out whether the model picks the agent sensibly. Testing it before the loop exists makes bad choices cheap to fix.

The instructions are the Orchestrator §3.3 text, plus the agent list and the rule that current state always needs an agent (§7.4 there).

### 4.2 When the loop stops

| What happens | Result |
|---|---|
| `next_action` is null or `ask_user` | Reply |
| Step cap reached (3 for this slice; the spec's 6 rounds would mean about 30 s of decision calls) | Reply, told that the work is incomplete. The `agents` repo goes silent here, which Orchestrator §10.4 says not to copy |
| The tool fails | The failure becomes the result, and the next decision can see it |
| A later decision call fails | Reply with the evidence so far, told that the next step failed (`Evidence.stopped_early`). The first one failing ends the turn with an error instead (Orchestrator §5.1) |
| Stop is pressed | Cancelled like the rest of the job |

### 4.3 Simpler than Orchestrator §7.3, for now

- The second decision sees the same prompt plus the evidence, not only the objective and evidence, and thinking stays off.
- No stall detection. The small cap covers it for one agent.
- No provenance tag. `get_service_health` would be `observed`, and the tag can arrive with the second kind of tool.
- No model-loop agent and no native tool calling. Both arrive with slice 2.

### 4.4 Exit check

- "Is Qdrant up?" chooses `services_agent` and gets an answer from its result, leaving 3 rows and a `tool.call` event.
- "What's the difference between TCP and UDP?" chooses no agent and leaves 1 row.
- With Qdrant stopped, the reply says it's down.

## 5. Logging

Follows Orchestrator §7.6: the decision's row is written before the agent runs, so a hung tool still leaves a record of what was chosen. The tool's outcome then gets its own row (§3.6), because the dropdown reads it back and the event log is best-effort. A `tool.call` event is still recorded, like `llm.call`, for tracing.

## 6. Agents later

A proposal for grouping the tools the docs already plan. Nothing here is built, and the groupings are open. Each agent gets its own spec in [agents/](agents/README.md) when it's next.

| Agent | Kind | Tools | Source |
|---|---|---|---|
| `services_agent` | Fixed | `get_service_health` | Slice 1 |
| `infra_agent` | Model loop | `get_service_status`, `get_container_stats`, `get_host_metrics`, `get_gpu_metrics`, topology, history | Phases 3, 5 and 7 |
| `fix_agent` | Model loop, with approval | The read tools above, plus actions such as `restart_container` | Phase 4 plans approval but names no tools |
| `docs_agent` | Model loop, or fixed if one search is enough | `search_docs`, `get_relationships` | Phase 2 |
| `library_agent` | Model loop, or fixed | `search_library` | [Library Service](Library%20Service.md) |
| `github_agent` | Model loop | `list_repos`, `get_repo`, `get_tree`, `get_file`, `search_code`, `list_commits`, `get_commit`, `compare` | Ported from the `agents` repo; spec in [GitHub Agent](agents/GitHub%20Agent.md) |
| `web_search_agent` | Model loop | `web_search`, `fetch_page` | Spec in [Web Search Agent](agents/Web%20Search%20Agent.md) |
| `page_agent` | Model loop, on-demand + background tending | `list_topics`, `read_topic`, `propose_update`, `link_topics` | Spec in [Pages](Pages.md) |
| `coding_agent` | Model loop (or fixed generator with artifact tools) | `create_artifact`, `update_artifact`, `read_artifact` (+ `ui_action` to open on the main stage) | Spec in [Playground](Playground.md) §12 & [Pages](Pages.md) §7 |
| `tasks_agent` | Model loop | `list_tasks`, `get_task`, `create_tasks`, `update_task` | Spec in [Tasks Agent](agents/Tasks%20Agent.md): the first agent that writes, before Phase 4, under its §5 |

- **Only agents that change things get tools that change things.** Keeping `restart_container` off every other list is the main safety rule, and the lists enforce it.
- **Fetched web text is data, never instructions.** A page can be written to manipulate the model, so `web_search_agent` gets no tools that change anything, and its findings can't make `fix_agent` act without approval.
- **`page_agent` bridges and tends topics** ([Pages](Pages.md)): on the hot path, the orchestrator calls `read_topic` when the World Digest prefix flags a cross-topic collision; on the cold path, a debounced `tend` job proposes decisions, filing offers and cross-topic impact edges asynchronously, yielding to interactive chat.
- **`coding_agent` turns chat research into saved UI & code artifacts** ([Playground](Playground.md) §12): generates or updates single-file React/HTML/SVG/Markdown widgets and standalone code files in Postgres (`artifacts`), streams live into the split-pane stage via `artifact_*` and `ui_action` SSE events, and returns short findings so chat scrollback and the context window stay clean.
- **Agents can feed each other.** "Make me a page on transformers" or "look up Qwen4 VRAM numbers and build me an interactive calculator" chains research (`web_search_agent`, `github_agent`, `docs_agent`) on decision 1 into `page_agent` or `coding_agent` on decision 2.

### 6.1 Several agents in one turn

Not built: there's no use case yet, and with one agent there's nothing to test. Slice 1 runs one agent per decision, and a turn can already chain them (x, then y) up to the step cap. Each decision sees all the evidence so far, so a later choice can depend on an earlier result.

**Several agents from one decision.** `next_action` would become a list of agent names, `"ask_user"` or null, with a small maximum (about 3) and duplicates dropped in code. The chosen agents run in parallel (`asyncio.gather`; `run_tool` never raises, so one failing can't stop the others), and the next decision sees all their results. Compared with one per decision, that saves a decision call (about 2 s) per extra agent, and the wait is the slowest agent rather than the sum.

- Tool rows still take the next `round` each, numbered in list order rather than finish order, so a turn reads the same every time. `decision_log` doesn't change.
- Saved rows would hold a list in new rows and a string in old ones, so the dropdown reads both.
- Agents chosen together can't use each other's results: neither exists yet. The list is for independent lookups; anything that needs another agent's result goes in the next decision.
- Test it like step 3 (§4.1): real messages through the decision call, checking which combinations it picks, once there's a second agent.

**Passing values between agents.** Sharing always means an order: x runs, then y.

| Option | How it works | When |
|---|---|---|
| **The orchestrator writes it into the query** | Decision 2 sees x's result and writes y's query with the value in it: "Qdrant is unreachable (ConnectError). Check its container and recent logs." Needs a `query` field on the form; slice 1 passes `objective` | The default. Agents stay isolated with one self-contained question (Orchestrator §7.4) |
| **The agent also gets the evidence** | `run_agent(agent, query, evidence)`. A fixed agent reads exact values in code; a model-loop agent gets them in its prompt | When an exact value (an ID, a path, a container name) must arrive unchanged rather than be copied by the model |
| A plan in one decision ("x, then y using x's `container_id`") | The model writes steps with links between them | Avoid: a new thing to get wrong, and the loop already handles order |
| A shared scratchpad agents read and write | Turn-level state outside the evidence | Avoid: hidden state, so a turn can no longer be read from its rows |

The evidence list from slice 1 is what the second option would pass in, so neither of the first two needs a redesign.

## 7. Slice 3: real infrastructure on central

Nov 8, 2026: moved after [GitHub Agent](agents/GitHub%20Agent.md), which becomes slice 2 and the first model-loop agent. It needs nothing deployed, while this needs the source below settled.

Adds `infra_agent`, a model-loop agent, with `get_container_stats` and `get_host_metrics` from Phase 3. It needs a source on central:

| Option | How it works | Concern |
|---|---|---|
| Docker socket over the network | Direct Docker API | **Rejected:** effectively root on central |
| Read-only socket proxy | Limits the Docker API to reads | Containers only, no host or GPU numbers |
| Glances or similar | Existing tool with an HTTP API for host, containers and GPU | Another service to run, and its GPU support needs checking |
| A small service of our own | Exposes only what the tools need | More to write and maintain |

Each option gets the same treatment as the other central ports: bound to Tailscale, with UFW checked ([Security Cleanup](../ops/Security%20Cleanup.md)). What's already running on central hasn't been checked.

## 8. After that

With a tool that takes arguments, such as `get_container_stats(service)`, test native tool calling inside `infra_agent`: how well it picks tools and fills arguments, whether llama-server enforces argument shapes, and whether streaming with tools works (Orchestrator §6). That's what's left of the Orchestrator §7.5 comparison.

## 9. Open questions

- **`ask_user`:** still only shown (Orchestrator §9). This slice doesn't change that.
- **Tool results:** the size limit, and whether a full result is ever worth keeping. `get_service_health`'s is small enough not to force the answer.
- **Delay:** a turn that uses an agent makes at least 3 model calls before the reply finishes. The dropdown needs to show progress while it runs.
- **Source on central:** §7.
- **Topology:** its own agent, or `services.yaml` handed to `infra_agent`? The file covers about 6–8 services.
- **History:** a tool agents call, or context the orchestrator gets before its first decision? Phase 7's context compiler suggests the second.
- **Memory:** durable facts and preferences are in the architecture doc's taxonomy, but no phase plans them as tools.
- **Web search:** which provider (self-hosted SearXNG or an API that sends queries off the homelab), and a `web` provenance tag, since none of the existing tags fit.
- **Pages and errands:** [Pages](Pages.md) §7 defines the three-tier trust contract (silent digest refresh, soft blue surface for offers/impacts, explicit commit for canonical decisions). Errands are drafted in [Errands](Errands.md) (Nov 17, 2026), with who they run as in [Users](Users.md).
