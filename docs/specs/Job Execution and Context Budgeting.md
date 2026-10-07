# Spec: Job Execution Model & Context Budgeting

Sep 28, 2026 · @Matthew Herradura

Status: design, not yet implemented
Roadmap: jobs + context guard → Phase 1 (steps 1b); summarization → Phase 7. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: Phase 1a persistence (`conversations`, `messages` in Postgres)
Blocks: `decision_log` (logs against `job_id`), Phase 4 multi-round loop (a turn's rounds live inside one job)

## 1. Problem

Two related gaps in the current design:

1. **Requests are tied to the connection.** `stream_chat` runs inside the
   request handler. If the client disconnects (closed tab, lost wifi,
   navigated away), FastAPI cancels the generator, which closes the HTTP
   stream to llama-server and stops generation. This is true for chat
   replies and would be true for any agentic task (codebase search, doc
   generation, research) built the same way. The desired behavior —
   fire a request, leave, come back later and see either progress or the
   finished result — requires generation to be decoupled from any single
   client connection.

2. **Context has no budget enforcement.** History grows unboundedly. There
   is no mechanism to keep `system + history + message + reply` under
   `n_ctx`, and no distinction between a background-safe optimization
   (summarize before it's urgent) and a correctness-critical fallback
   (summarize because it's already too big).

Both problems share a root cause: work is currently modeled as "something
that happens during a request," not as "something with its own lifecycle
that a request merely observes."

## 2. Job Execution Model

### 2.1 Core concept

A **job** is any unit of work the user fires off and may want to check on
independently of whether they're currently connected: a chat reply, a
research run, a codebase search, a generated document. The frontend is a
**subscriber** to a job's output, not the thing driving it.

Test for "should this be a job": (a) does it produce output incrementally
over a meaningful span of time, and (b) would the user plausibly want to
walk away and come back? A chat reply and a research run pass both. A
title-generation call or a classifier call passes neither — those stay as
plain awaited function calls inside whatever job (or request) invokes them.

A chat job is one **turn**: in Phase 4 all of a turn's planner rounds run
inside the same job, and `decision_log.turn_id` is the `job_id`.

### 2.2 Schema

```sql
CREATE TABLE jobs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    type            TEXT NOT NULL,          -- 'chat_reply' | 'research' | ...
    conversation_id UUID REFERENCES conversations(id),  -- nullable
    status          TEXT NOT NULL DEFAULT 'running',    -- running | done | error | cancelled
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ
);

ALTER TABLE conversations ADD COLUMN active_job_id UUID REFERENCES jobs(id);
-- messages.stopped (see §2.6) already exists: it lands in 1a, see Conversations and Chat §4.2
```

No `job_events` table. The `jobs` table plus structured logs cover
observability; the snapshot (§2.4) is the reconnect mechanism.

### 2.3 Lifecycle

1. Client sends a message → `POST /api/chat` (optional `conversation_id`;
   creates the conversation on first send — see [Conversations and
   Chat](Conversations%20and%20Chat.md)).
2. If `conversations.active_job_id` is set, return **409** — one active job
   per conversation. Otherwise the handler persists the user message,
   creates a `jobs` row (`status: running`), sets
   `conversations.active_job_id`, and spawns a **detached** task —
   `asyncio.create_task`, not awaited inline in the request handler.
3. Handler returns immediately with `{ job_id, conversation_id }`. The HTTP request that
   created the job is not the thing executing it.
4. The detached task runs the actual work (for chat: budget guard →
   assemble prompt → `stream_chat` → persist → mark done — see §3). It is
   unaffected by whether any client is currently connected.
5. On completion, in this order:
   1. One transaction: insert the assistant message, set `jobs.status =
      'done'` + `finished_at`, set `conversations.active_job_id = NULL`.
   2. Publish the terminal `done` event (carrying the new `message_id`) to
      subscribers.
   3. Keep the finished job in the in-memory registry for a short grace
      period (~30s), then evict it.

### 2.4 Snapshot, not event replay

Rather than logging every token event and replaying the log on reconnect,
each running job keeps a **live snapshot** — the reduction of all events so
far into current state:

```python
{
    "job_id": "...",
    "content": "accumulated text so far",
    "thinking": "accumulated reasoning so far",
    "seq": 147,          # monotonically increasing, one per emitted event
    "status": "running",
}
```

The snapshot shape is per job type (chat has `content`/`thinking`; a
research job would have per-stage status) — the registry and pub/sub
mechanism are shared.

In-process (single backend, single GPU) is sufficient for the current
scale — no Redis required unless/until backend-restart-survivability
becomes a real need. If the backend process restarts mid-generation, the
job is marked `error` and the user can regenerate.

### 2.5 Subscribing / reconnecting

```
GET /api/conversations/{id}     → { messages, active_job_id | null }
GET /api/jobs/{job_id}/stream   → NDJSON: one `snapshot` event, then live events
```

The stream endpoint reads the snapshot and registers the subscriber's queue
in the same synchronous block — no `await` between them. In a single
asyncio process nothing can run in between, so there is no
snapshot/subscribe race to handle client-side, and no need to retain past
events to serve "everything after seq N."

Frontend flow on conversation open:
- `active_job_id` is `null` → nothing running, render `messages` as-is
  (plain fetch, no stream).
- `active_job_id` is set → open the stream. Render the `snapshot` event as
  current state (no typing animation — it's "what the message currently
  says," not a history to replay), then apply live events.
- If the job finished between the two calls, the stream sends the terminal
  `done` (from the grace-period registry entry) or, if already evicted,
  `{type: "done", message_id}` from the `jobs` row. Either way the client
  refetches `messages`.

Because every connection starts with a fresh snapshot, reconnecting after a
dropped connection is just "open the stream again" — NDJSON over `fetch`
(the existing protocol) is sufficient; no `EventSource` needed.

### 2.6 Cancellation vs. disconnection

These must be distinct signals:

- **Disconnection** (closed tab, dropped connection) → the subscriber is
  removed; the detached task keeps running. Nothing about the job changes.
- **Explicit cancel** (user presses stop, `POST /api/jobs/{job_id}/cancel`)
  → calls `job_task.cancel()` deliberately. The partial reply is persisted
  with `stopped = true` and the job is marked `cancelled`.

`llm.py`'s `async with stream:` stays: an explicit cancel propagates
`CancelledError` into the generator, which closes the HTTP stream and lets
llama-server stop generating. Only its comment changes — it describes
explicit cancel now, not client disconnect. For a single-user homelab,
"close the tab, lose the reply" is worse than the small cost of
occasionally generating a reply nobody watches live.

1a already saves a partial reply with `stopped = true`, but there stop and
disconnect are the same signal (the client closing the stream). 1b changes
only what triggers the save — an explicit cancel — not the save itself
(shielded, as in Conversations and Chat §4.2).

### 2.7 Operational constraints

- **Hold strong references.** The event loop only keeps weak references to
  tasks; the job registry dict is the strong reference.
- **Catch everything.** The job task body is wrapped so any exception marks
  the job `error`, publishes an `error` event, and clears `active_job_id`.
- **Reconcile on startup.** On boot, mark every `running` job `error` and
  clear its `active_job_id` — no "detect on next check" logic.
- **Time limit.** The job body runs under an overall deadline
  (`asyncio.timeout`, ~10 min to start, in config — long enough for a
  thinking-mode reply at full `max_tokens`). The chunk read timeout,
  `max_tokens`, and reconciliation don't cover an `await` that never
  returns and never raises; without a deadline that job stays `running`
  and its conversation returns 409 until a restart. On expiry: handled like
  a stop (partial reply saved with `stopped = true`), job marked `error`.
- **Single worker.** The registry is in-process, so the backend runs with
  `--workers 1`. More workers would split jobs from their subscribers.

### 2.8 Where Celery does/doesn't fit

Chat generation: **not** Celery. Token-level streaming with per-event
overhead is a poor fit for Celery's task machinery. Plain
`asyncio.create_task` on the backend process is lighter, at the cost of not
surviving a backend restart mid-reply — an acceptable tradeoff at current
scale.

Research-style multi-stage jobs: start on the same asyncio job registry.
A Celery worker can't publish into the API process's memory, so moving
research to Celery also means adding Redis pub/sub (or DB polling) for
progress. Do that only once surviving worker restarts actually matters.

## 3. Context Budgeting & Summarization

Split across phases:

- **Phase 1b — guard (§3.5–3.6):** `max_tokens`, and a pre-request
  check that tokenizes the assembled prompt and drops oldest messages if
  it won't fit. No LLM calls.
- **Phase 7 — summarization (§3.1–3.4):** replaces the drop-oldest
  fallback once real long conversations exist to tune against.

### 3.1 Storage (Phase 7)

```sql
ALTER TABLE conversations ADD COLUMN summary TEXT;
ALTER TABLE conversations ADD COLUMN summarized_up_to_id BIGINT;
ALTER TABLE conversations ADD COLUMN last_summarized_at TIMESTAMPTZ;
```

`messages` table is untouched by summarization — append-only, permanent,
nothing is ever deleted. The summary is a cache layered on top for prompt
assembly, not a replacement for stored history. A bad summary is
recoverable by regenerating from the raw originals, which a later
recall/memory feature can also read.

### 3.2 Prompt assembly (Phase 7)

```
[system prompt + "Earlier in this conversation: <summary>"]   -- one system message
[raw messages after summarized_up_to_id]                        -- verbatim
[current user message]
```

The summary is appended to the single system message rather than sent as a
second one — some Qwen chat templates only expect a system message at
index 0. Prior turns' `thinking` is never sent back as history.

### 3.3 `ensure_within_budget(conversation_id)` (Phase 7)

Single function, re-reads current DB state itself (never trusts a passed-in
snapshot, to avoid staleness from delayed or concurrent calls). Two
thresholds:

- **Trigger** (start at 75% of `n_ctx`) — the level that causes this
  function to do anything.
- **Target** (start at 45% of `n_ctx`) — the level it summarizes *down
  to*. Without a target, a trigger-only design would re-fire almost every
  turn, which thrashes llama-server's KV-cache prefix reuse (`cache_n`) on
  every summarization. Summarizing infrequently, in large chunks, keeps the
  prefix stable for long stretches.

Token counts are computed on demand, never stored: this runs rarely, so it
tokenizes messages (via llama-server's `/tokenize`) at the moment it needs
them. Nothing to go stale when the model or tokenizer changes. Don't use
`prompt_n` for per-message counts; cache reuse makes it unreliable.

Selects tail messages oldest-first until projected usage would be at/under
the target, then folds them (plus the existing summary, if any) into a new
summary in **one** LLM call, and advances `summarized_up_to_id`. The
summarization prompt itself must fit in context — cap the batch size and
fold in multiple calls only if a single batch wouldn't fit.

### 3.4 Single call site (Phase 7)

`ensure_within_budget` runs inside the job task, after generation finishes,
before the job's `done` event is published. The job task consumes
`stream_chat` and publishes to the snapshot/subscribers — it is not a
generator the client drives:

```python
async def run_chat_job(job, conversation_id, prompt, think):
    done = None
    async for event in stream_chat(prompt, think=think):
        if event["type"] == "done":
            done = event          # hold it; published last
        else:
            job.publish(event)    # updates snapshot + fans out to subscribers

    # Shielded so an explicit stop arriving now can't interrupt bookkeeping.
    # All status changes happen *inside* the shielded coroutine: if the outer
    # task is cancelled, `await shield(...)` raises immediately even though
    # the inner work continues, so nothing after it is guaranteed to run.
    await asyncio.shield(finish_chat_job(job, conversation_id, done))


async def finish_chat_job(job, conversation_id, done):
    message_id = await persist_assistant_message(conversation_id, job.snapshot, done)
    if done.get("ctx_used", 0) > TRIGGER * done.get("ctx_max", 0):
        job.publish(status_event("Summarizing conversation…"))
        await ensure_within_budget(conversation_id)
    await mark_job_done(job, conversation_id)   # §2.3 step 5.1
    job.publish({**done, "message_id": message_id})
```

`ctx_used` overcounts on thinking turns (it includes `predicted_n`, and
reasoning is stripped from history), so it's fine as a trigger — it fires
early, never late — but the target is always computed from freshly
tokenized messages.

This eliminates:
- the async/fire-and-forget task and its staleness risk against concurrent
  DB state
- any locking: with one active job per conversation (§2.3), and the
  pre-request guard also running inside the job task, every
  `ensure_within_budget` call for a conversation is already serialized
- the need for a side-channel ("summarizing…" indicator) — there is always
  an open job to publish it on

The tradeoff: a turn that crosses the threshold pays the summarization
latency before that turn is marked `done` — visible, not hidden. The user
already has the reply on screen; only the bookkeeping is delayed (and a
new message during that window gets a 409).

### 3.5 Reserved reply budget (Phase 1b)

```
history_budget = n_ctx - system_tokens - reserved_reply_tokens - current_message_tokens
```

`reserved_reply_tokens` must be larger when `enable_thinking=True` — the
Qwen thinking switch — since reasoning tokens consume generation budget
before any visible answer appears. `stream_chat` passes `max_tokens`
explicitly, tied to this reserve. In llama-server `max_tokens` covers
reasoning and content together, so `finish_reason: "length"` can land
mid-thinking with no visible answer at all. The UI marks any `length`
finish as truncated (including the empty-answer case) rather than
presenting it as complete. A "continue" action is a follow-up — prefill
continuation is non-trivial with thinking on.

### 3.6 Pre-request guard (Phase 1b, kept after Phase 7)

Runs inside the job task, after prompt assembly, before the request.
Renders the full prompt through the chat template (`/apply-template`) and
counts it with `/tokenize` — exact, template overhead included, and always
matched to the loaded model's tokenizer. No token counts are stored. If
`prompt_tokens + reserved_reply_tokens > n_ctx`:

- **Phase 1b:** drop the oldest messages from the prompt (never from the
  DB) until it fits, and show an "earlier messages not included" marker.
  No LLM call. Only on this (rare) overflow path are individual messages
  tokenized to find the cut point; then the result is re-checked once.
- **Phase 7+:** call `ensure_within_budget` synchronously instead. In
  steady state this should essentially never trigger, since the post-`done`
  check keeps every conversation under the trigger threshold.

### 3.7 Explicitly out of scope

- **Oversized single messages** (a pasted doc, code files, images that
  alone approach or exceed `n_ctx`). This needs detection and routing
  *before* budget logic runs at all — likely ephemeral ingestion (chunk +
  embed into a scratch/TTL'd store, retrieved via RAG for that
  conversation) rather than sending the content inline, with promotion to
  permanent storage only on explicit user request (default: not saved
  forever). Tracked separately; not designed here.
- **Cross-conversation memory / recall.** Later phase, gated on
  `decision_log` existing first.

## 4. Failure modes

| Scenario | Behavior |
|---|---|
| Client disconnects during token generation | Task keeps running (§2.6); partial content is already in the snapshot |
| Client disconnects during the post-`done` bookkeeping | Unaffected — disconnect never touches the task |
| User presses stop during generation | `job_task.cancel()`; partial reply persisted with `stopped = true`, job `cancelled` (§2.6) |
| User presses stop during post-`done` bookkeeping | Shielded — persistence/summarization complete; job ends `done` (§3.4) |
| Job task raises | Caught; job `error`, `error` event published, `active_job_id` cleared (§2.7) |
| Job hangs without raising (stuck `await`) | Overall deadline expires; partial saved as stopped, job `error`, `active_job_id` cleared (§2.7) |
| Backend process restarts mid-job | In-memory snapshot lost; startup reconciliation marks it `error`, offer regenerate (§2.7) |
| New message while a job is active | 409 (§2.3) |
| Reconnect after job finished | `active_job_id` is `null`; served from `messages` directly |
| Job finishes between `GET conversation` and opening the stream | Stream returns terminal `done` with `message_id`; client refetches (§2.5) |
| Reconnect while job still running | Stream sends snapshot, then live events (§2.5) |
| A single turn spikes context past the budget on its own | Pre-request guard catches it before that prompt is sent (§3.6) |

## 5. Build order

Phase 1b (after 1a persistence, before 1c orchestrator):

1. `jobs` / `active_job_id`
   schema + detached task wrapper + registry for chat replies (§2.2–2.3, §2.7)
2. Snapshot-first stream endpoint (§2.4–2.5)
3. Explicit cancel, decoupled from disconnect (§2.6)
4. `max_tokens` / reserved reply budget + truncated-reply UI (§3.5)
5. Pre-request guard, drop-oldest mode (§3.6)

Phase 1c: `decision_log` rows key on `job_id`.

Phase 7:

6. `conversations.summary` / `summarized_up_to_id` schema (§3.1)
7. `ensure_within_budget` + post-`done` integration (§3.3–3.4)
8. Pre-request guard switches from drop-oldest to `ensure_within_budget` (§3.6)

## 6. Open questions

- Exact trigger/target percentages — starting at 75% / 45%, tune in
  Phase 7 against real usage.
- Grace period length for finished jobs in the registry (~30s is a guess).

Resolved:
- `job_events` — dropped; `jobs` table + logs cover observability (§2.2).
- Locking for `ensure_within_budget` — not needed given one active job per
  conversation and the guard running inside the job task (§3.4).
- Research jobs — same registry and pub/sub with a type-specific snapshot
  shape; Celery + Redis only once restart-survivability matters (§2.4, §2.8).
