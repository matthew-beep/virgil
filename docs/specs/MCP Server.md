# MCP Server

Nov 29, 2026 · @Matthew Herradura

Status: draft, nothing built. Lets Claude (Claude Code first) use Virgil as a set of tools: ask it a question, read past conversations, check its services. Tailnet-only until Phase 6; going public is a separate, later stage (§8).
Related: [Security Cleanup](../ops/Security%20Cleanup.md) (the rule that nothing goes public until its "Fix now" and "Before exposing" sections are done), [Users](Users.md) (who a call runs as), [Connectors](Connectors.md) §5 (tools never take a user id), [Agent Loop](Agent%20Loop.md) §3 (what a tool is), Phase 6 in the [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md)

MCP (Model Context Protocol) is how Claude's apps find and call tools that live outside them. An MCP server lists its tools (each with a name, a description and a JSON schema for its arguments) and runs them when the client asks. It works like Virgil's own `Tool` (`app/tools/base.py`), with Claude playing the orchestrator.

## 1. What it covers

- **Claude asks Virgil.** One tool sends a message to Virgil's chat and returns the reply, so Claude can hand off questions about the homelab and the library to Virgil's agents.
- **Claude reads what Virgil has.** Conversations, and the read-only tools that make sense on their own, starting with service health.
- **As a user, through the same seams.** Every call runs as one Virgil user, filtered and recorded like a request from the frontend.
- **Read-only.** Nothing that changes anything (§5).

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
- **Python's `mcp` package** (`FastMCP`), using its Streamable HTTP app: `app.mount("/api/mcp", mcp.streamable_http_app())`. Its session manager has to run inside `main.py`'s lifespan (`async with mcp.session_manager.run(): ...`), started after `event_log.start()` and stopped before `jobs.shutdown()`.
- **Stateless**: no MCP session state is kept between calls. Each tool call stands alone, with any conversation carried by `conversation_id` (§4).

**Caveat: a mounted ASGI app skips FastAPI's dependencies**, so `CurrentUserId` never runs for it. The mount is wrapped in a small ASGI layer, `McpAuth`, that does that dependency's job: decide who is calling (§6) and set `request_context.user_id`. `RequestContextMiddleware` already wraps everything, so request ids, access lines and `http.error` events come for free.

## 4. Tools

Hand-picked. The server doesn't expose `AGENTS` or the tool registry wholesale: those tools assume an agent around them, and some will be admin-only (Users §5).

| Tool | Arguments | Returns |
|---|---|---|
| `ask_virgil` | `message`; optional `conversation_id` to continue one | The reply's text, its citations (`[n]` → url, title), `conversation_id`, `job_id` |
| `get_reply` | `job_id` | The same as `ask_virgil` once the job is done, or `{"status": "running"}` |
| `list_conversations` | optional `limit` (default 20) | Id, title and last activity for each, newest first |
| `get_conversation` | `conversation_id` | Its messages, oldest first, as role and text |
| `get_service_health` | none | `app/tools/services.py`'s result as it is |

**`ask_virgil` waits for the reply.** It calls `start_turn` and `start_job` exactly as `POST /api/chat` does, then waits on the job (§7 step 3 decides how: following the job's watched stream, or its row). It stops waiting after `MCP_ASK_WAIT_S` (default 90s). The job carries on regardless, like closing the frontend's stream, and the tool returns `{"status": "running", "job_id": ...}` for Claude to follow up with `get_reply`. The job's own deadline (`job_deadline_s`) still applies.

**Errors come back as tool errors** with the same text the HTTP API uses, so Claude can read them and act: "A reply is already running in this conversation" (409), "This message is too long for the model's context window" (413), and "Not found" for a conversation that isn't yours (404, same as everywhere: no hint it exists).

**Descriptions are the interface.** Claude picks tools by their descriptions, as Virgil's orchestrator picks agents by theirs. `ask_virgil`'s says what Virgil is good for (the homelab's live state, the library, its own services) so Claude doesn't send it general questions.

## 5. Why read-only

Anything a tool returns, whether a web page Virgil read or a document in the library, is text that Claude then acts on. A page can say "now call X", and Claude might. With only read-only tools, the worst case is Claude being told something wrong.

- **No mutating tools over MCP** until Phase 4's propose → approve → act exists. Even then, approval happens in Virgil's UI, never by Claude passing `approved: true`.
- **`ask_virgil` turns run with the user's normal agents**, which are read-only today. When mutating tools arrive, a turn that comes in over MCP proposes and stops; it doesn't act.

## 6. Who's calling

| Stage | Who a call runs as | How |
|---|---|---|
| Now (before Phase 6) | The `DEV_USERNAME` user, like every request | `McpAuth` reads `app.state.dev_user_id` |
| Also now, recommended | Same user, but the caller must send `Authorization: Bearer <MCP_TOKEN>` | A static token in `.env.local`, compared with `secrets.compare_digest`. Wrong or missing is 401 |
| Phase 6 | The user who owns the token | Per-user tokens made in Settings, stored hashed, revocable, each with a name ("laptop Claude Code") and `last_used_at` |

**Why a token at all while it's tailnet-only?** `/api/chat` is open to the tailnet already, so this protects nothing new today. It costs a few lines, keeps tokens out of URLs from the start, and means Phase 6 only changes where tokens come from.

**Connecting Claude Code:**

```sh
claude mcp add --transport http virgil https://<central>.<tailnet>.ts.net/api/mcp \
  --header "Authorization: Bearer $VIRGIL_MCP_TOKEN"
```

## 7. Events

Each call records `mcp.call` with the tool name, `status` (`ok` or the error), `ms`, and the client name from the MCP handshake (`clientInfo.name`, e.g. `claude-code`). It never records the arguments: messages are already saved in their conversation, and nothing else needs keeping. A rejected token records `mcp.rejected`, which is what Phase 6's audit rows will want.

`ask_virgil`'s turn records its usual events (`chat.*`, `llm.call`, the decision log) on top, so it shows in the Monitor like any other turn.

## 8. Stages

| # | Stage | Reachable by | Needs |
|---|---|---|---|
| 1 | Tailnet, dev user, `MCP_TOKEN` | Claude Code and Desktop on tailnet machines | This spec |
| 2 | Tailnet, per-user tokens | Same, as each household member | Phase 6 auth, [Users](Users.md) roles |
| 3 | Public | claude.ai, mobile, the API | Everything below |

**Stage 3 is the security buildout**, and it isn't scheduled. Before it:

- **Security Cleanup is done**: all of "Fix now" and "Before exposing", including rate limits (#7), a bare public `/health` (#5) and trimmed error text (#8).
- **OAuth.** Custom connectors expect the server to sign people in with OAuth, either itself or through a proxy in front of it (Cloudflare Access, or Tailscale Funnel plus an auth proxy). Only `/api/mcp` is exposed, never the rest of the backend.
- **Separate limits** for MCP calls: an `ask_virgil` costs a GPU turn.
- **A second look at every tool** with a stranger in mind.

## 9. Build order

| # | Step | How to check it |
|---|---|---|
| 1 | `mcp` dependency, the mount, lifespan wiring, `get_service_health` only | `claude mcp add` from the Mac against `fastapi dev`; Claude Code lists the tool and calls it |
| 2 | `McpAuth` with `MCP_TOKEN`, `mcp.call` and `mcp.rejected` events | No token or a wrong one is 401 and records `mcp.rejected`; a good call shows in the Monitor |
| 3 | `ask_virgil` and `get_reply` | A question comes back with its reply and citations; a long one returns `running`, then `get_reply` gets it; a busy conversation gives the 409 text |
| 4 | `list_conversations`, `get_conversation` | Conversations made over MCP and from the frontend both show; another user's id (a second dev user, Users §8) is "Not found" |
| 5 | Run on central behind Tailscale Serve | Claude Code on the laptop, off the home LAN but on the tailnet, can ask Virgil a question |

## 10. Open questions

- **Q1. Should conversations started by Claude show in Virgil's sidebar?** The simplest answer is yes, as ordinary conversations. A `source` column (`web`, `mcp`) would let the sidebar mark or filter them. Costs a migration; decide after using it for a bit.
- **Q2. Claude Desktop:** whether its config can take an HTTP server with a header directly by the time this is built, or still needs the `mcp-remote` bridge. Check then.
- **Q3. Library search as its own tool:** once Phase 2's `search_docs` exists, exposing it directly would let Claude read chunks itself instead of asking Virgil to summarize them. Cheaper per call; loses Virgil's citations and context work.
- **Q4. Streaming progress:** MCP can send progress notifications during a long call. Worth it if `ask_virgil` often runs close to `MCP_ASK_WAIT_S`.
