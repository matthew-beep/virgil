# Bugs and Issues

Nov 9, 2026 · @Matthew Herradura

Status: open list. Started from a read-only review of `backend/` and `frontend/` on Nov 9, 2026. Line numbers are as of commit `33bd462` plus the uncommitted web-search work, and will drift.

This is the one place to track known defects and debt. Each item gets an id that never changes (`B` for backend, `F` for frontend, `X` for items spanning both). When something is fixed, mark it fixed with the date and commit; don't delete it. Items marked **unverified** come from the review and haven't been reproduced yet.

Severity: **high** means data is lost or a feature is silently broken. **Medium** means a real failure under plausible conditions. **Low** covers debt, polish or edge cases.

## Open

### Backend

| Id | Sev | Issue | Where |
|---|---|---|---|
| B2 | medium | **Raw tool output can flood the reply prompt.** When the wrap-up call fails or returns empty, findings get `text=None`. `Evidence.text()` then treats the agent as fixed and dumps every raw result (up to ~6 × 3 × 9k chars) into the prompt. Should go through `_unfinished(...)`. | `app/agents/base.py:226-229`, `app/agents/orchestrator.py:123-140` |
| B3 | medium | **GitHub URL segments aren't escaped.** `ref`, `path`, `sha`, `base`/`head` and `owner` are model-chosen and placed straight into URL paths. A `?`, `#` or `..` can reach other GitHub GET endpoints with the token, and prompt injection from repo content could drive it. The read-only token limits the damage. | `app/tools/github/code.py:65,125,163`, `changes.py:519,543` |
| B4 | medium | **Some database outages miss the error handling.** These catch only `SQLAlchemyError`, but an unreachable database raises a plain `OSError`/`TimeoutError` (as `app/agents/steps.py:52-59` notes). Widen to `(SQLAlchemyError, OSError, TimeoutError)`. | `app/jobs.py:318`, `app/turns.py:247,337` |
| B5 | medium | **The `search_code` cache has no size limit.** It can hold up to 1,500 × 300 KB of text per repo and is only pruned when an entry is added. Bound it by total bytes. | `app/tools/github/code.py:224,291` |
| B6 | medium | **Dependencies are unpinned.** `requirements.txt` has no versions, and `httpx` is imported directly but only arrives through other packages. | `backend/requirements.txt` |
| B7 | low | **SSE fails on non-JSON values.** `emit_sse` calls `json.dumps` without `default=`, while tool results under 9k chars are stored as raw objects. | `app/events.py:132`, `app/agents/base.py:364-365` |
| B8 | low | **`ask_user` ends the loop without saying so.** The reply prompt is never told to ask the user anything. | `app/agents/orchestrator.py:184` |
| B9 | low | **The repo name is hardcoded.** The orchestrator prompt names `matthew-beep/virgil` instead of using `github_default_owner`. | `app/agents/orchestrator.py:100` |
| B10 | low | **`include_unowned=true` has no admin check.** Fine for one user; needs fixing with real auth (Phase 6). | `app/api/events.py:34` |
| B11 | low | **Shared clients are never closed on shutdown.** Covers the shared httpx and OpenAI clients. Separately, `count_prompt` opens a new client on every call, and `drop_oldest` calls it in a loop. | `app/tools/github/client.py:36-41`, `app/llm.py:31`, `app/context.py:149` |
| B12 | low | **Importing `app.agents` needs a real `.env.local`.** `get_settings()` runs at import time, which makes tests depend on local config. | `app/agents/github.py:49-50,67` |
| B13 | low | **`EMBED_URL` is ignored.** It's in `.env.local.example`, but no setting reads it. | `.env.local.example`, `app/config.py` |
| B14 | low | **`mutating` and `provenance` aren't enforced at runtime.** They're only checked in a test. | `app/tools/base.py` |
| B15 | low | **Large test gaps.** There are no tests for the orchestrator or `run_agent` with a stubbed LLM, jobs (join/watch/cancel/deadline), turns, context summarizing, the SSE format, the API endpoints or the event log. The 51-case decision test from GitHub Agent.md §8 isn't in the repo. | `backend/tests/` |

### Frontend

| Id | Sev | Issue | Where |
|---|---|---|---|
| F1 | medium | **Regenerate deletes the question on a 413.** `prev.slice(0, -2)` also removes the user's question when `regenerate` is set, because only the reply placeholder was added in that case. | `hooks/useChat.ts:349`, `:324` |
| F2 | medium | **Malformed SSE frames retry silently.** `JSON.parse` is unguarded, so a bad frame looks like a dropped connection and is retried. A `type` field in the payload also overrides the SSE event name. | `lib/api/jobs.ts:51` |
| F3 | medium | **Abort listeners pile up.** One is added to the caller's signal on every request and never removed, so they accumulate across stream reconnects. | `lib/api/client.ts:59` |
| F4 | low | **The trace timer starts at 0 after a reload.** `useElapsed` counts from mount, not from the job's start, when a running reply is rejoined. See X2. | `app/TurnTrace.tsx:187-199` |
| F5 | low | **Existing chats show a blank title and "NEW".** This happens until the conversation list loads, or if the conversation isn't in it. Use `useConversation` instead. | `app/ChatView.tsx:111,191` |
| F6 | low | **GitHub excerpt links break on some paths.** `e.path` isn't URL-encoded, so paths with `#`, `?` or spaces give broken links. | `app/CodeExcerpts.tsx:28` |
| F7 | low | **Unchecked casts.** `agent_decision` events, saved decision rows and saved appearance JSON are cast to types without validation. | `hooks/useChat.ts:204,399`, `app/Appearance.tsx:136` |
| F8 | low | **Screen readers miss streaming changes.** The streaming reply, "Reconnecting…", errors and stopped/truncated notes aren't in a live region, and the "…" placeholder has no accessible text. | `app/ChatViewport.tsx:140`, `app/ChatView.tsx:245-256` |
| F9 | low | **Keyboard focus is invisible or unavailable in places.** The trace and code excerpts have no `:focus-visible` styles. RecentRing blocks are mouse-only. Check that the composer, which sets `outline: none`, has a replacement focus style. | `TurnTrace.css`, `CodeExcerpts.css`, `app/RecentRing.tsx:159-166`, `globals.css:1763` |
| F10 | low | **The default background is a heavy video.** It's the largest file (`jdm`, 27.9 MB) and uses `preload="auto"`. | `app/backgrounds.ts:9,21`, `app/Background.tsx:54` |
| F11 | low | **Dead code and duplication.** `think` is always `false`, but the Thinking UI is still rendered. The gear and moon icons are duplicated, and in the light theme Step-away and Dark-theme show the same moon. The status summary is computed twice. `StepAway` calls `clearInterval` inside a state updater. | `app/ChatView.tsx:92,149`, `AccountCard.tsx:11-12,58,62`, `Sidebar.tsx:27`, `HomeHeader.tsx:13-15,40`, `StepAway.tsx:99-101,113` |
| F12 | low | **No linting or tests.** There's no ESLint and no unit tests. `gen:api` uses typescript@5 against an installed TS 7, and `stripLeadColons.ts` imports `mdast` types that are only a transitive dependency. | `frontend/package.json`, `app/stripLeadColons.ts:1` |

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
