# Bugs and Issues

Nov 9, 2026 · @Matthew Herradura

Status: open list. Started from a read-only review of `backend/` and `frontend/` on Nov 9, 2026. Line numbers are as of commit `33bd462` plus the uncommitted web-search work, and will drift.

This is the one place to track known defects and debt. Each item gets an id that never changes (`B` for backend, `F` for frontend, `X` for items spanning both). When something is fixed, mark it fixed with the date and commit; don't delete it. Items marked **unverified** come from the review and haven't been reproduced yet.

On Dec 8, 2026 the older Bugs and Fixes list (Oct 7, now in [archive](../archive/Bugs%20and%20Fixes.md), with the full write-ups) was merged in: its open items are B18–B23 and F13–F16 below, checked against the code at `c975732`.

Severity: **high** means data is lost or a feature is silently broken. **Medium** means a real failure under plausible conditions. **Low** covers debt, polish or edge cases.

## Open

### Backend

| Id | Sev | Issue | Where |
|---|---|---|---|
| B5 | medium | **The `search_code` cache has no size limit.** It can hold up to 1,500 × 300 KB of text per repo and is only pruned when an entry is added. Bound it by total bytes. | `app/tools/github/code.py:224,291` |
| B10 | low | **`include_unowned=true` has no admin check.** Fine for one user; needs fixing with real auth (Phase 6). | `app/api/events.py:34` |
| B11 | low | **Shared clients are never closed on shutdown.** Covers the shared httpx and OpenAI clients. Separately, `count_prompt` opens a new client on every call, and `drop_oldest` calls it in a loop. | `app/tools/github/client.py:36-41`, `app/llm.py:31`, `app/context.py:149` |
| B12 | low | **Importing `app.agents` needs a real `.env.local`.** `get_settings()` runs at import time, which makes tests depend on local config. | `app/agents/github.py:49-50,67` |
| B14 | low | **`mutating` and `provenance` aren't enforced at runtime.** They're only checked in a test. | `app/tools/base.py` |
| B15 | low | **Large test gaps.** There are no tests for the orchestrator or `run_agent` with a stubbed LLM, jobs (join/watch/cancel/deadline), turns, context summarizing, the SSE format, the API endpoints or the event log. The 51-case decision test from GitHub Agent.md §8 isn't in the repo. | `backend/tests/` |
| B18 | low | **A stopped or failed reply with no answer text leaves the question unanswered.** A reply cut short with text is saved with `messages.stopped`; one with none (stopped while thinking, model unreachable, empty reply) isn't, so the next turn sends two user messages in a row. Regenerate covers it. From Bugs and Fixes. | `app/turns.py` |
| B19 | low | **Shutdown and reload wait for watched jobs.** uvicorn waits for open SSE responses before the lifespan shutdown that cancels jobs. Dev: Ctrl+C twice. Deployed: `--timeout-graceful-shutdown 5`, to add with the first deploy. From Bugs and Fixes. | `app/jobs.py`, [Deployment](../ops/Deployment.md) |
| B20 | medium | **A failed final-status write leaves the conversation stuck at 409.** If `_finish` can't write, `active_job_id` stays set until the next restart's `fail_orphaned_jobs`. Fix: `create_job` takes over a claim whose job isn't in `_registry`. From Bugs and Fixes. | `app/jobs.py` (`create_job`, `_finish`) |
| B21 | low | **The deadline can expire during title generation.** The reply is saved; only the "job deadline expired" log line misleads. From Bugs and Fixes. | `app/jobs.py`, `app/titles.py` |
| B22 | low | **Several `/props` fetches per turn.** `get_context_size` and `get_model_name` each fetch `/props` with a new client (context, turns, the done event). One fetch per turn would do. From Bugs and Fixes. | `app/llm.py:305-335` |
| B23 | low | **`/api/health` 500s when the pool is exhausted.** `check_health` catches `OSError`, the built-in `TimeoutError` and `DBAPIError`, but a full pool raises `sqlalchemy.exc.TimeoutError`, which is none of them. From Bugs and Fixes. | `app/db.py:84-89` |

### Frontend

| Id | Sev | Issue | Where |
|---|---|---|---|
| F7 | low | **Unchecked casts.** `agent_decision` events, saved decision rows and saved appearance JSON are cast to types without validation. | `hooks/useChat.ts:204,399`, `app/Appearance.tsx:136` |
| F8 | low | **Screen readers miss streaming changes.** The streaming reply, "Reconnecting…", errors and stopped/truncated notes aren't in a live region, and the "…" placeholder has no accessible text. | `app/ChatViewport.tsx:140`, `app/ChatView.tsx:245-256` |
| F9 | low | **Keyboard focus is invisible or unavailable in places.** The trace and code excerpts have no `:focus-visible` styles. RecentRing blocks are mouse-only. Check that the composer, which sets `outline: none`, has a replacement focus style. | `TurnTrace.css`, `CodeExcerpts.css`, `app/RecentRing.tsx:159-166`, `globals.css:1763` |
| F10 | low | **The default background is a heavy video.** It's the largest file (`jdm`, 27.9 MB). `preload` is `metadata` since Nov 30, 2026 (`e6207e4`), so a paused video (reduced motion, hidden tab) no longer fetches it all; a playing one still streams the whole file. Left: a lighter default, or `jdm` re-encoded smaller. | `app/backgrounds.ts:9,21` |
| F11 | low | **Dead code and duplication.** `think` is always `false`, but the Thinking UI is still rendered. The gear and moon icons are duplicated, and in the light theme Step-away and Dark-theme show the same moon. The status summary is computed twice. `StepAway` calls `clearInterval` inside a state updater. | `app/ChatView.tsx:92,149`, `AccountCard.tsx:11-12,58,62`, `Sidebar.tsx:27`, `HomeHeader.tsx:13-15,40`, `StepAway.tsx:99-101,113` |
| F12 | low | **No linting or tests.** There's no ESLint and no unit tests. `gen:api` uses typescript@5 against an installed TS 7, and `stripLeadColons.ts` imports `mdast` types that are only a transitive dependency. | `frontend/package.json`, `app/stripLeadColons.ts:1` |
| F13 | low | **The Thinking panel closes on its own** when the first answer token arrives, even if the user opened it (`open={streaming && !msg.content}`). Track the user's toggle. Moot while `think` is always false (F11). From Bugs and Fixes. | `app/ChatView.tsx:344` |
| F14 | low | **unverified: can't scroll to the end of a long first reply until refresh.** Seen in a new chat only. Suspects and the logging to do next time are in the archived Bugs and Fixes. | `app/ChatViewport.tsx` |
| F15 | low | **Delete confirmation should be a centered modal**, not a popover under the sidebar row. Base UI's Dialog is already used by `Attachments.tsx` and `ServerSheet.tsx`. From Bugs and Fixes. | `app/Sidebar.tsx:238` |
| F16 | low | **Too many open streams stall every tab (dev).** HTTP/1.1 allows 6 connections per host; each tab following a reply holds one. `useJobFeed` closes on `visibilitychange`; `useChat` doesn't yet. Deployed, the HTTP/2 proxy removes the limit. From Bugs and Fixes. | `hooks/useChat.ts` |

### Across both

| Id | Sev | Issue | Where |
|---|---|---|---|
| X1 | low | **Trace depth depends on status wording.** The frontend works out depth by matching the backend's `" running…"` text. Send a structured depth field instead. | `frontend/app/TurnTrace.tsx:70` |
| X2 | low | **The job start time isn't sent.** The backend should send it (or per-step timestamps) so the trace timer is right after a rejoin. Fixes F4. | `app/api/jobs.py`, `frontend/app/TurnTrace.tsx` |
| X3 | low | **unverified: the trace total may count time twice.** The frontend sums every step's latency. If an agent decision's latency already includes its tools' time, the total is too high. | `frontend/app/TurnTrace.tsx:33`, `backend/app/agents/steps.py` |

## Fixed

| Id | Issue | Fixed |
|---|---|---|
| B1 | **The event log wrote nothing**: `uuid.uuid7()` needs Python 3.14 and the venv was 3.13.5. | Nov 9, 2026, `3301e30`: venv rebuilt on 3.14.10, pinned in `backend/.python-version` and Dev Machine Setup; `tests/test_event_log.py` checks a recorded event reaches the writer's queue (fails on 3.13) |
| B2 | **Raw tool output can flood the reply prompt.** When the wrap-up call fails or returns empty, findings get `text=None`. `Evidence.text()` then treats the agent as fixed and dumps every raw result (up to ~6 × 3 × 9k chars) into the prompt. Should go through `_unfinished(...)`. | Nov 30, 2026, `ac26333`: an empty or failed wrap-up call now goes through `_unfinished(...)` like the other early stops (`app/agents/base.py`); `tests/test_orchestrator_evidence.py` |
| B3 | **GitHub URL segments aren't escaped.** `ref`, `path`, `sha`, `base`/`head` and `owner` are model-chosen and placed straight into URL paths. A `?`, `#` or `..` can reach other GitHub GET endpoints with the token, and prompt injection from repo content could drive it. The read-only token limits the damage. | Nov 30, 2026, `ac26333`: `url_part` in `app/tools/github/client.py` percent-encodes each segment and refuses `.`, `..` and empty ones, used for `owner`, `ref`, `path`, `sha`, `base` and `head`; `full_name` also refuses `.`/`..` repo names. Tests in `tests/test_github_tools.py` |
| B4 | **Some database outages miss the error handling.** These catch only `SQLAlchemyError`, but an unreachable database raises a plain `OSError`/`TimeoutError` (as `app/agents/steps.py:52-59` notes). Widen to `(SQLAlchemyError, OSError, TimeoutError)`. | Nov 30, 2026, `ac26333`: all three catch `(SQLAlchemyError, OSError, TimeoutError)` |
| B6 | **Dependencies are unpinned.** `requirements.txt` has no versions, and `httpx` is imported directly but only arrives through other packages. | Nov 30, 2026, `ac26333`: every direct dependency pinned to the installed version, `httpx` listed |
| B7 | **SSE fails on non-JSON values.** `emit_sse` calls `json.dumps` without `default=`, while tool results under 9k chars are stored as raw objects. | Nov 30, 2026, `ac26333`: `default=str`; tested |
| B8 | **`ask_user` ends the loop without saying so.** The reply prompt is never told to ask the user anything. | Nov 30, 2026, `ac26333`: `Evidence.ask_user` holds the decision's `unknown`, and the reply's prompt is told to ask for it; tested |
| B9 | **The repo name is hardcoded.** The orchestrator prompt names `matthew-beep/virgil` instead of using `github_default_owner`. | Nov 30, 2026, `ac26333`: the prompt's `{owner}` is filled from `github_default_owner` at decision time, like `{date}` |
| B13 | **`EMBED_URL` is ignored.** It's in `.env.local.example`, but no setting reads it. | Nov 30, 2026, `ac26333`: kept in both `.env` examples, marked as not read until RAG (Phase 2) |
| B16 | **Evidence could push the reply past `n_ctx`.** The history was kept under the cap before the agents ran, but nothing checked the prompt once their findings and cited code were added: llama-server returned 400 after all the agent work, or the answer was left with no room. | Dec 6, 2026, `8d4c6d7`: `fit_evidence` (`app/agents/orchestrator.py`) keeps the reply's prompt under `n_ctx − thinking_answer_allowance`, cutting cited code excerpts largest first (the user still sees them; the prompt says how many were left out), then the oldest messages; findings text is never cut. Records `context.evidence_trimmed`. Tests in `tests/test_orchestrator_evidence.py` |
| B17 | **A failed decision was silent.** When `decide` returned None the loop just stopped, and the reply wasn't told. With nothing found, the reply read as if the work was done: on Dec 18 a "yes" to 20 drafted task notes overran the decision's 800-token cap while copying them into `query`, no agent ran, and the reply said the notes were added. Covers a decision past `n_ctx` too. | Dec 19, 2026: `decide` returns `DecisionFailed` with a plain reason (`cut_off` on the event when the form hit `MAX_TOKENS`). A first decision that fails raises `RoutingFailed`, and `run_turn` ends the turn with an error saying nothing was looked up or changed. A later one sets `Evidence.stopped_early` and the reply says what was and wasn't done. Tests in `tests/test_orchestrator_evidence.py`. Passing large content to an agent (the cause here) is still open |
| F1 | **Regenerate deletes the question on a 413.** `prev.slice(0, -2)` also removes the user's question when `regenerate` is set, because only the reply placeholder was added in that case. | Nov 30, 2026, `e6207e4`: a regenerate takes off only its reply |
| F2 | **Malformed SSE frames retry silently.** `JSON.parse` is unguarded, so a bad frame looks like a dropped connection and is retried. A `type` field in the payload also overrides the SSE event name. | Nov 30, 2026, `e6207e4`: a frame that isn't a JSON object throws `StreamError` (`lib/api/jobs.ts`), which isn't retried and shows on the reply; the SSE event name now wins over a payload `type` |
| F3 | **Abort listeners pile up.** One is added to the caller's signal on every request and never removed, so they accumulate across stream reconnects. | Nov 30, 2026, `e6207e4`: without a timeout the caller's signal goes to fetch directly; with one, its listener is removed once the response arrives |
| F5 | **Existing chats show a blank title and "NEW".** This happens until the conversation list loads, or if the conversation isn't in it. Use `useConversation` instead. | Nov 30, 2026, `e6207e4`: falls back to `useConversation` when the list doesn't have it |
| F6 | **GitHub excerpt links break on some paths.** `e.path` isn't URL-encoded, so paths with `#`, `?` or spaces give broken links. | Nov 30, 2026, `e6207e4`: each path segment is encoded |
| F4 | **The trace timer starts at 0 after a reload.** | Found fixed Dec 8, 2026: `useChat` sets `startedAt` from the question's `created_at` on rejoin, and `useElapsed` counts from it (`hooks/useChat.ts:314`, `app/TurnTrace.tsx:200`). X2 stays open as the cleaner fix (the server sends the job's start) |
| — | **Closed from Bugs and Fixes on the Dec 8 merge**: long conversations overflowing the context (fixed by summaries, roadmap 1b step 6); auto-scroll fighting the user (the planned `ChatViewport` fix is built, with Jump to latest); the decision dropdown restyle (`DecisionPanel` replaced by the trace) | Dec 8, 2026 |
