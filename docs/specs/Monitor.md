# Monitor

Nov 9, 2026 · @Matthew Herradura

Status: draft. Nothing built.
Depends on: [Event Log](Event%20Log.md) (`record_event`, `GET /api/events`), [Job Execution](Job%20Execution.md) (the job registry and its event log), [Agent Loop](Agent%20Loop.md) (the agent registry, the turn's steps)
Related: the jobs dashboard ([Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md), Event Log §7), [Frontend Architecture](Frontend%20Architecture.md)

A `/monitor` page for seeing the backend from the browser, with three tabs:

- **Server**: the terminal: every line the FastAPI process logs, live.
- **Events**: the event log as structured rows, history plus live.
- **Agents**: a map of the orchestrator, its agents and their tools, lit up as turns run.

All three are fed by one SSE connection, `GET /api/monitor/stream`, plus `GET /api/events` for event history and `GET /api/agents` for the map's shape.

## 1. Problem

What the backend is doing is only visible in the terminal running `fastapi dev` on the machine it runs on. The event log is durable but read through `/docs`. A turn's agent work shows up in its conversation's trace, one turn at a time, and only once you're in that conversation. There's no single place to see:

- the raw log, including tracebacks and lines that aren't events (startup, `logger.exception`, decision forms)
- the event log without hand-writing query strings
- which agents are being chosen, which tools they run, how long they take, across turns

## 2. What it's not

- **Not the jobs dashboard.** That one answers user questions: what's running, what finished that I haven't seen (Event Log §7). The Monitor is a developer view of the server. They may merge later (§9).
- **Not durable logging.** Server lines live in a ring buffer and are gone on restart. What must survive goes through `record_event` (Event Log §8's test).
- **Not metrics.** Counts and charts over time are Grafana over `events` (Event Log §8). The map shows per-agent stats only as a later step (§9 step 6).

## 3. The hub (`app/monitor.py`)

One in-memory fan-out for everything the stream carries. It works because the backend is one process, like the job stream. With more than one, it moves to Postgres `LISTEN/NOTIFY` and callers don't change (Event Log §7).

```python
def publish(message: dict) -> None: ...        # never raises, never waits
async def subscribe(user_id) -> AsyncIterator[dict]: ...
```

- **Subscribers**: a set of `asyncio.Queue(maxsize=1000)`, one per open stream. `publish` does `put_nowait` to each. A full queue (a stalled tab) gets its message dropped and the subscriber marked lagged; its next message is preceded by `{"type": "gap", "dropped": n}`. Publishing never waits on a slow reader.
- **Ring buffer**: the last 1,000 `log` messages (§4), replayed to each new subscriber. Only `log` is buffered: events have history in Postgres (§5), and steps are replayed from the job registry (§6).
- **Threads**: `logging` can be called from any thread (SQLAlchemy, the default executor). `publish` checks whether it's on the loop's thread; off it, it hands off with `loop.call_soon_threadsafe`. The loop is captured in `start()`.
- **Lifecycle**: `monitor.start()` in `lifespan` before `event_log.start()`; `monitor.shutdown()` after `event_log.shutdown()`, which puts a stop marker on every subscriber queue so their streams end. Before `start()`, `publish` is a no-op (scripts, tests).

## 4. Server lines

A `logging.Handler`, `MonitorHandler`, added in `setup_logging()` next to the terminal's handler.

- **Which loggers**: the root logger, and `uvicorn` (uvicorn's config gives it its own handler with `propagate: False`, so its lines never reach root). Step 1 checks what `fastapi dev` actually prints against what arrives and adds loggers until they match.
- **Level**: INFO, as the terminal. `/api/health` and `/api/monitor/stream` are in `QUIET_PATHS` (DEBUG), so neither the 15 s health poll nor the stream's own access line shows up.
- **Shape**:

```json
{"type": "log", "at": "2026-11-09T18:02:11.412Z", "level": "INFO", "logger": "virgil.http",
 "request_id": "3f2a91c0…", "job_id": null, "message": "POST /api/chat 202 41ms 127.0.0.1",
 "exc": null}
```

  `request_id` and `job_id` come from the contextvars in `emit`, as `ContextFilter` reads them. `exc` is the formatted traceback, if any, cut to its last 4,000 characters like `http.error`'s.
- **Never raises, never recurses**: `emit` wraps everything in try/except and calls `handleError` on failure. Nothing in the hub logs through `logging`, so a line can't produce another line.
- **Not captured**: `print()`, and output from `fastapi dev`'s reloader process (the parent that watches files and restarts the worker). Only what the app process sends through `logging` arrives.

## 5. Events

`record_event` already logs each event on `virgil.events`, so it shows up on the Server tab as a text line, as in the terminal. The Events tab needs it structured, so `record_event` also publishes:

```json
{"type": "event", "id": "0193…", "at": "…", "kind": "llm.call", "level": "info",
 "user_id": "…", "conversation_id": "…", "job_id": "…", "request_id": "…", "data": {…}}
```

The same fields as `EventOut`, published at the same point the row is queued. The subscriber filters by `user_id` the way `GET /api/events` does (own rows, plus unowned ones).

The Events tab loads the newest page from `GET /api/events` on open, then adds live `event` messages on top. Both use the uuid7 `id`, so a row that arrives both ways is shown once. Scrolling down loads older pages with `before`.

This is the live tail Event Log §7 described as optional ("needs no buffer"), and it needs none: history is the table.

## 6. Agent steps

Steps are not events: they go to the job's own log (`Job.publish`) and to `decision_log`, not to `record_event`. For the map to see every turn without the page following each job's stream, `Job.publish` also hands step events to the hub:

```json
{"type": "step", "job_id": "…", "conversation_id": "…", "user_id": "…",
 "event": {"type": "tool_call", "agent": "github_agent", "name": "get_file", "ok": true, "latency_ms": 812, …}}
```

- **Which events**: `decision`, `agent_decision`, `tool_call`, `status`, and the terminal `done` / `error` / `cancelled`. Not `token` or `thinking`: they carry the reply, many per second, and the map has no use for them.
- **Sizes**: `tool_call.result` is dropped from the step (the trace already shows it; the map only needs `ok` and latency). `agent_decision` keeps `outcome` but drops `excerpts`.
- **Replay on connect**: a new subscriber is sent, for each running job in the registry that's the user's, the step events already in its log. Opening the page mid-turn shows where the turn is.

## 7. The pages

### 7.1 `/monitor`

A sidebar entry under Settings. Three tabs; the open one is remembered in the URL (`?tab=server`). One stream for the page, held by `useMonitorStream` (hooks/), read with the same fetch-based SSE parser as `streamJob` in `lib/api/jobs.ts`. On disconnect it reconnects after 1 s, then backing off to 10 s; on reconnect the Server tab's lines are replaced by the replayed buffer.

### 7.2 Server tab

- Monospace, one line per message: time, level (colour from tokens), logger, `req=`/`job=` short ids, message. A traceback folds under its line.
- Follows the bottom while scrolled there; scrolling up pauses following and shows a "N new lines" pill that jumps back down.
- Filters: minimum level, logger, text. A `job=` or `req=` id is a link that filters to it.
- Keeps the last 2,000 lines in memory; older ones fall off the top.
- A `gap` message shows as a divider: "N lines dropped".

### 7.3 Events tab

- A table: time, level, kind, conversation, job, and a one-line summary of `data` (`llm.call` → name, status, total_ms; `http.error` → method path status). A row opens to its full `data` as JSON.
- Filters: level, kind (multi-select from the kinds seen), and the job / conversation / request ids, which map to `GET /api/events` parameters. Changing a filter refetches; live rows that don't match are left out.
- A conversation id links to `/c/{id}`.

### 7.4 Agents tab

**The map.** From `GET /api/agents`, drawn left to right as hand-laid SVG (no graph library: one orchestrator, three agents, about ten tools):

```
              ┌── services_agent ─── check_service, …
orchestrator ─┼── github_agent ───── list_repos, get_file, search_code, …
              ├── web_search_agent ─ web_search
              └── (reply directly)
```

Each agent node shows its kind (fixed / model loop) and `max_steps`. A tool node marks `mutating` tools and its `provenance`.

**Live.** Driven by `step` messages, per job:

| Step | On the map |
|---|---|
| `status` "Deciding…" / `decision` pending | orchestrator pulses |
| `decision` with `next_action` = an agent | edge to that agent lights; the agent runs |
| `decision` with no agent / `ask_user` | edge to "reply directly" lights |
| `tool_call` | the agent→tool edge flashes, green or red by `ok`, with `latency_ms` on it |
| `agent_decision` with `calls` | the agent shows its step count (2 / 3) |
| `agent_decision` with findings | the agent settles: answered / partial / not found |
| `done` / `error` / `cancelled` | the job's highlight fades over ~3 s |

Several jobs at once each get their own highlight. Next to the map, a list of the last ~20 turns seen since the page opened: the agent chosen, tools run, total time, outcome, and a link to the conversation.

Selecting a node shows its description (what the orchestrator chooses from) and, for an agent, its tools with their descriptions.

## 8. Endpoints

| | |
|---|---|
| `GET /api/monitor/stream` | SSE. On connect: the `log` buffer (§4), then running jobs' steps (§6), then live `log` / `event` / `step` / `gap` messages. A ping comment every 15 s. Needs `CurrentUserId` |
| `GET /api/agents` | The registry: `[{name, description, kind: "fixed" \| "model_loop", max_steps, tools: [{name, description, mutating, provenance}]}]`. `max_steps` is null for a fixed agent. Built from `AGENTS`, so a new agent appears with no frontend change |

Messages use `emit_sse` with no id: there's nothing to resume (a reconnect gets the buffer again), so no `Last-Event-ID`.

Server lines aren't scoped to a user: they're the whole server's. Fine with one user; admin-only once Phase 6 brings more, like `include_unowned` (Event Log §6). Lines can carry tracebacks and request arguments, which is the other reason.

## 9. Build steps

1. **Hub and server lines.** `app/monitor.py`, `MonitorHandler`, `GET /api/monitor/stream` with `log` only, lifespan wiring, `QUIET_PATHS`. Tests: fan-out to several subscribers, buffer replay, a full queue drops and sends `gap`, `publish` from another thread, `emit` never raises. Check by hand that the stream matches the terminal (§4).
2. **`/monitor` page, Server tab.** `useMonitorStream`, the sidebar entry, the tab.
3. **Events.** `record_event` publishes; the Events tab with history, live rows and filters.
4. **Steps and the registry.** `Job.publish` hands steps to the hub, replay on connect, `GET /api/agents`. Tests: tokens never reach the hub; a job's steps replay to a late subscriber.
5. **Agents tab.** The map, live highlights, the recent turns list.
6. **Later: stats on the map.** Per agent and tool from `decision_log`: runs, p50 / p95 latency, failure rate, outcome mix, over a chosen window. Its own endpoint, `GET /api/agents/stats`.
7. **Later: a turn's waterfall.** Click a turn in the list (or in the conversation trace) for a timeline: decision → agent → each model call and tool → reply, as bars sized by latency. Rough version from `decision_log` order and the turn's `llm.call` events; exact nesting once spans exist (Event Log §9, "Agents").

## 10. Open questions

- **Merge with the jobs dashboard?** Both want "what's running". Likely one page later with the Monitor's tabs plus a Jobs tab; built separately for now since the jobs dashboard needs `GET /api/jobs?state=…` and a seen marker first.
- **Buffer size.** 1,000 server lines is a few minutes when busy, hours when idle. Revisit once it's in use.
- **Writing server lines to a file** (rotating, a day or two) so a restart doesn't lose them, and the page could read back further. Not now: anything worth keeping should be an event.
- **Where the map's layout lives.** Hand-placed columns are fine for ~15 nodes. If agents start calling agents, a layered layout (dagre / elkjs) may be needed.

## 11. Alternatives considered

- **Tail a log file.** Needs file logging set up first, and a reader that handles rotation; the handler gets the same lines directly, structured.
- **An external log stack (Loki + Grafana, or journald).** Better search and retention, but another service to run on central for one user. The Monitor is for watching now; Grafana remains the answer for charts over `events`.
- **Poll `GET /api/events` instead of streaming events.** Fine for events alone, but the stream is needed for server lines anyway, and adding events to it is a few lines.
- **WebSocket instead of SSE.** The stream is one-way, and SSE is already how the job stream works, parsed the same way on the frontend.
- **Steps as events** (`record_event("agent.step", …)`). Would also make them durable, but they're already durable in `decision_log`; doubling them into `events` buries turn timelines. The hub carries them live only.
- **A buffered live event feed** (Event Log §10.5, dropped). Still not needed for events: history is the table. The buffer here is only for server lines, which have no other history.
