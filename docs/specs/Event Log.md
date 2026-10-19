# Event Log

Oct 18, 2026 · @Matthew Herradura

Status: design, not yet implemented. Replaces the `job_steps` table sketched in [Job Execution](Job%20Execution.md) §15.
Roadmap: Phase 1b, before step 6 (summarizing), so the summary call is recorded from the start. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: the jobs machinery and request context ([Job Execution](Job%20Execution.md) §9)
Related: [Conversations and Chat](Conversations%20and%20Chat.md) (the chat turn these events trace), `decision_log` (1c, the *why* behind an agent's choices)

A durable record of what happens in each chat turn: one row per event, written as it happens, so a turn from yesterday can be traced after the terminal output is gone.

## 1. Problem

Log lines go to the terminal and are lost on restart. The in-memory job log, which carries the `done` stats, is evicted ~30 s after a job ends. What's durable today is the `messages` table and one `jobs` row per job (status, user-facing error, start and finish times). So it's possible to see *what* was said and *whether* a job failed, but not *how* a turn went: time to first token, tokens, context used, whether the title failed, or the cause behind an error.

## 2. Table

```
events
  id               bigint, identity
  at               timestamptz       set by record_event when the event happens, not on insert
  kind             text      'job.started', 'llm.call', …
  level            text      'info' | 'warning' | 'error'
  user_id          uuid, nullable, FK users
  conversation_id  uuid, nullable, FK conversations ON DELETE SET NULL
  job_id           uuid, nullable, FK jobs
  request_id       text, nullable    same id as the log tag and X-Request-ID
  data             jsonb             the event's own fields (§4)
```

- **Append-only.** Rows are never updated.
- **`conversation_id` survives deletion as null**, so a deleted conversation's history stays in the log. The `conversation.deleted` row keeps the id in `data`.
- **No client details** (IP, user agent) for now. `request_id` is enough to join them in later if they're ever stored.
- Indexes: `(job_id)`, `(conversation_id)`, `(at)`, and `(level, at)` for finding errors.

## 3. Writing events

Code lives in `app/event_log.py` (`app/events.py` is already taken by the SSE event types); the model is `LogEvent`.

**`record_event(kind, level="info", user_id=None, conversation_id=None, job_id=None, **data)`** is a plain function, not async. It builds the row, puts it on an in-memory `asyncio.Queue` with `put_nowait`, and returns at once:

- Fills `request_id` and `job_id` from the contextvars the middleware and job wrapper already set. A job copies its request's context, so its rows keep the id of the request that started it. `user_id` and `conversation_id` are passed by the caller.
- Sets `at` itself, when the event happens: the row is written a moment later.
- Also logs the event as a normal log line, so the terminal and the table tell the same story.
- **Never raises and never waits.** Callers don't `await` it, so it adds no delay to a turn, works from plain functions (the middleware's `_log_access`), and needs no shielding inside a cancelled job.

**`run_writer()`** is one long-running task that drains the queue: it waits for an event, takes whatever else is already queued, and writes the batch in one insert in its own session. Separate from any caller's transaction, so an event is kept even if the caller rolls back.

- **Order is kept**: the queue is first in, first out, and there's one writer. One task per event (`create_task`) was rejected: tasks finish in any order, can be garbage-collected unless referenced, and are cancelled at shutdown. A blocking write was rejected because it would stall the event loop, and with it every other request and stream.
- **A failed write is logged and the batch dropped**, like a failed title. No retry. Recording must never break a chat.

**Lifecycle** (`main.py` `lifespan`): start `run_writer` at startup. At shutdown, after `jobs.shutdown()` (so cancelled jobs' final events are queued) and before the engine is disposed, stop the writer and write whatever is left in the queue.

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
| `job.error` | Ends as `error` | the message the user saw; the cause (model error, deadline expired, backend restarted, crash); traceback, truncated |
| `job.orphaned` | At startup, jobs left `running` by a dead process are marked error | count |

### 4.3 The reply

`turns.py` `run_turn`.

| Event | When | `data` |
|---|---|---|
| `llm.call` (name `chat_reply`) | The stream ends, successfully or not | model, ttft ms, total ms, ctx used / max, gen tokens, tok/s, finish reason, think, status |
| `reply.saved` | The assistant message is written | length, `truncated` |
| `reply.cut_short` | A partial reply is saved (stop, model error, deadline, shutdown) | length so far, why |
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
| `conversation.deleted` | `api/conversations.py` | conversation id; or a 409 if a reply is running |
| `job.cancel_requested` | `api/jobs.py` cancel | — |

### 4.6 Middleware

| Event | When | `data` |
|---|---|---|
| `http.error` | An unhandled exception (500), and any other 4xx/5xx response | method, path, status; traceback for 500s, truncated |

### 4.7 With 1b step 6

Specified in [Conversations and Chat](Conversations%20and%20Chat.md) §4.4–4.5, not yet in the code.

| Event | When | `data` |
|---|---|---|
| `chat.rejected` (413) | A message too long for the context window is refused | message tokens, limit |
| `llm.call` (name `summarize`) | The summary call returns or fails | total ms, tokens, status |
| `summary.done` | The summary is saved | messages folded, tokens before / after |
| `summary.failed` | The summary call failed; fell back to dropping the oldest messages | error |

### 4.8 Left out

- **Tokens and stream events**: hundreds of rows per reply; `llm.call` holds the totals.
- **Opening or reconnecting to a stream** (`GET /jobs/{id}/stream`): noisy, and only useful for debugging the stream itself. Add if it ever misbehaves.
- **Reads** (listing or opening conversations) and **health polls**.
- **Prompts and full outputs**: the `messages` table has the text. Errors may carry a truncated excerpt.

## 5. What a turn looks like

A normal first turn, about seven rows:

```
message.sent → job.started → llm.call (chat_reply) → reply.saved → job.finished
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

## 6. Open questions

- **Retention**: keep everything for now (single user, a few rows per turn). Revisit if the table grows past what's useful.
- **4xx in `http.error`**: every 4xx, or only 5xx plus the ones handlers don't already record (a 409 from `/chat` is already a `chat.rejected` row, so it would appear twice).
- **Agents (Phase 4)**: tool calls become `tool.call` rows; a `parent` field in `data` (or a column) ties a tool call to its agent step.
