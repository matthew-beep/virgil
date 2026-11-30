# Event Log

Oct 18, 2026 · @Matthew Herradura

Status: implemented Nov 1–2, 2026 (migration `6eeb09fb7d34`, `app/event_log.py`, `app/api/events.py`). Design settled Oct 29, 2026: the alternatives raised in review are decided in §10. Replaces the `job_steps` table sketched in [Job Execution](Job%20Execution.md) §15.
Roadmap: Phase 1b step 7. Planned before step 6 (summarizing) but built after it, so §4.7's events are added to existing code. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: the jobs machinery and request context ([Job Execution](Job%20Execution.md) §9)
Related: [Conversations and Chat](Conversations%20and%20Chat.md) (the chat turn these events trace), `decision_log` (1c, the *why* behind an agent's choices), `audit` (Phase 4/6, §8)

A durable record of what happens in each chat turn: one row per event, written as it happens, so a turn from yesterday can be traced after the terminal output is gone.

## 1. Problem

Log lines go to the terminal and are lost on restart. The in-memory job log, which carries the `done` stats, is evicted ~30 s after a job ends. What's durable today is the `messages` table and one `jobs` row per job (status, user-facing error, start and finish times). So it's possible to see *what* was said and *whether* a job failed, but not *how* a turn went: time to first token, tokens, context used, whether the title failed, or the cause behind an error.

**The event log is a diagnostic record, not a source of truth.** State lives in `jobs`, `messages` and `conversations`; nothing reads events to decide what the app does. A missing row is a gap in the story, never a wrong answer, which is what lets writing be best-effort (§3). Anything that must never be lost belongs in `audit` (§8).

## 2. Table

```
events
  id               uuid, PK          uuid7, made by record_event: time-ordered, known before the insert
  at               timestamptz       set by record_event when the event happens, not on insert
  kind             text              'job.started', 'llm.call', …
  level            text              'info' | 'warning' | 'error'
  user_id          uuid, nullable    no FK
  conversation_id  uuid, nullable    no FK
  job_id           uuid, nullable    no FK
  request_id       text, nullable    same id as the log tag and X-Request-ID
  data             jsonb             the event's own fields (§4)
```

- **Append-only.** Rows are never updated.
- **The id is made in app code, not by the database.** A uuid7 starts with a timestamp, so `ORDER BY id` is time order. Because it exists before the row is written, it can name the event elsewhere: a live view (§7) and, later, agent spans (§9).
- **No foreign keys.** The writer inserts a moment after the event; a conversation deleted in that gap would violate an FK and drop the whole batch (§3). A log should also outlive what it describes: a deleted conversation's rows keep their `conversation_id`.
- **No client details** (IP, user agent) for now. `request_id` is enough to join them in later if they're ever stored.
- Indexes: `(job_id)`, `(conversation_id)`, `(request_id)`, `(at)`, and `(level, at)` for finding errors.

## 3. Writing events

Code lives in `app/event_log.py` (`app/events.py` is already taken by the SSE event types); the model is `LogEvent`.

**`record_event(kind, level="info", user_id=None, conversation_id=None, job_id=None, **data)`** is a plain function, not async. It builds the row, puts it on an in-memory `asyncio.Queue` with `put_nowait`, and returns at once:

- Makes the `id` (uuid7) and sets `at`, when the event happens: the row is written a moment later.
- Fills `request_id` from the contextvars, and `job_id` and `user_id` when the caller doesn't pass them: `job_id` is set by the job wrapper, `user_id` by the `current_user_id` dependency once it runs (so the middleware's `http.error` gets it too). A job copies its request's context, so its rows keep the id of the request that started it. `conversation_id` is passed by the caller.
- Turns `data` into plain JSON straight away (a UUID or datetime becomes a string), so a value Postgres can't store fails nothing later.
- Also logs the event as a normal log line, so the terminal and the table tell the same story.
- **Never raises and never waits.** Callers don't `await` it, so it adds no delay to a turn, works from plain functions (the middleware's `_log_access`), and needs no shielding inside a cancelled job: a Stop can't interrupt a call that never yields.

**The writer** (`_run_writer`) is one long-running task that drains the queue: it waits for an event, takes whatever else is already queued, and writes the batch in one insert in its own session. Separate from any caller's transaction, so an event is kept even if the caller rolls back.

- **When it runs.** Everything shares one event loop, so the writer runs the next time the recording code reaches an `await` (the next token, a database call). In a streaming turn that's within milliseconds. Events recorded between two such points go in one batch on their own.
- **Order is kept**: the queue is first in, first out, and there's one writer.
- **A failed write is logged and the batch dropped**, like a failed title. No retry. Recording must never break a chat.
- **A 5 s timeout around each write** (`asyncio.timeout`), covering the wait for a pooled connection as well as the insert, so an unreachable or hung database fails the batch instead of holding the writer while the queue grows. Chosen over `statement_timeout`, which only limits a query once it's running.
- **Not tied to one table.** The writer adds whatever model rows it's handed, so a second table (§8's `ui_events`) can share the queue and writer later.

**Recording around a state write.** Where the code already writes to the database (`_finish`, `_save_reply`, `start_turn`, the title and summary saves), commit first, then call `record_event`. If the commit fails, record the failure instead (`reply.save_failed`, an error-level row). The event never claims something that didn't commit, and a failed write still gets recorded, which an event inside the same transaction would lose (§10.3). The cost: a hard kill between the commit and the writer's insert leaves the state change without its event, which §1 accepts.

**Lifecycle** (`main.py` `lifespan`): `event_log.start()` at startup creates the writer task. `event_log.shutdown()` runs after `jobs.shutdown()` (so cancelled jobs' final events are queued) and before the engine is disposed: it detaches the queue, so later events only reach the terminal, puts a stop marker at its end, and waits up to 5 s for the writer to write everything before it and return. Only if that times out is the writer cancelled; cancelling first could interrupt an insert and lose its batch. Before `start()` and after `shutdown()` (scripts, tests), events only reach the terminal.

**What can be lost**: a clean stop (Ctrl+C, a dev reload) writes everything out first. A hard kill (`kill -9`, power loss) loses whatever was still queued, at most a few milliseconds of events. Postgres being down loses the batches that failed, with a warning in the log.

The middleware records only what nothing else can see (§4.6). Everything else is recorded by the code where it happens: middleware sees a request from the outside (method, path, status), not what the request did, and a job keeps running after its request has returned.

## 4. Events

### 4.1 Sending a message

`turns.py` `start_turn`, called from `api/chat.py`.

| Event | When | `data` |
|---|---|---|
| `conversation.created` | A message arrives with no `conversation_id` | placeholder title |
| `message.sent` | The user's question is saved | length in characters, `think` |
| `message.regenerate` | Regenerate asked for; no new question saved | — |
| `chat.rejected` | `start_turn` refuses: 409 busy, 409 nothing to regenerate, 404 not found | status, reason |

### 4.2 The job

`jobs.py` `start_job`, `_run`, `_finish`, `fail_orphaned_jobs`.

| Event | When | `data` |
|---|---|---|
| `job.started` | The task starts | type (`chat_reply`), deadline |
| `job.finished` | Ends as `done` | duration |
| `job.cancelled` | Ends as `cancelled` (the user's stop) | duration |
| `job.error` | Ends as `error` | the message the user saw; the cause (`reported by the job`: the body's own error, recorded in detail by its own event; `deadline`, `shutdown`, `crash`, `no terminal event`); traceback, truncated, for a crash |
| `job.status_save_failed` | `_finish` couldn't write the final status | the status it meant to save, error |
| `job.orphaned` | At startup, a job left `running` by a dead process is marked error. One row per job, under its own ids, so the job's timeline ends here | the message, `started_at` (the row's `created_at`) |

### 4.3 The reply

`turns.py` `run_turn`; the `decision` events come from `agents/orchestrator.py`.

| Event | When | `data` |
|---|---|---|
| `llm.call` (name `decision`) | The decision call returns or fails | total ms, `prompt_n`, `cache_n`, gen tokens, status |
| `decision.made` | The form parsed | next action, confidence, latency ms |
| `decision.failed` | The call failed or the form didn't parse. No row, and the reply still happens | error type, error, the start of the raw output if there was one |
| `decision.save_failed` | The `decision_log` write failed or timed out. The reply still happens | error type, error |
| `llm.first_token` (name `chat_reply`) | The first thinking or answer chunk arrives. Tells "the model answered, then stopped" from "it never answered" | which kind of chunk |
| `llm.call` (name `chat_reply`) | The stream ends, successfully or not | model, ttft ms, total ms, ctx used / max, gen tokens, tok/s, finish reason, think, status |
| `reply.saved` | The assistant message is written | length, `truncated`, model |
| `reply.cut_short` | A partial reply is saved | length so far, why (`stopped`, `model error`, or `interrupted`: the deadline or shutdown; `job.error`'s cause tells which) |
| `reply.empty` | The model returned nothing, or ran out of room while thinking | finish reason |
| `reply.save_failed` | The database write failed | error |

### 4.4 The title

`titles.py` `generate_title`, after a conversation's first reply.

| Event | When | `data` |
|---|---|---|
| `llm.call` (name `title`) | The title call returns or fails | total ms, status |
| `title.set` | The title is written | title |
| `title.failed` | The call errored or returned nothing usable | error or raw output |

### 4.5 Outside the turn

| Event | Where | `data` |
|---|---|---|
| `conversation.deleted` | `api/conversations.py` | — (the conversation id is a column) |
| `conversation.delete_refused` | `api/conversations.py`: 409, a reply is running | status |
| `job.cancel_requested` | `api/jobs.py` cancel | — |

### 4.6 Middleware

| Event | When | `data` |
|---|---|---|
| `http.error` | An unhandled exception, or any 5xx response. Not 4xx: the ones worth keeping are recorded by their handler (`chat.rejected`) (§9) | method, path, status, ms; traceback, truncated, for an unhandled exception |

### 4.7 With 1b step 6

Specified in [Conversations and Chat](Conversations%20and%20Chat.md) §4.4–4.5. Recorded since Nov 1.

| Event | When | `data` |
|---|---|---|
| `chat.rejected` (413) | A message too long for the context window is refused | message tokens, limit |
| `llm.call` (name `summarize`) | The summary call returns or fails | total ms, tokens, status |
| `summary.done` | The summary is saved | messages folded, tokens before / after |
| `summary.failed` | The summary call failed (before the request: the turn falls back to dropping the oldest messages) | when, error |
| `context.dropped` | Summarizing failed and the oldest messages were left out of this prompt | how many |

### 4.8 Left out

- **Tokens and stream events**: hundreds of rows per reply; `llm.call` holds the totals, time to first token included.
- **Opening or reconnecting to a stream** (`GET /jobs/{id}/stream`): noisy, and only useful for debugging the stream itself. Add if it ever misbehaves.
- **Reads** (listing or opening conversations) and **health polls**.
- **Prompts and full outputs**: the `messages` table has the text. Errors may carry a truncated excerpt.
- **Start events for model calls** (`llm.started`): `llm.call` is recorded at the end, and its start is `at` minus total ms. Worth adding with agents, if a live view needs to show a call in progress.

## 5. What a turn looks like

A normal first turn, about nine rows:

```
message.sent → job.started → llm.call (decision) → decision.made
  → llm.call (chat_reply) → reply.saved → job.finished
  → llm.call (title) → title.set
```

Useful queries:

```sql
-- Recent errors
SELECT at, kind, data FROM events WHERE level = 'error' ORDER BY at DESC LIMIT 50;

-- One turn, start to finish
SELECT at, kind, data FROM events WHERE job_id = '…' ORDER BY id;

-- Everything one request caused (from an X-Request-ID shown in the UI)
SELECT at, kind, data FROM events WHERE request_id = '…' ORDER BY id;

-- Reply speed over the last day
SELECT at, data->>'ttft_ms', data->>'gen_per_sec' FROM events
WHERE kind = 'llm.call' AND data->>'name' = 'chat_reply' AND at > now() - interval '1 day';
```

## 6. Reading events

`GET /api/events`, newest first, one page at a time:

| Parameter | |
|---|---|
| `job_id`, `conversation_id`, `request_id` | One turn, one conversation, everything one request caused |
| `level`, `kind` | Errors only; one or more kinds (`?kind=llm.call&kind=reply.saved`) |
| `include_unowned` | Also rows with no user: a crash before auth ran. Off by default |
| `before` | The last id of the previous page: `WHERE id < :before ORDER BY id DESC`. uuid7s sort by time, so this needs no offset and stays fast |
| `limit` | Default 100, capped |

Returns `{events, next_before}`; `next_before` is null on the last page. Scoped to the current user; `include_unowned` adds rows with no `user_id`, and becomes admin-only once Phase 6 brings more users. No frontend calls it yet: until the jobs dashboard, it's read through FastAPI's `/docs`. This is how the dashboard and any later tooling read the log; Grafana can also read the table directly for charts.

## 7. Seeing what's happening

The dashboard's questions are mostly about jobs, and are answered from jobs, not from this log:

- **What's running now**: the in-memory job registry (`get_job` and friends), through `GET /api/jobs?state=active`. It already knows exactly what's running.
- **What finished that I haven't seen**: the `jobs` table plus a "seen" marker, through `GET /api/jobs?state=unseen`. A read-state question, so it goes to the source of truth: the log may be missing a row (§1). Which marker is open (§9).
- **Keeping it current**: re-fetch every few seconds at first. If the lag matters, `start_job` and `_finish` push a "jobs changed, re-fetch" notice to open dashboards; no history is kept for it.
- **What happened in that job**: `GET /api/events?job_id=…` (§6).

A live tail of events is optional and needs no buffer: `record_event` would hand each event to whoever is connected at that moment, and anything older comes from `GET /api/events`. It's in-memory push, like the job stream, which works because the backend runs one process. With more than one, the push would move to Postgres `LISTEN/NOTIFY` and callers wouldn't change. Not part of step 7; specced in [Monitor](Monitor.md) §5.

## 8. Other observability

The test for what goes here: **is it acceptable to lose a row now and then?**

| Kind | Examples | Where |
|---|---|---|
| **Diagnostics** | `llm.call`, `http.error`, `auth.login_failed`, `auth.token_expired` | This log, through `record_event`. Best-effort is fine |
| **Audit** | Login success or failure, new device, session created or revoked; an agent's propose / approve / act / verify | A separate `audit` table, written in the same transaction as the action: never dropped, longer retention, possibly tamper-resistant. Already planned (Phase 4, extended to login and session events in Phase 6) |
| **Metrics** | Requests per second, reply speed over time, pool use | Derived: Grafana over `events`, or Prometheus later. Counts don't need a row each |
| **User behaviour** | Page views, button clicks | Not now (one user). If wanted: a `track()` helper in the frontend that batches and sends with `sendBeacon`, `POST /api/ui-events` that checks names and sizes, and its own `ui_events` table written by the same writer (§3). Kept out of `events` so turn timelines and error queries aren't buried |

Auth will often do both: the audit row inside the login transaction, plus a `record_event` so it shows up in the same timeline as everything else.

## 9. Open questions

- **Retention**: keep everything for now (single user, a few rows per turn). Revisit if the table grows past what's useful.
- ~~**4xx in `http.error`**~~: decided Nov 1, 5xx only (§4.6). A 4xx worth keeping is recorded by its handler.
- ~~**The "seen" marker**~~ (§7): decided Nov 29, 2026: `jobs.seen_at`, not `conversations.last_seen_at`. Not every job has a conversation (errands, and a deleted conversation's jobs), and opening a conversation can still mark all of its jobs seen. Rules and endpoints: [Monitor](Monitor.md) §13.1. Not scheduled yet.
- **Retry a failed batch row by row**: mostly moot, since `record_event` makes `data` plain JSON up front (§3). Revisit only if batches are seen failing for one bad row.
- ~~**Replace duplicate log calls**~~: done Nov 1. Where a `logger` call said the same as the event (`chat done`, the title, a summary, orphaned jobs, the llm error lines), the event replaced it. `logger.exception` calls stay where they carry a traceback the event doesn't.
- **Agents (Phase 4)**: tool calls become rows of their own. Each agent or tool step makes a `span_id` (uuid7) when it starts and puts it in a contextvar, as `request_id` and `job_id` are; `record_event` fills `span_id` and `parent_span_id` into `data`, so a turn's rows form a tree (turn → agent → tool / model call). The ids come from the app, not the table, because the writer inserts a moment later (§3). Promoted to columns if they become main query dimensions.

## 10. Alternatives considered

Raised Oct 20–21, 2026 while reviewing this design before building it; decided Oct 29, 2026.

### 10.1 When the writer writes — on arrival (decided)

- **A. On arrival** (chosen): wait for an event, take everything else already queued, one insert. Batches on its own when busy; rows land within milliseconds.
- **B. On a timer** (e.g. every 2 s): fewer inserts, but rows show up late, a hard kill loses up to one interval, and the loop wakes when idle.
- **C. Arrival plus a short pause** (~0.5 s after the first event): a turn's bursts (`reply.saved → job.finished → llm.call`) go in one insert. A one-line change from A if load ever matters.

At a few rows per turn, batching for throughput buys nothing.

### 10.2 Writing straight to the database, no queue — rejected

`await record_event(...)` inserting in its own session. Cost is ~1–5 ms per event, ~10–30 ms per turn: not noticeable. It drops the writer task and lifespan wiring, keeps order, and a row exists when the call returns. Against it:

- **Cancellation**: Stop cancels the job task, interrupting any `await`, exactly when `job.cancelled` and `reply.cut_short` are recorded. Each such site needs `asyncio.shield`.
- **A slow or exhausted pool stalls the chat**: the insert waits for a connection (30 s by default). Needs a short `wait_for` timeout.
- **Must be awaited**: rules out plain functions like the middleware's `_log_access` without reworking them.

The safe version (`shield(wait_for(insert, 2))` inside a try/except) is about as much code as the queue and still lets a slow database add time to a turn. The queue was never about batching; it's about `record_event` never waiting.

Also rejected: a `create_task` per event (tasks finish in any order, can be garbage-collected unless referenced, and are cancelled at shutdown), and a blocking write (stalls the event loop, and with it every other request and stream).

### 10.3 Recording in the same transaction as state writes — rejected

A job already writes at fixed points: `start_turn` (conversation, user message), `create_job` (`jobs` row, `active_job_id`), `context.py` (summary), `_save_reply` (assistant message, shielded), `_finish` (job status), `titles.py` (title), `fail_orphaned_jobs`. Events at those points could ride in the same session: no extra round trip, and the event exists exactly when the state change commits. But most events have no write to ride on (`llm.call`, `job.started`, `reply.empty`, `title.failed`, `http.error`, `chat.rejected`, `summary.failed`), so it would mean two paths, and a failed state write would lose its event, which is the case most worth recording. Since the log isn't a source of truth (§1), there's no need for a transactional outbox either. Instead: commit, then record (§3).

### 10.4 External queue and worker — later, if ever

An outside broker (NATS JetStream, Redis Streams, Kafka) with a separate worker process writing to Postgres or TimescaleDB, batching 100–500 rows. The in-process queue already gives the decoupling; what the broker adds is surviving a backend crash and isolating the writer, at the cost of another service to run and new ways to fail. At a few rows per turn a 100-row batch takes hours to fill. Fits better with the roadmap's separate job worker or cross-service observability service, when there's more than one producer. Callers only use `record_event()`, so the switch would stay inside `event_log.py`.

### 10.5 A live feed with a buffer of recent events — dropped

Earlier sketch: `record_event` keeps the last ~50–500 events in memory and `GET /api/events/stream` replays them, then streams new ones, for a "Live log" panel. Dropped because the dashboard's real questions (what's running, what finished unseen) are about jobs and are answered from the registry and the `jobs` table (§7). History comes from `GET /api/events` (§6). A live tail, if added, needs no buffer.
