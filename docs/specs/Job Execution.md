# Job Execution

Sep 28, 2026 · @Matthew Herradura

Status: design, not yet implemented. Split from "Job Execution and Context Budgeting" on Oct 9, 2026: everything specific to a chat turn (prompt assembly, context budget, summarization, what a stopped reply saves) moved to [Conversations and Chat](Conversations%20and%20Chat.md).
Roadmap: Phase 1b — Jobs, Stop & Context Budget. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: Phase 1a persistence (`conversations`, `messages` in Postgres)
Blocks: `decision_log` (logs against `job_id`), Phase 4 multi-round loop (a turn's rounds live inside one job), research jobs
Related: [Conversations and Chat](Conversations%20and%20Chat.md) (chat replies, the first job type)

How long-running work runs independently of the request that started it: the `jobs` table, the in-process registry, streaming and reconnecting, cancel, and the request context every log line carries. Generic on purpose; each job type's own behavior lives in its own spec.

## 1. Problem

Work is tied to the connection. `stream_chat` runs inside the request handler: if the client disconnects (closed tab, lost wifi, navigated away), Starlette cancels the generator, which closes the HTTP stream to llama-server and stops generation. The same would be true of any agentic task (codebase search, doc generation, research) built that way.

The desired behavior is to fire a request, leave, and come back later to see either progress or the finished result. That requires the work to have its own lifecycle that a request merely observes.

## 2. Core concept

A **job** is any unit of work the user fires off and may want to check on independently of whether they're connected: a chat reply, a research run, a codebase search, a generated document. The frontend is a **subscriber** to a job's output, not the thing driving it.

Test for "should this be a job": (a) does it produce output incrementally over a meaningful span of time, and (b) would the user plausibly want to walk away and come back? A chat reply and a research run pass both. A title-generation call or a classifier call passes neither; those stay plain awaited function calls inside whatever job (or request) invokes them.

A job has three layers: the **trigger** that starts it (an HTTP request now; a schedule or a button later), the **job** itself (the `jobs` row, status, body, published progress), and the **runner** that executes it (an asyncio task in the backend now; possibly a separate worker later). `app/jobs.py` holds no HTTP or chat code, so any trigger calls the same `start_job`.

Chat replies are the first job type (`chat_reply`). A chat job is one **turn**: in Phase 4 all of a turn's planner rounds run inside the same job, and `decision_log.turn_id` is the `job_id`.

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
- No `job_events` table. The `jobs` table plus structured logs (§9) cover observability; the snapshot (§5) is the reconnect mechanism.

## 4. Lifecycle

1. **The endpoint does its quick work first**: validation, ownership checks, and the writes that can still fail with a real HTTP status (404, 422).
2. **Claim the conversation, in the same transaction as those writes.** Insert the `jobs` row, then `UPDATE conversations SET active_job_id = :job WHERE id = :conv AND active_job_id IS NULL`. No row updated means a job is already running: roll back and return **409**. One active job per conversation, checked atomically (no read-then-write race), and a 409 leaves nothing behind.
3. **Spawn a detached task** with `asyncio.create_task`, not awaited by the request handler, and store it in the registry (§8, strong references).
4. **Return immediately** with the `job_id` (plus whatever the job type needs, e.g. `conversation_id`). The request that created the job is not the thing running it.
5. **The task runs the job type's body** inside a common wrapper: deadline, catch-all, `job_id` in the log context (§8–9). It is unaffected by whether any client is connected.
6. **Finish, in this order:**
   1. The body writes its result (for chat: the reply message).
   2. One transaction: set `jobs.status` and `finished_at`, and clear `conversations.active_job_id` (`WHERE active_job_id = :job`).
   3. Publish the terminal event (`done`, `error`, or `cancelled`) to subscribers.

   Clearing `active_job_id` before publishing means a client that sends again on seeing `done` never gets a 409.
7. **Optional follow-up work after the terminal event.** A job type may do non-essential work after finishing (chat: the title). The job is already `done`; the stream stays open until the task ends, so a client that refetches on stream close sees the result. Failures here are logged, never reported.
8. **Grace period.** The finished job stays in the registry for ~30 s after the task ends, then is evicted.

## 5. Snapshot, not event replay

An alternative to §5–6, an append-only log read through per-watcher cursors and streamed as SSE, is written up in §14. Undecided; settle it before 2b is built.

Rather than logging every event and replaying the log on reconnect, each running job keeps a **live snapshot**: the reduction of all events so far into current state.

```python
{
    "type": "snapshot",
    "job_id": "...",
    "status": "running",
    "seq": 147,          # monotonically increasing, one per published event
    # job-type fields, e.g. for chat:
    "content": "accumulated answer so far",
    "thinking": "accumulated reasoning so far",
}
```

`job.publish(event)` applies the event to the snapshot, increments `seq`, and puts the event on every subscriber's queue. The snapshot shape is per job type (chat has `content`/`thinking`; a research job would have per-stage status); the registry and publish mechanism are shared.

In-process (single backend, single GPU) is enough at this scale; no Redis unless backend-restart survival becomes a real need. If the backend restarts mid-job, the job is marked `error` and the user can retry (§8).

## 6. Subscribing and reconnecting

```
GET /api/jobs/{job_id}/stream   → NDJSON: one `snapshot` event, then live events
```

- **404** if the job doesn't exist or isn't the user's.
- **In the registry**: the endpoint reads the snapshot and registers the subscriber's queue in the same synchronous block, with no `await` between them. In a single asyncio process nothing can run in between, so there's no snapshot/subscribe race to handle client-side, and no need to keep past events to serve "everything after seq N." If the task has already ended, the snapshot is followed by the terminal event and the stream closes.
- **Evicted**: the endpoint builds the terminal event from the `jobs` row (`done`, `error` with `jobs.error`, or `cancelled`) and closes. It carries no stats; the client refetches whatever the job produced.

The snapshot is rendered as current state, not replayed (no typing animation). Because every connection starts with a fresh snapshot, reconnecting after a dropped connection is just "open the stream again"; NDJSON over `fetch` (the existing protocol) is enough, no `EventSource`.

A disconnect only removes the subscriber's queue. Nothing about the job changes.

## 7. Cancel vs. disconnect

These are distinct signals:

- **Disconnect** (closed tab, dropped connection): the subscriber is removed; the task keeps running. For a single-user homelab, "close the tab, lose the reply" is worse than occasionally generating a reply nobody watches live.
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
- **Catch everything.** Any exception from the body marks the job `error` with a user-safe message, publishes an `error` event, and clears `active_job_id`. The detail goes to the log.
- **Deadline.** The body runs under `asyncio.timeout` (`job_deadline_s`, ~600 s to start; long enough for a thinking-mode reply at full `max_tokens`). The chunk read timeout, `max_tokens` and startup cleanup don't cover an `await` that never returns and never raises; without a deadline that job stays `running` and its conversation returns 409 until a restart.
- **Graceful shutdown.** The lifespan's shutdown cancels every running job and waits briefly, so partial work is saved and the jobs end `error` ("the backend restarted"). This matters in dev, where `fastapi dev` restarts on every code change.
- **Startup cleanup.** On boot, mark every remaining `running` job `error` and clear its `active_job_id`. This covers hard kills where shutdown never ran. No "detect on next check" logic.
- **Single worker.** The registry is in-process, so the backend runs with one worker (`fastapi dev` already does). More workers would split jobs from their subscribers.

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
- **Later readers.** `decision_log` (1c) stores the full `request_id`; the `audit` rows (Phase 6) store `request_id` and `client_ip`. Both read the same contextvars. `user_id` stays a dependency (`current_user_id`), not a contextvar.

## 10. Why asyncio, and where Celery does and doesn't fit

Jobs are I/O-bound: a reply spends nearly all its time awaiting llama-server, and a research agent awaits the model and HTTP calls. asyncio interleaves those waits in one process, so a 30-minute job doesn't block other requests as long as it never does slow work without an `await` (CPU-heavy steps go through `asyncio.to_thread`). Running in the API process also makes live streaming trivial: the job and its subscribers share memory. The real contention is downstream: one GPU, so concurrent jobs queue at llama-server, whatever the runner.

The cost is that jobs die with the process: every `fastapi dev` reload in dev, every deploy in production (§8 marks them `error`).

Chat generation: **not** Celery. Token-level streaming with per-event overhead is a poor fit for Celery's task machinery, and a lost reply is one Regenerate away.

Research-style and scheduled jobs: start on the same asyncio registry. When restart survival starts to matter, in order of preference:
1. **Resume on startup**: re-run unfinished jobs from their `jobs` rows instead of marking them `error`. Needs bodies that are safe to restart (or checkpoint).
2. **A separate worker process** running the same code, taking `queued` jobs from the `jobs` table (Postgres as the queue). API reloads no longer touch long jobs. Progress then needs DB polling or Postgres `LISTEN/NOTIFY` to reach subscribers.
3. **Celery + Redis**: built for many workers across machines and high volume. Unlikely to be needed at single-user scale.

## 11. Failure modes

Generic job behavior. What each case means for a chat reply is in Conversations and Chat §5.

| Scenario | Behavior |
|---|---|
| Client disconnects while the job runs | Subscriber removed; the task keeps running and the snapshot keeps updating (§7) |
| Explicit cancel | Body cleanup runs shielded; job `cancelled` (§7) |
| Cancel arrives during the body's finishing writes | Those writes are shielded and complete; the job ends with whatever status it reached |
| Body raises | Caught; job `error`, `error` event published, `active_job_id` cleared (§8) |
| Body hangs without raising | Deadline expires; cleanup runs, job `error` (§8) |
| Backend shuts down cleanly | Running jobs cancelled, cleanup runs, jobs `error` (§8) |
| Backend killed | Snapshot lost; startup cleanup marks the job `error` (§8) |
| Second job for a busy conversation | 409, nothing written (§4) |
| Stream opened after the task ended, still in the registry | Snapshot, then the terminal event (§6) |
| Stream opened after eviction | Terminal event built from the `jobs` row (§6) |

## 12. Build steps

Roadmap 1b, steps 1–4 (the chat side of each step is in Conversations and Chat §8):

1. [x] Request-context middleware, contextvars and log filter (§9)

Steps 2–3 land as roadmap step 2. Until roadmap step 3 adds the stream endpoint, `POST /api/chat` subscribes to the job it just started and relays its events (same subscribe code §6 uses), so the frontend keeps working unchanged.

2. [x] Migration `c150f719b7bc`: `jobs`, `conversations.active_job_id` (§3); schema doc regenerated
3. [ ] Registry, `start_job` with the atomic claim, the task wrapper (deadline, catch-all, `job_id`), shutdown and startup cleanup (§4, §8)
4. [ ] `GET /api/jobs/{id}/stream`, snapshot first (§5–6)
5. [ ] `POST /api/jobs/{id}/cancel` (§7)

## 13. Open questions

- Grace period for finished jobs in the registry: ~30 s is a guess.
- Deadline length: ~600 s to start; revisit once thinking-mode reply lengths are measured.
- Delivery to watchers: snapshot + per-subscriber queues over NDJSON (§5–6), or an append-only log + cursors over SSE (§14). Leaning §14. Decide before 2b.
- If §14: rename the `error` event to `failed`, since `EventSource` also fires `error` for network drops.

Settled:
- `job_events`: dropped; the `jobs` table and logs cover observability (§3).
- Research jobs: same registry and publish mechanism with a type-specific snapshot; Celery + Redis only once restart survival matters (§10).
- Context middleware: lands with the jobs, since a detached job's log lines are otherwise untraceable (§9).

## 14. Alternative: append-only log, cursors and SSE

Status: proposed Oct 11, 2026, not adopted. Replaces §5–6 if chosen; everything else (lifecycle, cancel, the wrapper, cleanup) is unchanged.

### Why consider it

§5–6 keep the same text in two places: the snapshot, and a copy of each event in every subscriber's queue. Keeping them consistent needs the "no `await` between reading the snapshot and registering the queue" rule, the job has to track its subscribers, and every disconnect has to remove a queue. Reconnecting always starts over with a full snapshot, and the frontend owns the reconnect logic.

The snapshot has to exist anyway for late joiners. If watchers read it directly, the queues aren't needed.

### Queue vs cursor

- **Queue (mailboxes)**: `publish` copies each event into every watcher's buffer; a watcher takes items out. What's left in its buffer is what it hasn't seen. The job must know its watchers, and a late joiner needs a separate snapshot.
- **Cursor (one book, many bookmarks)**: `publish` appends to one list and signals "something changed". Each watcher holds an integer, its position in that list, and on waking sends everything from its position to the end. The job doesn't know who's reading; a late joiner starts at 0, which *is* the snapshot.

| | Queue (§5–6) | Cursor (this section) |
|---|---|---|
| A watcher owns | A buffer of unread events | One integer |
| `publish` | Updates the snapshot and copies into each queue | Appends to the log, `notify_all()` |
| Late join | Snapshot event, then live | Same loop, starting at 0 |
| Disconnect | Remove the queue from `subscribers` | Nothing: the integer goes with the coroutine |
| Slow or half-dead watcher | Its queue grows | Nothing grows; it gets one larger chunk later |
| Reconnect | Fresh snapshot | Resume at the old position |

### The job

```python
@dataclass
class Job:
    id: UUID
    user_id: UUID
    conversation_id: UUID | None
    status: str = "running"
    log: list[tuple[str, str]]          # [("thinking", "..."), ("token", "Imm"), ...], append-only
    terminal: dict | None = None        # done / failed / cancelled, set once
    ended: bool = False                 # task fully finished, follow-up work included
    changed: asyncio.Condition          # wakes watchers
    task: asyncio.Task | None = None
```

No `snapshot`, reducer, `seq` or `subscribers`. `publish(kind, text)` appends one entry and notifies. `watch(after=0)` is an async generator: send everything from `after` to the end of the log, coalesced into one event per run of the same kind; then the terminal event once it's set; then `end` once `ended`; otherwise wait on `changed`. The cursor is the log index, sent as the event id.

It's the same loop for the first connection, a reconnect and a tab opened mid-job. A watcher that wakes after a burst sends "Immich is slow because" as one event, not four.

### Stream protocol

`GET /api/jobs/{job_id}/stream` returns `text/event-stream`:

```
id: 147
event: token
data: {"content": "Immich is slow"}

id: 152
event: done
data: {"finish_reason": "stop", "ctx_used": 5120, ...}

event: end
data: {}
```

- **In the registry**: start at `Last-Event-ID` (0 when absent) and relay `job.watch(after=...)`.
- **Evicted**: the terminal event built from the `jobs` row, then `end`.
- **Not found, or not the user's**: 404. `EventSource` doesn't retry on a non-200.
- **A reconnect after `end`** (the client didn't close): 204, which tells `EventSource` to stop for good.
- **Keepalive**: a `: ping` comment every 15 s, so proxies don't drop a stream while the model thinks, and a half-dead connection fails on write sooner.

Events: `thinking` and `token` (text chunks, possibly several tokens each), `status`, then exactly one of `done` / `failed` / `cancelled`, then `end`. `end` is needed because `EventSource` can't tell a clean close from a dropped connection; it reconnects after both. It replaces "refetch when the stream closes": `done` means the reply is complete (unlock send, refetch messages); `end` means follow-up work is done too (refetch the conversation list, `es.close()`).

`job.watch()` yields plain dicts; the endpoint picks the format. In step 2, `POST /api/chat` relays the same generator as NDJSON without ids, so the frontend is unchanged until step 3.

### Frontend

```ts
const es = new EventSource(`${API}/api/jobs/${jobId}/stream`, { withCredentials: true });
es.addEventListener("thinking", e => appendThinking(data(e).content));
es.addEventListener("token",    e => append(data(e).content));
es.addEventListener("done",     e => { finishReply(data(e)); refetchMessages(); });
es.addEventListener("failed",   e => showError(data(e).message));
es.addEventListener("end",      () => { es.close(); refetchConversations(); });
```

- **Reconnecting is the browser's job**: after a drop it reconnects in ~3 s (the server can set `retry:`) and sends `Last-Event-ID`. No reconnect code in `useChat`.
- **Opening a conversation** with `active_job_id` set opens its stream; leaving calls `es.close()`. Forgetting to close wastes a connection until `end`; it can't break anything.
- The backend's CORS needs `allow_credentials=True` (the origin is already explicit).

### Costs

- **Only state goes through the log.** Fine for chat (text plus a final status) and research jobs (the current stage is state). A one-off event that isn't part of the job's state has no place in it.
- **Memory**: one small tuple per chunk, ~100 bytes of overhead per token; a 4,000-token reply is ~0.5 MB, held until eviction. If that ever matters, the body can merge tokens every ~50 ms before publishing.
- **`EventSource` is GET-only and can't set headers.** The stream is already a GET; auth has to be cookie-based (Phase 6), the natural fit for a browser app.
- **~6 connections per host over HTTP/1.1**, the dev setup; each open stream holds one. Gone behind the HTTP/2 reverse proxy.
- **Our `error` event clashes with `EventSource`'s own `error`** (network drops), hence `failed`.

### What it changes

- §5–6: replaced by this section.
- §11: the reconnect rows simplify (resume from `Last-Event-ID`; no snapshot).
- Conversations and Chat §2 (stream events) and §6 (reconnect logic, refetch on close).
- Build: 2b builds the log, `Condition` and `watch()`; 3a speaks SSE; 3c shrinks to opening the stream on `active_job_id` and attaching on 409.
