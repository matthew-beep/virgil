# Virgil Rebuild Roadmap

Dec 9, 2026 · @Matthew Herradura

Build-order roadmap for the Virgil rebuild: the agent framework (`agents` repo) as the spine, athena's persistence and RAG migrated in as the data layer. Companion to [Virgil Agentic Architecture — Consolidated Design](Virgil%20Agentic%20Architecture%20%E2%80%94%20Consolidated%20Design.md), which has the full design detail; this doc is the execution order, what's actually built, and the exit criteria. First written Sep 22, 2026; rewritten Dec 1, 2026 to match the code, since a lot was built out of the original order. Reordered Dec 8, 2026: a minimal Pages slice, then RAG, then images and files now come ahead of the deploy and login (see Next).

**Phase numbers are unchanged** from the Sep 22 plan, because specs refer to them ("Phase 6", "Phase 1b"). What changed is the order: Phases 3 and 4 were started before Phase 2, and several tracks that weren't on the plan (the Monitor and Home, the MCP server, Image Chat) were built alongside. Phase 6 is now split into 6a (users and roles, no login) and 6b (login).

## Where Things Stand (Dec 9, 2026)

| Phase / track | State | Spec |
|---|---|---|
| 0 — Dev environment | Done for dev. Open: embed server, LAN/UFW checks, llama-server Baseline "Change now" config (key enforced Dec 6) | [Dev Machine Setup](../ops/Dev%20Machine%20Setup.md), [LLM Server Baseline](../ops/LLM%20Server%20Baseline.md) |
| 0 — Deployment | Not started. Virgil runs only on dev machines | [Deployment](../ops/Deployment.md) (stub) |
| 1a, 1b, 1c — Chat, jobs, decision log | Done (Oct 9 – Nov 4) | [Conversations and Chat](../specs/Conversations%20and%20Chat.md), [Job Execution](../specs/Job%20Execution.md), [Orchestrator](../specs/Orchestrator.md), [Event Log](../specs/Event%20Log.md) |
| 2 — Ingestion and search (RAG) | Not started. Starts with shared foundations F1–F3; its decisions are still open | [RAG](../specs/RAG.md), [Image Chat](../specs/Image%20Chat.md) §9 |
| 3 — Live tools and agents | Partly: four agents built (`services`, `github`, `web_search`, `vision`); no infrastructure tools on central | [Agent Loop](../specs/Agent%20Loop.md), [agents/](../specs/agents/README.md) |
| 4 — Multi-round loop | Partly: the loop runs agents up to 3 decisions; no Blocked states, no approval | [Agent Loop](../specs/Agent%20Loop.md) |
| 5 — Topology | Not started | — |
| 6a — Users and roles | Specced, nothing built. Next step 7, ahead of the Library, which needs to know whose files are whose | [Users](../specs/Users.md) |
| 6b — Login | After the first deploy (Then: Security and Accounts). Not specced | — |
| 7 — Context compiler | Partly: evidence placement and summarization exist | [Conversations and Chat](../specs/Conversations%20and%20Chat.md) |
| 8 — Evaluation | Routing check (`decision_test`) and model-swap eval harness (`evals/model_swap/`) | [Qwen4 Evaluation](../ops/Qwen4%20Evaluation.md) |
| Monitor, Home, `/logs` | Done (Nov 21 – Dec 1) | [Monitor](../specs/Monitor.md) |
| MCP Server | Step 1 of 6 | [MCP Server](../specs/MCP%20Server.md) |
| Image Chat | Done, steps 1–5 (Dec 6). Captions and image search move to Phase 2 | [Image Chat](../specs/Image%20Chat.md) |
| Playground | Done, v1 & v2 offline previews (Dec 9) and v2.5 multi-file `coding_agent` loop (Dec 10); known gaps in §12.5; v3 planned: saved versioned `artifacts` & split-pane stage | [Playground](../specs/Playground.md) |
| **Core model** (objects, the chat-and-stage shell) | **Next step 3.** Draft (Dec 19), nothing built | [Core Model](../specs/Core%20Model.md) |
| Pages (living topics) | Last slice of Next step 3. Vision + architecture draft (Dec 9–10): persistent side chat widget with `ui_action` steering, hybrid typed primitives + saved artifacts | [Pages](../specs/Pages.md) |
| Library (images and files) | Next step 8. Design pass not done | [Library Service](../specs/Library%20Service.md) |
| Connectors, Errands, Observability Agent | Specced; Connectors step 1 only | [Connectors](../specs/Connectors.md), [Errands](../specs/Errands.md), [Observability Agent](../specs/agents/Observability%20Agent.md) |
| Tasks (productivity) | Phase A1, a task list over MCP, is specced and next to build (Dec 15). A2–D are a concept, not on the near-term track | [Tasks](../specs/Tasks.md), [handoff](../specs/tasks-handoff.md), [Projects](../specs/Projects.md) |

## Next: Pages, RAG, Images and Files

The near-term order (reordered Dec 8, updated Dec 9, 2026). Each step lists what it waits on.

| # | Step | Waits on | Where |
|---|---|---|---|
| 1 | ~~**Fix now, the small part**~~ (done Dec 6): the llama-server key (#1) and no `changeme` (#11) | Done | [Security Cleanup](../ops/Security%20Cleanup.md), Fix now below |
| 2 | ~~**Image Chat step 5**~~ (done Dec 6): `vision_agent` with `look_at_image` + lightbox notes | Done | [Image Chat](../specs/Image%20Chat.md), Image Chat track below |
| 3 | **Core model**, in four slices: the chat-and-stage shell with tasks, code workspaces with `coding_agent`, diagrams, then pages (living topics, behind their evaluation gate) | Its defaults confirmed (§8) | [Core Model](../specs/Core%20Model.md) §7, [Pages](../specs/Pages.md), [Diagrams](../specs/Diagrams.md) |
| 4 | **Phase 2 foundations** F1–F3: background jobs behind a chat-first queue, the embed server and model, Postgres and Qdrant kept in step on delete | The embed server back on central | Phase 2 below |
| 5 | **`search_docs`** (RAG): documents in, hybrid search as a `docs_agent` | Step 4; Decisions to Lock First | [RAG](../specs/RAG.md), Phase 2 below |
| 6 | **Chat image captions and image search** | Step 4 (F1, F2) | [Image Chat](../specs/Image%20Chat.md) §9 |
| 7 | **Users, steps 1–5** (6a): roles, dev user switch, isolation tests, agent audience, `require_admin` | Nothing; can run earlier, alongside any step | [Users](../specs/Users.md) §10, Phase 6a below |
| 8 | **Library**: design pass, then Immich and Seafile indexed through one `index_document()`, `search_library`, a Files view | Steps 4–7; Immich's own auth | [Library Service](../specs/Library%20Service.md) |
| 9 | **Security and Accounts**, the rest: LAN check, Postgres app role, first deploy, login, MCP stage 2 | Per the table below | Then: Security and Accounts |

**Why this order.** Step 1 is an hour and closes a confirmed hole, so it doesn't wait. Step 2 finishes in-flight work. Step 3 is the product's core idea and needs nothing else, so it comes before the data layer. Within it the shell comes first because everything else opens on it, and pages come last because they arrange the rest. RAG's foundations are shared by documents, chat images and the library ([Image Chat](../specs/Image%20Chat.md) §9), so they're built once (step 4) and used three times (steps 5, 6 and 8). The library is the first feature with another person's data in it, so users and roles (step 7) come first. Deploy and login wait: until then Virgil stays on the tailnet and runs from dev machines.

**Portfolio checkpoints.** The Virgil case study ships in two passes: v1 after step 2, on what's already built (the agent loop, decision log and trace, the local model numbers in [LLM Server Baseline](../ops/LLM%20Server%20Baseline.md)); v2 after step 3, leading with pages.

MCP steps 2–5 wait until after step 9, except MCP step 2 (per-user API tokens, made by a script; Dec 18), which the task list needs and is being built with it.

## Then: Security and Accounts

The rest of the original near-term track, in this order. Fix now #1 and #11 moved to Next step 1, and Users steps 1–5 to Next step 7; they're kept here so the order and the exit criteria stay in one place.

| # | Step | Waits on | Where |
|---|---|---|---|
| 1 | **Fix now**: llama-server key, LAN exposure check, Postgres app role, no `changeme` | Nothing | [Security Cleanup](../ops/Security%20Cleanup.md) #1, #2, #9, #10, #11 |
| 2 | **Users, steps 1–5**: roles, dev user switch, isolation tests, agent audience, `require_admin` | Nothing; can run alongside 1 | [Users](../specs/Users.md) §10, Phase 6a below |
| 3 | **First deploy** to central, with a separate dev database | Step 1; step 2's production guard on `DEV_USER_SWITCH` | [Deployment](../ops/Deployment.md), Phase 0 below |
| 4 | **Login** (Phase 6b): spec it, then build it | Step 3 gives the stable HTTPS hostname passkeys need | Phase 6b below |
| 5 | **MCP stage 2**: making and revoking tokens in Settings (the tokens themselves came early, by script, Dec 18) | Step 4 | [MCP Server](../specs/MCP%20Server.md) §6, §8 |

**Why this order.** Step 1 closes a confirmed hole (the model answers anyone on the tailnet, with or without a key). Step 2 needs no login and turns the isolation tests into something that runs today. The deploy comes before login because Tailscale Serve on central gives Virgil the HTTPS `*.ts.net` hostname that passkeys need, and because either login option assumes the backend is reached through Serve. Per-user MCP tokens need real users to belong to.

### 1. Fix now

From [Security Cleanup](../ops/Security%20Cleanup.md). Key enforcement (#1) and `changeme`/blank-secret refusal (#11) landed Dec 6, 2026; LAN check, Postgres app role, and the remaining Baseline "Change now" flags remain.

- [ ] **#1 llama-server key.** Key part done Dec 6, 2026: `LLAMA_API_KEY` in a mode-600 `.env` on central, the same value in the Mac's `.env.local`, wrong/no key gets 401 on `/props` and chat (see Security Cleanup #1). Still to do: the rest of [LLM Server Baseline](../ops/LLM%20Server%20Baseline.md) "Change now" (`-c 32768`, `-ub 1024`, `-fa on`), keeping mmproj for Image Chat
- [ ] **#2 / #10 LAN exposure.** The compose port is already bound to the Tailscale IP ([LLM Server Baseline](../ops/LLM%20Server%20Baseline.md) "Initial State"), so `--host 0.0.0.0` inside the container likely isn't reachable from the LAN. Verify rather than change: from a LAN-only device (phone with Tailscale off, on home Wi-Fi), 5432, 6333, 8081, 8083 and 8084 on central's LAN IP all refuse
- [ ] **#9 Postgres app role.** A `virgil` role owning only the `virgil` database (and `virgil_dev`, step 3), used by `DATABASE_URL`; the superuser kept for admin and, if needed, migrations
- [x] **#11 `changeme`.** Done Dec 6, 2026. Templates (`.env.example`, `.env.local.example`) get empty values; the backend refuses to start if a secret equals `changeme`
- [x] **#12 Pinned backend dependencies**: done Nov 30, 2026 (`ac26333`, Bugs and Issues B6)
- [ ] **#13 SSH host key** for central verified and trusted on the Mac, before `deploy.sh` depends on `ssh central`

**Exit criteria**: a wrong-key request to llama-server is 401; nothing on central answers from the LAN; the app connects as a non-superuser; a `changeme` secret stops startup.

## Decisions to Lock First

Still open. All four are Phase 2 (RAG) decisions and block nothing on the near-term track. [RAG](../specs/RAG.md) §4 holds the current thinking on each.

- [ ] **Keyword search** (was "BM25 approach"). Reframed in RAG §4.1: athena had already moved to `pg_search`, and central's Postgres is plain PostgreSQL 16 without it. Leaning: add `pg_search` to central's Postgres, after a backup and a tested path. Alternatives: built-in full-text search, or `rank-bm25` in the backend
- [ ] **Document scoping**: `search_docs(query, document_ids=...)` or a conversation setting. RAG §4.3 leans toward searching everything by default, with attached documents narrowing it
- [ ] **Scope drop**: quizzes, SM-2, the concept graph and `collections` (RAG §4.4)
- [ ] **Embedding model**: chosen on recall@5 over ~30 real query → chunk pairs with hybrid search; that set seeds Phase 8's retrieval eval. Store `embedding_model` per chunk; one config module for model, chunk size and prefixes (RAG §4.2)

Decided elsewhere since Sep 22, and no longer open: the orchestrator calls agents and agents call tools (Orchestrator §7.5 settled as option B in [Agent Loop](../specs/Agent%20Loop.md) §3.1); tools are a plain registry list, no `@tool` decorator yet (Agent Loop §3.4); web search uses self-hosted SearXNG ([Web Search Agent](../specs/agents/Web%20Search%20Agent.md) §3).

## Phase 0 — Dev Environment & Deployment

**Status (Dec 1, 2026)**: the dev side has been done since Sep 28. Deployment hasn't started; it's step 3 of the near-term track.

**State lives only on the server:**

- [x] Postgres + Qdrant via Docker Compose on central, ports bound to the Tailscale IP (`~/homelab/virgil/docker-compose.yml`)
- [x] `llm` llama-server in its own compose file (`~/homelab/llama-server`), Qwen3.6-35B-A3B Q4\_K\_M, `-ngl 99 --n-cpu-moe 20`, port bound to the Tailscale IP. API key enforced since Dec 6, 2026 (`LLAMA_API_KEY` in its `.env`; Fix now #1)
- [ ] `embed` llama-server on 8083 (`--embedding -ngl 0`). It was up once and hasn't come back since central froze on Oct 15 ([Central Idle Freeze](../ops/Central%20Idle%20Freeze.md)); it also needs to start on boot. Needed only for Phase 2
- [x] SearXNG on 8084, bound to the Tailscale IP (Nov 9, for the web search agent)
- [ ] UFW and LAN checks for every Virgil port: Fix now #2 / #10
- [ ] Model benchmark, partly done: the measurements and capability checks in [LLM Server Baseline](../ops/LLM%20Server%20Baseline.md) are done, including thinking + JSON schema in one call. The "Change now" config (32k context) isn't applied, and the sweeps in [llama-server Tuning Tests](../ops/llama-server%20Tuning%20Tests.md) wait for real long agent prompts

**Code runs on dev machines:**

- [x] Private `virgil` repo; `.gitignore` covers `.env` and `.env.local`; `.env.example` and `.env.local.example` templates
- [x] `.env.local` points at central's Tailscale IP; the server's `.env` will use Docker service names
- [x] `fastapi dev` and `npm run dev` against central's Postgres, Qdrant and llama-server over Tailscale

**Deployment** (manual on purpose; detail to be written in [Deployment](../ops/Deployment.md)):

- [ ] Dockerfiles for backend and frontend; Virgil's own `docker-compose.yml` on central, separate from Immich and Seafile
- [ ] One origin behind a reverse proxy (`/` → Next, `/api` → FastAPI), so the hardcoded `localhost:3000` CORS goes away rather than becoming `*` ([Security Cleanup](../ops/Security%20Cleanup.md) #6)
- [ ] Tailscale Serve in front, for HTTPS on the tailnet. No Funnel, tunnel or port forwarding until Phase 6 is done (Security Cleanup #4)
- [ ] **A `virgil_dev` database** on the same Postgres, with `.env.local` pointed at it, before the first deploy. Required: `jobs.fail_orphaned_jobs()` assumes it's the only backend, so a dev backend on the shared database fails the server's running jobs on every start and `--reload` (Deployment, [Migration Process and Schema](../specs/Migration%20Process%20and%20Schema.md) §8)
- [ ] How dev gets its data (empty, a prod copy refreshed by hand, or a seed script; prod → dev only), and migrations run on dev first, then by `deploy.sh` on prod
- [ ] `deploy.sh`: `git pull && docker compose up -d --build && docker compose exec backend alembic upgrade head`
- [ ] llama-server for the server: `-m /path/to/file.gguf` instead of `-hf`, and the image pinned to a build tag ([LLM Server Baseline](../ops/LLM%20Server%20Baseline.md) "When Virgil moves onto the server")
- [ ] MCP on central: the tailnet host in the DNS-rebinding allow-list (`app/mcp/__init__.py`), a token made on central with `app.scripts.api_tokens` ([MCP Server](../specs/MCP%20Server.md) §9 step 6)
- [ ] CI/CD: deliberately deferred (Later / Parallel)

**Exit criteria**: dev exit met Sep 28, 2026 (`GET /health` round-trips central's Postgres and Qdrant). Deploy exit: Virgil runs on central behind Tailscale Serve, reachable from a laptop off the home LAN; a dev backend on `virgil_dev` doesn't touch the server's jobs; `deploy.sh` applies a new migration.

## Phase 1 — Chat Skeleton, No Tools

**Status (Dec 1, 2026)**: done. Design: [Conversations and Chat](../specs/Conversations%20and%20Chat.md), [Job Execution](../specs/Job%20Execution.md), [Orchestrator](../specs/Orchestrator.md), [Event Log](../specs/Event%20Log.md), [Migration Process and Schema](../specs/Migration%20Process%20and%20Schema.md); tables in [database.md](../schema/database.md).

### 1a — Persistence

- [x] `users`, `conversations`, `messages` from athena, SQLAlchemy + Alembic (`6268a37a4297`); `messages.stopped` (`a720494dcd34`)
- [x] Single CLI-created dev user (`app/scripts/create_user.py`, `DEV_USERNAME`); no real auth (Phase 6)
- [x] All routes under `/api`; `POST /api/chat` with server-side history; conversation list, `/c/new`, `/c/{id}`, stop. Frontend layering per [Frontend Architecture](../specs/Frontend%20Architecture.md)
- Skipped: the architecture doc's folder layout. `app/` grew `agents/`, `tools/` and `mcp/` as they were needed

**Exit check**: reload and the conversation is still there. **Passed Oct 9, 2026.**

### 1b — Jobs, Stop & Context Budget

- [x] **1.** Request-context middleware: `request_id`, `X-Request-ID`, ids on every log line
- [x] **2.** Replies as jobs: `jobs` table (`c150f719b7bc`), `conversations.active_job_id`, in-process registry, one active job per conversation (409), deadline and startup cleanup
- [x] **3.** `GET /api/jobs/{id}/stream` over SSE with resume by log position; `streamJob` in `lib/api`
- [x] **4.** Explicit stop (`POST /api/jobs/{id}/cancel`), partial save, regenerate an unanswered question
- [x] **5.** `messages.truncated` (`6367dc339518`); no `max_tokens`, the prompt kept under `summary_trigger` × `n_ctx`
- [x] **6.** Summarization (`f0173be6570f`), drop-oldest fallback, 413 for a message too long to fit
- [x] **7.** Event log: `events` table (`6eeb09fb7d34`), `record_event` and one batch writer, `GET /api/events`

**Exit check**: closing the tab mid-reply and stop + reload passed by hand (Nov 1, 2026). The restart and summarization checks were skipped, not passed; left to normal use and the event log.

### 1c — Orchestrator & Decision Log

- [x] Decision call on the real model (Qwen3.6, non-thinking) through the `openai` SDK with a custom `base_url`, inside the job (`app/llm.py`, `app/agents/orchestrator.py`)
- [x] Part 1: the form shown under the reply (Nov 2)
- [x] Part 2: `decision_log` (`8f004f47bf34`), one row per step; read back into conversations on reload (Nov 4)

**Exit criteria**: met Nov 3–4, 2026. A message round-trips the loop and leaves a real `decision_log` row; a failed decision call doesn't cost the reply.

## Phase 2 — Ingestion and Search: `search_docs` first

Design: [RAG](../specs/RAG.md), [Image Chat](../specs/Image%20Chat.md) §9. **Status (Dec 8, 2026)**: not started. Moved behind the agent loop on Nov 4, 2026 ([Agent Loop](../specs/Agent%20Loop.md) §1). Now Next steps 4–6, after the Pages slice and ahead of the security and accounts track. Needs the embed server back (Phase 0) and the decisions above.

Reframed Dec 2, 2026: documents, chat images and the library all follow one shape (ingest once as a background job → text in Postgres, vectors in Qdrant → a tool finds it → look at the original). So this phase starts with what they share, and documents are its first consumer, not its only one.

**Phase 2 foundations** (first, in this order):

- [ ] **F1. Background jobs that don't hold a conversation**, behind a "chat first" queue in front of llama-server's single slot. Captions, ingestion and library batches all compete with chat for one GPU ([Job Execution](../specs/Job%20Execution.md) §10, [Central Idle Freeze](../ops/Central%20Idle%20Freeze.md))
- [ ] **F2. Embed server and embedding model**: the first two items below
- [ ] **F3. Postgres and Qdrant kept in step on delete** (RAG §8), decided once for documents, chat images and the library
- F4. `app/vision.py` (`image_tokens`, `look_at_image`, `describe_image`) comes from Image Chat; nothing to do here

**Built on them**: chat image captions as a background job (needs only F1, so it can come first) → the `search_docs` items below → embedding chat image captions with the same model and code → the Library (Later / Parallel Tracks).

**`search_docs`:**

- [ ] Bring back the embed server, starting on boot
- [ ] Settle keyword search, scoping and the scope drop (Decisions to Lock First)
- [ ] `documents`, `document_chunks` models and migration; Qdrant collection with point id = `document_chunks.id`, content in Postgres
- [ ] Ingestion as a Virgil job (replaces athena's Celery task), with a placeholder embedding model on a few real documents
- [ ] Embedding evaluation; lock the model, re-embed if it changes
- [ ] `search_docs` (athena's RRF fusion, rewritten for SQLAlchemy and `/v1/embeddings`), `provenance="documented"`, behind a `docs_agent`
- [ ] Upload and document screens
- [ ] A separate dev collection in Qdrant ([Deployment](../ops/Deployment.md))

**Exit criteria**: a knowledge question resolves via one `search_docs` call, tagged `documented`, with a `decision_log` row showing the call.

## Phase 3 — Live Tools and Agents

Design: [Agent Loop](../specs/Agent%20Loop.md), [agents/](../specs/agents/README.md). Started ahead of Phase 2 (Nov 4, 2026) to prove the loop without RAG. The orchestrator now calls **agents** and each agent calls its own **tools**, not the flat tool list this phase first described.

**Status (Dec 1, 2026)**: three agents built, but not the infrastructure tools this phase was about. The backend runs on the Mac, so host and container tools need a source on central, and that choice is open (Agent Loop §7).

- [x] `app/tools/` (`Tool`, `ToolResult`, `run_tool`, the registry) and `app/agents/` (`Agent`, `run_agent`), Nov 6
- [x] `services_agent` (fixed) with `get_service_health`: Virgil's own model server, Postgres and Qdrant. Slice 1
- [x] `github_agent` (model loop, native tool calling), eight read-only GitHub tools, code cited rather than quoted, Nov 8. Slice 2. [GitHub Agent](../specs/agents/GitHub%20Agent.md)
- [x] `web_search_agent` (model loop) with `web_search` (SearXNG) and `fetch_page` (with the homelab guard), numbered and checked citations, site icons, Nov 9–22. [Web Search Agent](../specs/agents/Web%20Search%20Agent.md). Still to do: a real chat checking the Sources list, and the decision test re-run
- [x] Every tool declares `mutating` and `provenance` (`observed` / `documented` / `web`); only checked in a test so far (Bugs and Issues B14)
- [ ] Source on central for container and host data (Agent Loop §7: socket proxy, Glances, or a small service of our own)
- [ ] `infra_agent`: `get_service_status`, `get_container_stats`, `get_host_metrics`, `get_gpu_metrics`, all `observed`, read-only. Slice 3
- [ ] Status of the household's services (Immich, Seafile, Jellyfin) as up or down for every user, apart from `infra_agent`'s internals ([Users](../specs/Users.md) §5, §11)

**Exit criteria**: "is Immich running" and "what's using the most RAM" both resolve via live tool calls, tagged `observed`, never touching Qdrant. Not met: today only Virgil's own services can be checked.

## Phase 4 — Multi-Round Planner Loop

**Status (Dec 1, 2026)**: the loop exists and is used, in a simpler form than planned ([Agent Loop](../specs/Agent%20Loop.md) §4.3). What's built and what isn't:

- [x] `decision_log` holds one row per step (decision or tool), sharing `job_id` with a `round` order and `kind` / `agent` in the JSON. No migration needed (Agent Loop §3.6)
- [x] Agents chained across decisions, each seeing the evidence so far; evidence appended to the latest message to keep the prompt cache
- [x] A cap: 3 orchestrator decisions per turn, 6 steps per model-loop agent; the reply is told the work is incomplete
- [x] `ask_user` reaches the reply, which asks for what's unknown (Bugs and Issues B8)
- [x] The trace: steps streamed as `tool_call` events and nested by agent, and read back from saved rows
- [ ] Thinking mode for decisions after the first
- [ ] Several agents from one decision, run in parallel (Agent Loop §6.1)
- [ ] No-progress detection on `known` / `unknown`, and the `Blocked` states
- [ ] `final_outcome`: `resolved` / `blocked_cap` / `blocked_stalled` / `blocked_token_budget` / `action_pending`
- [ ] `mutating: true` tools: propose → approve → act → verify, with `audit.*` rows. The check runs inside the agent, which pauses a nested loop (Orchestrator §9). No mutating tool exists yet
- [ ] Investigation playbooks as starting hypotheses

**Exit criteria**: a multi-tool investigation runs 2+ decisions, resolves or blocks correctly, and every step is a distinct `decision_log` row. Partly met: chained turns work, but there's no blocking logic and no infrastructure tools to investigate with.

## Phase 5 — Topology & Graph Tools

**Status (Dec 1, 2026)**: not started. Whether topology is its own agent or a file handed to `infra_agent` is open (Agent Loop §9).

- [ ] `config/services.yaml`: name, `depends_on`, `uses`, `part_of` for the ~6–8 real services
- [ ] `get_relationships(entity)`, `find_dependency_path(source, target)` reading the YAML, `documented` provenance

**Exit criteria**: "what would restarting Postgres affect" resolves via `find_dependency_path`, no graph database.

## Phase 6 — Users, Login and Trust

The original Stage B, resumed. Split in two: 6a needs no login and can be built now; 6b is login itself. Who the users are was decided Nov 17, 2026: household members and others who already reach the homelab over the tailnet, never a public signup ([Users](../specs/Users.md) §3).

### 6a — Users and roles (no login)

Design: [Users](../specs/Users.md). **Status (Dec 1, 2026)**: nothing built. `app/auth.py`'s `current_user_id` returns the dev user, and `is_admin` returns true for everyone.

- [ ] **1.** `users.role` (`admin` / `member`, CHECK) and `users.display_name`, migration; the owner set to admin; `--role` on `create_user.py`
- [ ] **2.** `DEV_USER_SWITCH` with the `X-Dev-User` header, and an `ENVIRONMENT` setting that refuses to start with the switch on in production
- [ ] **3.** `tests/test_isolation.py` with a second dev user: conversations, jobs, chat, events, decision rows (Users §8). Stays as the Phase 6 gate
- [ ] **4.** `audience` on each agent; the decision schema and `AGENT_LIST` built per turn (they're built at import today); `run_agent` checks again
- [ ] **5.** `require_admin`, first on `include_unowned` (Bugs and Issues B10), raising 404
- [ ] **6.** Measure two turns at once against llama-server's single slot (Users §7). Not needed before login, but before a second person uses it

**Exit criteria**: as user B, every row in Users §8 that exists today is 404 or filtered; removing one endpoint's user filter makes the tests fail; a member's decision schema has no admin-only agent.

### 6b — Login

**Status (Dec 1, 2026)**: not specced. Write the spec first. Phase 6 replaces only the body of `current_user_id` (Users §9); endpoints, jobs and events don't change.

The first decision in the spec:

| Option | How | For | Against |
|---|---|---|---|
| **Tailscale identity** | Tailscale Serve adds `Tailscale-User-Login` (and name) headers to requests from tailnet users; `current_user_id` maps the login to a `users` row | No passwords, sessions or login page; matches "on the tailnet is the bar" (Users §3) | Only as safe as "the backend is reachable only through Serve"; ties identity to Tailscale accounts; nothing for clients that don't come through Serve (MCP from scripts, a later public stage) |
| **Own login** | Passkeys (WebAuthn) with TOTP as fallback; server-side sessions, the session id in an `HttpOnly`, `Secure` cookie and stored hashed | Independent of the network path; what the original Stage B planned; works for a later public stage | More to build; passkeys need HTTPS and a stable hostname, such as the `*.ts.net` name Serve gives after the first deploy |

Either way:

- [ ] Accounts created only from the CLI on central (already true; `--role` from 6a)
- [ ] `devices` and `sessions` tables (or their equivalent for the chosen option), wired into the request-context middleware
- [ ] Rate limits per user, and a bare public `/health` with the detail behind auth ([Security Cleanup](../ops/Security%20Cleanup.md) #5, #7)
- [ ] `audit.*` rows for `login_success`, `login_failure`, `new_device`, `session_created`, `session_revoked` (Phase 4's approval rows join them later)
- [ ] New-device login alert, within a minute
- [ ] Postgres RLS on `conversations`, `messages`, `jobs`, `decision_log` and later `documents`, as a second line behind the query filters. Not yet checked against the app connecting as one role (Fix now #9)

Not this: the old line "Replace `core/security.py` (JWT + bcrypt)" referred to athena's code. Virgil has no `core/security.py` and no JWT or passwords; there's nothing to replace, only `current_user_id` to fill in.

**Exit criteria** (from the original Stage B): accounts only creatable via the CLI; cross-user isolation tests pass (6a step 3, now against real sessions); a new-device login alerts within a minute.

**After 6b**: MCP stage 2, a Settings page for the per-user tokens that already exist (made by script since Dec 18) ([MCP Server](../specs/MCP%20Server.md) §6, §8); per-user [Connectors](../specs/Connectors.md) (steps 2–5), which lets `github_agent` move from admin-only to everyone (Users §5); and [Errands](../specs/Errands.md), which run as their owner.

## Phase 7 — Context Compiler & Provenance

**Status (Dec 1, 2026)**: pieces exist; the compiler as a whole doesn't.

- [x] Rolling conversation summary (moved to 1b step 6)
- [x] Agent evidence appended after the history, so llama-server's prompt cache survives (Agent Loop §4.1 step 5); tool results trimmed to 9,000 characters per result
- [ ] Context compiler: conversation, accumulated evidence and `known` / `unknown`, trimmed to a token budget; evidence budget as a third `Blocked` trigger
- [ ] Synthesis thinking-mode heuristic, checked against real latency and quality
- [ ] Provenance tags carried through to the reply and the trace (tools declare it; nothing shows it yet)
- [ ] `search_decision_log` / `search_previous_incidents`. The [Observability Agent](../specs/agents/Observability%20Agent.md)'s `recent_turns` and `turn_timeline` cover part of this

**Exit criteria**: a `decision_log` entry for any real turn shows a clean trail of provenance-tagged evidence from request to answer.

## Phase 8 — Evaluation Harness

**Status (Dec 1, 2026)**: `app/scripts/decision_test.py` runs routing checks against the live model (Nov 9); the GitHub and web search agents were tuned with it. The 51-case set from GitHub Agent §8 isn't saved in the repo (Bugs and Issues B15).

- [ ] Test-set scenarios per the architecture doc ("Immich is slow", "why is my GPU at 100%"), with expected avenues
- [ ] Measures: tool selection, retrieval relevance, unnecessary calls, missing evidence, unsupported conclusions, action safety, final-answer accuracy
- [ ] `user_feedback` on `decision_log` (thumbs up / down)

**Exit criteria**: agent quality is measured, not just felt.

## Tracks Outside the Phases

Built or planned alongside the phases rather than inside one.

### Monitor, Home and `/logs` — done

Design: [Monitor](../specs/Monitor.md), [Event Log](../specs/Event%20Log.md). Covers what the old "Jobs dashboard / running indicators" item asked for.

- [x] Steps 0–6 (Nov 21–22): sidebar running indicator, the hub and `/api/monitor/stream`, events and steps live, `app/observability.py` with `GET /api/jobs` and `/api/jobs/{id}/timeline`, the server log file (`backend/logs/server.jsonl`), the Server card and sheet
- [x] Job view (Nov 29): a turn's stages (`app/stages.py`), the job page `/jobs/{id}`
- [x] Home as an activity inbox, H1–H5 (Nov 29–30): Issues, the Details panel, conversation rows, `/logs`
- [x] H6, the seen marker (Dec 1): `jobs.seen_at` (`3e48e38f0697`), unseen turns on Home and in the sidebar
- [ ] Step 7: the [Observability Agent](../specs/agents/Observability%20Agent.md). Its tools are MCP step 3, so they're built once for both
- [ ] Later: agent stats, the agent characters, a time picker; "Load earlier" on `/logs` (admin-only)

### MCP Server — in progress

Design: [MCP Server](../specs/MCP%20Server.md). Lets Claude Code use Virgil's tools. Tailnet-only.

- [x] Step 1 (Dec 1): `app/mcp/`, the `Tool` adapter, `get_service_health` at `/api/mcp`
- [ ] Step 2: per-user API tokens (`api_tokens`, a script, `McpAuth`), `mcp.call` / `mcp.rejected` events. Changed Dec 18 from a single `MCP_TOKEN`
- [ ] Step 3: the log tools (`recent_turns`, `turn_timeline`, `search_events`, `server_lines`), shared with the Observability Agent
- [ ] Steps 4–5: `ask_virgil`, `get_reply`, `list_conversations`, `get_conversation`
- [ ] Step 6: on central behind Tailscale Serve (with the first deploy)
- [ ] Stage 2, per-user tokens: the tokens come with step 2; their Settings page after Phase 6b. Stage 3, public: not scheduled; needs all of Security Cleanup plus OAuth

### Image Chat — steps 1–5 done

Design: [Image Chat](../specs/Image%20Chat.md), [Vision Agent](../specs/agents/Vision%20Agent.md). Needs llama-server's vision projector kept loaded ([LLM Server Baseline](../ops/LLM%20Server%20Baseline.md)).

- [x] Step 1 (Dec 1): vision confirmed on central; image cost measured, `ceil(w/32) × ceil(h/32) + 2` tokens
- [x] Step 2 (Dec 1): `attachments` table (`fe624c05a2cc`), `POST` / `GET /api/attachments`, resizing and metadata stripping, startup cleanup
- [x] Step 3 (Dec 3): `attachment_ids` on `POST /api/chat`, image parts in the prompt, references for older images, exact counting. Two decision-call behaviors left open (Image Chat Q7, Q8)
- [x] Step 4 (Dec 3): the composer, chips, thumbnails, lightbox. "What's known" in `alt` and the lightbox waits for step 5
- [x] Step 5 (Dec 6): `vision_agent` with `look_at_image`, answers kept as notes on the attachment (`7738afabb6bd`); two decision rules for when to look ([Vision Agent](../specs/agents/Vision%20Agent.md) §6.1)
- [x] "What's known" in the frontend (Dec 6): notes as `alt` text and in the lightbox (Image Chat §6)

- [ ] After step 5: `screenshot_page` for `web_search_agent`, a headless browser behind the homelab guard, reusing `look_at_image` ([Web Search Agent](../specs/agents/Web%20Search%20Agent.md) §11)

Steps 1–5 are done (Dec 6), usable with nothing from Phase 2. Captions, image search and "save to library" are built on Phase 2's foundations (below; Image Chat §9).

### Connectors, Errands, Observability Agent — specced

- **[Connectors](../specs/Connectors.md)**: per-user, encrypted tokens set in Settings. Step 1 done (`get_credential` reading `GITHUB_TOKEN`, Nov 8). Steps 2–5 after 6a, since they're per user
- **[Errands](../specs/Errands.md)**: scheduled or Run-now jobs that run as their owner, results in a conversation per errand. Replaces the old "Scheduled jobs" item. Needs 6a (who an errand runs as, which agents it may use); its steps 1–3 work with one user
- **[Observability Agent](../specs/agents/Observability%20Agent.md)**: answers questions about Virgil's own logs and turns. Admin-only (Users §5). Tools come from MCP step 3

### Frontend look

[Paper and Key](../specs/Paper%20and%20Key.md) is in force (Nov 4): the reskin, Settings page and chosen backgrounds. It replaces the Virgil Design System and Virgil Hub Style Guide docs (deleted Dec 1, 2026; in git history). [Pages-first — Canvas vs Style Guide](../archive/Pages-first%20%E2%80%94%20Canvas%20vs%20Style%20Guide.md) (archived Dec 9) recorded the Oct 29 canvas fixes for the older doc-plus-chat-sidebar boards; the current living-topics direction is in [Pages](../specs/Pages.md).

### Bugs

[Bugs and Issues](../specs/Bugs%20and%20Issues.md) is the one open list. A fix round on Nov 30 closed 13 items (B2–B4, B6–B9, B13, F1–F3, F5, F6) and part of F10; B16 was fixed Dec 6. On Dec 8 the older Bugs and Fixes list (Oct 7) was merged in: its open items became B18–B23 and F13–F16, the rest were closed, and the old list moved to [archive](../archive/Bugs%20and%20Fixes.md). F4 was found already fixed. Open: B5, B10 (fixed by 6a step 5), B11, B12, B14, B15, B17–B23, F7–F16, X1–X3.

## Later / Parallel Tracks

Don't block the phases on these.

- **Research / long-running jobs**: on the in-process job registry first; resume-on-startup, then a separate worker, once restart survival matters ([Job Execution](../specs/Job%20Execution.md) §10)
- **Context agent**: decides what goes into a turn's context (summary, past conversations, documents, past turns, memory) and fits it to the budget; grows out of Phase 7 ([Conversations and Chat](../specs/Conversations%20and%20Chat.md) §1, §4.2)
- **Edit & regenerate from any point**: delete the later messages or branch with `messages.parent_id`; open ([Conversations and Chat](../specs/Conversations%20and%20Chat.md) §5)
- **Step away pond**: the step-away view is built (Nov 8, the current background with a summary card); the ASCII pond isn't ([Step Away Pond](../specs/Step%20Away%20Pond.md))
- **Usage analytics**: `track()`, `POST /api/ui-events`, a `ui_events` table ([Event Log](../specs/Event%20Log.md) §8)
- **Library extras**: "save to library" on a chat image, opt-in, after the Library itself (Next step 8)
- **Pages beyond the initial slices**: full `page_agent` tending and errand findings landing on living topics ([Pages](../specs/Pages.md) Slice 3, Agent Loop §6, Errands §5)
- **Inference gateway**: an OpenAI-compatible surface for other projects, separate from Virgil's orchestrator
- **Cross-service observability service**: only once there's more than one producer
- **Deterministic pre-router** and **distilled routing model**: mined from real `decision_log` and `user_feedback` volume, never built upfront
- **Public flip** (old Stage F) and **MCP stage 3**: gated on all of [Security Cleanup](../ops/Security%20Cleanup.md) and Phase 6
- **CI/CD**: tests on push, webhook or runner deploys, a registry. Worth it once there's a second contributor or an uptime expectation

Reference, not planned work: [Legacy Repos Reference](../reference/Legacy%20Repos%20Reference.md) (what to port from athena and `agents`), [Backend Plan](../archive/Backend%20Plan.md) (archived; the thin proxy that came before 1a).

## Open Questions

- **Login option** (6b): Tailscale identity headers or own login. Can a household member's device that reaches central through a shared node send Serve identity headers the same way as a tailnet member's? Check before choosing.
- ~~**In-flight work vs. the security track**~~: decided Dec 8, 2026. Image Chat step 5 is Next step 2; MCP steps 2–5 wait, except step 2, which can go with Fix now.
- **Migrations as which role** (Fix now #9): the app role, or a separate owner role for Alembic.
- **RLS** (6b): worth it with one app role, or are the query filters plus isolation tests enough at this scale?
- **Phase 3's source on central** (Agent Loop §7): still open, and it gates Phase 3's exit, Phase 4's investigations and Phase 5.
- **Household services** (Users §11): which ones members can ask about, and where their up/down status comes from.
