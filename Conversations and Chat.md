# Conversations and Chat

Oct 6, 2026 · @Matthew Herradura

Status: Design. Tables are live (migration `6268a37a4297`); endpoints and frontend not started
Roadmap: Phase 1a — Persistence. See [Virgil Rebuild Roadmap](Virgil%20Rebuild%20Roadmap.md).
Related: [Migration Process and Schema](Migration%20Process%20and%20Schema.md) (tables, sessions, §5 chat request flow), [Job Execution and Context Budgeting](Job%20Execution%20and%20Context%20Budgeting.md) (what changes in 1b)

How a user starts, continues, and reopens a chat: the API, how a message is saved and streamed, and how the frontend moves between conversations.

## 1. Where things stand

- `POST /chat` is stateless. The frontend holds the whole history in React state and sends all of it every turn (`frontend/app/page.tsx`).
- `users`, `conversations`, `messages` exist on central. The dev user's id is looked up at startup into `app.state.dev_user_id`; nothing reads it yet.
- `llm.stream_chat` and the NDJSON event protocol (`app/events.py`) carry over unchanged.
- The sidebar shows one hard-coded entry for the live chat.

## 2. Decisions

- **One send endpoint: `POST /api/chat`, with an optional `conversation_id`.** The operation is "send this message in a chat"; whether the chat exists yet is state the backend handles. No id → create a conversation, then proceed as normal. This replaces the roadmap's `POST /api/conversations/{id}/messages`.
- **Conversations are created on the first send**, never by opening a blank chat. No empty conversations to hide or clean up.
- **Every backend route lives under `/api`**, including `/health` and `/model`. The deploy plan (Security Cleanup) puts both apps behind one origin with `/` → Next and `/api` → FastAPI; anything outside `/api` would be unreachable there. Prefixing in the backend (not stripping in the proxy) keeps dev and deployed paths identical.
- **`/chat` always persists.** Model calls with no conversation — titles, classifiers, later the planner — call the `llm` module directly as plain function calls (jobs spec §2.1), not over HTTP. If an unsaved user-facing chat is ever needed, it gets its own endpoint rather than a flag that skips persistence through every step.
- **Every query filters by `user_id`.** A conversation that doesn't exist or isn't yours is 404 (not 403). Phase 6 only changes where the id comes from.
- **Blank chat lives at `/c/new`**, an existing one at `/c/{id}`. Leaves `/` free for the dashboard.

### Alternatives considered

| Option | Why not |
|---|---|
| `POST /api/conversations`, then `POST /api/conversations/{id}/messages` | Two calls for the first message; the frontend has to sequence them. Same partial-failure cases as one call, just spread over two requests |
| Create the conversation when "New chat" is clicked | Leaves empty conversations whenever a blank chat is abandoned |
| `new` as a sentinel id in the path (`/conversations/new/messages`) | A magic word in a UUID parameter; same behavior as an optional body field, less plain |
| Separate "create with first message" endpoint beside the send endpoint | Two paths that send messages, both of which change in 1b |

## 3. API

| Endpoint | Purpose |
|---|---|
| `POST /api/chat` | Send a message, new or existing conversation; streams the reply |
| `GET /api/conversations` | Sidebar list |
| `GET /api/conversations/{id}` | One conversation and its messages |
| `DELETE /api/conversations/{id}` | Optional in 1a — cheap, the cascade is already in the schema |
| `GET /api/health`, `GET /api/model` | Existing, moved under `/api` |

### `POST /api/chat`

```json
{ "conversation_id": "uuid | omitted", "content": "…", "think": false }
```

- `content` must be non-empty. History is never sent — the backend loads it.
- `404` if `conversation_id` is given but not found or not the user's. A typo must not silently start a new chat.
- Response: the existing NDJSON stream (`thinking` / `token` events, then exactly one `done` or `error`).
- **The new conversation's id** has to reach the client while the reply streams. Either an `X-Conversation-Id` response header (arrives before the body; needs `expose_headers` in dev CORS) or a first `{"type":"conversation","id":…}` event. **Open** — see §7.

### `GET /api/conversations`

The user's conversations, most recently active first (`ix_conversations_user_id_updated_at`). Each item: `id`, `title`, `updated_at`. No pagination in 1a.

### `GET /api/conversations/{id}`

`id`, `title`, and `messages` in order (`id`, `role`, `content`, `model`, `created_at`). 1b adds `active_job_id`.

## 4. Send flow

The pattern from Migration §5 — short sessions, no connection held while streaming:

1. **Before the response starts** (in the endpoint, so a 404 is a real HTTP status):
   - With an id: load the conversation filtered by `user_id`; 404 if missing.
   - Without: insert a conversation with `title` from the start of the message.
   - Insert the user message, bump `updated_at`, load the history ordered by `id`. Commit — connection returned.
2. **Stream** `llm.stream_chat(system prompt + history, think)`. No database connection held.
3. **On `done`**, a new session: insert the assistant message (the concatenated `token` content) with `model` from `llm.get_model_name()`, bump `updated_at`. Commit.

The system prompt stays server-side and is never stored. Thinking content isn't stored either (no column) — after a reload only the answer shows.

### Accepted gaps in 1a

| Case | Result | Fixed by |
|---|---|---|
| Model errors mid-stream or is unreachable | User message saved, no reply | 1b jobs (error state, regenerate) |
| Client disconnects mid-reply | Generator cancelled, step 3 never runs, partial reply lost | 1b (`stopped = true`, decoupled from disconnect) |
| Reload mid-stream | Question shows with no answer | 1b (reconnect to the job) |
| Postgres fails at step 3 | Reply was shown but isn't saved | — rare; revisit if seen |

Keep the streaming-and-save logic (steps 2–3) in its own function, separate from the endpoint, so it moves into the job task in 1b nearly unchanged.

## 5. Frontend

### Routes

| URL | Shows |
|---|---|
| `/` | Redirects to `/c/new` for now; becomes the dashboard later |
| `/c/new` | Blank chat. Reloading it is a blank chat again |
| `/c/{id}` | Loads the conversation via `GET /api/conversations/{id}` |

### First send: changing the URL without losing the stream

After the first send the URL must change from `/c/new` to `/c/{id}`, or a reload would show a blank chat. The reply is already streaming by the time the id is known, so the change must not unmount the component that holds the stream.

- **Chosen:** one `app/c/[id]/page.tsx` handles both (`id === "new"` is the empty state), and the URL is updated with `window.history.replaceState`. That changes only the address bar — no Next navigation, nothing remounts — and `usePathname()` / `useParams()` still see the new URL. Back skips `/c/new`, which is what you want.
- **Not** `router.push` / `router.replace` from a separate `/c/new` page: that's a navigation to a different component, and the stream dies with it.
- **Fallback** if chat state ever needs to outlive the page: hold it in `app/c/layout.tsx`. Layouts stay mounted across child navigation, so the router becomes safe to use.

### State

- The frontend sends only `{conversation_id, content, think}`. Messages on screen live in state but are loaded from the server when a conversation opens.
- The sidebar list comes from `GET /api/conversations`. Refetch after the first send (the new conversation appears) and after each reply (ordering by `updated_at`).
- "New chat" is a link to `/c/new`.

## 6. What changes in 1b

- `POST /api/chat` stops streaming: it starts a job and returns `{job_id, conversation_id}` as JSON. Returning a new conversation's id becomes trivial, so the header/event from §3 goes away.
- The stream moves to `GET /api/jobs/{id}/stream`; the frontend subscribes there and reconnects on conversation open.
- `GET /api/conversations/{id}` adds `active_job_id`; one active job per conversation (409 otherwise).
- The gaps in §4 close.

## 7. Open questions

- New conversation id during the 1a stream: response header or first event?
- Title: how many characters of the first message, cut at a word boundary? A model-generated title can replace it later.
- Should thinking content be stored (new nullable column), or is answer-only history fine?
- `DELETE` in 1a, or wait?
- Context middleware (`request_id`, origin, `user_id` contextvar — roadmap 1a) before these endpoints, so they read the user from it instead of `app.state`?
- Repo layout (roadmap 1a: `orchestrator/`, `tools/`, `memory/`, `db/`, `config/`) — settle before adding files, or leave `app/` flat for now?

## 8. Build steps

1. [ ] Move all routers under `/api`; update the frontend's `/model` fetch, `HealthStatus.tsx`, and the `curl …/health` lines in `Dev Machine Setup.md`
2. [ ] Context middleware, if decided (§7)
3. [ ] `GET /api/conversations`, `GET /api/conversations/{id}` — test against seeded rows
4. [ ] `POST /api/chat` per §4
5. [ ] Frontend: `/c/[id]` route, `replaceState` on first send, sidebar list, send only the new message
6. [ ] Remove the old `POST /chat`
7. [ ] Docs: roadmap 1a bullet (`POST /api/chat` replaces `/conversations/{id}/messages`); jobs spec §2.3 step 1 and §2.5

**Exit check** (roadmap 1a): reload the page and the conversation is still there, loaded from Postgres.
