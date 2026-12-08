# Monitor

Nov 9, 2026 · @Matthew Herradura

Status: steps 0–6 built Nov 21–22, 2026. Step 6, the dashboard: the Server card on Home (running turns, the last lines), the Server sheet (Output, Events, Turns) and the turn view, all on one `useMonitorFeed` stream (frontend/hooks/useMonitorFeed.ts). Steps 0–5: sidebar running indicator (polling, then live on the `job` topic); the hub and its stream; `app/observability.py` with `GET /api/events` (now with `since` / `until` / `text`), `GET /api/jobs`, `GET /api/jobs/{id}/timeline`, `GET /api/agents`; the log file (`backend/logs/server.jsonl`, `LOG_DIR`). Next: the Observability Agent (step 7). Steps replayed on connect carry `at: null`: the job log keeps no times. Design reviewed Nov 9, 2026 against the "Virgil — Logs & Agents" canvas (§13). Revised Nov 21, 2026: topics per subscriber, `job` messages for the sidebar's running indicators (§8), streams closed while a tab is hidden (§4), scoping by role (§5), the shutdown risk spelled out (§12), build steps redone (§14).
Depends on: [Event Log](Event%20Log.md) (`record_event`, `GET /api/events`), [Job Execution](Job%20Execution.md) (the job registry and its event log), [Agent Loop](Agent%20Loop.md) (the agent registry, `decision_log`), [Users](Users.md) (roles, for what each subscriber may see)
Related: [Observability Agent](agents/Observability%20Agent.md) (reads the same sources through §10), the jobs dashboard and sidebar indicators (Job Execution §14, Event Log §7, [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md)), [Frontend Architecture](Frontend%20Architecture.md)

Seeing the backend from the browser: the server's log lines live, the event log with history, and any turn start to finish. One in-memory hub fans everything live out to SSE streams, each subscribed to the topics its page needs; Postgres and a log file carry the history. The same hub carries job starts and finishes for the sidebar's running indicators, and the same queries back an agent that answers questions about the logs (§10).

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

- **Not the jobs dashboard** (what's running, what finished unseen: Event Log §7). They may merge later (§15). The sidebar's running indicators do ride this hub once they go live (§8, Job Execution §14), as a `job` topic of their own.
- **Not metrics.** Charts over time are Grafana over `events` (Event Log §8).
- **Not a source of truth.** Lines and the live feed are best-effort, like events. Nothing here changes how a turn runs or what it saves, and a turn never waits on it.

## 4. The flow

**Load history once, then listen.**

On opening Home (or the Server sheet), in parallel:

1. `GET /api/monitor/stream?topics=log,event,step,job` opens the live connection. It first sends the buffered server lines (§6) and the user's running jobs with their steps so far (§8), then stays open.
2. `GET /api/events` fills the event list from Postgres.
3. `GET /api/agents` if the page shows agents.

While open, the stream sends each new `log`, `event` and `step` as it happens; `gap` if the tab fell behind. A live event the page already fetched is skipped by `id`.

Opening a turn: `GET /api/jobs/{id}/timeline` (§9), from Postgres and the log file, for a turn from now or last week. If it's still running, each live `step` / `event` / `log` message for it refetches the timeline (debounced 400 ms) rather than being merged in by hand: the server's merge stays the only one, and a turn is a few dozen entries.

On disconnect the page reconnects (1 s, backing off to 10 s); the stream re-sends the buffer, the page replaces its lines with it and refetches the first page of events.

**Two subscriptions, each owned by what uses it.** Same endpoint, separate connections, each with its own queue in the hub:

| Subscriber | Topics | Lives in | Open while |
|---|---|---|---|
| Sidebar | `job` | the app layout | the app is open and the tab visible |
| Dashboard | `log`, `event`, `step`, `job` | the Home page | Home is mounted and the tab visible |

Leaving Home unmounts the page; its hook aborts the fetch, the connection closes, and the server drops that queue (the generator's `finally`). The sidebar's connection is untouched. Coming back opens a fresh stream, which replays. This is how the chat's job stream already behaves on switching conversations.

**Hidden tabs hold nothing.** On `visibilitychange` to hidden, both hooks abort; on visible, they reconnect and the replay fills them back in. A visible tab holds at most 2 connections (sidebar plus the dashboard, or sidebar plus an open chat's job stream), which matters on HTTP/1.1's ~6 per host in dev.

Not one connection per tab with topics changed as you navigate: SSE is one-way, so changing topics would need a second request naming the open stream (`POST /api/monitor/subscriptions/{id}`), stream ids on the server, and handling that request arriving before the stream is set up. It saves one connection while on Home.

## 5. The hub (`app/monitor.py`)

One in-memory fan-out. It works because the backend is one process, like the job stream. With more than one, it moves to Postgres `LISTEN/NOTIFY` and callers don't change (Event Log §7).

```python
def publish(message: dict) -> None: ...   # never raises, never waits, any thread
async def subscribe(user, topics, replay) -> AsyncIterator[dict]: ...
```

- **Subscribers**: one `asyncio.Queue(maxsize=1000)` per open stream, with the stream's user and topics. A pass-through: normally empty, its stream takes each message straight out. `publish` loops over the subscribers and does `put_nowait` to each that may see the message; with none open it does nothing. The queues share the one dict, which nothing changes after publishing; each stream serializes it as it sends.
- **Topics**: the message `type` (`log`, `event`, `step`, `job`). A subscriber gets only the types it asked for; `gap` and pings go to everyone.
- **A full queue** (a stalled tab): the message is dropped for that tab and counted; its next message is preceded by `{"type": "gap", "dropped": n}`. Other tabs and the turn are unaffected.
- **Scoping** ([Users](Users.md) §4): `log` to admins only (the whole server's, belonging to no one). `event` to its owner; events with no owner to admins only, as `include_unowned`. `step` and `job` to the job's owner. Until roles exist, the one user is the admin.
- **Threads**: `logging` can be called off the loop (SQLAlchemy, the default executor). Off the loop, `publish` hands off with `loop.call_soon_threadsafe`; the buffer and queues are only touched on the loop.
- **Taking turns**: after each message it sends, replay included, a stream gives the loop a turn (`await asyncio.sleep(0)`), even with more queued. A send to a closed socket doesn't raise, and uvicorn only learns the client left on a turn of the loop, so a stream that sent its backlog without one could hold the whole backend.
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
- **A stream's own lines stay off the streams**: a line logged while sending to a monitor stream (`request_context.monitor_stream`, set by `subscribe` in the stream's task) goes to the terminal and the file, never to the live streams. Otherwise it lands on that stream's own queue, and since a send to a closed socket logs `socket.send() raised exception.` each time, the stream never runs out of messages to send ([Bugs and Fixes](../archive/Bugs%20and%20Fixes.md), Monitor; archived).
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

## 8. Steps and jobs

Steps aren't events: they go to the job's log and `decision_log`. `Job.publish` and `Job.finish` also hand them to the hub, after their existing "already finished" check (a step about to raise never reaches the feed), so every turn is visible without following each job's stream:

```json
{"type": "step", "job_id": "…", "user_id": "…", "conversation_id": "…",
 "event": {"type": "tool_call", "agent": "github_agent", "name": "get_file", "ok": true, "latency_ms": 812, "result": null, …}}
```

- **Which**: `status`, `decision`, `agent_decision`, `tool_call`, and the terminal `done` / `error` / `cancelled`. Never `token` or `thinking`: the reply itself, many per second.
- **Trimmed**: `tool_call.result` and `agent_decision`'s `excerpts` are dropped. The trace and the timeline have them.
- **Replay**: a new subscriber gets the steps so far of the user's running jobs, from the registry.
- `jobs.py` imports `monitor`, never the reverse, and nothing in `api/`: jobs stays free of HTTP code.

**Job lifecycle.** `start_job` and `_finish` publish one small message each, for the sidebar's running indicators (Job Execution §14) and the dashboard's "what's running":

```json
{"type": "job", "job_id": "…", "user_id": "…", "conversation_id": "…", "job_type": "chat_reply",
 "status": "running", "progress": null}
```

- `status`: `running`, then `done` / `error` / `cancelled`. `progress` is Job Execution §14's one-line state (`{"agent": "github_agent", "tool": "get_file"}`) once jobs keep one; a change to it publishes again.
- **Replay**: a new subscriber gets a `job` message per running job of the user's, from the registry. A reconnect rebuilds the list from that; no ids.
- On a `job` message with a terminal status, the sidebar refetches `GET /api/conversations` (new title, new order), as it does on a reply stream's `end`.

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
- **Lines**: from the buffer and the log file, matching `job_id` or the job's `request_id`. Optional (`?lines=false`), and empty past the file's 7 days. Read by time first: only the files covering the `jobs` row's start to finish (a few seconds either side, and to now while running), skipping lines outside that window before matching ids. `server_lines` with `since` / `until` reads the same way. Admins only, like all server lines; a member's timeline has events and steps (§15). Leaves out `virgil.events` lines: each repeats an event already in the timeline.
- **Sorting**: all three are timestamptz; a stable sort keeps steps' round order on ties.
- **Ownership**: the `jobs` row is checked first; another user's job is a 404, as the job stream.

"Highlight this job" anywhere on the page matches `job_id` **or** the job's `request_id`, for the same reason: the request's access line and `message.sent` carry only the request id.

### 9.1 Stages

The timeline also carries `stages`: the turn as the steps it took, for the job page and the bars in the turns list (canvas "Virgil — Events log refinement", board E). `app/stages.py`, pure, from the job's events alone: every `llm.call` names its caller (`decision`, an agent, `chat_reply`, `summarize`) and every `tool.call` its agent, each with its duration, so steps aren't needed.

```json
{"n": 2, "kind": "agent", "name": "github_agent", "start_ms": 4651, "ms": 44594, "status": "ok",
 "next_action": null, "confidence": null, "llm_calls": 7, "tool_calls": 17, "failed": 0, "skipped": 4,
 "items": [{"kind": "llm", "name": "github_agent", "end_ms": 6050, "ms": 1379, "status": "ok", "error": null, "data": {…}}, …]}
```

- **Kinds**: `decision` (one per orchestrator call; `next_action` and `confidence` from `decision.made`), `agent` (one per run: the same agent chosen twice is two stages), `reply` (its `llm.call`, then `reply.saved` / `.empty` / `.cut_short` / `.save_failed`), `summary`. `title` calls come after the turn and aren't a stage.
- **Times**: ms from the job's `created_at`. A stage starts when its first call did (end less `total_ms`); the reply starts where the stage before it ended, since its first token lands before its `llm.call` does.
- **Status**: `error` on a failed call (decision, agent or reply), a decision that didn't parse, or a reply that wasn't saved; `cancelled` for a reply cut short by stop. A stage that never finished ends as the job did: `running` (sized to now), `cancelled` or `error`.
- **Skipped**: a tool call over the per-step limit ("Not run: …", app/agents/base.py) is `skipped`, not a failure, and not counted in `tool_calls`.
- **While running**: after a decision, what it chose (an agent, or the reply) shows as a `running` stage before its first event lands. While deciding, nothing does: the decision's `llm.call` arrives only when it finishes.
- **Turns list**: `GET /api/jobs` carries each turn's stages slim (no items; `tool_calls` run, and `fail_ms`, where its calls failed), built from the same events in one query for the page of jobs.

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
| `GET /api/monitor/stream?topics=` | SSE. `topics`: any of `log`, `event`, `step`, `job` (comma-separated; required). On connect, for the topics asked: the line buffer, running jobs, their steps so far; then live messages and `gap`. Ping every 15 s. No event ids: a reconnect gets the replay again. A member asking for `log` gets no lines, not an error |
| `GET /api/events` | Unchanged contract; adds `since` / `until`. Body moves to `query_events` |
| `GET /api/jobs/{id}/timeline` | §9 |
| `GET /api/jobs?since=&until=&conversation_id=&limit=` | `recent_turns`: the turns list, newest first |
| `GET /api/agents` | The registry: `[{name, description, kind: "fixed" \| "model_loop", max_steps, tools: [{name, description, mutating, provenance}]}]`, from `AGENTS` |

Server lines aren't scoped to a user, and carry tracebacks and arguments: admins only (§5).

## 12. Shutting down with a page open

uvicorn waits for open responses before running the lifespan shutdown (checked against 0.54), and the monitor stream never ends on its own. With the sidebar subscribed in every visible tab, a page is almost always open, so a graceful stop (Ctrl+C, SIGTERM on central) would hang. Worse than a hang: a second Ctrl+C forces the exit and skips the lifespan, so `event_log.shutdown()` never runs and the events still queued are lost. `monitor.start()` wraps the SIGINT and SIGTERM handlers uvicorn installed: on a signal it first ends every open stream (a stop marker on each queue), then calls uvicorn's handler. `monitor.shutdown()` in the lifespan does the same for anything left. (On Windows, `fastapi dev`'s reload kills the worker outright, so reloads aren't affected either way.)

## 13. The pages

From the "Virgil — Logs & Agents" canvas. What holds, and what changes against the backend:

**Sidebar**: a spinner on each conversation with a running reply. Polling first (§14 step 0), then the `job` topic (§4, §8).

**Home tail**: the last few lines on Home, with "Expand logs" opening the Server sheet. Its stream is open while Home is mounted and visible, and closed when you leave (§4).

**Server sheet, Output**: one row per line, level dot, message, logger in small mono; event lines tagged; tracebacks fold under their line; pause with "N new lines waiting"; a buffer count ("812 / 1,000"); "Python logging only · print() and the reload watcher aren't captured". Source chips `virgil.*`, `uvicorn + httpx`, `events`. Changes: no DEBUG chip (§6); the access line is `virgil.http`, not `uvicorn.access`.

**Server sheet, Events**: changes. The canvas's kinds (`decision`, `agent_decision`, `tool_call`, `job_finished`) are steps, not events. This column shows real events (`llm.call` with timings, `reply.saved`, `title.*`, `http.error`, `chat.rejected`…), with kind filters built from the kinds seen, newest first, "Load older" by `before`. ids are uuids, shown short.

**Picking a job**: dims everything not of that job (by `job_id` or `request_id`, §9) and opens its **turn view**: the timeline, events and steps and lines together. That's where `decision` and `tool_call` belong. Works for any turn, live or past.

**Agents**: the characters map onto `step` messages (decision chose an agent → working; `tool_call` → a bubble; findings → done). Three gaps: the roster on the canvas is invented (real: `services_agent`, `github_agent`, `web_search_agent`; "chat" is the orchestrator answering without one; no memory agent yet); `tool_call` arrives only once a tool finishes, so a "calling …" bubble works only for model-loop agents, which announce `calls` first; runs today, medians and activity lanes need history (§14 step 8).

### 13.1 Home, redesigned (canvas "Virgil — Events log refinement", board G8)

Decided Nov 29, 2026, after boards A–G7 on the same canvas. Home becomes a quiet personal activity inbox, not a monitoring dashboard. Three levels, each more technical than the last, never collapsed into one:

| Level | Question | Where |
|---|---|---|
| Home | What happened? | The turn list, in words. No execution timings: timestamps only |
| Details | What did Virgil do? | A panel sliding in over Home: stages, then calls, then the turn's own server lines |
| Server logs | What did the system say while doing it? | `/logs`: every line, for debugging |

**Home.**
- The header keeps the date, the running chip ("Nothing running" / "N running", with New chat), the services line and Step away. A small icon in the top-right corner opens `/logs`: no label (tooltip and `aria-label` "Server logs"), with a dot that's amber while there are warnings and red while there are errors.
- The main column lists conversations (board G11, Nov 30): one row each, the one with the newest turn first and any running at the top. A turn with no conversation (deleted, or an errand) is a row of its own. Each row has a status dot (amber when calls failed and it carried on), the title, a tag (RUNNING, FAILED, "N ✕" summed over its turns, ASKED YOU), a mark per recent turn (up to 5, oldest to newest), what its latest turn did in words ("2 turns · latest: …"; while running, `liveLabel`), and the time. The row opens its conversation; a separate Details key opens the panel. Rows finished since you looked are marked, with "Mark all seen" (the seen marker, below).
- The right column is quiet and secondary: Issues, then the Server card as a summary (lines a minute, warnings, errors, "All server logs"), then the services as chips. RecentRing leaves Home: on a page about what happened, it was decoration.
- **Issues** separates what needs a look (failed turns, lost replies, model errors, server 5xx, a restart mid-turn) from what Virgil carried on from (a tool call failing in a turn that still finished). Those that need a look lead, louder; the rest stay a quiet line each. The copy stays human: "3 things went wrong, and Virgil carried on."

**Details** (board G11, with G10's icons): a conversation's turns, top to bottom:
1. The kicker ("2 TURNS · LATEST 17:23 · 4 FAILED, CARRIED ON"), the title, the close key
2. Actions: Open conversation; "Show model steps" (an agent's LLM calls, hidden by default; a failed one always shows)
3. Each turn, newest first: "TURN 2 · 17:23", a tag, its total and call counts, what it did in words. The newest, the one the URL named and any running start open; the rest fold. A turn's timeline is fetched only when it's opened
4. An open turn's timeline: one row per stage and, under each agent, its calls, in columns At · What happened (an icon per kind, the name, its line) · a bar on the turn's one scale · Took. An agent's row folds its calls; any other row opens its detail (`itemSummary`, `itemFields`)
5. Under it: Full page (`/jobs/{id}`), Copy logs, Server logs (`/logs?turn={id}`), and Stop while running

The panel opens at `/?conv={id}`, so Back closes it, as do Escape and a click outside. `/?turn={id}` opens that turn's conversation with the turn open, or the turn alone when it has none. The turns come from `GET /api/jobs?conversation_id=`, each timeline from §9; the frontend reconstructs nothing (a call's start is its end less its duration).

**`/logs`** is the Server sheet's Output as a page, plus:
- a level filter (All / Warnings + / Errors)
- folding Home's own requests (`GET /api/jobs`, `/api/events`, `/api/health`, `/api/conversations`) into one row each run, which opens on a click
- `?turn={id}`: that turn's lines are marked with a band (by `job_id` or `request_id`, §9), with nothing else hidden, and a banner to clear it
- "Load earlier", reading back past the buffer (needs an endpoint: §14, step H6)

**The seen marker** (Event Log §9): `jobs.seen_at`, since not every job has a conversation (errands, deleted conversations). A job is unseen once it finishes, until you open its conversation, its Details or its job page, or it finishes while its conversation is open. A running job is never unseen. "Asked you" is a label, seen like anything else. Built Dec 1, 2026:
- **Jobs, not conversations.** Chat replies and errand runs are both jobs, and an errand owns a conversation (Errands §5), so both work the same way. A job whose conversation was deleted keeps its marker; it's seen through Details, its job page or "Mark all seen". An errand run with nothing to report is saved seen (Errands §5, when errands are built).
- **Rolled up to the conversation.** A conversation is unseen while any of its finished jobs is. Opening it sees all of them. Its row opens the conversation as before; the chat shows the new replies at the bottom.
- **Backend.** The migration stamps every job already finished as seen. `GET /api/jobs?state=unseen` lists finished jobs not yet seen; each turn carries `seen`. `POST /api/jobs/seen` takes exactly one of `job_ids`, `conversation_id` or `all: true` and returns how many changed; running jobs and other users' are left alone.
- **Frontend.** The chat marks its conversation seen on opening and each time a reply ends while it's open (the job's row is saved before its terminal event, so the mark finds it finished). Details marks its conversation (or its lone turn), the job page its job. Explicit calls, not a side effect of reading, so a background refetch never sees anything for you.
- **Home.** An unseen row gets a dot by its time (hover: "N turns finished since you looked") and a heavier title. The header adds "N NEW" and a quiet "Mark all seen".
- **Sidebar.** Each conversation carries `unseen` (its unseen jobs, counted on the list) and an unseen one gets the same dot by its time and a heavier title. Not on the open conversation, which is being seen. Marking anything seen refetches the list.

**Row hints** (Dec 1): hovering a row's icon says what it means ("GitHub agent · finished, some calls failed"), and hovering its tag says what the tag means. What the latest turn did, with its marks, shows from the Details key (hover or focus), not the whole row.

## 14. Build steps

Each step works and is tested on its own. 0 and 1 are independent; 2 needs 1; 3 needs 2; 4 and 5 can go alongside 3; 6 needs 2 and 4.

0. **Sidebar spinners, polling** (Job Execution §14 stage 1; no hub). `active_job_id` on `ConversationSummary`; a spinner when it's set; refetch every few seconds while something runs, every 30–60 s otherwise, and at once on send and stream end. Test: the list carries `active_job_id` while a reply runs and drops it after. By hand: send in A, switch to B, the spinner on A comes and goes.
1. **Hub and server lines.** `app/monitor.py` (`publish`, `subscribe(user, topics)`, the thread hand-off), `MonitorHandler`, the buffer, the stream with `log` only, lifespan wiring, `QUIET_PATHS`, the signal wrap (§12). Tests: fan-out to several queues, topic filtering, buffer replay, `gap` on a full queue, publish from a thread, `emit` never raises. By hand: the stream matches the terminal; Ctrl+C with a page open stops at once, and events queued at that moment are written.
2. **Events, steps and jobs live.** `record_event` publishes `event`; `Job.publish` / `finish` publish `step` (after their check, never tokens, trimmed); `start_job` / `_finish` publish `job`; replay of running jobs and their steps; scoping by user and role. Tests: tokens never reach the hub; results and excerpts are trimmed; a late subscriber gets a running job; a `topics=job` subscriber never gets a `log`; user B never gets A's messages; a member gets no lines and no unowned events.
3. **Sidebar live** (only if step 0's lag bothers). The layout's hook opens `?topics=job` and updates spinners from it; closes while the tab is hidden; polling drops to the slow interval as a fallback.
4. **`app/observability.py` and the read endpoints.** `query_events` (`GET /api/events` moves onto it, adds `since` / `until`), `turn_timeline` without lines, `recent_turns`, `GET /api/jobs`, `GET /api/jobs/{id}/timeline`, `GET /api/agents`. Tests: a merged turn including `message.sent` from before the job; 404 on another user's job.
5. **Log file.** The JSONL handler; `server_lines`; lines in the timeline, read by the job's time window (§9).
6. **Frontend dashboard**: Home tail, Server sheet, Events, turn view (separate plan). Its hook lives on Home: opens the full-topics stream on mount, aborts on unmount and while hidden.
7. **[Observability Agent](agents/Observability%20Agent.md)**, on §10.
8. **Later**: agent stats (runs, p50 / p95, outcomes from `decision_log`); the agent characters; looking back by time in the UI (a time picker on events and turns).

**Home redesign (§13.1)**. Frontend only first; the backend steps wait. H1–H5 built Nov 29, 2026 (branch `job-view`).

- H1. **Issues**: what needs a look, apart from what Virgil carried on from.
- H2. **Details**: the panel over Home, from the timeline, reusing the job page's parts.
- H3. **Turn rows**: no timings; the row opens the conversation, Details is its own button.
- H4. **`/logs`**: the Output view as a page, with the level filter, folding and turn marking. A turn's own lines come from its timeline, so they show even after they've left the buffer.
- H5. **Header and right column**: the corner icon, the Server card as a summary, services as chips, RecentRing off Home.
- H6. **Seen marker** (built Dec 1, 2026): `jobs.seen_at` and its migration (existing finished jobs count as seen), `GET /api/jobs?state=unseen`, `POST /api/jobs/seen`; the new dot, "N NEW" and "Mark all seen" on Home (§13.1). *Still later*: an admin-only read of `server_lines` for "Load earlier".

## 15. Open questions

- ~~**Merge with the jobs dashboard?**~~ Decided Nov 29: Home is the jobs dashboard (§13.1).
- **Which issues need a look.** §13.1's list is a first cut; failed decisions and rejected messages could go either way.
- **The Server sheet**, once `/logs` exists: keep its Events and Turns tabs, fold them into `/logs`, or retire it.
- **RecentRing**: off Home (§13.1). Somewhere else (the sidebar, Settings), or gone.
- **Expected tool failures log at ERROR.** `virgil.tools` logs a failed tool call (a page answering 403) with `logger.exception`, so the log's error count and the header icon's red dot count failures Issues rightly calls "carried on". Likely fix: WARNING without the traceback for the expected kinds (`WebError`), ERROR for the unexpected. Backend; not done yet.
- **Buffer and file sizes.** 1,000 lines and 7 days are guesses; revisit once in use.
- **Endpoint name**: `/api/monitor/stream` (this spec) vs `/api/logs/stream` (the canvas note). Keeping `monitor`: it carries more than logs.
- **A member's own lines.** Server lines are admin-only (§5, Users §4), so a member's turn view has no lines, even ones tagged with their own job. Showing those would need confidence that a job's lines never carry another user's data; not until a second user is real.
- **Steps sort by end time** (§9). If that reads wrong in the turn view, steps could carry a start time (`created_at − latency_ms`, or a new field).

## 16. Alternatives considered

- **Broadcast from `Job.publish` only** (steps and tokens, nothing else). Covers turns in progress but none of the lines or events, and sends every token to every dashboard. Rejected: lines are the main thing lost today.
- **Tail a log file for the live view.** The handler gets the same lines directly, structured; the file is for history.
- **Lines in a table.** Queryable, but many rows of low value and the turn's queries only need time and ids. A file is enough; revisit if the agent needs more.
- **An external log stack** (Loki + Grafana, journald). Better search and retention, another service on central for one user.
- **Poll `GET /api/events`.** Fine for events alone; the stream is needed for lines anyway.
- **WebSocket.** One-way traffic; SSE matches the job stream and its parser.
- **Steps as events** (`record_event("agent.step")`). Already durable in `decision_log`; doubling them buries turn timelines. The timeline joins them instead.
- **A separate jobs feed** (`GET /api/jobs/events`, Job Execution §14 stage 2, with its own per-user wake-up). The hub already does the fan-out; a `job` topic on it is the same thing without a second mechanism.
- **One connection per tab, topics changed in place.** Needs a client-to-server request naming the open stream; see §4.
- **A buffered live event feed** (Event Log §10.5, dropped). Still unneeded for events; the buffer here is only for lines, which have no other history until the file.
