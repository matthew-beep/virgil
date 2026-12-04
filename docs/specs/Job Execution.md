# Job Execution

Sep 28, 2026 · @Matthew Herradura

Status: built (§12, Oct 11–Nov 1, 2026: `app/jobs.py`, `app/request_context.py`). §14 was delivered by the [Monitor](Monitor.md); §15 was superseded by the [Event Log](Event%20Log.md). Split from "Job Execution and Context Budgeting" on Oct 9, 2026: everything specific to a chat turn (prompt assembly, context budget, summarization, what a stopped reply saves) moved to [Conversations and Chat](Conversations%20and%20Chat.md).
Roadmap: Phase 1b — Jobs, Stop & Context Budget. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: Phase 1a persistence (`conversations`, `messages` in Postgres)
Blocks: `decision_log` (logs against `job_id`), Phase 4 multi-round loop (a turn's rounds live inside one job), research jobs
Related: [Conversations and Chat](Conversations%20and%20Chat.md) (chat replies, the first job type)

How long-running work runs independently of the request that started it: the `jobs` table, the in-process registry, streaming and reconnecting, cancel, the request context every log line carries, and (later) watching many jobs at once. Generic on purpose; each job type's own behavior lives in its own spec.

## 1. Problem

Work is tied to the connection. `stream_chat` runs inside the request handler: if the client disconnects (closed tab, lost wifi, navigated away), Starlette cancels the generator, which closes the HTTP stream to llama-server and stops generation. The same would be true of any agentic task (codebase search, doc generation, research) built that way.

The desired behavior is to fire a request, leave, and come back later to see either progress or the finished result. That requires the work to have its own lifecycle that a request merely observes.

## 2. Core concept

A **job** is any unit of work the user fires off and may want to check on independently of whether they're connected: a chat reply, a research run, a codebase search, a generated document. The frontend is a **watcher** of a job's output, not the thing driving it.

Test for "should this be a job": (a) does it produce output incrementally over a meaningful span of time, and (b) would the user plausibly want to walk away and come back? A chat reply and a research run pass both. A title-generation call or a classifier call passes neither; those stay plain awaited function calls inside whatever job (or request) invokes them.

A job has three layers: the **trigger** that starts it (an HTTP request now; a schedule or a button later), the **job** itself (the `jobs` row, status, body, the log of its progress), and the **runner** that executes it (an asyncio task in the backend now; possibly a separate worker later). `app/jobs.py` holds no HTTP or chat code, so any trigger calls the same `start_job`.

Chat replies are the first job type (`chat_reply`). A chat job is one **turn**: in Phase 4 all of a turn's planner rounds run inside the same job, and `decision_log.job_id` is the turn.

## 3. Schema

```sql
CREATE TABLE jobs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES users(id),
    type            TEXT NOT NULL,                      -- 'chat_reply' | 'research' | ...
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,  -- nullable
    status          TEXT NOT NULL DEFAULT 'running',    -- running | done | error | cancelled
    error           TEXT,                               -- user-safe message when status = 'error'
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ
);

ALTER TABLE conversations ADD COLUMN active_job_id UUID REFERENCES jobs(id) ON DELETE SET NULL;
```

- `user_id` because every query filters by user (Conversations and Chat §1), and not every job has a conversation.
- `ON DELETE SET NULL` on `conversation_id`: deleting a conversation keeps its job rows as history. In 1c `decision_log` points at them.
- `status` has a CHECK constraint; `type` doesn't, so a new job type needs no migration.
- Index on `jobs.conversation_id`: Postgres doesn't index foreign keys, and without it every conversation delete scans `jobs` to null it out.
- `error` holds the message shown when someone opens the stream after the job was evicted from the registry (§6).
- No `job_events` table. The `jobs` table plus structured logs (§9) cover observability; the in-memory log (§5) is the reconnect mechanism.

## 4. Lifecycle

1. **The endpoint does its quick work first**: validation, ownership checks, and the writes that can still fail with a real HTTP status (404, 422).
2. **Claim the conversation, in the same transaction as those writes.** Insert the `jobs` row, then `UPDATE conversations SET active_job_id = :job WHERE id = :conv AND active_job_id IS NULL`. No row updated means a job is already running: roll back and return **409**. One active job per conversation, checked atomically (no read-then-write race), and a 409 leaves nothing behind.
3. **Spawn a detached task** with `asyncio.create_task`, not awaited by the request handler, and store it in the registry (§8, strong references).
4. **Return immediately** with the `job_id` (plus whatever the job type needs, e.g. `conversation_id`). The request that created the job is not the thing running it.
5. **The task runs the job type's body** inside a common wrapper: deadline, catch-all, `job_id` in the log context (§8–9). It is unaffected by whether any client is connected.
6. **Finish, in this order:**
   1. The body writes its result (for chat: the reply message).
   2. One transaction: set `jobs.status` and `finished_at`, and clear `conversations.active_job_id` (`WHERE active_job_id = :job`).
   3. Set the terminal event (`done`, `error`, or `cancelled`); watchers send it (§5).

   Clearing `active_job_id` before the terminal event means a client that sends again on seeing `done` never gets a 409.
7. **Optional follow-up work after the terminal event.** A job type may do non-essential work after finishing (chat: the title). The job is already `done` and publishes nothing more. When the task ends, the job is marked `ended` and watchers send `end` (§6), so a client that refetches on `end` sees the result. Failures here are logged, never reported.
8. **Grace period.** The finished job stays in the registry for ~30 s after the task ends, then is evicted.

## 5. The log and its watchers

Each job in the registry keeps one append-only **log** of everything it has published. A **watcher** (one open stream) holds only its position in that log, an integer. When the log grows, each watcher sends everything from its position to the end and moves its position forward.

```python
@dataclass
class Job:
    id: UUID
    user_id: UUID
    conversation_id: UUID | None
    log: list[dict] = field(default_factory=list)  # published events, append-only
    terminal: dict | None = None                    # done / error / cancelled, set once
    ended: bool = False                             # task fully finished, follow-up work included
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
```

- **`publish(event)`** appends one event dict (what the body yields, e.g. `{"type": "token", "content": "Imm"}`) and wakes watchers: set `changed`, then replace it with a fresh `asyncio.Event`. It's synchronous, and needs no lock in a single event loop. Publishing after `terminal` is set is a bug and raises.
- **`watch(after=0)`** is an async generator, the same loop for a first connection, a reconnect and a viewer that joins mid-job:
  1. Take the current `changed` event.
  2. Send `log[after:]`, then set `after = len(log)`.
  3. If `terminal` is set and not yet sent (`after <= len(log)`), send it.
  4. If `ended`, send `end` and stop.
  5. Wait on the event taken in step 1, at most 15 s; on timeout, yield a keepalive (§6). Repeat.

  Taking the event before reading the log means a publish in between still wakes the watcher: nothing awaits between steps 1 and 2, and the publish sets the very event the watcher holds.
- **Joining.** Consecutive `thinking` entries are sent as one event, and so are consecutive `token` entries, their `content` concatenated. Everything else (`status`, and later a research job's stages or an agent's tool calls) is sent one entry per event, since dicts don't concatenate. A viewer that joins mid-reply gets the reply so far as one event; one that joins a research job gets its steps as a quick burst, then live.
- **Positions.** Every event carries an id. For log entries it's the log length after the entries it covers, so resuming at `after = id` sends exactly what came next. The terminal event's id is `len(log) + 1` (the log is frozen by then), so a watcher resuming from it skips straight to waiting for `end`. `end` and keepalives carry no id.

A watcher's position is a local variable in its `watch()` call. The job never knows who is watching: a disconnect just ends the call, and there's nothing to clean up.

| Case | Starts at | First thing sent |
|---|---|---|
| First connection, new tab, other device | 0 | Everything so far, joined |
| Reconnect after a drop | Its last id | Only what it missed |
| Reconnect between the terminal event and `end` | The terminal's id | Nothing until `end` |
| Job finished, still in the registry | 0 or its last id | The rest of the log, the terminal event, `end` |

Every job type shares the log and watchers; the event kinds are per type (chat: `thinking`, `token`, `status`, Conversations and Chat §2).

In-process (single backend, single GPU) is enough at this scale; no Redis unless backend-restart survival becomes a real need (§10). If the backend restarts mid-job, the log is lost and the job is marked `error` (§8).

**Memory**: one dict per published chunk, a few hundred bytes each. A 4,000-token reply is ~1 MB, held until eviction. If that ever matters, the body can merge tokens every ~50 ms before publishing.

### Alternative considered: snapshot + per-watcher queues

Each job would keep a live snapshot (all events so far reduced to current state) plus one queue per watcher; `publish` updates the snapshot and copies the event into every queue, and a new connection reads the snapshot and registers its queue with no `await` in between. Rejected: the same text is kept twice and has to stay consistent, the job has to track and clean up its watchers, a slow watcher's queue grows without bound, and every reconnect starts over from a full snapshot. For agent jobs a snapshot also shows only the current state, where the log shows the steps that led to it.

## 6. Streaming and reconnecting

`GET /api/jobs/{job_id}/stream` returns `text/event-stream` (SSE):

```
id: 147
event: token
data: {"content": "Immich is slow"}

id: 153
event: done
data: {"finish_reason": "stop", "ctx_used": 5120, ...}

event: end
data: {}
```

- **404** if the job doesn't exist or isn't the user's.
- **In the registry**: start at the `Last-Event-ID` header (0 when absent) and relay `job.watch(after=...)`.
- **Evicted**: the terminal event built from the `jobs` row (`done`, `error` with `jobs.error`, or `cancelled`), then `end`. It carries no stats; the client refetches whatever the job produced. A client that had already seen the terminal event gets it again here, so its handler must be safe to repeat (refetching is).
- **Keepalive**: an SSE comment (`: ping`) when nothing has been sent for 15 s, so proxies don't drop a stream while the model thinks or an agent waits on a tool, and a half-dead connection fails on write sooner.

Events: the job type's entries (chat: `thinking`, `token`, `status`), then exactly one terminal event (`done`, `error` or `cancelled`), then `end`. `done` means the result is complete (unlock send, refetch it); `end` means follow-up work is done too (refetch lists, stop reading). `end` makes a finished stream explicit, so the client never has to guess whether a closed connection was the end or a drop.

`job.watch()` yields plain dicts; the endpoint picks the format. In roadmap step 2, `POST /api/chat` relays the same generator as NDJSON, without ids or `end` (it closes instead), so the frontend is unchanged until step 3.

### Client

The frontend reads the stream through the injected `fetch`, not `EventSource`: `lib/api` stays free of browser globals so a React Native app can share it (Frontend Architecture §3). `streamJob(api, jobId, signal)` parses SSE and reconnects itself:

- It remembers the last `id` it received. If the connection fails, or closes before `end`, it reconnects with `Last-Event-ID` set to that id: after ~1 s, backing off to ~10 s.
- It reports a reconnecting state so the UI can show "Reconnecting…", and gives up after ~30 s of failed attempts (the UI offers a retry). A 404 stops it at once.
- It stops after `end`, or when `signal` aborts (switching away).

The server doesn't depend on this client: any SSE client, `EventSource` and `curl -N` included, gets the same resume behavior. Auth can be a cookie or a header, since `fetch` can send either (Phase 6 decides).

Over HTTP/1.1 (the dev setup) a browser allows ~6 connections per host, shared across tabs, and each open stream holds one. Gone behind the HTTP/2 reverse proxy.

## 7. Cancel vs. disconnect

These are distinct signals:

- **Disconnect** (closed tab, dropped connection): that watcher's `watch()` call ends; the task keeps running. For a single-user homelab, "close the tab, lose the reply" is worse than occasionally generating a reply nobody watches live.
- **Explicit cancel**: `POST /api/jobs/{job_id}/cancel` calls `task.cancel()`, then waits (bounded, a few seconds) until the job reaches a final status, and returns **204**. Waiting means the client's refetch after cancel already sees what the job saved. Cancelling a job that has already finished is a no-op 204.

How cancellation reaches the body: `task.cancel()` raises one `CancelledError` at the task's current `await`. Unlike the Starlette cancellation 1a would have relied on (anyio's, which re-cancels every later `await` in the scope), asyncio's is delivered once. Even so, cleanup that must finish (chat: saving the partial reply) runs inside `asyncio.shield(...)`, so a second cancel or the deadline can't interrupt it. If the outer task is cancelled again, `await shield(...)` raises immediately while the inner work continues, so every status change happens *inside* the shielded coroutine; nothing after the `await` is guaranteed to run.

The wrapper is the top of the task, so it catches `CancelledError` and doesn't re-raise it. Its final status depends on why it was cancelled:

| Cause | Final status |
|---|---|
| `POST …/cancel` | `cancelled` |
| Deadline (`asyncio.timeout` turns the cancel into `TimeoutError`) | `error`: "took too long" |
| Backend shutdown (§8) | `error`: "the backend restarted" |

`llm.py`'s `async with stream:` stays: a cancel propagates into the generator, which closes the HTTP stream and lets llama-server stop generating. Only its comment changes: it describes cancel now, not client disconnect.

## 8. Operational constraints

- **Hold strong references.** The event loop keeps only weak references to tasks; the registry dict is the strong reference.
- **Catch everything.** Any exception from the body marks the job `error` with a user-safe message, clears `active_job_id`, and sets the terminal `error` event. The detail goes to the log.
- **Deadline.** The body runs under `asyncio.timeout`, set per job type (`chat_reply`: `job_deadline_s`, ~600 s to start, long enough for a thinking-mode reply at full `max_tokens`; an agent turn with several planner and tool rounds will need more). The chunk read timeout, `max_tokens` and startup cleanup don't cover an `await` that never returns and never raises; without a deadline that job stays `running` and its conversation returns 409 until a restart.
- **Graceful shutdown.** The lifespan's shutdown cancels every running job and waits briefly, so partial work is saved and the jobs end `error` ("the backend restarted"). This matters in dev, where `fastapi dev` restarts on every code change.
- **Startup cleanup.** On boot, mark every remaining `running` job `error` and clear its `active_job_id`. This covers hard kills where shutdown never ran. No "detect on next check" logic.
- **Single worker.** The registry is in-process, so the backend runs with one worker (`fastapi dev` already does). More workers would split jobs from their watchers.

## 9. Request context and logging

Middleware gives every request a context that its log lines, and any job it starts, carry with them. Nothing is stored: the ids appear only in log lines and a response header. Code: `app/request_context.py`.

- **Middleware** (pure ASGI, not `BaseHTTPMiddleware`, which runs the endpoint in a separate task and buffers streaming responses). Per HTTP request it sets two contextvars:
  - `request_id`: a new UUID (hex), also returned as an `X-Request-ID` response header (exposed to the browser through CORS). An incoming `X-Request-ID` is ignored until there's a trusted proxy to set it.
  - `client_ip`: the client address. Named so it isn't confused with the CORS `Origin` header. Behind the reverse proxy this becomes `X-Forwarded-For`, trusted only from the proxy's address; that's a deploy-time change.

  uvicorn runs each request in its own task with an empty context, so the values never leak between requests and need no reset.
- **Unhandled errors.** Starlette's 500 handler sits outside user middleware, so the middleware catches errors itself: before the response has started, it logs the traceback (tagged) and sends a JSON 500 with `request_id` in the body and the header. CORS wraps the middleware, so that 500 gets CORS headers and the browser can read it; the cost is that preflights, which CORS answers itself, get no id or access line. After the response has started (a stream failing partway), it logs the traceback (tagged), re-raises, and uvicorn closes the connection; the access line still shows the 200 the stream started with.
- **Access log.** One line per request, written when the response finishes (so a stream's line shows its full duration): `GET /api/conversations 200 13ms 127.0.0.1`. It replaces uvicorn's access log, whose format can't carry the ids. `/api/health`, polled every 15 s, logs at DEBUG.
- **Jobs inherit it for free.** `asyncio.create_task` copies the current context into the new task, so a job's log lines keep the `request_id` of the request that created it. The wrapper also sets a `job_id` contextvar; set inside the task, it affects only that task.
- **Log filter.** A `logging.Filter` on the root *handler* (a logger's filters skip records from its child loggers) adds `request_id` and `job_id`, first 8 characters each, to every line: `INFO virgil.turns [req=3f2a91c0 job=9c1e44b2]  chat done: …`. Lines outside any request (startup, shutdown) have no tag.
- **Later readers.** The `audit` rows (Phase 6) store `request_id` and `client_ip`, read from the same contextvars. `decision_log` doesn't need them: its `job_id` leads to the event log. `user_id` stays a dependency (`current_user_id`), not a contextvar.

## 10. Why asyncio, and where Celery does and doesn't fit

Jobs are I/O-bound: a reply spends nearly all its time awaiting llama-server, and a research agent awaits the model and HTTP calls. asyncio interleaves those waits in one process, so a 30-minute job doesn't block other requests as long as it never does slow work without an `await` (CPU-heavy steps go through `asyncio.to_thread`). Running in the API process also makes live streaming trivial: the job and its watchers share memory. The real contention is downstream: one GPU, so concurrent jobs queue at llama-server, whatever the runner.

The cost is that jobs die with the process: every `fastapi dev` reload in dev, every deploy in production (§8 marks them `error`).

Chat generation: **not** Celery. Token-level streaming with per-event overhead is a poor fit for Celery's task machinery, and a lost reply is one Regenerate away.

Research-style and scheduled jobs: start on the same asyncio registry. When restart survival starts to matter, in order of preference:
1. **Resume on startup**: re-run unfinished jobs from their `jobs` rows instead of marking them `error`. Needs bodies that are safe to restart (or checkpoint).
2. **A separate worker process** running the same code, taking `queued` jobs from the `jobs` table (Postgres as the queue). API reloads no longer touch long jobs. The log then moves to a table: watchers read rows after their position, woken by Postgres `LISTEN/NOTIFY` instead of an `asyncio.Event`. The position model (§5) carries over unchanged.
3. **Celery + Redis**: built for many workers across machines and high volume. Unlikely to be needed at single-user scale.

## 11. Failure modes

Generic job behavior. What each case means for a chat reply is in Conversations and Chat §5.

| Scenario | Behavior |
|---|---|
| Client disconnects while the job runs | Its watcher ends; the task keeps running and the log keeps growing (§7) |
| Client reconnects | Resumes from `Last-Event-ID`, sent only what it missed (§5–6) |
| Explicit cancel | Body cleanup runs shielded; job `cancelled` (§7) |
| Cancel arrives during the body's finishing writes | Those writes are shielded and complete; the job ends with whatever status it reached |
| Body raises | Caught; job `error`, `active_job_id` cleared, terminal `error` event (§8) |
| Body hangs without raising | Deadline expires; cleanup runs, job `error` (§8) |
| Backend shuts down cleanly | Running jobs cancelled, cleanup runs, jobs `error` (§8) |
| Backend killed | Log lost; startup cleanup marks the job `error` (§8) |
| Second job for a busy conversation | 409, nothing written (§4) |
| Stream opened after the task ended, still in the registry | The log, the terminal event, `end` (§5) |
| Stream opened after eviction | Terminal event built from the `jobs` row, then `end` (§6) |

## 12. Build steps

Roadmap 1b, steps 1–4 (the chat side of each step is in Conversations and Chat §8):

1. [x] Request-context middleware, contextvars and log filter (§9)

Steps 2–3 land as roadmap step 2. Until roadmap step 3 adds the stream endpoint, `POST /api/chat` watches the job it just started and relays `job.watch()` as NDJSON (§6), so the frontend keeps working unchanged.

2. [x] Migration `c150f719b7bc`: `jobs`, `conversations.active_job_id` (§3); schema doc regenerated
3. [x] Registry, `start_job` with the atomic claim, the task wrapper (deadline, catch-all, `job_id`), shutdown and startup cleanup (§4, §8); the log, `publish` and `watch()` with joining and positions (§5)
4. [x] `GET /api/jobs/{id}/stream` as SSE: `Last-Event-ID`, the eviction fallback, keepalive (§6)
5. [x] `POST /api/jobs/{id}/cancel` (§7). A job cancelled before its task first runs only gets the flag: a task cancelled before its first step never runs its handlers, so `_run` checks `cancel_requested` first thing (`eager_start` would also do it, but uvloop's `create_task` doesn't accept it)

## 13. Open questions

- Grace period for finished jobs in the registry: ~30 s is a guess.
- Deadline length: ~600 s to start; revisit once thinking-mode reply lengths are measured.

Settled:
- Watching many jobs at once (§14): built as the [Monitor](Monitor.md) (sidebar running indicator, the hub and its stream), Nov 21–22, 2026.
- A durable record of each model and tool call (§15): the [Event Log](Event%20Log.md)'s `events` table, built Nov 1–2, 2026.
- `job_events`: dropped; the `jobs` table and logs cover observability (§3).
- Delivery to watchers (Oct 11, 2026): an append-only log read by per-watcher positions, streamed as SSE with the position as the event id (§5–6). Snapshot + per-watcher queues over NDJSON was the earlier design (§5, alternative considered).
- Stream client: SSE parsed in `lib/api` over the injected `fetch`, with its own reconnect, not `EventSource`, so the code is shared with React Native (§6). The terminal error event stays `error`: with no `EventSource`, nothing clashes with the name.
- Research jobs: same registry, log and watchers, with their own event kinds; Celery + Redis only once restart survival matters (§10).
- Context middleware: lands with the jobs, since a detached job's log lines are otherwise untraceable (§9).

## 14. Later: watching many jobs

Status: noted Oct 14, 2026. Built Nov 21–22, 2026 as the [Monitor](Monitor.md); this section is kept for the reasoning. Nothing in §5–6 changed for it.

The job stream (§6) answers "show me everything this one job is doing." A dashboard of several running jobs, or a spinner in the sidebar next to each conversation with a running reply, asks a different question: what is running across all my jobs, and roughly where is each one. That's two levels of detail:

| Level | Example | Needs | Mechanism |
|---|---|---|---|
| **Summary** | Sidebar spinner per conversation; dashboard cards ("Research: reading immich docs…") | Which jobs are running, their type, current stage, finished or not | One endpoint or feed covering all the user's jobs |
| **Detail** | The open chat; an expanded dashboard card | Every token, every step | The per-job stream (§6) |

Not one stream per job for the summary: every token of every job would flow just to update a spinner, and in dev a few running jobs would use up the browser's ~6 connections per host (§6).

**Stage 1, polling** (start here):
- `GET /api/conversations` list items include `active_job_id`; the sidebar shows a spinner when it's set.
- `GET /api/jobs?status=running`: the user's running jobs with `id`, `type`, `conversation_id`, `created_at` and `progress`.
- The frontend polls these every few seconds while something is running (TanStack Query `refetchInterval`), and slowly (30–60 s) otherwise, so a job started elsewhere (another device, later a schedule) still shows up.

**Stage 2, a user-level feed**, only if polling's lag bothers in practice. *Superseded Nov 21, 2026: built as the `job` topic on the [Monitor](Monitor.md) hub (Monitor §4, §8, §14 step 3) rather than its own endpoint and wake-up. Kept below for the reasoning; the costs and the visible-only rule carry over.*
- `GET /api/jobs/events`: one SSE stream per tab with lifecycle changes only (started, stage changed, finished), never tokens.
- The same sleep-and-wake pattern as §5, one level up: a per-user `changed` event, rung when any of the user's jobs starts, changes stage or finishes.
- No ids or log: a reconnect refetches the (small) list.
- Costs: one open connection per tab while the app is open (one sleeping coroutine server-side, a ping every 15 s), on top of the open chat's own stream; on HTTP/1.1 several tabs approach the connection limit. Open it only while the tab is visible (refetch on becoming visible) and only on pages that show the summary.

**Progress**: the summary needs a one-line current state, not the log. Each job keeps a `progress` value the body overwrites as it goes: chat `"replying"` or `"summarizing conversation"`; research `{"stage": "reading", "detail": "immich.app/docs"}`; an agent turn `{"agent": "github_agent", "tool": "get_file"}`. State, not history: replaced, never appended.

**What it needs from the job layer**: `type` and `created_at` on the in-memory `Job` (to label and sort cards), a registry lookup of a user's running jobs, and a `progress` field with a setter. All small; add them when the summary level is built.

## 15. Later: recording each step

Status: noted Oct 14, 2026. Superseded Oct 18, 2026 by [Event Log](Event%20Log.md): one append-only `events` table, where a model call is an `llm.call` row. Kept below for the reasoning.

What's recorded today: log lines tagged with `request_id` and `job_id` (§9), and the `jobs` row (status, error, `created_at` to `finished_at`). Planned: `decision_log` in 1c, one row per planner round with the structured decisions as JSONB (Virgil Agentic Architecture — Consolidated Design, "Observability & Audit Schema"). That records *why* the agent did what it did.

The gap: nothing durable records *how each model or tool call went*. A chat turn already makes several model calls (the reply, the title, later summarizing), and their stats (time to first token, token counts, context used) exist only in the `chat done:` log line; the `done` event that carries them isn't kept. The in-memory log (§5) can't fill this: it's evicted ~30 s after the job ends, and it's a delivery mechanism, not a record.

A small table, one row per model or tool call, would fill it:

```
job_steps
  id, job_id, parent_id (nullable: a tool call inside an agent step),
  kind ('llm' | 'tool'), name ('chat_reply', 'title', 'summarize', 'github.get_file'),
  started_at, duration_ms, status ('ok' | 'error' | 'cancelled'), error,
  model, prompt_tokens, gen_tokens, ttft_ms, ctx_used,
  data JSONB   -- step-specific: truncated inputs and outputs, thinking text if wanted
```

- **`decision_log` keeps the why; `job_steps` records what, how long and how much.** Both are keyed by `job_id`.
- **The body writes it, never the log**, in its own short session after each call. A failed write is logged and ignored, like a failed title (Conversations and Chat §3.3).
- **Postgres is enough at single-user scale.** Langfuse or an OpenTelemetry stack would add a UI but bring their own services; they fit the roadmap's later cross-service observability service better.
- **Cheap to start**: in 1b, the reply's `done` stats and the title call become two `llm` rows; Phase 4 adds agent and tool rows with `parent_id`.

To decide before building it:
- How much of the prompts and outputs to store: full prompts make replaying a bad run possible but are large. One middle ground: full on errors, truncated otherwise.
- When: alongside roadmap step 2 (recorded from the first job on), or as its own small step after it.
