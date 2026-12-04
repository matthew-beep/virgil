# Conversations and Chat

Oct 6, 2026 · @Matthew Herradura

Status: 1a built: routes under `/api`, conversation endpoints, `POST /api/chat` streaming the reply, titles, and the frontend (routes, sidebar list, saved conversations). 1b built Oct 10 – Nov 2, 2026: replies run as jobs, explicit stop with partial save, reconnect, regenerate, reply budget, summarization. The restart and summarization exit checks were left to normal use, not passed by hand (roadmap 1b).
Roadmap: Phase 1a — Persistence; Phase 1b — Jobs, Stop & Context Budget. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Related: [Job Execution](Job%20Execution.md) (the job machinery a reply runs on: registry, stream, cancel, request context), [Migration Process and Schema](Migration%20Process%20and%20Schema.md) (tables, sessions), [Frontend Architecture](Frontend%20Architecture.md) (code layering)

How a user starts, continues, stops and reopens a chat: the API, how a turn is saved and streamed, how its prompt is kept inside the context window, and how the frontend moves between conversations.

Sections describe the 1b design. Where 1a, as built today, differs, it says so.

## 1. Decisions

- **One send endpoint: `POST /api/chat`, with an optional `conversation_id`.** The operation is "send this message in a chat"; whether the chat exists yet is state the backend handles. No id → create a conversation, then proceed as normal.
- **Conversations are created on the first send**, never by opening a blank chat. No empty conversations to hide or clean up.
- **Every backend route lives under `/api`**, including `/health` and `/model`. The deploy plan (Security Cleanup) puts both apps behind one origin with `/` → Next and `/api` → FastAPI; anything outside `/api` would be unreachable there. Prefixing in the backend (not stripping in the proxy) keeps dev and deployed paths identical.
- **`/chat` always persists.** Model calls with no conversation (titles, summaries, classifiers, later the planner) call the `llm` module directly as plain function calls (Job Execution §2), not over HTTP.
- **Every query filters by `user_id`.** A conversation or job that doesn't exist or isn't yours is 404 (not 403). The id comes from a `current_user_id` dependency that returns `app.state.dev_user_id` for now; Phase 6 changes only that function.
- **A reply runs as a job (1b).** `POST /api/chat` saves the question, starts a `chat_reply` job and returns its id; the reply streams from `GET /api/jobs/{id}/stream`. Closing the tab doesn't stop it, and reopening the conversation reconnects.
- **Stop is explicit (1b).** The stop button calls `POST /api/jobs/{id}/cancel`. A disconnect never stops generation. In 1a, stop aborts the fetch, which is a disconnect.
- **A reply cut short is kept (1b).** Stop, a model error partway, or the job deadline saves whatever answer text was generated, with `messages.stopped = true`. In 1a it's lost and only the question remains.
- **Stored history is never changed to fit the context window.** `messages` is append-only. A rolling summary (§4) is a cache layered on top for prompt assembly, and the UI always shows every message.
- **The prompt is kept under a fraction of the context window; the reply uses the rest** (§4.3). No separate reply reserve and no `max_tokens`: one setting, and a reply is never cut short while there's room.
- **The context window is checked on every turn, twice** (§4): exactly before the request, and cheaply after the reply. Summarizing normally happens after a reply; the check before the request catches what that missed.
- **Titles: placeholder first, generated after the first reply** (§3.3).
- **Blank chat lives at `/c/new`**, an existing one at `/c/{id}`. Leaves `/` free for the dashboard.

### Alternatives considered

| Option | Why not |
|---|---|
| `POST /api/conversations`, then `POST /api/conversations/{id}/messages` | Two calls for the first message; the frontend has to sequence them. Same partial-failure cases as one call, just spread over two requests |
| Create the conversation when `/c/new` opens, then redirect to `/c/{id}` | Every abandoned blank chat leaves a row, and creating on page load fires more often than intended (StrictMode double effects, reload, back/forward) |
| Discard the partial reply on stop | Stopping a half-useful answer would lose it on reload |
| Summarize only after replies | A stopped or failed turn skips that check, and the next prompt can overflow |
| Summarize whenever the prompt is near the limit, with no lower target | Fires almost every turn once a conversation is long; each summary rewrites the start of the prompt, throwing away llama-server's cached prefix (`cache_n`), so every following turn reprocesses the whole prompt |
| Summarize after every turn | Same cache loss every turn, plus an extra model call queued on the single slot, and incremental summaries drift. A per-turn record belongs to the memory work (roadmap, Later: context agent), not the budget |
| A fixed reply reserve as `max_tokens` (2048, or 8192 with thinking) | Cuts long answers off even with the context mostly empty, and adds two settings. Decided Oct 18, 2026, for the prompt cap below |
| Drop the oldest messages instead of summarizing | Silently forgets the start of the conversation. Kept only as the fallback when summarizing fails (§4.4) |

## 2. API

| Endpoint | Purpose |
|---|---|
| `POST /api/chat` | Send a message, new or existing conversation, or regenerate an unanswered last question; starts a reply job |
| `GET /api/conversations` | Sidebar list |
| `GET /api/conversations/{id}` | One conversation, its messages and its running job |
| `DELETE /api/conversations/{id}` | Delete; messages go with it (`ON DELETE CASCADE`). 409 while a reply is running |
| `GET /api/jobs/{id}/stream`, `POST /api/jobs/{id}/cancel` | Follow or stop a reply: [Job Execution](Job%20Execution.md) §6–7 |
| `GET /api/health`, `GET /api/model` | Health and model info |

### `POST /api/chat`

```json
{ "conversation_id": "uuid | omitted", "content": "…", "think": false, "regenerate": false }
```

- `content` is stripped, then must be non-empty (422). History is never sent; the backend loads it.
- `404` if `conversation_id` is given but not found or not the user's. A typo must not silently start a new chat.
- `409` if the conversation already has a reply running. Nothing is saved.
- `413` if the message is too long to fit the context window even with the rest of the conversation summarized (§4.4, size check). Nothing is saved.
- `regenerate: true` answers the conversation's last message again without saving a new one: needs `conversation_id`, takes no `content` (422 otherwise). Allowed only when the last message is the user's (the reply failed, came back empty, or was lost to a backend restart); otherwise **409**, checked after the claim so another tab's reply can't slip in between. A stopped reply with saved text counts as answered. Decided Oct 18, 2026, over a separate `POST /api/conversations/{id}/regenerate`: it's the same turn minus one insert.
- Response (1b): `{ "conversation_id": "uuid", "job_id": "uuid" }` as JSON, returned before the model starts. The client then opens the job's stream.

1a, as built: the response is the NDJSON stream itself, starting with a `{"type": "conversation", "id": …}` event for new conversations. 1b removes that event, since the id is in the JSON response.

### `GET /api/conversations`

A bare JSON array of the user's conversations, most recently active first (`updated_at DESC, id DESC`; `ix_conversations_user_id_updated_at`). Each item: `id`, `title`, `updated_at`. No pagination yet.

### `GET /api/conversations/{id}`

`id`, `title`, `active_job_id` (null when nothing is running; 1b), and `messages` in order (`id`, `role`, `content`, `model`, `stopped`, `truncated`, `created_at`).

### Reply stream events

A chat job's stream (Job Execution §5–6) is SSE with these events, defined in `app/events.py`. A viewer that joins mid-reply, or reconnects, first gets what it missed (the reply so far, as one `thinking` and one `token` event), then live events.

| Event | When |
|---|---|
| `thinking`, `token` | Chunks of reasoning and answer; append each to what's shown |
| `status` | Progress worth showing, e.g. `{"message": "Summarizing conversation…"}`; the latest one replaces the last |
| `done` | Reply finished: the stats it has today, plus `message_id`, `finish_reason` and `dropped_messages` (§4.4) |
| `cancelled` | Stopped by the user; the partial reply (if any) is saved |
| `error` | Terminal; `message` is safe to show the user |
| `end` | Follow-up work (the title, §3.3) is done too; the stream is finished |

Exactly one of `done`, `cancelled` or `error` ends the reply, and `end` always comes last. Clients treat the terminal event as the end of the reply and refetch the conversation list on `end`.

## 3. Turn flow

### 3.1 Steps

```
POST /api/chat  { conversation_id?, content, think }

── In the endpoint: errors are real HTTP statuses ──

1. Validate          content not empty after strip                   → else 422
                     size check (§4.4): system + summary allowance +
                     message under the cap                           → else 413

2. Conversation      has id?
                       yes → load it WHERE user_id = you               → not found: 404
                       no  → create it, title = placeholder (§3.3)

3. Save + claim      one transaction:
                       insert the jobs row, claim the conversation
                       (active_job_id was NULL)                        → else roll back, 409
                       insert the user message, bump updated_at
                     COMMIT

4. Start             spawn the job task; return {conversation_id, job_id}

── In the job task: errors are `error` events ──

5. Prompt            load the summary and the messages after summarized_up_to_id
                     pre-request check (§4.4): may summarize first (`status` event),
                     or if summarizing fails drop the oldest messages from the prompt

6. Stream            llm.stream_chat(prompt, think, thinking budget); no max_tokens,
                     the reply uses the rest (§4.3)
                     publish thinking / token events

7. Save              completed with answer text → save the reply (truncated if
                                                  finish_reason = "length")
                     completed, no answer text  → nothing saved; job `error`
                     cut short with answer text → save it, stopped = true (shielded)

8. After-reply check completed only: ctx_used over the trigger → `status` event,
                     ensure_within_budget (§4.5)

9. Finish            job done / cancelled / error, active_job_id cleared,
                     then the terminal event (Job Execution §4)

10. Title            first saved reply in the conversation → generate title (§3.3)
                     the task ends; the stream sends `end`
```

Regenerate (`regenerate: true`) is the same flow without inserting a user message in step 3; after loading the history it checks the last message is the user's.

Steps 1–4 are `start_turn`; steps 5–10 are `run_turn`, which yields event dicts and becomes the job body nearly unchanged. In 1a the endpoint also loads the history in step 3 and returns `run_turn`'s events as the NDJSON response; in 1b prompt assembly moves into the job (step 5), since it needs the summary and the budget check.

Code: `app/api/chat.py` (HTTP only), `app/turns.py` (`start_turn`, `run_turn`), `app/titles.py`; summarization in a new `app/context.py`.

Each step opens its own short session with `get_sessionmaker()`; no connection is held while the model streams or while summarizing.

The system prompt stays server-side and is never stored. Thinking content isn't stored either (no column): after a reload only the answer shows. Prior turns' thinking is never sent back as history.

### 3.2 Saving the reply

- **Save before the terminal event.** The reply row exists by the time any client sees `done` and refetches. A failed save is reported: `error` ("The reply couldn't be saved.") instead of `done`.
- **Cut short = stop, model error partway, or deadline.** The body's `finally` saves the answer text so far with `stopped = true`, inside `asyncio.shield` (Job Execution §7). Nothing is saved if there's no answer text yet (stopped while thinking).
- **Empty answer.** A completed reply with no answer text (possible with thinking on: `finish_reason: "length"` while still thinking) saves nothing and ends `error` ("The model ran out of room before answering."). Regenerate is offered.
- **Truncated by length.** A reply with answer text and `finish_reason: "length"` is saved with `truncated = true`, so the marker survives a reload.
- **Deleted mid-reply.** `DELETE /api/conversations/{id}` returns **409** while a reply is running (`active_job_id` set); stop it first. Decided Oct 17, 2026, over cancelling the job inside the delete: a delete never discards a reply as a side effect.

Verify the cut-short path for real: start a long reply with curl, cancel it partway, check the row has `stopped = true`.

### 3.3 Titles

1. **On create:** `title` = first ~50 characters of the message, cut at a word boundary. The sidebar has something to show immediately.
2. **After the first saved reply** (step 10): a short non-thinking call through `llm.complete()`: `max_tokens` 20, the question plus the first 1000 characters of the answer, "3–6 word title, no quotes". `clean_title` takes the first line and strips quotes, a `Title:` prefix and trailing punctuation.
3. **"First saved reply", not "new conversation".** Decided from the history: no assistant message before this one. If the first reply fails (model down), the next successful one still gets a title. A stopped partial reply counts as saved. No flag column needed.
4. **On failure:** log and keep the placeholder. Never an `error` event.
5. **Not streamed.** It's ~10 tokens; streaming would only make the sidebar flicker through a half-written title.

Why after the reply: llama-server has one slot (`-np 1`). Before the reply, the title would delay every new chat's first token; alongside it, the two calls queue behind each other. Afterwards nothing competes, and the title can use the answer too. Cost: the title call replaces the slot's cached prompt, so the second turn reprocesses the history: one short exchange, once per conversation.

It runs after the terminal event, so the reply isn't held up (Job Execution §4, step 7). The stream sends `end` once the title is saved or has failed, about half a second later. **The frontend refetches the conversation list on `end`**, so it always sees the final title: no timers, no title event.

## 4. Context budget

Keeps `system + summary + history + message + reply` inside `n_ctx`. `n_ctx` comes from llama-server's `/props` at the moment it's needed, so it stays right when the server is restarted with a different `-c` (16k today, 32k planned: LLM Server Baseline).

### 4.1 Storage

```sql
ALTER TABLE conversations ADD COLUMN summary TEXT;
ALTER TABLE conversations ADD COLUMN summarized_up_to_id BIGINT;  -- last message folded into summary
ALTER TABLE conversations ADD COLUMN last_summarized_at TIMESTAMPTZ;
ALTER TABLE messages ADD COLUMN truncated BOOLEAN NOT NULL DEFAULT false;
```

`messages` is untouched by summarization: append-only, permanent, nothing deleted. A bad summary is recoverable by regenerating it from the raw messages, which a later recall/memory feature can also read.

### 4.2 Prompt assembly

```
[system prompt + "Earlier in this conversation: <summary>"]   -- one system message
[messages after summarized_up_to_id]                            -- verbatim
[current user message]                                          -- already saved, so it's the last of these
```

The summary is appended to the single system message rather than sent as a second one; some Qwen chat templates only expect a system message at index 0.

**Whatever changes every turn goes last.** llama-server reuses its cache of the previous prompt only up to the first token that differs (`cache_n`), so anything added per turn (retrieved documents, memory, later the context agent's picks) goes with the current message, never in the system message or ahead of the history. Put there, it would make every turn reprocess the whole prompt. The summary is the exception that proves it: it sits at the top but only changes when a summary is made, and then the whole prompt after it changes anyway.

### 4.3 Room for the reply

```
prompt_tokens ≤ summary_trigger × n_ctx
```

The prompt is kept under the trigger; the reply gets the rest, at least `(1 − summary_trigger) × n_ctx` (4k at 16k and 0.75, 8k at 32k). `stream_chat` sends no `max_tokens`, so a reply is never cut short while there's room. Decided Oct 18, 2026, over a fixed `reply_reserve` passed as `max_tokens`, which cut long answers off with the context mostly empty. The same rule carries to the orchestrator (1c), where one turn makes several calls of different sizes: the history is kept under the cap, each call uses what's left.

The context window is a hard limit: prompt plus reply (thinking included) never exceeds `n_ctx`. A reply that reaches it stops with `finish_reason: "length"` (context shift is off by default in recent llama-server builds; central doesn't enable it). Budgeting makes that rare, not impossible: a reply's length isn't known in advance, and reasoning spends the same room before any answer appears, so `length` can land mid-thinking with no answer at all. With answer text, the reply is saved `truncated`; without, it's the "ran out of room" error with Regenerate. A "continue" action is a follow-up; prefill continuation is non-trivial with thinking on. A bigger context (`-c 32768`) is the main lever.

**Thinking budget.** On thinking turns, `stream_chat` sends `reasoning_budget_tokens` so the answer always keeps room:

```
thinking_budget = n_ctx − prompt_tokens − thinking_answer_allowance
```

When the thinking reaches it, llama-server injects `reasoning_budget_message` (" Time to answer."), closes the thinking itself, and the model writes its answer; only thinking tokens count. The budget follows the room: a short conversation thinks freely, a full one thinks briefly (~2k at 16k with the prompt at the cap). With it, `length` needs an answer longer than its allowance. `prompt_tokens` is the pre-request count (§4.4). Per-request support checked in central's build `b11206` (LLM Server Baseline): with a budget of 200 the thinking was cut mid-sentence and the answer still finished with `stop`, doing the remaining work itself. A thinking cut short can mean a weaker answer to a hard question; that's the trade at 16k, and 32k makes it rare. Decided Oct 18, 2026.

### 4.4 Pre-request check (every turn)

Runs in the job, after prompt assembly, before the request:

1. Render the full prompt through the chat template (`/apply-template`) and count it with `/tokenize`: exact, template overhead included, always matched to the loaded model's tokenizer. No token counts are stored.
2. If `prompt_tokens ≤ summary_trigger × n_ctx`: send it. This is the steady state.
3. Otherwise: publish `status` ("Summarizing conversation…"), run `ensure_within_budget` (§4.5), re-assemble and re-count. The size check (below) guarantees this can bring the prompt under the cap.
4. If summarizing failed (model error): drop the oldest messages from the prompt (never from the database) until it fits. Only on this path are individual messages tokenized to find the cut point. `done.dropped_messages` reports how many, for the "earlier messages not included" marker.
5. If even system + current message doesn't fit: end the job with `error` ("This message is too long for the model's context window."). Only a backstop: the size check rejects these before they're saved, so this is reached only if `n_ctx` shrank since (llama-server restarted with a smaller `-c`) and an old question is regenerated.

Step 3 is what catches turns the after-reply check missed: a stopped or failed reply, or a pasted message much longer than usual.

**Logged every turn**, in the `chat done` line: `n_ctx`, the pre-request count, llama-server's own count (`cache_n + prompt_n`), `summarized_up_to_id`, `dropped_messages` and the thinking budget. When an answer misses something said earlier, that shows whether the model saw it at all (a context problem, not a model one). The two counts should agree; a gap means the pre-request count is wrong, most likely `/apply-template` rendering with a different `enable_thinking` than the request. llama-server never truncates silently: a prompt over `n_ctx` is refused with "request (N tokens) exceeds the available context size" (`server-context.cpp`, `b11206`), so the gap is a counting bug to fix, not a lost prompt.

#### Size check (in `POST /api/chat`, before anything is saved)

A message is rejected when summarizing couldn't make room for it:

```
system prompt + summary_max_tokens + current message  >  summary_trigger × n_ctx   →  413
```

Only what can't be summarized is counted. Earlier messages, the last `summary_keep_turns` exchanges included, can always be folded into the summary, so a message that passes always fits once the history is summarized. Counting the kept exchanges too would refuse a short "thanks" because of a long paste one turn earlier.

It runs in `start_turn` before the transaction (one `/tokenize` call plus `/props`; no connection is held during them). On a 413 nothing is saved and no job starts; the frontend puts the text back in the input and says it's too long. Skipped on regenerate (the question was checked when it was sent) and when llama-server can't be reached (the job then fails with "can't reach the model server" as before). Decided Oct 18, 2026, over saving the question and failing in the job, which left an unanswerable question in the history with a Regenerate that could never work, and first spent a summary call that couldn't help.

### 4.5 `ensure_within_budget(conversation_id)`

One function, used by both checks. It re-reads the conversation from the database itself and never trusts a passed-in snapshot. Two thresholds, as fractions of `n_ctx`:

- **Trigger** (`summary_trigger`, start at 0.75): the after-reply check calls it above this.
- **Target** (`summary_target`, start at 0.45): it summarizes down to this. Summarizing rarely, in large chunks, keeps the prompt's prefix (and llama-server's cache of it) stable for long stretches.

What it does:

1. Count the whole prompt exactly (`count_prompt`). At or under the cap: nothing to do (the after-reply check fires on `ctx_used`, which includes the reply's thinking, so the exact count decides).
2. Pick messages oldest-first until the projected prompt is at or under the target. The projection starts from the exact total plus the new summary's allowance (`summary_max_tokens`) and subtracts each picked message's `/tokenize` count plus ~5 template tokens; only picked messages are counted one by one. The old summary stays counted, so it folds slightly more than needed, never less, and the re-count after is exact. Leave the last `summary_keep_turns` exchanges (start at 2) verbatim, even if that misses the target, unless the prompt would still be over the cap: then keep picking past them, up to (never including) the current message. An exchange starts at a user message, so an unanswered question followed by a new one counts as one.
3. Fold the existing summary plus the picked messages into a new summary in **one** non-thinking `llm.complete()` call, capped at `summary_max_tokens` (start at 1024). The summarization prompt must fit too: if the picked messages are too large for one call, fold them in batches.
4. One transaction: write `summary`, `summarized_up_to_id`, `last_summarized_at`.

The summary prompt asks for the facts, decisions, open threads and user preferences needed to continue the conversation, written as notes, not a narrative.

No locking: with one active job per conversation (Job Execution §4) and both checks running inside the job, every call for a conversation is already serialized.

### 4.6 After-reply check (every completed turn)

Step 8 of the turn flow. Free: it reads `ctx_used` from the `done` stats (`cache_n + prompt_n + predicted_n`). `ctx_used` overcounts on thinking turns (reasoning is in `predicted_n` but never sent back as history), so it fires early, never late; `ensure_within_budget` then counts the prompt exactly and does nothing if it's under the cap.

It runs before `done` is sent: the reply is saved and on screen, but the composer unlocks only after the summary, so the next send can't start a second one alongside it. A stop pressed during it cancels the summary (nothing is written) and ends the job `cancelled`; the reply is already saved, so a reload shows it unmarked.

It runs before the job is marked done, so a turn that crosses the trigger pays the summarizing time before the composer unlocks. The reply is already on screen; only the bookkeeping is delayed, and the `status` event says why. A summarizing failure here is logged and ignored: the pre-request check retries next turn.

### 4.7 Config

Starting values, in `Settings` so they can be tuned (and lowered to test summarizing without a 12k-token conversation):

| Setting | Start | Note |
|---|---|---|
| `summary_trigger` | 0.75 | Fraction of `n_ctx`: the prompt cap (§4.3), and where the after-reply check summarizes |
| `summary_target` | 0.45 | Fraction of `n_ctx` |
| `summary_keep_turns` | 2 | Exchanges kept verbatim unless the prompt can't fit under the cap without folding them |
| `summary_max_tokens` | 1024 | Cap on the summary itself |
| `thinking_answer_allowance` | 2048 | Room the thinking budget leaves for the answer (§4.3) |

### 4.8 Out of scope

- **Oversized single messages** (a pasted doc, code files, images that alone approach `n_ctx`). Needs detection and routing before budget logic runs, likely ephemeral ingestion (chunk + embed into a short-lived store, retrieved via RAG for that conversation) rather than sending the content inline. Tracked separately.
- **Fitting tool evidence into the budget**: Phase 7, once tools produce evidence.
- **Cross-conversation memory / recall**: later, gated on `decision_log`.

## 5. Edge cases

| Case | Saved | Result |
|---|---|---|
| Unknown / someone else's `conversation_id` | Nothing | 404; frontend shows "not found" with a New chat link |
| Malformed id, empty content | Nothing | 404 / 422 |
| Reply already running (second tab) | Nothing | 409; frontend says a reply is running and opens its stream |
| Message too long to fit even with the history summarized | Nothing | 413; frontend puts the text back in the input and says it's too long |
| Postgres down at step 3 | Nothing | 500; frontend puts the text back in the input |
| Model unreachable | Question only | `error`; Regenerate offered |
| Closed tab or switched conversation mid-reply | Reply, when it finishes | Reopening shows it streaming, or finished |
| Stop partway | Question + partial reply, `stopped` | `cancelled`; "stopped" marker |
| Model error or deadline partway | Question + partial reply, `stopped` | `error`; "stopped" marker |
| Reply with no answer text | Question only | `error` ("ran out of room before answering"); Regenerate offered |
| Reply truncated by length | Question + reply, `truncated` | "truncated" marker, also after reload |
| Backend restart mid-reply | Question (+ partial if shutdown was clean) | Job `error`; Regenerate offered |
| Prompt over budget | Summary updated | `status` "Summarizing conversation…", then the reply |
| Summarizing fails and the prompt is over budget | Nothing extra | Oldest messages left out of the prompt; "earlier messages not included" marker |
| Postgres fails saving the reply | Question only | `error` ("reply not saved") |
| Title call fails | — | Placeholder title stays |

### Accepted gaps after 1b

| Case | Result | Fixed by |
|---|---|---|
| Regenerate a saved reply (replace it) | Not offered | Edit & regenerate from any point (roadmap, Later) |
| Edit a sent message | Not offered | Edit & regenerate from any point (roadmap, Later) |
| Continue a truncated or stopped reply | Not offered | Later; prefill continuation with thinking on is non-trivial |
| A single message too long for the context window | Refused (413) | Oversized-message handling (§4.8) |
| Thinking text after a reload | Gone; only the answer is stored | Revisit if it's missed |

## 6. Frontend

Code layering (`lib/api`, `hooks/`, components) and API conventions: [Frontend Architecture](Frontend%20Architecture.md).

### Routes

| URL | Shows |
|---|---|
| `/` | Redirects to `/c/new` for now; becomes the dashboard later |
| `/c/new` | Blank chat. Reloading it is a blank chat again |
| `/c/{id}` | Loads the conversation via `GET /api/conversations/{id}`; 404 → "not found" with a New chat link |

The chat lives in `app/c/layout.tsx`, not the page, so navigating between `/c/new` and `/c/{id}` doesn't unmount it; `app/c/[id]/page.tsx` renders nothing. In 1a this was required: the streaming request ran the model, so the URL change on the first send couldn't remount the component holding it. In 1b the id is known before anything streams (a plain `router.replace` after the POST), so the chat could move into the page; the layout keeps working either way.

`useChat` tells its own URL change from a switch by setting the shown conversation id before calling `router.replace`.

### Sending, following and stopping (1b)

- **Send**: `POST /api/chat` → `{conversation_id, job_id}`; on a new chat, `router.replace("/c/{id}")`; then open `GET /api/jobs/{job_id}/stream`.
- **Open a conversation**: render `messages`. If `active_job_id` is set, open its stream: the first events carry the reply so far, then live events follow.
- **Switching away** aborts the stream (a disconnect). The reply keeps running; switching back opens it again from the start.
- **A dropped stream** while the job is running: `streamJob` reconnects from the last event id on its own (Job Execution §6). Show "Reconnecting…" while it does, and a retry link if it gives up.
- **Send is disabled while a reply is running** in this conversation. On 409 (another tab), say a reply is already running and open its stream.
- **On 413**, put the text back in the input and say the message is too long for the model's context window.
- **Send unlocks at the terminal event** (`done`, `cancelled`, `error`), not at `end`; the stream stays open briefly for the title.
- **Stop**: `POST /api/jobs/{id}/cancel`, then refetch the conversation. The partial reply comes back with `stopped`.
- **Status events** show as a quiet line under the reply in progress ("Summarizing conversation…").
- **Markers**, from the message (so they survive a reload) or the `done` event:
  - "stopped" when `stopped`;
  - "truncated" when `truncated`;
  - "earlier messages not included" when `done.dropped_messages > 0` (live only).
- **Errors** show inline under the question, with **Regenerate** when the last message is the user's.
- Thinking text and stats for replies streamed in this session are kept in `useChat`'s state; after a reload only answers show.

1a, as built: one streaming `POST /api/chat`; stop aborts the fetch; switching conversations cancels the reply.

### Sidebar

- The list comes from `GET /api/conversations`. Refetch after the first send (the new conversation appears with its placeholder title) and on each reply stream's `end` (new ordering by `updated_at`, and the generated title).
- "New chat" is a link to `/c/new`.

## 7. Open questions

- Summary thresholds: starting values in §4.7, tune against real conversations.
- Should the UI show where the summary boundary is (a divider: "earlier messages are summarized for the model")? Needs `summarized_up_to_id` in `GET /api/conversations/{id}`. Leaning no until it's missed.
- Show the summary itself somewhere (debug view)? Useful for tuning the summary prompt.

Settled:
- New conversation id → in the `POST /api/chat` response (1b); the `conversation` event goes away.
- Title → placeholder from the first ~50 characters, generated after the first saved reply, not streamed (§3.3).
- Thinking content → not stored.
- Summarization → pulled forward from Phase 7 into 1b; checked before every request and after every completed reply (§4).
- Truncated replies → `messages.truncated`, mirroring `stopped`.
- Context middleware → Job Execution §9, built with the jobs.
- Stream transport → SSE from the job's log, resumed by event id, read with `streamJob` in `lib/api` (Job Execution §5–6). No `snapshot` event; `end` added.
- Repo layout → `app/` stays flat; `orchestrator/` and the rest arrive with 1c.

## 8. Build steps

### 1a (done)

1. [x] Move all routers under `/api`; update the frontend's `/model` fetch, `HealthStatus.tsx`, and the `curl …/health` lines in `Dev Machine Setup.md`
2. [x] Migration: `messages.stopped BOOLEAN NOT NULL DEFAULT false`; regenerate the schema doc
3. [x] `current_user_id` dependency (`app/auth.py`)
4. [x] `GET /api/conversations`, `GET /api/conversations/{id}`, `DELETE /api/conversations/{id}` (`app/api/conversations.py`)
5. [x] `POST /api/chat`: `start_turn` / `run_turn` (`app/turns.py`), `conversation` event in `events.py`
6. [x] `llm.complete()` and title generation (`app/titles.py`)
7. [x] Frontend: `/c/new` and `/c/{id}`, chat in `app/c/layout.tsx`, sidebar list, open saved conversations, refetch on stream close

**Exit check** (roadmap 1a): reload the page and the conversation is still there, loaded from Postgres. Passed.

### 1b

Numbered by roadmap step. The generic job pieces are in Job Execution §12.

1. **Request context**: nothing chat-specific.
2. **Replies as jobs**:
   - [x] `start_turn` claims the conversation and saves the question in one transaction (409); `run_turn` runs as the job body, title included; `POST /api/chat` still streams for now by relaying `job.watch()` as NDJSON (the frontend is unchanged)
   - [x] `active_job_id` in `GET /api/conversations/{id}`; regenerate the OpenAPI types
3. **Stream and reconnect**:
   - [x] `POST /api/chat` returns `{conversation_id, job_id}` instead of streaming
   - [x] `cancelled` and `end` events in `events.py`; drop the `conversation` event (`status` comes with the first job that sends one)
   - [x] Frontend: `streamJob` in `lib/api` (SSE parsing, reconnect from the last id); `useChat` sends with POST then follows the stream; opens it on conversation open when `active_job_id` is set; 409 handling
4. **Stop, partial save, regenerate**:
   - [x] Shielded partial save with `stopped = true` (stop, model error partway, deadline, clean shutdown); `DELETE` returns 409 while a reply is running
   - [x] Regenerate: `regenerate: true` on `POST /api/chat` (409 when the last message already has a reply)
   - [x] Frontend: Stop calls cancel; "stopped" marker
   - [x] Frontend: inline errors with Regenerate (`send(…, { regenerate: true })`; shown when the last message is the user's or a reply with no answer text)
5. **Reply reserve**:
   - [x] Migration: `messages.truncated`; saved on a `length` finish with answer text (§3.2). No `max_tokens` (§4.3)
   - [x] Frontend: "truncated" marker, replacing the "hit the context limit" error
6. **Summarization**:
   - [x] Migration: `conversations.summary`, `summarized_up_to_id`, `last_summarized_at` (§4.1). Columns on `conversations`, chosen Oct 18, 2026 over a `conversation_summaries` table: branching (roadmap, Later) would need this reworked
   - [x] Prompt assembly with the summary (§4.2), in the job (`app/context.py`); config values (§4.7)
   - [x] `ensure_within_budget` (§4.5); the pre-request check (§4.4) and after-reply check (§4.6); drop-oldest fallback
   - [x] Size check in `start_turn` (413 before anything is saved; §4.4)
   - [x] Thinking budget on thinking turns (`reasoning_budget_tokens`, §4.3)
   - [ ] Per-turn log line: counts, `n_ctx`, summary boundary, dropped, thinking budget (§4.4). Counts, `n_ctx` and budget done; boundary and dropped come with summaries
   - [x] Frontend: status line, "earlier messages not included" marker, 413 puts the text back. Not yet checked in a browser

**Exit check** (roadmap 1b):
- Close the tab mid-reply and reopen: it's still streaming.
- Stop partway and reload: the partial reply is there, marked stopped.
- Restart the backend mid-reply: the conversation shows an error with Regenerate.
- With the thresholds lowered, a long conversation summarizes (status line shows) and the next reply still knows what was said early on.
