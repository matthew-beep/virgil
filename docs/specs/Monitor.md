# Monitor

Nov 9, 2026 · @Matthew Herradura

Status: draft, nothing built. Design reviewed Nov 9, 2026 against the "Virgil — Logs & Agents" canvas (§13).
Depends on: [Event Log](Event%20Log.md) (`record_event`, `GET /api/events`), [Job Execution](Job%20Execution.md) (the job registry and its event log), [Agent Loop](Agent%20Loop.md) (the agent registry, `decision_log`)
Related: [Observability Agent](agents/Observability%20Agent.md) (reads the same sources through §10), the jobs dashboard ([Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md), Event Log §7), [Frontend Architecture](Frontend%20Architecture.md)

Seeing the backend from the browser: the server's log lines live, the event log with history, and any turn start to finish. One SSE connection carries everything live; Postgres and a log file carry the history. The same queries back an agent that answers questions about the logs (§10).

## 1. Problem

What the backend does is only visible in the terminal running `fastapi dev`, on the machine it runs on.

1. **Log lines are lost.** Terminal output is gone on restart or once it scrolls, and isn't visible from the browser or another machine.
2. **The event log has no viewer.** Events are in Postgres but read through `/docs`, with filters typed by hand.
3. **A turn can't be seen whole.** Its agent steps show only in the trace above that one reply; its timings (ttft, tok/s, failures) are in the event log; its raw lines and tracebacks are in the terminal. Nothing shows a turn start to finish, or turns across conversations.

## 2. What exists today

```
browser ── POST /api/chat ──► request (middleware: request_id)
                                 ├─ create job ──► job task (inherits request_id, adds job_id)
                                 │                    ├─ decisions, agent → tools ─► Steps.save ─► decision_log
                                 │                    │                          └─► Job.publish ─► job's in-memory log
                                 │                    ├─ reply tokens ───────────────► Job.publish
                                 │                    └─ done / error / cancelled ───► Job.finish
record_event(...) anywhere ──┬─► logger ──► terminal
                             └─► queue ──► writer ──► events table
browser ◄── GET /api/jobs/{id}/stream  (one job's in-memory log)
browser ◄── GET /api/events            (nothing calls it yet)
```

| | What | Where | How long | Read by |
|---|---|---|---|---|
| Terminal lines | every `logging` call, tagged `[req= job=]` | stdout | until it scrolls or restarts | you, at the terminal |
| Events | lifecycle and diagnostics: `message.sent`, `job.started`, `llm.call`, `reply.saved`, `title.set`, `http.error`… | `events` | permanent | `GET /api/events` |
| Steps | decisions, agent decisions, tool runs with latency | `decision_log` | permanent | the conversation's trace |
| Job log | everything a job publishes, tokens included | memory, per job | ~30 s after it ends | `GET /api/jobs/{id}/stream` |
| Jobs | status, error, start and finish | `jobs` | permanent | rebuilding a finished job's stream |

What ties them together already exists: `request_id` on every line and event; `job_id` on a job's lines, events and steps. A job inherits the request_id of the request that started it. Nothing gathers them in one place.

## 3. What it's not

- **Not the jobs dashboard** (what's running, what finished unseen: Event Log §7). They may merge later (§15).
- **Not metrics.** Charts over time are Grafana over `events` (Event Log §8).
- **Not a source of truth.** Lines and the live feed are best-effort, like events. Nothing here changes how a turn runs or what it saves, and a turn never waits on it.

## 4. The flow

**Load history once, then listen.**

On page load, in parallel:

1. `GET /api/monitor/stream` opens the live connection. It first sends the buffered server lines (§6) and the steps so far of the user's running jobs (§8), then stays open.
2. `GET /api/events` fills the event list from Postgres.
3. `GET /api/agents` if the page shows agents.

While open, the stream sends each new `log`, `event` and `step` as it happens; `gap` if the tab fell behind. A live event the page already fetched is skipped by `id`.

Opening a turn: `GET /api/jobs/{id}/timeline` (§9), from Postgres and the log file, for a turn from now or last week. If it's still running, live `step` / `event` / `log` messages with its `job_id` append to it.

On disconnect the page reconnects (1 s, backing off to 10 s); the stream re-sends the buffer, the page replaces its lines with it and refetches the first page of events.

## 5. The hub (`app/monitor.py`)

One in-memory fan-out. It works because the backend is one process, like the job stream. With more than one, it moves to Postgres `LISTEN/NOTIFY` and callers don't change (Event Log §7).

```python
def publish(message: dict) -> None: ...   # never raises, never waits, any thread
async def subscribe(user_id, replay) -> AsyncIterator[dict]: ...
```

- **Subscribers**: one `asyncio.Queue(maxsize=1000)` per open stream. A pass-through: normally empty, its stream takes each message straight out. `publish` does `put_nowait` to each and returns.
- **A full queue** (a stalled tab): the message is dropped for that tab and counted; its next message is preceded by `{"type": "gap", "dropped": n}`. Other tabs and the turn are unaffected.
- **Scoping**: `log` to every subscriber (the whole server's; admin-only in Phase 6). `event` to its owner and for unowned rows, as `GET /api/events`. `step` to the job's owner.
- **Threads**: `logging` can be called off the loop (SQLAlchemy, the default executor). Off the loop, `publish` hands off with `loop.call_soon_threadsafe`; the buffer and queues are only touched on the loop.
- **Registering**: `subscribe` registers, then snapshots the buffer and `replay()` with no await between, so a message lands in exactly one of them.
- **Memory**: bounded. At most 1,000 buffered lines, plus up to 1,000 messages per open tab in the worst case.

## 6. Server lines

`MonitorHandler`, a `logging.Handler` added in `setup_logging()`. Each record becomes:

```json
{"type": "log", "at": "2026-11-09T18:02:11.412Z", "level": "INFO", "logger": "virgil.http",
 "request_id": "3f2a91c0…", "job_id": null, "message": "POST /api/chat 202 41ms 127.0.0.1", "exc": null}
```

- **Which loggers**: root, and `uvicorn` (its config gives it `propagate: False`). httpx logs each outgoing request at INFO, so llama-server and SearXNG calls show up. Step 1 checks the stream against what the terminal prints.
- **Level**: INFO, as the terminal. Nothing below INFO is captured, so there's no DEBUG filter. `/api/health` and `/api/monitor/stream` are in `QUIET_PATHS`.
- **ids**: `request_id` and `job_id` from the contextvars at `emit`, as `ContextFilter` reads them. Lines from another thread have neither.
- **`exc`**: the formatted traceback, cut to its last 4,000 characters, like `http.error`'s.
- **Never raises, never recurses**: `emit` catches everything and calls `handleError`; the hub logs nothing.
- **Not captured**: `print()`, and `fastapi dev`'s reloader process. The page says so.

**Buffer**: the last 1,000 lines in memory (`deque(maxlen=1000)`), replayed to each new subscriber, so an idle page still shows recent lines. Gone on restart.

**Log file**: the same dicts, one JSON object per line, appended to `logs/server.jsonl` and rotated at midnight, keeping 7 days (`TimedRotatingFileHandler`, behind a `QueueHandler` / `QueueListener` so file writes happen off the event loop). Directory from a `LOG_DIR` setting, gitignored. This is what answers "lines since Tuesday", for the turn view (§9) and the agent (§10); the buffer only reaches back minutes when busy. A file rather than a table: many rows, less valuable than events, read only by time and id.

## 7. Events

`record_event` already logs each event on `virgil.events`, so it shows as a server line, as in the terminal. It also publishes it structured, in `GET /api/events`' shape:

```json
{"type": "event", "id": "0193…", "at": "…", "kind": "llm.call", "level": "info",
 "user_id": "…", "conversation_id": "…", "job_id": "…", "request_id": "…", "data": {…}}
```

`EventOut.model_validate(row).model_dump(mode="json")`, at the point the row is queued, inside `record_event`'s existing try. Not buffered: history is the table.

## 8. Steps

Steps aren't events: they go to the job's log and `decision_log`. `Job.publish` and `Job.finish` also hand them to the hub, so every turn is visible without following each job's stream:

```json
{"type": "step", "job_id": "…", "user_id": "…", "conversation_id": "…",
 "event": {"type": "tool_call", "agent": "github_agent", "name": "get_file", "ok": true, "latency_ms": 812, "result": null, …}}
```

- **Which**: `status`, `decision`, `agent_decision`, `tool_call`, and the terminal `done` / `error` / `cancelled`. Never `token` or `thinking`: the reply itself, many per second.
- **Trimmed**: `tool_call.result` and `agent_decision`'s `excerpts` are dropped. The trace and the timeline have them.
- **Replay**: a new subscriber gets the steps so far of the user's running jobs, from the registry.
- `jobs.py` imports `monitor`, never the reverse, and nothing in `api/`: jobs stays free of HTTP code.

## 9. A turn, start to finish

`GET /api/jobs/{id}/timeline`: one job's events, steps and server lines, merged in time order.

```json
{"job_id": "…", "conversation_id": "…", "request_id": "…",
 "entries": [
   {"source": "event", "at": "…", "kind": "message.sent", "level": "info", "data": {…}},
   {"source": "line",  "at": "…", "kind": "virgil.http", "level": "info", "data": {"message": "POST /api/chat 202 41ms …"}},
   {"source": "step",  "at": "…", "kind": "decision", "latency_ms": 338, "data": {…}},
   …]}
```

- **Events**: `WHERE job_id = :id`, plus `WHERE request_id = :rid AND job_id IS NULL`: `message.sent` and the rest of the starting request were recorded before the job existed.
- **Steps**: `decision_log WHERE job_id = :id ORDER BY round`. `kind` is `decision["kind"]`, `"decision"` when absent. `at` is `created_at`, written just after the step finished, so a step sorts by its end.
- **Lines**: from the buffer and the log file, matching `job_id` or the job's `request_id`. Optional (`?lines=false`), and empty past the file's 7 days.
- **Sorting**: all three are timestamptz; a stable sort keeps steps' round order on ties.
- **Ownership**: the `jobs` row is checked first; another user's job is a 404, as the job stream.

"Highlight this job" anywhere on the page matches `job_id` **or** the job's `request_id`, for the same reason: the request's access line and `message.sent` carry only the request id.

## 10. Shared queries (`app/observability.py`)

The endpoints and the [Observability Agent](agents/Observability%20Agent.md)'s tools ask the same questions, so the queries live in one module and both are thin wrappers:

| Function | Reads | Used by |
|---|---|---|
| `query_events(user_id, since, until, level, kind, job_id, conversation_id, request_id, text, before, limit)` | `events` | `GET /api/events` (moved here), `search_events` tool |
| `turn_timeline(user_id, job_id, lines=True)` | events, `decision_log`, buffer + file | `GET /api/jobs/{id}/timeline`, `turn_timeline` tool |
| `recent_turns(user_id, since, until, conversation_id, status, limit)` | `jobs`, with each job's agent and timings from its events and steps | the turns list (§12), `recent_turns` tool |
| `server_lines(last_n, since, until, level, logger, text, job_id, request_id)` | buffer, then the file further back | `server_lines` tool; the page uses the stream |

They return plain data (rows or dicts). How much of it to show, and how to trim it for a model, is the caller's business.

## 11. Endpoints

| | |
|---|---|
| `GET /api/monitor/stream` | SSE. On connect: the line buffer, then running jobs' steps, then live `log` / `event` / `step` / `gap`. Ping every 15 s. No event ids: a reconnect gets the buffer again |
| `GET /api/events` | Unchanged contract; adds `since` / `until`. Body moves to `query_events` |
| `GET /api/jobs/{id}/timeline` | §9 |
| `GET /api/jobs?since=&until=&conversation_id=&limit=` | `recent_turns`: the turns list, newest first |
| `GET /api/agents` | The registry: `[{name, description, kind: "fixed" \| "model_loop", max_steps, tools: [{name, description, mutating, provenance}]}]`, from `AGENTS` |

Server lines aren't scoped to a user, and carry tracebacks and arguments: admin-only once Phase 6 brings more users.

## 12. Shutting down with a page open

uvicorn waits for open responses before running the lifespan shutdown, and the monitor stream never ends on its own. With a tail on Home, a page is almost always open, so a graceful stop (Ctrl+C, SIGTERM on central) would hang. `monitor.start()` wraps the SIGINT and SIGTERM handlers uvicorn installed: on a signal it first ends every open stream (a stop marker on each queue), then calls uvicorn's handler. `monitor.shutdown()` in the lifespan does the same for anything left. (On Windows, `fastapi dev`'s reload kills the worker outright, so reloads aren't affected either way.)

## 13. The pages

From the "Virgil — Logs & Agents" canvas. What holds, and what changes against the backend:

**Home tail**: the last few lines on Home, with "Expand logs" opening the Server sheet. Keeps the stream open while Home is open (§12).

**Server sheet, Output**: one row per line, level dot, message, logger in small mono; event lines tagged; tracebacks fold under their line; pause with "N new lines waiting"; a buffer count ("812 / 1,000"); "Python logging only · print() and the reload watcher aren't captured". Source chips `virgil.*`, `uvicorn + httpx`, `events`. Changes: no DEBUG chip (§6); the access line is `virgil.http`, not `uvicorn.access`.

**Server sheet, Events**: changes. The canvas's kinds (`decision`, `agent_decision`, `tool_call`, `job_finished`) are steps, not events. This column shows real events (`llm.call` with timings, `reply.saved`, `title.*`, `http.error`, `chat.rejected`…), with kind filters built from the kinds seen, newest first, "Load older" by `before`. ids are uuids, shown short.

**Picking a job**: dims everything not of that job (by `job_id` or `request_id`, §9) and opens its **turn view**: the timeline, events and steps and lines together. That's where `decision` and `tool_call` belong. Works for any turn, live or past.

**Agents**: the characters map onto `step` messages (decision chose an agent → working; `tool_call` → a bubble; findings → done). Three gaps: the roster on the canvas is invented (real: `services_agent`, `github_agent`, `web_search_agent`; "chat" is the orchestrator answering without one; no memory agent yet); `tool_call` arrives only once a tool finishes, so a "calling …" bubble works only for model-loop agents, which announce `calls` first; runs today, medians and activity lanes need history (§14 step 7).

## 14. Build steps

1. **Hub and server lines.** `app/monitor.py`, `MonitorHandler`, the stream with `log` only, lifespan wiring, `QUIET_PATHS`, the signal wrap (§12). Tests: fan-out, buffer replay, `gap` on a full queue, publish from a thread, `emit` never raises. By hand: the stream matches the terminal; Ctrl+C with a page open stops at once.
2. **Events and steps live.** `record_event` and `Job.publish` / `finish` publish; replay of running jobs' steps. Tests: tokens never reach the hub; results and excerpts are trimmed; a late subscriber gets a running job's steps; scoping by user.
3. **`app/observability.py` and the read endpoints.** `query_events` (`GET /api/events` moves onto it, adds `since` / `until`), `turn_timeline` without lines, `recent_turns`, `GET /api/agents`. Tests: a merged turn including `message.sent` from before the job; 404 on another user's job.
4. **Log file.** The JSONL handler; `server_lines`; lines in the timeline.
5. **Frontend**: Home tail, Server sheet, Events, turn view (separate plan).
6. **[Observability Agent](agents/Observability%20Agent.md)**, on §10.
7. **Later**: agent stats (runs, p50 / p95, outcomes from `decision_log`); the agent characters; looking back by time in the UI (a time picker on events and turns).

## 15. Open questions

- **Merge with the jobs dashboard?** Both want "what's running". Likely one page later.
- **Buffer and file sizes.** 1,000 lines and 7 days are guesses; revisit once in use.
- **Endpoint name**: `/api/monitor/stream` (this spec) vs `/api/logs/stream` (the canvas note). Keeping `monitor`: it carries more than logs.
- **Steps sort by end time** (§9). If that reads wrong in the turn view, steps could carry a start time (`created_at − latency_ms`, or a new field).

## 16. Alternatives considered

- **Broadcast from `Job.publish` only** (steps and tokens, nothing else). Covers turns in progress but none of the lines or events, and sends every token to every dashboard. Rejected: lines are the main thing lost today.
- **Tail a log file for the live view.** The handler gets the same lines directly, structured; the file is for history.
- **Lines in a table.** Queryable, but many rows of low value and the turn's queries only need time and ids. A file is enough; revisit if the agent needs more.
- **An external log stack** (Loki + Grafana, journald). Better search and retention, another service on central for one user.
- **Poll `GET /api/events`.** Fine for events alone; the stream is needed for lines anyway.
- **WebSocket.** One-way traffic; SSE matches the job stream and its parser.
- **Steps as events** (`record_event("agent.step")`). Already durable in `decision_log`; doubling them buries turn timelines. The timeline joins them instead.
- **A buffered live event feed** (Event Log §10.5, dropped). Still unneeded for events; the buffer here is only for lines, which have no other history until the file.
