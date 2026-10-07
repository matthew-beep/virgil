# Conversations and Chat

Oct 6, 2026 · @Matthew Herradura

Status: Design. Tables are live (migration `6268a37a4297`); `messages.stopped`, endpoints and frontend not started
Roadmap: Phase 1a — Persistence. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Related: [Migration Process and Schema](Migration%20Process%20and%20Schema.md) (tables, sessions, §5 chat request flow), [Job Execution and Context Budgeting](Job%20Execution%20and%20Context%20Budgeting.md) (what changes in 1b)

How a user starts, continues, stops, and reopens a chat: the API, how a message is saved and streamed, and how the frontend moves between conversations.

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
- **Every query filters by `user_id`.** A conversation that doesn't exist or isn't yours is 404 (not 403). The id comes from a `current_user_id` dependency that returns `app.state.dev_user_id` for now; Phase 6 changes only that function.
- **A reply cut short is kept.** Stop, disconnect, or a model error partway through saves whatever answer text was generated, with `messages.stopped = true`. The column moves up from 1b (instant migration, constant default).
- **Stop is a disconnect in 1a.** The stop button aborts the fetch; the backend can't tell that from a dropped connection, and doesn't need to — both save the partial reply. 1b separates them (§6).
- **Titles: placeholder first, generated after the first reply** (§4.3).
- **Blank chat lives at `/c/new`**, an existing one at `/c/{id}`. Leaves `/` free for the dashboard.

### Alternatives considered

| Option | Why not |
|---|---|
| `POST /api/conversations`, then `POST /api/conversations/{id}/messages` | Two calls for the first message; the frontend has to sequence them. Same partial-failure cases as one call, just spread over two requests |
| Create the conversation when `/c/new` opens, then redirect to `/c/{id}` | Simplifies sending (always an id, no id event, no `replaceState`), but every abandoned blank chat leaves a row, and creating on page load fires more often than intended (StrictMode double effects, reload, back/forward). "Get or create the empty draft" would contain that, but it's permanent machinery for a problem 1b removes anyway (§6) |
| `new` as a sentinel id in the path (`/conversations/new/messages`) | A magic word in a UUID parameter; same behavior as an optional body field, less plain |
| Separate "create with first message" endpoint beside the send endpoint | Two paths that send messages, both of which change in 1b |
| Discard the partial reply on stop/disconnect | Stopping a half-useful answer would lose it on reload |

## 3. API

| Endpoint | Purpose |
|---|---|
| `POST /api/chat` | Send a message, new or existing conversation; streams the reply |
| `GET /api/conversations` | Sidebar list |
| `GET /api/conversations/{id}` | One conversation and its messages |
| `DELETE /api/conversations/{id}` | Delete; messages go with it (`ON DELETE CASCADE`) |
| `GET /api/health`, `GET /api/model` | Existing, moved under `/api` |

### `POST /api/chat`

```json
{ "conversation_id": "uuid | omitted", "content": "…", "think": false }
```

- `content` is stripped, then must be non-empty (422). History is never sent — the backend loads it.
- `404` if `conversation_id` is given but not found or not the user's. A typo must not silently start a new chat.
- Response: the existing NDJSON stream (`thinking` / `token` events, then exactly one `done` or `error`), with one new event for new conversations:

```json
{ "type": "conversation", "id": "uuid" }
```

  Sent first, before any model output. Chosen over an `X-Conversation-Id` header: it keeps the whole protocol typed in `events.py` and needs no CORS `expose_headers`. It goes away in 1b (§6).

### `GET /api/conversations`

The user's conversations, most recently active first (`ix_conversations_user_id_updated_at`). Each item: `id`, `title`, `updated_at`. No pagination in 1a.

### `GET /api/conversations/{id}`

`id`, `title`, and `messages` in order (`id`, `role`, `content`, `model`, `stopped`, `created_at`). 1b adds `active_job_id`.

## 4. Send flow

### 4.1 Steps

```
POST /api/chat  { conversation_id?, content, think }

1. Validate          content not empty after strip              → else 422

2. Conversation      has id?
                       yes → load it WHERE user_id = you          → not found: 404
                       no  → create it, title = placeholder (§4.3)

3. Save question     insert user message, bump updated_at,
                     load history ordered by id
                     COMMIT — connection returned before anything slow

   ── HTTP response starts here: errors after this are `error` events, not status codes ──

4. Tell the client   new conversation only: {"type":"conversation","id":…}

5. Stream            system prompt + history → llm.stream_chat
                     relay thinking/token events, collect the answer text

6. Finish            completed  → save reply (stopped = false), THEN send `done`
                     cut short  → answer text so far? save it with stopped = true
                                  none? save nothing — the question stays unanswered

7. Title             new conversation + completed reply → generate title (§4.3)
```

Steps 1–3 run in the endpoint, so a 404 or 422 is a real HTTP status. Steps 4–7 are the body of the `StreamingResponse` — a separate generator function (`run_turn`), so it moves into the job task in 1b nearly unchanged:

```python
@router.post("/api/chat")
async def chat(body: ChatRequest, user_id: UUID = Depends(current_user_id)) -> StreamingResponse:
    turn = await start_turn(body, user_id)          # steps 1–3
    return StreamingResponse(run_turn(turn), ...)    # steps 4–7
```

Each step opens its own short session with `get_sessionmaker()` — not the `get_session` dependency, whose cleanup timing around a streamed response isn't something to rely on. No connection is held while the model streams.

The system prompt stays server-side and is never stored. Thinking content isn't stored either (no column) — after a reload only the answer shows.

### 4.2 Saving the reply

- **Save before `done`.** If `done` were sent first, a client that closes the connection on seeing it would cancel the generator before the save runs. Saving first also means a failed save can be reported: send `error` ("reply not saved") instead of `done`.
- **Cut short = stop, disconnect, or model error.** On disconnect Starlette cancels the generator, and its cancellation is level-triggered: every `await` inside the cancelled scope is cancelled again, so a plain `await save()` in an `except` never completes. The partial save goes in a `finally`, inside `anyio.CancelScope(shield=True)`. `finally` covers both ways the generator can end (cancelled, or closed after a failed send).
- **Empty answer.** If generation produced no answer text — stopped instantly, or `finish_reason: "length"` while still thinking — nothing is saved; a completed-but-empty reply sends `error` ("ran out of room before answering") instead of `done`.
- **Truncated by length** with some answer text is saved as a normal reply. The live UI marks it from `done.finish_reason`; after a reload it looks complete (no column for it in 1a).
- **Conversation deleted mid-reply.** The save hits a foreign-key error; catch it and log, don't surface it.

Verify the cut-short path for real: start a long reply with curl, Ctrl-C partway, check the row exists with `stopped = true`.

### 4.3 Titles

1. **On create:** `title` = first ~50 characters of the message, cut at a word boundary. The sidebar has something to show immediately.
2. **After the first reply is saved** (step 7): a short non-thinking call through a new non-streaming `llm.complete()` — `max_tokens` ~20, "3–6 word title, no quotes"; strip stray quotes and trailing punctuation. Runs only when this request created the conversation, so no "has a generated title" flag is needed.
3. **On failure** (or if the client disconnects first): log and keep the placeholder. Never an `error` event.

Why after the reply: llama-server has one slot (`-np 1`). Before the reply, it delays every new chat's first token; alongside it, the two calls queue behind each other. Afterwards nothing competes, and the title can use the answer too. Cost: the title call replaces the slot's cached prompt, so the second turn reprocesses the history — one short exchange, once per conversation.

It runs after `done`, so the reply isn't held up. The frontend refetches the sidebar once more shortly after `done` to pick it up.

### 4.4 Edge cases

| Case | Saved | Result |
|---|---|---|
| Unknown / someone else's `conversation_id` | Nothing | 404; frontend shows "not found" with a New chat link |
| Malformed id, empty content | Nothing | 422 |
| Postgres down at step 3 | Nothing | 500; frontend puts the text back in the input |
| Model unreachable, or stopped before any answer text | Question only | `error` event; on reload, question with no answer |
| Stop / disconnect / model error partway | Question + partial reply, `stopped = true` | Shown with a "stopped" marker |
| Disconnect before the `conversation` event | Conversation + question | URL stays `/c/new`; the chat appears in the sidebar |
| Postgres fails saving the reply | Question only | `error` ("reply not saved") instead of `done` |
| Title call fails | — | Placeholder title stays |

### 4.5 Accepted gaps in 1a

| Case | Result | Fixed by |
|---|---|---|
| History grows past the context window | llama-server rejects every request with a 400 before generating; each failed send still saves its question, so the conversation can't recover. The `error` message says so and suggests a new chat | 1b pre-request guard (drop oldest from the prompt) |
| Retry after a reply with no answer text | The question is saved twice in a row. Harmless to the model; shows twice in the UI | 1b regenerate |
| Closing the tab or reloading mid-reply | Counts as a disconnect: generation stops, partial reply saved as stopped | 1b (disconnect no longer stops the job) |
| Two sends to one conversation at once (two tabs) | Replies interleave; llama-server's single slot runs them one after another | 1b (one active job per conversation, 409) |
| A reply truncated by length | Looks complete after reload | 1b truncated-reply marker |

## 5. Frontend

### Routes

| URL | Shows |
|---|---|
| `/` | Redirects to `/c/new` for now; becomes the dashboard later |
| `/c/new` | Blank chat. Reloading it is a blank chat again |
| `/c/{id}` | Loads the conversation via `GET /api/conversations/{id}`; 404 → "not found" with a New chat link |

### First send: changing the URL without losing the stream

After the first send the URL must change from `/c/new` to `/c/{id}`, or a reload would show a blank chat. The reply is already streaming by the time the id is known, so the change must not unmount the component that holds the stream.

- **Chosen:** one `app/c/[id]/page.tsx` handles both (`id === "new"` is the empty state). On the `conversation` event, the URL is updated with `window.history.replaceState`. That changes only the address bar — no Next navigation, nothing remounts. Back skips `/c/new`, which is what you want.
- **Keep the id in component state** once known; don't read it back from `useParams()`. Next documents `replaceState` syncing `usePathname` / `useSearchParams`, not `useParams`.
- **Moving between conversations** (`/c/a` → `/c/b`) must reset the chat state — check it does, or key the chat component on the id.
- **Not** `router.push` / `router.replace` from a separate `/c/new` page: that's a navigation to a different component, and the stream dies with it.
- **Fallback** if chat state ever needs to outlive the page: hold it in `app/c/layout.tsx`. Layouts stay mounted across child navigation, so the router becomes safe to use.

### Sending and stopping

- The frontend sends only `{conversation_id, content, think}`. Messages on screen live in state but are loaded from the server when a conversation opens.
- **Send is disabled while a reply streams.** Prevents double-clicks and interleaved replies.
- **Stop button** while streaming: `AbortController.abort()`. The partial reply stays on screen with a "stopped" marker — the same marker a reload shows from `stopped`.
- **Navigating to another conversation does not abort.** Only the stop button aborts the fetch. Left alone, the browser keeps reading in the background, the backend finishes and saves the reply, and it's there when you come back.

### Sidebar

- The list comes from `GET /api/conversations`. Refetch after the first send (the new conversation appears), after each reply (ordering by `updated_at`), and once more shortly after a new conversation's `done` (generated title).
- "New chat" is a link to `/c/new`.

## 6. What changes in 1b

- `POST /api/chat` stops streaming: steps 1–3 stay in the endpoint, which starts a job running `run_turn` and returns `{job_id, conversation_id}` as JSON. The `conversation` event and `replaceState` go away — the id is known before anything streams, so a plain `router.replace` works.
- The stream moves to `GET /api/jobs/{id}/stream`; the frontend subscribes there and reconnects on conversation open.
- **Stop becomes explicit** (`POST /api/jobs/{id}/cancel`); disconnecting no longer stops generation. Saving a partial reply with `stopped = true` is unchanged — only what triggers it changes.
- Title generation runs inside the job, after the reply is saved.
- `GET /api/conversations/{id}` adds `active_job_id`; one active job per conversation (409 otherwise).
- The gaps in §4.5 close.

## 7. Open questions

None blocking 1a. Settled here:

- New conversation id during the stream → first `conversation` event (§3).
- Title → placeholder from the first ~50 characters, generated after the first reply (§4.3).
- Thinking content → not stored in 1a; revisit in 1b, where the job snapshot already tracks it.
- `DELETE` → in 1a.
- Context middleware → a `current_user_id` dependency for now (§2); `request_id` / origin middleware separately, not blocking these endpoints.
- Repo layout → leave `app/` flat; `orchestrator/` and the rest arrive with 1c.

## 8. Build steps

1. [ ] Move all routers under `/api`; update the frontend's `/model` fetch, `HealthStatus.tsx`, and the `curl …/health` lines in `Dev Machine Setup.md`
2. [ ] Migration: `messages.stopped BOOLEAN NOT NULL DEFAULT false`; regenerate the schema doc
3. [ ] `current_user_id` dependency
4. [ ] `GET /api/conversations`, `GET /api/conversations/{id}`, `DELETE /api/conversations/{id}` — test against seeded rows
5. [ ] `POST /api/chat` per §4: `start_turn` / `run_turn`, `conversation` event in `events.py`, partial save under a shielded cancel scope
6. [ ] `llm.complete()` and title generation (§4.3)
7. [ ] Frontend: `/c/[id]` route, `replaceState` on the `conversation` event, sidebar list, send only the new message, stop button, "stopped" marker
8. [ ] Remove the old `POST /chat`; update the `POST /chat` mentions in `schemas.py` and `events.py`

**Exit check** (roadmap 1a): reload the page and the conversation is still there, loaded from Postgres. Stop a reply partway and reload: the partial reply is there, marked stopped.
