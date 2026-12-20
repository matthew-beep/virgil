# Orchestrator

Nov 1, 2026 · @Matthew Herradura

Status: 1c built. Part 1 (the form, §2, §8) and part 2 (`decision_log`, §4, §5) built Nov 2–4, 2026. §7.5 was settled by [Agent Loop](Agent%20Loop.md) §3 (option B, two layers: the orchestrator chooses agents, agents call tools), which is now the build plan for §7. Open items are in §9.
Roadmap: Phase 1c, then Phases 2–4. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: [Job Execution](Job%20Execution.md) (a turn's calls all run inside one job), [Conversations and Chat](Conversations%20and%20Chat.md) (the prompt and its budget), [Event Log](Event%20Log.md)
Related: [Virgil Agentic Architecture — Consolidated Design](../planning/Virgil%20Agentic%20Architecture%20—%20Consolidated%20Design.md) (the original design for the decision object and tool contract), the `agents` repo (`docs/STREAMING.md`, `docs/REGISTRY.md`)

The step that decides what a turn should do next, and the record of why. In 1c it makes one decision per turn and always answers. From Phase 2 that decision can send work to tools.

## 1. Problem

A chat turn today makes one model call: it streams a reply. Nothing can look anything up, and nothing records why a turn went the way it did. The event log records *what* happened; it has no reasoning to record.

1c adds the decision step and its log with no tools registered, so the plumbing is proven before tool execution adds a variable.

**In 1c the decision can't change the reply.** It adds a model call per turn and leaves a log row. That's the point of this step, not a side effect: the payoff starts with the first tool in Phase 2.

## 2. A turn in 1c

The new steps sit inside `run_turn`, between the budget check and the reply call. Everything else stays as it is.

```
build the prompt (summarize if needed)
show a status line
decision call: non-streaming, thinking off, returns the form    NEW
log the form and send it to the frontend                        NEW
reply call: streams, same prompt as today
save the reply (summarize if needed)
done, title on the first reply, end
```

**Exactly one call per turn streams: the final reply, with no tools attached.** Carried over from the `agents` repo, where the rule came from an Ollama bug with streaming and tools together. It's kept because it also means a reply can't turn into a tool call midway.

That's part 1. The form goes to the backend log and to a `decision` stream event, shown in a collapsed panel under the reply. Part 2 adds the `decision_log` row and the events in §4, and the panel becomes a readable `Decided in 4.0s` line that survives a reload (§4.1).

New code: `app/orchestrator/decision.py`, moved to `app/agents/orchestrator.py` with the agent loop, (the instructions, the call, its events and the row; it handles its own failures, so `run_turn` only sees a form or nothing), the `Decision` model in `app/schemas.py` (the stream event needs it too), and `llm.complete_json()`. `llm.py` stays the only module that talks to llama-server. `app/` otherwise stays flat: `tools/`, `memory/` and the rest arrive with their phases.

## 3. The decision

### 3.1 The form

```json
{
  "objective": "explain the difference between TCP and UDP",
  "known": [],
  "unknown": [],
  "next_action": null,
  "confidence": 1.0
}
```

- Sent as a JSON schema in `response_format`, so llama-server only allows output of this shape.
- In 1c `next_action` can only be `null` or `ask_user`, enforced by the schema. `ask_user` is shown in the panel and doesn't change the reply yet (§9). Phase 2 adds agents.
- `round` is set by our code, not the model.
- `known` and `unknown` get a cap on their length, so a padded form can't run long.

### 3.2 Where the instructions go

The system prompt stays as it is today, shared with the reply call. The decision instructions are added to the end of the latest user message, on the decision call only.

The reason is the prompt cache. llama-server has one slot, so a decision prompt that differs early from the reply prompt would reprocess the whole history twice per turn. Keeping the two identical up to the end of the latest message should let the reply reuse the cache. **Untested**: it's the first thing to check in the build (§8), using `prompt_n` and `cache_n`.

As far as we know, llama-server uses the schema only to constrain the output, so descriptions inside it may not reach the model. Not confirmed; the instructions carry the meaning either way.

### 3.3 The instructions

Draft, tuned in build step 2. Tool or agent lists and their rules arrive with Phase 2 (§7.4).

```
---
Decide the next step for this turn. Don't answer the user here.

Fill in:
- objective: what the user wants, in one line.
- known: facts the user stated or tools returned. Not your general
  knowledge, not who you are, and not a restatement of the request.
- unknown: facts you'd have to ask for or look up to answer well. If you
  already know it, it isn't unknown. Don't list things that wouldn't
  change the answer, or questions about your own abilities.
- next_action: "ask_user" only if you can't give a useful answer without
  something only the user can tell you. Otherwise null.
- confidence: 0 to 1, how sure you are that you can answer well with what
  you have now. Use under 0.7 if the request is ambiguous or you're
  missing something you need.
```

### 3.4 What the first test showed

Five calls against the live model on Nov 1, 2026 (`UD-Q4_K_M`, `-c 16384`), with a one-sentence instruction and a JSON schema. Short prompts with no conversation history, so these are early signs, not a benchmark.

| Message | Thinking | Time | Output tokens | Confidence | Result |
|---|---|---|---|---|---|
| "hey, how's it going?" | off | 2.0 s | 89 | 1.0 | Listed the user's mood as `unknown` |
| "What's the difference between TCP and UDP?" | off | 3.0 s | 173 | 1.0 | Put the answer's facts in `known` |
| "it's been running for two hours" | off | 2.7 s | 158 | 0.5 | Unsure, with four unknowns |
| "hey, how's it going?" | on | 2.6 s | 149 | 1.0 | Valid |
| "What's the difference between TCP and UDP?" | on | 5.6 s | 337 | 1.0 | Valid |

- All five returned valid JSON, including thinking and a schema in the same call, which the architecture doc flagged as a risk for Phase 4.
- The schema enforces the shape, not the meaning. The padding in `known` and `unknown` is what §3.3 is written to fix.
- **Not every turn is high confidence**, as the roadmap expected: a vague message scored 0.5 (§5).

## 4. `decision_log`

Part 2 of 1c: nothing here is built in part 1.

One row per decision. A turn has one in 1c. The migration creates the table.

```
decision_log
  id               uuid, PK
  job_id           uuid, FK jobs       the turn: turn_id = job_id
  round            int                 unique with job_id; always 1 in 1c
  user_id          uuid, FK users
  conversation_id  uuid, nullable      FK, SET NULL: a deleted conversation keeps its history, as jobs do
  message_id       bigint, nullable    FK, SET NULL: the question this turn answers
  decision         jsonb               the full form
  latency_ms       int
  created_at       timestamptz
```

- **`message_id`:** nothing else links a job to its message, and matching on time breaks on regenerate, where a second job answers the same question. Rows can't be reliably filled in later, so it's there from the start. `start_turn` passes the id along on `Turn`. Deleting a conversation deletes its messages, so those rows lose the wording; the form's `objective` still says roughly what was asked.
- **The form is JSON, so changing it needs no migration.** Old rows keep their old shape. The table doesn't have to wait for the form to settle.
- **Written right after the decision call, in its own short session, not through the event log's queue**, so a row can be read back as soon as it's written. A failed write is logged and ignored: it can't cost a reply. That means catching every `Exception`, since an unreachable database raises a plain `OSError` or `TimeoutError`, and giving up after 5 s so the reply doesn't wait on a hung database. Stop during the write loses the row, which is fine for a record that's best-effort.
- **Columns left for later:** each arrives in its own small migration once something fills it. `final_outcome` when an outcome can differ (§5), the step columns with the first tool or agent (§7.6), `user_feedback` in Phase 8. `prompt_tokens`, `request_id` and `service` aren't planned: `job_id` already leads to the event log.
- **Differences from the architecture doc:** in the same schema as the other tables rather than a separate `app` schema, and no `session_id` for now.
- **The event log still gets its own events:** `decision.made`, `decision.failed` and `decision.save_failed`, plus an `llm.call` for the decision call ([Event Log](Event%20Log.md) §4.3).

### 4.1 Reading it back

`GET /api/conversations/{id}` returns each reply's decisions as `MessageOut.decisions`: not a column, built from the conversation's rows. A row points at the question, so a reply takes the rows of the message before it.

- **Regenerate:** a question can have rows from several turns. Its reply takes only the newest `job_id`'s rows; the older ones stay in the table. Deleting them would make the read simpler, but regenerate only runs after a turn with no reply, so it would remove the attempts most worth inspecting.
- **A known mismatch:** messages don't store a `job_id`, so if a regenerated turn's decision call fails, its reply shows the previous attempt's decision. Rare, and only in a collapsed line.
- **`decision` is a plain dict in the API:** rows keep the form's shape from when they were written, so an old row can't fail validation and stop a conversation from loading. The frontend treats every field as optional.
- **A list, though a turn has one decision today:** agent steps (§7.6) can join it without changing the API. They'll need `message_id` on their rows, and ordering by step number instead of `round`.

Live, the same panel fills from the `decision` stream event, which carries `latency_ms`.

## 5. Outcomes

Every turn gets a normal reply in 1c, so `final_outcome` waits until an outcome can differ (Phase 4).

| The form says | 1c | From Phase 4 | `final_outcome` |
|---|---|---|---|
| `next_action` null, confident | Normal reply | Normal reply | `resolved` |
| `next_action` null, under 0.7, unknowns left | Normal reply | Best answer, says what it couldn't determine | `blocked_low_confidence` (proposed, §9) |

The architecture doc lists a low-confidence `null` as a `Blocked` trigger, but its `final_outcome` values have nothing for it. No label is needed in 1c: `confidence` and `unknown` are in the row's `decision`, which gives real data for setting the 0.7 threshold before Phase 4 starts acting on it, and no row says "blocked" when the reply looked normal.

### 5.1 When a step fails

| What happens | Result |
|---|---|
| The decision call fails or returns bad JSON | `decision.failed` event (with `cut_off` when the form hit `MAX_TOKENS`) and no row. The **first** decision: the turn ends with an error saying nothing was looked up or changed, and Regenerate (`RoutingFailed`). A reply with nothing to go on read as if the work was done (Bugs and Issues B17). A **later** one: the reply goes ahead with the findings so far, told that Virgil stopped early, since an agent may already have changed something |
| The `decision_log` write fails or takes over 5 s | `decision.save_failed` event, no row, and the panel and reply still happen |
| Stop is pressed during the decision call | Cancelled like any other part of the job; Regenerate covers it |
| The reply call fails | As today |

## 6. Cost

**Every message takes at least 2 model calls**, up from 1. A conversation's first reply adds the title call, and summarizing adds another when it runs.

The first token arrives later, about 2–3 s in the test above. The reply itself should generate at the same speed. A long conversation could make the wait worse if the cache doesn't work as §3.2 expects. Fixing the padding in the form should help, since the form's length is a large part of that time.

Ways to get back to one call, none of them in 1c:

| Option | How it works | Trade-off |
|---|---|---|
| Pre-router | Simple rules skip the decision on obvious messages | Already on the roadmap; needs real `decision_log` data first |
| Native calling first | Attach tools and stream: the model answers right away or requests a tool | No form on simple turns, and streaming with tools is untested on llama-server |
| An `answer` field in the form | Skip the second call | Can't stream normally and loses the Think toggle. Rejected |

`decision_log` and the event log will show the real delay. If it feels bad, native streaming goes into the comparison in §7.5.

## 7. From Phase 2: agents and tools

A direction, not a decision: §7.5 confirms it.

### 7.1 Two jobs, two formats

- **"Where are we, and what's needed next?"** The JSON form. It tracks progress and goes in `decision_log`. Stall detection, the low-confidence rule and the logged reasoning all run on its `known`, `unknown` and `confidence`.
- **"Which exact tool, with what arguments?"** Native tool calling, the format the model's chat template is built for. Putting tool names and arguments in the form would rebuild what native calling already provides.

The `agents` repo uses native calling alone and rejected a JSON planner. What it rejected was a classifier that only picked a branch, and it has no equivalent of the form's fields. Native calling there is proven in practice, on Ollama; JSON tool selection isn't proven at all, which is why §7.5 exists.

The model only ever requests a tool. Our code validates it, checks it's allowed, and runs it.

### 7.2 What an agent is

As in the `agents` repo's `docs/REGISTRY.md`: not special code, a config entry run through one shared loop.

| Piece | Example |
|---|---|
| Name | `docs_agent` |
| Description, which the orchestrator reads to choose it | "Search the homelab documentation." |
| System prompt | "Answer using what your tools return. If nothing relevant comes back, say so." |
| Tools | `search_docs` |

Each agent gets only its own tools, in the `tools` field of its model call. The orchestrator gets no `tools`: it sees agents as a text list, and the schema limits `next_action` to real agent names. The registry is the one source for both, so adding an agent updates them together.

The first agent gets defined at the start of Phase 2, when there's a real tool to give it. 1c doesn't need one.

### 7.3 The loop

```
Round 1: decision call (sees the conversation)
   ├─ next_action null, confident ──────────────→ final reply
   ├─ next_action null, low confidence, unknowns → blocked reply
   └─ next_action names an agent
         agent runs its own native tool loop
         findings join the evidence, tagged by source
         stuck, or at the round cap? ── yes ─────→ blocked reply
         no: round 2+ decision call (sees the objective and evidence)
```

| Call | Sees | Tools attached | Returns |
|---|---|---|---|
| Decision, round 1 | Conversation, instructions, agent list | None, schema only | The form |
| Decision, round 2+ | Objective and evidence, thinking on | None, schema only | The form |
| Agent | Its system prompt and the `query`, **not the conversation** | Its own, natively | Tool requests, then findings as text |
| Final reply | Conversation and evidence | None | Streamed answer |

Since an agent can't see the conversation, `query` has to stand alone: "memory use of the Immich containers", not "how much memory is it using?"

Only the question and the final answer join the conversation history. Tool failures go back to the agent as results, and an agent that fails or hits its cap becomes evidence, so the next decision can try another route.

A round's loop also ends on: no change in `known` and `unknown` between rounds (`blocked_stalled`), 6 rounds (`blocked_cap`), too much evidence for the budget (`blocked_token_budget`), or a step that would change something (`action_pending`).

### 7.4 Instructions with agents

The §3.3 text, plus a list from the registry and these rules:

```
Agents you can send work to:
- infra_agent: Live state of services, containers, host and GPU.
- docs_agent: Search the homelab documentation.

Rules:
- Current state (is it running, how much memory) always needs an agent.
  Never answer that from memory or from earlier in the conversation.
- General knowledge questions need no agent.
- The agent can't see this conversation, so the query must stand alone:
  name the service and say what you need.
```

The list goes at the end of the prompt with the other instructions, to protect the cache. The architecture doc puts tool schemas in the stable prefix, which would make the decision and reply prompts differ early. Untested.

### 7.5 Comparison before Phase 2

**Mostly settled Nov 5, 2026, in favour of B** ([Agent Loop](Agent%20Loop.md) §3): the orchestrator calls only agents, and an agent can be fixed code with no model call, which removes B's extra calls on simple lookups. What's left is testing native tool calling inside model-loop agents (Agent Loop §8).

Using `search_docs` and real questions, compare:

| Option | How it works | Concern |
|---|---|---|
| **A: JSON then native, each round** | The form assesses progress, then a native call picks the tool | An extra call every tool round; the `tools` list may hurt the cache |
| **B: Two layers** (leaning this way) | The form picks an agent and a query; the agent runs a native tool loop | Stall detection only sees outer rounds; the inner loop needs its own cap |
| **C: JSON only** | The form names the tool and its arguments | Tool choice may be worse; rebuilds native calling |

Measure tool choice, total calls and time per turn, and cache reuse. Also try streaming with tools on llama-server (§6), and whether it enforces argument shapes on native calls.

The sharpest test is that `docs_agent` has one tool, and one question usually means one search: under B, a simple lookup takes at least 2 extra model calls. Agents may only earn their place for multi-step work like GitHub in Phase 3, with simple tools called directly from the form.

### 7.6 Logging the steps

A direction for Phase 2, not built in 1c. It replaces the `tools_called` column in the architecture doc, and the roadmap's Phase 2 exit criteria would need updating to match.

**Every model call that decides something gets its own write-once row, whoever made it**: the orchestrator's forms, and each agent response that chooses tools. The row is written right after that response and before its tools run, so a hung or crashed tool still leaves a record of what was chosen and how far the turn got.

```
You: "why is Immich slow?"
├─ orchestrator decides ─► row 1: form, next_action: infra_agent
├─ infra_agent decides ──► row 2: tool_calls: get_container_stats(immich)
│    └─ tool runs
├─ infra_agent decides ──► row 3: tool_calls: get_host_metrics()
│    └─ tool runs
├─ infra_agent decides ──► row 4: findings
├─ orchestrator decides ─► row 5: form, next_action: null
└─ reply streams
```

An agent uses native tool calling and doesn't fill in the form, so its rows hold a different shape in `decision`. One response can request several tools:

```json
{
  "query": "memory use of the Immich containers",
  "tool_calls": [
    {"name": "get_container_stats", "args": {"service": "immich"}},
    {"name": "get_host_metrics", "args": {}}
  ]
}
```

This adds an `agent` column (null for the orchestrator) and a step number ordering the turn's rows, which changes the `round` uniqueness rule. If §7.5 drops agents, the rule still holds and `agent` goes unused. [Agent Loop](Agent%20Loop.md) §3.3 replaces these columns for now: steps go in the existing table with no migration, with `kind` and `agent` inside the JSON.

**Prompts aren't saved whole.** Each step's prompt repeats the one before, and tool results can be large. A close match can be rebuilt from the pieces: the system prompt from the agent's config (later edits won't show on old rows), the query, the tool calls, and each tool result cut to a size limit. For orchestrator rows, the conversation is already in `messages`, reached through `message_id`.

**Why one row per step:** it makes a turn's steps readable, and it shows what repeats. Grouping turns by their sequence of tool names (not arguments, which differ by service, and not `objective`, which is free text) finds the common paths. With enough real volume, a common path can become, in rough order of effort:

1. A line in the instructions or a playbook (Phase 4).
2. A direct route that skips the model's choice: the roadmap's deterministic pre-router.
3. One combined tool, such as `diagnose_service(name)`.

Tool names therefore have to stay in a structured field. The same rows can show an agent repeating itself, which §7.5's option B otherwise can't see.

## 8. Build order for 1c

**Part 1: show the form, save nothing**

1. `llm.complete_json()` and the `Decision` model.
2. Wire it into `run_turn`, with the status line and the backend log line.
3. The `decision` stream event and a collapsed panel in the chat.
4. Test the cache behavior (§3.2) on a long conversation; tune the instructions on real messages.
5. Exit check: send a message, see the form in the panel and the log, and get the normal streamed reply. If the decision call fails, the reply still arrives.

**Part 2: keep it**

6. Migration and model for `decision_log`, by Phase 2 at the latest. `Turn` gets the question's `message_id`.
7. Write the row and record the events (§4).
8. Exit check: send a message, get a streamed reply, find one real row.

## 9. Open questions

- **Asking the user:** low confidence can mean the request is ambiguous, a tool could find the answer, or nothing can, and only the first calls for a question. So the model chooses `ask_user` directly, rather than a question following from the 0.7 score. If it picks well, the reply call gets an instruction to ask, which may narrow the low-confidence `Blocked` path in §5. Being watched in the panel first.
- **`final_outcome` for a low-confidence turn (§5):** `blocked_low_confidence` is proposed for Phase 4, when it changes the reply.
- **Logging agent steps (§7.6):** settle the columns and the size limit on tool results with the first tool in Phase 2.
- **Tool selection (§7.5):** build 1c with the form and `next_action` as `null` only; settle this before Phase 2.
- **Approval with agents:** `mutating` is a property of a tool, but under option B the tool is chosen inside the agent. So the check has to run there, in our code, just before the tool runs. That pauses a nested loop, and resuming it after approval is the hardest part of this design.
- **Progress in the UI:** a multi-round turn makes several non-streaming calls before the reply starts, and 2–3 s only covers a short non-thinking call. It will need visible progress; the `agents` repo's `agent_start`, `tool_call` and `agent_end` events are the starting point.
- **`@tool` decorator or plain registry:** the architecture doc has a decorator, and the `agents` repo's `docs/REGISTRY.md` argues against building one early. Settle in Phase 2.

## 10. Alternatives considered

### 10.1 Separate router and planner — rejected

The architecture doc already settled on one decision step: round 1 of the loop is the router. Separate passes would each add a call, at 2–3 s or more.

### 10.2 A provider adapter — not needed

`llm.py` is already the only module that talks to llama-server, through the OpenAI SDK, so changing backends is mostly a config change.

### 10.3 Building the tool registry and executor now — too early

There are no tools in 1c. They arrive in Phase 2 with `search_docs`.

### 10.4 What to take from the `agents` repo

- **Reuse:** the one-streaming-call rule, the registry, feeding tool failures back to the model, and the activity events with timings.
- **Don't copy:** the orchestrator goes to the final reply at `MAX_ROUNDS` without saying the work is incomplete, which `Blocked` exists to prevent. `ollama.py` and its `tool_name` messages are tied to Ollama's API.
- **Stale reference:** [Legacy Repos Reference](../reference/Legacy%20Repos%20Reference.md) describes that repo as of Jul 5 ("half-refactored", "don't port"). Commits on Jul 12 and Jul 21 came after that: the loop is real now, and `base.py` has a round cap. Read the code rather than that section.
