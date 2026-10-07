# Legacy Repos Reference

Sep 27, 2026 · @Matthew Herradura

Snapshot of what the two predecessor repos contain, so the rebuild can port from them deliberately instead of by memory. Neither repo is a base for the new codebase — see the [Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md) for what gets migrated and when.

| | `athena` | `agents` |
|---|---|---|
| Remote | `matthew-beep/athena` | `matthew-beep/agents` |
| Local path | `Code/athena` (also a second clone at `Code/athena-practice`) | `Code/agents` |
| Commits / last commit | 65 / May 11, 2026 | 15 / Jul 5, 2026 |
| What it is | Chat + RAG app with auth, documents, projects, and learning-platform features | Minimal orchestrator + GitHub sub-agent with an NDJSON event stream |
| Model backend | Ollama (`/api/chat`, `/api/embeddings`) | Ollama (`/api/chat`) |
| State | Working end-to-end; uncommitted edits to `CLAUDE.md`, `README.md` | Mid-refactor; orchestrator only half-rewritten |

## Shared caveat: both talk to Ollama, the new server is llama-server

Every model call in both repos uses Ollama's native API. The new stack runs `llama-server`, which is OpenAI-compatible, so the model-calling layer cannot be ported as-is from either repo — everything around it can.

| | Ollama (legacy repos) | llama-server (new) |
|---|---|---|
| Chat endpoint | `POST /api/chat` | `POST /v1/chat/completions` |
| Stream format | NDJSON, text in `message.content`, final chunk `done: true` | SSE `data: {...}`, text in `choices[0].delta.content`, ends `data: [DONE]` |
| Thinking toggle | `"think": false` | `chat_template_kwargs: {"enable_thinking": false}` |
| Thinking output | `message.thinking` | `delta.reasoning_content` (with `--reasoning-format auto`) |
| Embeddings | `POST /api/embeddings`, `{model, prompt}` → `embedding` | `POST /v1/embeddings`, `{input}` → `data[0].embedding` |
| Auth | none | `Authorization: Bearer $LLM_API_KEY` |
| Token stats | `eval_count`, `eval_duration` on final chunk | `usage` / `timings` on final chunk |

Using the `openai` SDK with `base_url=<LLM_URL>/v1` covers all of this.

## athena

### Backend (`backend/app/`, FastAPI + asyncpg)

| Area | Files | Notes |
|---|---|---|
| Entry | `main.py` | Lifespan seeds an admin user; mounts 9 routers: `auth`, `chat`, `documents`, `research`, `quizzes`, `graph`, `system`, `collections`, `projects` |
| Config | `config.py` | `pydantic-settings`, reads repo-root `.env`. Fields are Ollama/Redis/Crawl4AI/JWT-shaped — pattern is reusable, fields are not |
| Chat | `api/chat.py` | `POST /api/chat` → SSE stream. Events: `sources`, `status`, `context_debug`, `token`, `error`, `done`. Saves user message before streaming, assistant message after. Logs TTFT broken into rag / build / connect / prefill — worth keeping. Tightly coupled to auth, Postgres, RAG, context |
| Context mgmt | `core/context.py` | Token-budgeted history with cached rolling summary. `TOTAL_BUDGET = 4096` (sized for a 4B model — far too small for the new 16k–32k context). Three paths: under budget / cached summary / generate summary |
| RAG | `core/rag.py` | Hybrid retrieval: Qdrant vector search + ParadeDB `pg_search` BM25, fused with `reciprocal_rank_fusion()`. `find_referenced_document()` narrows to one doc when the query names it. `format_rag_context()` trims to 2000 tokens |
| Ingestion | `core/ingestion.py`, `tasks/ingestion.py` | Chunking (500 tokens, 50 overlap), text extraction (PDF, DOCX, text, audio/video via faster-whisper), URL ingestion via Crawl4AI. Runs as Celery tasks |
| DB clients | `db/postgres.py`, `db/qdrant.py`, `db/redis.py` | Thin asyncpg pool helpers (`fetch_one/fetch_all/execute/execute_many`). Qdrant collection `virgil_knowledge`, 768-dim vectors (nomic-embed-text) |
| Auth | `core/security.py`, `api/auth.py` | JWT + bcrypt. Slated for replacement in Phase 6 |
| Dropped scope | `api/quizzes.py`, `api/graph.py`, `api/research.py`, `api/collections.py`, `api/projects.py` | Learning-platform + unfinished research pipeline — not carried over |

### Schema (`backend/sql/schema.sql` + 4 migrations)

`users`, `conversations`, `messages`, `documents`, `conversation_documents`, `document_chunks` (with `pg_search` BM25 index), `collections`, `projects`, `project_documents`, `surfaces`.

> **Roadmap correction:** the roadmap's "BM25 approach" decision frames it as keep `rank-bm25` + `bm25_indexes` vs. migrate to ParadeDB `pg_search`. athena has already migrated — there is no `rank-bm25` or `bm25_indexes` left in the code. The decision is effectively made unless there's a reason to go back.

### Frontend (`frontend/`, Next.js 15 + React 18 + Tailwind + zustand)

- `hooks/useSSEChat.ts` — SSE reader, optimistic user message, temp conversation IDs swapped on `done`, abort support
- `stores/` — zustand stores for auth, chat, projects, system, theme, ui
- `components/chat/` — `ChatWindow`, `MessageList`, `MessageInput`, `VirgilMarkdown`, `CitationChip`, `DevModeOverlay`, etc.
- `components/ui/` — glass-style UI kit (`GlassCard`, `GlassButton`, `Modal`, `Pill`, ...)
- Pages for chat, documents, projects, settings, plus dropped-scope pages (graph, quizzes, research)

### Infra

`docker-compose.yml`: `postgres` (paradedb pg16), `ollama` + `init-ollama`, `qdrant`, `redis`, `crawl4ai`, `backend`, `celery-worker`. Each app owns its own Ollama container — the pattern the rebuild explicitly moves away from.

### Docs in repo

`CLAUDE.md` (describes a router, research pipeline, and MCP layer that were never built — don't trust it), `CODEBASE_STATUS.md`, `DEPLOYMENT.md`, `HANDOFF phase 1.md`, `TODO.md`, `auth.md`, `backend.md`, `athena_basic_context_management_v2.md`, `frontend_design_vision.md`, `docs/document-upload-ingestion-analysis.md`.

> **Note:** athena's `.env` is committed to git (DB password, JWT secret, API key fields). Treat any real values in it as exposed.

## agents

### Backend (`backend/`, FastAPI + httpx, no DB)

| File | Notes |
|---|---|
| `main.py` | ~60 lines. CORS for `localhost:3000`. `POST /generate` takes `{model, messages, think}` and returns `application/x-ndjson`. Also a `GET /search` passthrough to GitHub and a stub `/message` |
| `agents/events.py` | Typed event protocol + `emit()` → one JSON line. Events: `plan`, `agent_start`, `tool_call`, `agent_end`, `token`, `done` (`tokens`, `tokens_per_sec`, `duration_ms`, `total_ms`). Clean and backend-agnostic — directly reusable. Tested in `tests/test_events.py` |
| `agents/ollama.py` | `chat()` (non-streaming) and `emit_token_stream()` (streaming → `token`/`done` events). Ollama-specific; replace |
| `agents/base.py` | `run_agent()` sub-agent tool loop: stream, collect `tool_calls`, execute from a `tool_map`, append `role: tool` results, repeat. No round cap, no error handling; known bug with streaming while tools are attached (see `docs/STREAMING.md`) |
| `agents/orchestrator.py` | Half-refactored. Current `run()` makes a wasted non-streaming call, then streams the same prompt with no tool handling. Most of the file is commented-out prior loops and a pasted TODO. Don't port |
| `agents/github_agent.py` | System prompt + `run_agent()` call with GitHub tools |
| `tools/github.py` | `search_repos`, `get_repo`, `get_repo_tree`, `get_file` + OpenAI-style `TOOLS` schemas and `TOOL_MAP`. Roadmap Phase 3 ports this as `tools/agents/github_agent` |

### Frontend (`frontend/`, Next.js 15 + React 19, no state library)

Single `app/page.tsx` (~420 lines): input form, NDJSON stream reader, markdown rendering (`react-markdown` + `remark-gfm`), collapsible thinking text, per-message agent-activity panel. History is sent from the client on every request; model name hardcoded to `qwen3.5:9b`.

### Docs in repo

- `docs/STREAMING.md` — planned event protocol rewrite: drop `plan`, add `thinking` + `agent_error`, round loop instead of a classifier, `run_agent` as a generator. Closest precursor to the architecture doc's decision loop
- `docs/virgil_model_reference_2026.md` — model selection research; its "Approach A" (Qwen3.6-35B-A3B with MoE expert offload) is what the architecture doc adopted
- `docs/AGENTS.md`, `docs/ROADMAP.md`, `docs/TODO.md` — "project discovery agent" roadmap (GitHub → web search → frontend agents); superseded by the rebuild roadmap

## What to take, by phase

| Rebuild need | Take from | How |
|---|---|---|
| Minimal chat (input → LLM → streamed reply) | `agents/main.py`, `agents/events.py`, `agents/frontend/app/page.tsx` | Copy structure; swap `ollama.py` for an `openai` SDK client; strip plan/agent UI state |
| Config | `athena/config.py` | Same `pydantic-settings` pattern, new fields (`DATABASE_URL`, `QDRANT_URL`, `LLM_URL`, `EMBED_URL`, `LLM_API_KEY`) |
| Timing / error handling on the stream | `athena/api/chat.py` | TTFT breakdown logging, connect-error + non-200 handling |
| Postgres helpers | `athena/db/postgres.py` | Not ported — queries go through SQLAlchemy (see [Migration Process and Schema](../specs/Migration%20Process%20and%20Schema.md)) |
| Conversations/messages schema | `athena/sql/schema.sql` | Done (Phase 1a) — rewritten as SQLAlchemy models, trimmed; see [Migration Process and Schema](../specs/Migration%20Process%20and%20Schema.md) §3 |
| `search_docs` tool | `athena/core/rag.py`, `core/ingestion.py`, `db/qdrant.py` | Phase 2 — swap Ollama embeddings for llama-server `/v1/embeddings`; vector size follows the embedding-model decision |
| Context budgeting / rolling summary | `athena/core/context.py` | Phase 7 — logic is reusable, budgets must be resized |
| GitHub tool | `agents/tools/github.py` | Phase 3 — wrap in `@tool` / `ToolResult` |
| Tool loop | `agents/agents/base.py` | Reference only — the planner loop in the architecture doc replaces it |
