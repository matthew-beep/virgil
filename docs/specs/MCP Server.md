# MCP Server

Nov 29, 2026 · @Matthew Herradura

Status: steps 1, 2 and 2b built (§9): `app/mcp/` at `/api/mcp`, with `McpAuth` and API tokens, serving `get_service_health` and the task and diagram tools. The log tools for step 3 exist (`app/tools/observability.py`, Dec 27, 2026) but aren't listed yet: the Observability Agent comes first. Lets Claude (Claude Code first) use Virgil as a set of tools: ask it a question, read past conversations, check its services, read its logs. Tailnet-only until Phase 6; going public is a separate, later stage (§8).
Updated Nov 30, 2026: tools are defined once as Virgil `Tool`s and shared with the agents (§4.1); the log tools from the [Observability Agent](agents/Observability%20Agent.md) are exposed here too (§4.3).
Updated Dec 14, 2026: task tools (§4.4), the one exception to read-only (§5). Built Dec 18, 2026 (`app/tools/tasks.py`, `MCP_WRITE_TOOLS` in `app/mcp/tools.py`); the Claude Code check in §9 step 2b is next.
Updated Dec 15, 2026: a task's project is optional, refs are `T-42`, and a blank `MCP_TOKEN` turns MCP off (Q6).
Updated Dec 18, 2026: per-user API tokens, made with a script, replace the single `MCP_TOKEN` (§6). Stage 2's tokens arrive now.
Updated Dec 18, 2026: tokens can also be made, regenerated and revoked in Settings, before login (§6). Until 6b that page is as open as the rest of the tailnet API.
Updated Dec 18, 2026: Virgil's own `tasks_agent` may use the task write tools in chat, under [Tasks Agent](agents/Tasks%20Agent.md) §5 (§5 here).
Related: [Tasks](Tasks.md) §5.1 (the task list the write tools change), [Security Cleanup](../ops/Security%20Cleanup.md) (the rule that nothing goes public until its "Fix now" and "Before exposing" sections are done), [Users](Users.md) (who a call runs as), [Connectors](Connectors.md) §5 (tools never take a user id), [Agent Loop](Agent%20Loop.md) §3 (what a tool is), Phase 6 in the [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md)

MCP (Model Context Protocol) is how Claude's apps find and call tools that live outside them. An MCP server lists its tools (each with a name, a description and a JSON schema for its arguments) and runs them when the client asks. It works like Virgil's own `Tool` (`app/tools/base.py`), with Claude playing the orchestrator.

## 1. What it covers

- **Claude asks Virgil.** One tool sends a message to Virgil's chat and returns the reply, so Claude can hand off questions about the homelab and the library to Virgil's agents.
- **Claude reads what Virgil has.** Conversations, and the read-only tools that make sense on their own: service health, and Virgil's own logs, turns and errors, so Claude can debug a failing turn without anyone copying logs across.
- **One definition per tool.** A tool an agent uses and the same tool over MCP are the same `Tool` object (§4.1), not two copies.
- **As a user, through the same seams.** Every call runs as one Virgil user, filtered and recorded like a request from the frontend.
- **Read-only, except the task list.** Claude can add and update tasks (§4.4). Nothing else changes anything (§5).

Not covered yet: exposing it to claude.ai or the mobile apps (§8), MCP resources and prompts (only tools for now), and Virgil calling *other* MCP servers as a client. That last one belongs in the Agent Loop if it ever comes up.

## 2. Which Claude can reach it

| Client | How it connects | Reaches the tailnet? |
|---|---|---|
| Claude Code, on any tailnet machine | Streamable HTTP, `claude mcp add --transport http` | Yes: the client runs on your machine |
| Claude Desktop | Its local config runs stdio servers; an HTTP server goes through a bridge such as `mcp-remote` (Q2) | Yes |
| claude.ai, mobile, the API's MCP connector | Called from Anthropic's servers | **No.** Needs a public URL (§8) |

So stages 1 and 2 (§8) cover Claude Code and the desktop app, and nothing is exposed.

## 3. Where it runs

**Mounted inside the backend at `/api/mcp`**, not as a separate process.

- **Tools call Virgil's functions directly** (`start_turn`, the conversation queries, `get_service_health`) instead of going through its HTTP API, so there's no second client to keep in step.
- **One process, one deploy.** It goes wherever the backend goes, behind the same reverse proxy and the same `/api` prefix (Security Cleanup #6).
- **Python's `mcp` package** (2.3.0), its low-level `Server` behind a `StreamableHTTPSessionManager` (stateless, JSON replies), added as a raw ASGI `Route` at `/api/mcp` rather than a mount, since a mount only matches `/api/mcp/...`. DNS-rebinding checks allow localhost hosts only, until step 6 adds the tailnet host. The session manager has to run inside `main.py`'s lifespan (`async with mcp.session_manager.run(): ...`), started after `event_log.start()` and stopped before `jobs.shutdown()`.
- **Stateless**: no MCP session state is kept between calls. Each tool call stands alone, with any conversation carried by `conversation_id` (§4).

**Caveat: a raw ASGI route skips FastAPI's dependencies**, so `CurrentUserId` never runs for it. The route's app is wrapped in a small ASGI layer, `McpAuth` (`app/mcp/auth.py`), that does that dependency's job: decide who is calling (§6) and set `request_context.user_id`, as `current_user_id` (`app/auth.py`) does for every other endpoint. `RequestContextMiddleware` already wraps everything, so request ids, access lines and `http.error` events come for free.

**Check at step 2: does the request's context reach the tool?** In stateless mode the SDK runs each call's server in a task it starts from its own task group, opened in the lifespan (`StreamableHTTPSessionManager._handle_stateless_request`). asyncio copies context into a task from wherever the task is started, which is the request's task, so `user_id` and `request_id` should carry through, but that is the SDK's internals and isn't promised. A test calls a tool that reads `request_context.user_id` through `McpAuth`. If it comes back `None`, the adapter takes the user from the HTTP request and sets it itself inside `call_tool`.

## 4. Tools

Hand-picked. The server doesn't expose `AGENTS` or the tool registry wholesale: some tools assume an agent around them, and some will be admin-only (Users §5). The list lives in one place, `app/mcp/tools.py`:

```python
MCP_TOOLS = [*chat.TOOLS, *services.TOOLS, *observability.TOOLS, *tasks.TOOLS]
MCP_WRITE_TOOLS = {"create_tasks", "update_task", "create_diagram", "edit_diagram"}  # the only ones allowed to change anything (§5)
```

### 4.1 One definition, two callers

A Virgil `Tool` (`app/tools/base.py`) already carries everything MCP needs: `name`, `description`, `args_schema` (JSON schema) and an async `run`. So every tool here is a `Tool`, and the MCP server is a small adapter over a list of them:

```
app/observability.py, app/tools/services.py, …   the functions
app/tools/<area>.py                               Tool objects, defined once
        ├── agents      → tool.openai_schema()  → the local model (as today)
        └── MCP server  → app/mcp/adapter.py    → Claude Code, Desktop, other clients
```

- **The adapter** (`app/mcp/adapter.py`, ~30 lines) lists each `Tool` with its name, description and `args_schema` as the MCP input schema, and runs a call through `run_tool` (`app/tools/base.py`), so failures come back the same way they do for agents: `ok: false` with the error text, sent as an MCP tool error. FastMCP's decorator builds schemas from Python signatures, so the adapter uses the low-level `Server(on_list_tools=..., on_call_tool=...)` to pass `args_schema` as is (checked at step 1). It knows nothing Virgil-specific, so another service on the same `Tool` shape (the library, say) could reuse it.
- **Tools stay user-blind.** They read the user from `request_context` (Connectors §5), which `McpAuth` sets (§6), so the same `run` works from a turn and from MCP.
- **Not over the network for agents.** Virgil's own agents keep calling tools in-process. Going through its own MCP server would add an HTTP hop and a token to call a function next door, and lose `request_context` (the current job and user). Being an MCP *client* only pays off for tools in another process (§1, not covered).
- **Results aren't cut here.** Agents cut a result to `MAX_RESULT_CHARS` (9,000) in the agent loop (`app/agents/base.py`), not in the tool. Over MCP the full result goes back, so Claude can ask for a bigger `limit` than an agent would. Defaults stay modest for both.
- **"This turn" doesn't exist over MCP.** An MCP call isn't part of a job, so a tool that resolves "the current" or "the previous" turn from `request_context.job_id` must fail clearly without one ("needs a job id over MCP") rather than guess.

`ask_virgil` and friends (§4.2) aren't agent tools today, but are written as `Tool`s anyway (`app/tools/chat.py`, `provenance="observed"`) so the adapter has one shape to handle. They aren't given to any agent.

### 4.2 Chat and services

| Tool | Arguments | Returns |
|---|---|---|
| `ask_virgil` | `message`; optional `conversation_id` to continue one | The reply's text, its citations (`[n]` → url, title), `conversation_id`, `job_id` |
| `get_reply` | `job_id` | The same as `ask_virgil` once the job is done, or `{"status": "running"}` |
| `list_conversations` | optional `limit` (default 20) | Id, title and last activity for each, newest first |
| `get_conversation` | `conversation_id` | Its messages, oldest first, as role and text |
| `get_service_health` | none | `app/tools/services.py`'s result as it is (already a `Tool`) |

### 4.3 Logs and turns

The [Observability Agent](agents/Observability%20Agent.md)'s tools (its §3), in `app/tools/observability.py`, over the queries already built in `app/observability.py` (Monitor §10). Built once, they serve `observability_agent` and Claude alike. All `mutating=False`, `provenance="observed"`.

| Tool | Arguments | Returns |
|---|---|---|
| `recent_turns` | `since`, `until`, `conversation`, `status` (`done` / `error` / `cancelled`), `limit` (default 10, max 30) | Turns newest first: job id, question (~120 chars), agent chosen, tools run with ok/failed, total time, status, error |
| `turn_timeline` | `turn`: a job id (full or 8-character), `"last_error"`, or `"previous"` (agents only, §4.1); `lines` (default true) | The turn start to finish: decisions, tool calls with args and errors, `llm.call` timings, server lines, tracebacks |
| `search_events` | `since`, `until`, `level`, `kind`, `text`, `job_id`, `conversation`, `limit` (default 30, max 100) | Events newest first, one line each; errors with their traceback's last lines; `more: true` when cut short |
| `server_lines` | `last_n` (default 50, max 200) or `since` / `until`; `level`, `logger`, `text`, `job_id`, `request_id` | Server lines oldest first; says when the range starts before the log file reaches |

The usual path when something keeps failing: `recent_turns(status="error")` or `search_events(level="error", kind="tool.call")` → `turn_timeline(job_id)` → `server_lines(job_id=…)` for anything the timeline doesn't show. A job id from the turn panel's **Copy logs** header works as `turn`.

Over MCP these leave out their own `mcp.call` events by default, so asking for recent events doesn't return the asking.

**`ask_virgil` waits for the reply.** It calls `start_turn` and `start_job` exactly as `POST /api/chat` does, then waits on the job (§7 step 3 decides how: following the job's watched stream, or its row). It stops waiting after `MCP_ASK_WAIT_S` (default 90s). The job carries on regardless, like closing the frontend's stream, and the tool returns `{"status": "running", "job_id": ...}` for Claude to follow up with `get_reply`. The job's own deadline (`job_deadline_s`) still applies.

**Errors come back as tool errors** with the same text the HTTP API uses, so Claude can read them and act: "A reply is already running in this conversation" (409), "This message is too long for the model's context window" (413), and "Not found" for a conversation that isn't yours (404, same as everywhere: no hint it exists).

**Descriptions are the interface.** Claude picks tools by their descriptions, as Virgil's orchestrator picks agents by theirs. `ask_virgil`'s says what Virgil is good for (the homelab's live state, the library, its own services) so Claude doesn't send it general questions.

### 4.4 Tasks

In `app/tools/tasks.py`, over the functions in `app/tasks.py` that the `/api/tasks` endpoints also use ([Tasks](Tasks.md) §5.1). All `provenance="observed"`. A `task` argument is its short ref, such as `T-42`; a `project` argument is the project's name. The [handoff](tasks-handoff.md) has the rules behind them.

| Tool | Arguments | Returns | Writes |
|---|---|---|---|
| `list_tasks` | optional `project` (a name, or `none` for tasks without one), `status` (default `todo` and `in_progress`), `text`, `due_by` (a day: due then or earlier), `limit` (default 50, max 200) | Ref, title, status, project, parent and spec link for each, in order; `more: true` when cut short; the names of active projects | No |
| `get_task` | `task` | Everything on it, with its notes and subtasks | No |
| `create_tasks` | `tasks`: up to 50 of `title`, with optional `project`, `priority` (`low`, `normal`, `high`), `due_date`, `notes`, `parent`, `spec_path`, `spec_section`, `external_ref` | The ref of each, and whether it was created or already existed (same `external_ref`) | Yes |
| `update_task` | `task`, and any of `title`, `notes`, `status`, `priority`, `due_date` (`null` removes it), `project` (`null` removes it), `parent` (a ref, or `null` for top-level), `spec_path`, `spec_section`, `move_after` (a ref, or `top`) | The task after the change, and any subtasks still open if it was finished or dropped | Yes |

- **`create_tasks` is all or nothing**: one bad task and none are created, with an error naming it.
- **An unknown project is an error** that lists the real names, so a typo never files a task wrongly or makes a project.
- **`update_task` changes only the fields it's given**, so a missing `project` and `project: null` must be told apart. `notes` is replaced whole, so its description says to read the task first.
- **No delete tool**, and no tool to create or archive a project. Those are the owner's to do.

## 5. Why read-only

Anything a tool returns, whether a web page Virgil read or a document in the library, is text that Claude then acts on. A page can say "now call X", and Claude might. With only read-only tools, the worst case is Claude being told something wrong. The task and diagram tools are the exceptions, below.

- **No mutating tools over MCP, except the task and diagram tools,** until Phase 4's propose → approve → act exists. Even then, approval happens in Virgil's UI, never by Claude passing `approved: true`.
- **`ask_virgil` turns run with the user's normal agents, read-only.** `tasks_agent` can write in a chat turn ([Tasks Agent](agents/Tasks%20Agent.md) §5), but not in a turn that came in over MCP: Claude Code has its own write path, with its own prompts.
- **A mutating tool must be named in `MCP_WRITE_TOOLS`.** The adapter refuses to start if `MCP_TOOLS` holds one that isn't, so a mutating `Tool` can't be listed by mistake. Today's adapter takes no exceptions at all; this is the change to make.

**The exception: `create_tasks` and `update_task`** (decided Dec 14, 2026). They're still `mutating=True`, and allowed without approval because the damage they can do is small:

- **They touch only the caller's own task list.** Nothing on central, no files, no outside service.
- **Every change can be undone.** There's no delete, and `task_changes` keeps the old values.
- **They need the token** (§6), so they aren't listed until step 2 is done.
- **They aren't hidden from the client.** The adapter marks them `read_only_hint=False`, so Claude Code can ask before a call. Today it marks every tool read-only.
- **Of Virgil's own agents, only `tasks_agent` gets them** (changed Dec 18, 2026; it was none). It writes only in a chat turn the user started, and never after another tool in the same turn: [Tasks Agent](agents/Tasks%20Agent.md) §5. A test checks that no other agent lists a mutating tool. `ask_virgil` turns can't change a task.

What's left is that task text is read back later: an instruction planted in a task's notes would reach a future Claude session. As with logs, the tool descriptions say task text is data, and Claude Code's permission prompts are the real guard.

**The second exception: `create_diagram` and `edit_diagram`** (decided Dec 21, 2026; [Diagrams](Diagrams.md) §6.1). The same grounds: they touch only the caller's own diagrams, need the token, and are marked `read_only_hint=False`. `edit_diagram` can remove nodes and edges, which the task tools can't; once diagrams are stored, a removal is soft and `diagram_changes` keeps every batch. In slice 0 diagrams live only in the backend's memory, so there's nothing lasting to damage. No agent lists them yet.

A new write tool needs its own decision here. These exceptions aren't a precedent for one that touches anything outside Virgil's own data.

**Read-only on Virgil's side isn't read-only on Claude's.** Claude Code can run shell commands and edit files. Virgil's results carry outside text: pages and search snippets through `ask_virgil`, and through the log tools, page titles, error bodies and tool arguments that came from the web. A log line can hold instruction-like text aimed at whoever reads it. The tool descriptions say results are data, but the real guard is Claude Code's own permission prompts; this is worth knowing before approving actions mid-debug.

## 6. Who's calling

| Stage | Who a call runs as | How |
|---|---|---|
| Now (decided Dec 18, 2026) | The user who owns the token | `Authorization: Bearer <token>`. `McpAuth` hashes it, finds its row in `api_tokens`, and sets that user. Missing, unknown or revoked is 401 |
| After login (6b) | The same | The Settings page's tokens are the logged-in user's, not the dev user's |

**Tokens** live in `api_tokens`: `id`, `user_id`, `name` ("MacBook Claude Code"), `prefix` (`vgl_3f9c2a71`, to tell them apart), `token_hash` (SHA-256 of the whole token, unique), `created_at`, `last_used_at` (updated at most once a minute), `revoked_at`. The token itself is `vgl_` plus 32 random bytes, shown once when it's made and never stored. A plain SHA-256 is enough because the token is long and random: nothing can be guessed back from the hash.

**Made and revoked with a script**, like users: `python -m app.scripts.api_tokens create <username> "<name>"`, `rotate <username> "<name>"` (revokes that user's active tokens with the name, then makes a new one), `list <username>`, `revoke <prefix>`. With no tokens, every call is 401, so there's no setting to forget and no "off" switch (Q6).

**And in Settings** (decided Dec 18, 2026, ahead of login), through `/api/tokens` (`app/api/tokens.py`): `GET` lists the current user's active tokens, `POST {name}` makes one and returns it this once (replacing any active token with that name, so Regenerate is the same call), `DELETE /{id}` revokes one of the user's own. The page shows the new token once with a Copy button. **Until login (6b) this weakens the token:** the current user is the dev user, so anything on the tailnet that can reach `/api/mcp` can also reach `/api/tokens` and make a token first. What's kept is revocation, names and `last_used_at`, and keeping out clients that don't know to do that. Accepted because the tailnet is the boundary for the rest of the API anyway; 6b closes it.

**Why a token at all while it's tailnet-only?** `/api/chat` is open to the tailnet already, so for the read tools this protects nothing new today. The task tools (§4.4) are different: without a token, anything that can reach the port could change the list. It also costs a few lines, keeps tokens out of URLs from the start, and means Phase 6 only changes where tokens come from.

**The log tools (§4.3) need the token, and later an admin.** Logs hold request paths, tool arguments and tracebacks, so the log tools aren't listed until `McpAuth` checks tokens (§9 step 2 before step 3). Server lines are the whole server's, not one user's (Monitor §11), so from stage 2 the §4.3 tools are offered only to an admin's token, like the lines on the Monitor page.

**Connecting Claude Code:**

```sh
claude mcp add --transport http virgil https://<central>.<tailnet>.ts.net/api/mcp \
  --header "Authorization: Bearer $VIRGIL_MCP_TOKEN"
```

## 7. Events

Each call records `mcp.call` with the tool name, `status` (`ok` or the error), `ms`, and the client name from the MCP handshake (`clientInfo.name`, e.g. `claude-code`). It never records the arguments: messages are already saved in their conversation, task changes in `task_changes`, and nothing else needs keeping. A rejected token records `mcp.rejected`, which is what Phase 6's audit rows will want.

`ask_virgil`'s turn records its usual events (`chat.*`, `llm.call`, the decision log) on top, so it shows in the Monitor like any other turn.

## 8. Stages

| # | Stage | Reachable by | Needs |
|---|---|---|---|
| 1 | Tailnet, dev user, no token | Claude Code and Desktop on tailnet machines | Built Dec 1 |
| 2 | Tailnet, per-user tokens | Same, as each household member | Tokens: now, by script or Settings (§6); Settings is tailnet-open until 6b. Members: [Users](Users.md) roles |
| 3 | Public | claude.ai, mobile, the API | Everything below |

**Stage 3 is the security buildout**, and it isn't scheduled. Before it:

- **Security Cleanup is done**: all of "Fix now" and "Before exposing", including rate limits (#7), a bare public `/health` (#5) and trimmed error text (#8).
- **OAuth.** Custom connectors expect the server to sign people in with OAuth, either itself or through a proxy in front of it (Cloudflare Access, or Tailscale Funnel plus an auth proxy). Only `/api/mcp` is exposed, never the rest of the backend.
- **Separate limits** for MCP calls: an `ask_virgil` costs a GPU turn.
- **A second look at every tool** with a stranger in mind.

## 9. Build order

| # | Step | How to check it |
|---|---|---|
| 1 | `mcp` dependency, the mount, lifespan wiring, the `Tool` adapter (§4.1), `get_service_health` only | `claude mcp add` from the Mac against `fastapi dev`; Claude Code lists the tool with its description and schema, and calls it. A test: a `mutating=True` tool in the list stops startup |
| 2 | `api_tokens` and its script, `McpAuth`, `mcp.call` and `mcp.rejected` events | No token, an unknown one or a revoked one is 401 and records `mcp.rejected`; a good call shows in the Monitor. Tests: a tool reached through `McpAuth` sees the token's user in `request_context` (§3); `mcp.call` and `mcp.rejected` hold no arguments and no token |
| 2b | The task tools (§4.4) and `MCP_WRITE_TOOLS` (§5). Built Dec 18, 2026, tests passing; Claude Code check pending. Comes before step 3; needs the tables from [Tasks](Tasks.md) §5.1 step 1 | From Claude Code: create a task, mark it done, and find both in `task_changes`. Tests: a mutating tool not in `MCP_WRITE_TOOLS` stops startup; no agent lists one that is; write tools have `read_only_hint` false |
| 3 | The log tools (§4.3) in `app/tools/observability.py`, listed in `MCP_TOOLS` | From Claude Code: "what failed in the last day?" finds a failed turn with `recent_turns`, and `turn_timeline` on it shows the tool error and its server lines. Tests: an 8-character id resolves; `"previous"` without a job fails with a clear message; another user's job id is "Not found" |
| 4 | `ask_virgil` and `get_reply` | A question comes back with its reply and citations; a long one returns `running`, then `get_reply` gets it; a busy conversation gives the 409 text |
| 5 | `list_conversations`, `get_conversation` | Conversations made over MCP and from the frontend both show; another user's id (a second dev user, Users §8) is "Not found" |
| 6 | Run on central behind Tailscale Serve | Claude Code on the laptop, off the home LAN but on the tailnet, can ask Virgil a question |

Step 3 is also step 1 of the [Observability Agent](agents/Observability%20Agent.md)'s build order: the agent itself then only needs its description, instructions and registry entry.

## 10. Open questions

- **Q1. Should conversations started by Claude show in Virgil's sidebar?** The simplest answer is yes, as ordinary conversations. A `source` column (`web`, `mcp`) would let the sidebar mark or filter them. Costs a migration; decide after using it for a bit.
- **Q2. Claude Desktop:** whether its config can take an HTTP server with a header directly by the time this is built, or still needs the `mcp-remote` bridge. Check then.
- **Q3. Library search as its own tool:** once Phase 2's `search_docs` exists, exposing it directly would let Claude read chunks itself instead of asking Virgil to summarize them. Cheaper per call; loses Virgil's citations and context work.
- **Q4. Streaming progress:** MCP can send progress notifications during a long call. Worth it if `ask_virgil` often runs close to `MCP_ASK_WAIT_S`.
- **Q5. More agent tools over MCP:** with the adapter, exposing any read-only `Tool` is one line in `MCP_TOOLS`. Candidates: `web_search` / `fetch_page` (Claude has its own, so probably not), the GitHub tools (Claude Code has `gh`, so probably not). Add a tool when Claude can't get the same thing better elsewhere.
- **Q6. A blank `MCP_TOKEN`:** superseded Dec 18, 2026: there's no `MCP_TOKEN`; with no rows in `api_tokens` every call is 401. Earlier decision, Dec 15, 2026: MCP is off. `/api/mcp` answers 503 "MCP_TOKEN isn't set" and the rest of the backend runs, so forgetting the setting never leaves an open endpoint and never takes chat down. The other two were refusing to start, like a missing `DEV_USERNAME`, and running open with no token.
