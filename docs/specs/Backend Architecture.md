# Backend Architecture

Dec 10, 2026 · @Matthew Herradura

Status: Reference snapshot of `backend/` as of commit `e25c799` (plus the `playground-v2.5` prototype).
Related: [Frontend Architecture](Frontend%20Architecture.md), [Job Execution](Job%20Execution.md), [Agent Loop](Agent%20Loop.md), [Orchestrator](Orchestrator.md), [Event Log](Event%20Log.md), [Monitor](Monitor.md), [MCP Server](MCP%20Server.md), [Bugs and Issues](Bugs%20and%20Issues.md)

A map of how the FastAPI backend is structured, the invariants it enforces, and the technical debt tracked for later phases.

---

## 1. Footprint & Stack

- **Size:** ~8.5k LOC across `backend/app/`, ~3.5k LOC across 17 pytest files (`313 passed`), and 11 Alembic migrations in `backend/migrations/versions/`.
- **Runtime:** Python 3.14, FastAPI `0.141.1`, SQLAlchemy `2.1.1` (`asyncio` + `asyncpg`), `openai` SDK pointed at `llama-server`, `httpx`, `mcp` `2.3.0`, `trafilatura`, `Pillow`, `pydantic-settings`.

---

## 2. Layer Map

| Layer | Key Modules | Responsibility |
|---|---|---|
| **Entry & HTTP** | `app/main.py`, `app/request_context.py`, `app/api/*` | Lifespan startup/shutdown ordering, pure-ASGI request-ID & access-log middleware, all REST/SSE routers under `/api`, raw ASGI route at `/api/mcp`. |
| **Config & Data** | `app/config.py`, `app/db.py`, `app/models.py`, `app/schemas.py`, `app/auth.py` | Fail-fast secret validation, pooled async Postgres, 8 tables (`users`, `conversations`, `messages`, `attachments`, `jobs`, `decision_log`, `events`, `site_icons`), single-user dev auth placeholder. |
| **Jobs & Turns** | `app/jobs.py`, `app/turns.py`, `app/context.py`, `app/titles.py` | Detached job execution with `Last-Event-ID` SSE replay, atomic per-conversation locking (`active_job_id`), exact token budgeting, rolling summarization, post-reply titling. |
| **LLM & Vision** | `app/llm.py`, `app/vision.py`, `app/attachments.py` | Single gateway to `llama-server` (streaming, JSON-schema completions, tool calls, exact `/apply-template` + `/tokenize` counting), 32×32 patch image token math, upload sanitization. |
| **Orchestrator & Agents** | `app/agents/orchestrator.py`, `app/agents/base.py`, `app/agents/steps.py`, `app/agents/*`, `app/tools/*` | Schema-constrained decision loop (`MAX_DECISIONS = 3`), fixed agents (`services_agent`, `vision_agent`) and model-loop agents (`github_agent`, `web_search_agent`), plus the standalone Playground pipeline prototype. |
| **Observability & MCP** | `app/event_log.py`, `app/monitor.py`, `app/observability.py`, `app/stages.py`, `app/mcp/*` | Non-blocking batched DB event writer (`uuid7`), live SSE Monitor, pure stage-timeline reconstruction, stateless read-only MCP server. |

---

## 3. Core Invariants & Strengths

### Async database hygiene
- All ORM relationships use `lazy="raise"`, and `Attachment.image` uses `deferred_raiseload=True` (`app/models.py`), preventing implicit queries or accidental blob loads.
- Streaming and long-running paths open short-lived sessions via `get_sessionmaker()` so no connection is held across LLM streams.
- Single-flight per conversation is enforced atomically in SQL (`UPDATE conversations ... WHERE active_job_id IS NULL`) in `app/jobs.py`.
- Deterministic Alembic constraint/index naming conventions live on `Base.metadata`.

### Failure isolation & recovery
- **Partial replies:** `app/turns.py` shields partial saves (`asyncio.shield`) with `messages.stopped = true` on cancel, timeout, model error, or shutdown.
- **Non-blocking telemetry:** `app/steps.py` and `app/event_log.py` cap DB writes at 5s and swallow write failures so observability never breaks a chat reply.
- **Graceful orchestration:** If a decision call fails or an agent errors, `gather_evidence` returns what it has and the final reply still runs.
- **Crash recovery:** `jobs.fail_orphaned_jobs()` runs at startup to mark stale `running` rows as `error` and clear `conversations.active_job_id`.
- **Middleware:** `RequestContextMiddleware` is pure ASGI (avoiding `BaseHTTPMiddleware` streaming buffering) and propagates `request_id` / `user_id` via `ContextVar` into detached job tasks.

### Security fundamentals
- **SSRF guard (`app/tools/web/guard.py`, `fetch.py`):** Resolves DNS, rejects non-global / Tailscale (`100.64.0.0/10`) / IPv4-mapped IPv6 addresses, pins the connected IP with `sni_hostname` + `Host` header, and re-checks every redirect manually.
- **Upload hardening (`app/attachments.py`):** Checks image format from bytes (never filename/header), enforces a 50 MP decompression-bomb cap before decoding, strips EXIF/metadata, and serves with `X-Content-Type-Options: nosniff`.
- **Path & secret hygiene:** `app/config.py` refuses blank or `changeme` secrets with `hide_input_in_errors=True`; `app/tools/github/client.py` (`url_part`) percent-encodes segments and blocks `.` / `..`.
- **MCP read-only gate (`app/mcp/adapter.py`):** `build_server()` refuses to register any tool with `mutating=True`.

### Prompt-cache awareness
- Decision instructions and gathered evidence are appended at the *end* of the latest user message (`app/agents/orchestrator.py`), maximizing KV cache reuse between decision calls and the streamed reply.
- Context summarization uses hysteresis (`summary_trigger = 0.75` → `summary_target = 0.45`) so prefixes remain stable across turns.

---

## 4. Prototype Note: Playground & `coding_agent`

The Playground endpoint (`app/api/playground.py`) and its generate → build → run → repair pipeline (`app/agents/playground_pipeline.py`, `app/agents/file_blocks.py`, `app/tools/workspace.py`) are currently a **prototype** and intentionally stay lightweight rather than integrating with the full chat-turn machinery. If/when Playground graduates past prototype status, align it with the core backend:

- **Stream error handling & headers:** Validate `body.files` paths before starting the HTTP 200 SSE stream (currently a bad path raises `ValueError` inside `VirtualWorkspace` mid-stream), and add `Cache-Control: no-cache` / `X-Accel-Buffering: no`.
- **Shared abstractions & telemetry:** Route through `app/tools/base.py` (or record `llm.call` / `tool.call` via `app/event_log.py`) and the pipeline has unit tests (`tests/test_file_blocks.py`, `tests/test_playground_pipeline.py`) and a real-model eval (`scripts/playground_eval.py`).
- **Deployment decoupling:** `check_build()` and `run_check()` spawn `node` against `frontend/scripts/check-playground-build.mjs` and `run-playground.mjs` (headless Chromium via Playwright) with `cwd=REPO_ROOT / "frontend"`. Separate backend/frontend containers on central will need Node, esbuild, Playwright and Chromium in the backend image, or a dedicated check service.

---

## 5. Known Debt & Pre-Phase 6 Items

Most items below are already tracked in [Bugs and Issues](Bugs%20and%20Issues.md):

- **HTTP client lifecycle (B11, B22):** `llm.py` opens a fresh `httpx.AsyncClient` on every `/apply-template`, `/tokenize`, and `/props` call (including inside loops in `context.py` and `orchestrator.py`), and `GET /api/model` calls `/props` twice in parallel. Singleton clients (`llm.get_client()`, `github/client.py`) are also not explicitly closed in `main.py`'s `lifespan`.
- **Import-time settings (B12):** `app/agents/github.py` and `app/agents/orchestrator.py` call `get_settings()` at import time, coupling `app.agents` imports to a valid `.env.local`.
- **Test coverage gaps (B15):** Strong unit tests exist for pure logic and tools, but `app/api/*` routes, `turns.py`, `jobs.py`, `context.py` summarization, lack automated coverage.
- **Pre-Phase 6 auth & deployment:** Single-user dev auth in `app/auth.py` (`is_admin()` always returns `True`), no auth middleware on `/api/mcp` yet, and localhost-only CORS (`app/main.py`) and MCP `allowed_hosts`/`allowed_origins` (`app/mcp/__init__.py`).
