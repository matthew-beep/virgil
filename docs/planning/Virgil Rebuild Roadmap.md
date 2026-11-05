# Virgil Rebuild Roadmap

Sep 22, 2026 · @Matthew Herradura

Build-order roadmap for the Virgil rebuild — agent framework (`agents` repo) as spine, athena's persistence + RAG migrated in as the data layer and first tool. Companion to [Virgil Agentic Architecture — Consolidated Design](https://claude.ai/code/artifact/8b645070-4c1f-4e83-9a82-a4bc54f97fde), which has the full design detail; this doc is the execution order and exit criteria.

## Decisions to Lock First

Small, but they change what gets migrated from athena's schema — worth resolving before Phase 1's migration, not mid-migration.

- [ ] **BM25 approach**: keep athena's working `rank-bm25` + cached `bm25_indexes` table, or migrate to ParadeDB `pg_search` (the principles-doc target)? Determines whether `bm25_indexes` carries over or gets dropped.
- [ ] **Document-scoping design**: does "attach documents to a conversation" become a `search_docs(query, document_ids=...)` tool parameter, or a conversation-level setting the context compiler applies before the tool runs? Determines how `conversation_documents` gets used, not whether it migrates.
- [ ] **Confirm scope drop**: learning-platform features (quizzes, SM-2, concept graph, `collections`) — dropped for good, or does `collections` survive as a document-organization feature independent of the learning-platform framing it was built alongside?
- [ ] **Embedding model**: pick before Phase 2's ingestion runs — every Qdrant vector depends on it, so changing later means a full re-embed. Candidates: Qwen3-Embedding-0.6B (32k context, pairs with Qwen3-Reranker-0.6B), nomic-embed-text-v1.5, bge-m3, EmbeddingGemma-300m; baseline is whatever athena uses today. Decide via recall@5 on ~30 real query → expected-chunk pairs (hybrid BM25 + RRF, not vector-only) — that query set seeds Phase 8's retrieval-relevance eval. Once chosen: store `embedding_model` per chunk, and keep model name, chunk size, and query/document prefixes in one config module shared by ingestion and `search_docs`.

## Phase 0 — Dev Environment & Deployment

None of the "Decisions to Lock First" block this phase — they only matter for Phase 2's document tables and ingestion. This phase can start immediately.

**State lives only on the server:**

- [ ] Postgres + Qdrant + model servers via Docker Compose on the server, ports bound to the Tailscale IP — same pattern as Immich/Seafile's `tailscale0`-gated ports
- [ ] Model servers in their own compose file, not bundled per-app (shared services other things connect to, per the tools-&-resources list — not a migration of athena's "each app owns its own Ollama container" pattern). Two `llama-server` instances, replacing Ollama (reasoning in the architecture doc's Model & Hardware Plan):
  - `llm` — Qwen3.6-35B-A3B, `-ngl 99 --n-cpu-moe N` expert offload, `--api-key`
  - `embed` — embedding model, `--embedding -ngl 0` (CPU-only, off the VRAM budget)
- [ ] Verify UFW isn't blocking the new ports on `tailscale0` specifically — don't assume it's covered by the existing Immich/Seafile rules
- [ ] Verify reachability from dev machines before writing app code: `psql`, Qdrant health endpoint, `/health` + `/v1/models` on both llama-server instances, all over Tailscale
- [ ] Model benchmark before Phase 1 (checklist in the architecture doc's Model & Hardware Plan; procedure and results log in [llama-server Tuning Tests](../ops/llama-server%20Tuning%20Tests.md)): tune `--n-cpu-moe` against Jellyfin headroom, Q8\_K\_XL vs. Q4\_K\_M, prompt-processing speed, and **thinking mode + JSON-schema output in the same call** — Phase 4 depends on that last one

**Code runs on dev machines, not the server:**

- [ ] New private GitHub repo (`virgil`) — not a continuation of `agents` or `athena`, which stay as migration reference
- [ ] `.gitignore` covers `.env` and `.env.local` from the first commit; `.env.example` and `.env.local.example` committed as templates (placeholder values only)
- [ ] `.env.local` (Mac/desktop) points `DATABASE_URL`/`QDRANT_URL`/`LLM_URL`/`EMBED_URL` at the server's Tailscale IP; the server's own `.env` (used by the containerized deploy) points at Docker-internal service names — keep these visibly distinct so a container-vs-host mixup doesn't become a debugging session
- [ ] `fastapi dev main.py` and `npm run dev` both run locally, hot-reload, against the server's Postgres/Qdrant/llama-server over Tailscale — no local Postgres, no rebuild-per-change loop

**Multi-machine (Mac + desktop) comes largely for free** from state living server-side — no local database to diverge between machines. The one thing that doesn't follow automatically: uncommitted work-in-progress. Commit small and push (a `wip` branch is fine) before switching machines, rather than discovering something was left uncommitted on the other box.

**Deployment — manual, on purpose, right-sized for single-user scale:**

- [ ] SSH into the server, `git pull`, rebuild — wrapped in a `deploy.sh`: `git pull && docker compose up -d --build && docker compose exec backend alembic upgrade head`, so the migration step can't be skipped by typo
- [ ] Virgil gets its own `docker-compose.yml`, separate from Immich/Seafile's — one stack's `docker compose down` never touches another
- [ ] CI/CD (automated tests on push, a self-hosted runner or webhook triggering deploy, a container registry, rolling/blue-green deploys) is a real thing worth building — deliberately deferred, not a gap. See "Later / Parallel Tracks."

**Exit criteria**: a trivial FastAPI endpoint, run locally on either machine, round-trips a row to the server's Postgres over Tailscale. This is the actual "ready for Phase 1" gate — proves the dev loop before the orchestrator adds complexity on top of it.

**Status (Sep 28, 2026)**: exit gate met — `GET /health` on the local backend round-trips a row through central's Postgres and makes an authenticated Qdrant request over Tailscale (`{"llm":"ok","postgres":"ok","qdrant":"ok"}`). Postgres/Qdrant run from `~/homelab/virgil/docker-compose.yml` with named volumes and secrets in that directory's `.env`; see [Dev Machine Setup](../ops/Dev%20Machine%20Setup.md). Still open from the list above: the `embed` llama-server (port 8083 — 8082 is Seafile's), UFW verification, and the model benchmark.

## Phase 1 — Chat Skeleton, No Tools

Proves the full request lifecycle plumbing (context assembly → decision call → context compiler → synthesis → streaming) in isolation, before tool execution adds a variable. Every message resolves as `next_action: null`, high confidence, round 1 — that's expected and correct for this phase.

Split into three steps, each with its own exit check. Jobs (1b) land before the orchestrator (1c) so `decision_log` is built against `job_id` from the start rather than against the request-scoped `/chat` and rewritten later. Design detail: [Job Execution](../specs/Job%20Execution.md) (the job machinery) and [Conversations and Chat](../specs/Conversations%20and%20Chat.md) (the chat turn, stop, context budget and summarization).

Each step ships its own frontend slice — the 1a and 1b exit checks are things you verify in the browser, so the UI grows alongside the backend rather than as a separate pass.

### 1a — Persistence

- [ ] Repo skeleton per the folder layout in the architecture doc (`orchestrator/`, `tools/` empty, `memory/`, `db/`, `config/`) — deferred: `app/` stays flat until 1c needs `orchestrator/`
- [x] Migrate `users`, `conversations`, `messages` from athena's `schema.sql`, close to unchanged (no stored token counts — the 1b check tokenizes the assembled prompt per turn). SQLAlchemy models + Alembic, migration `6268a37a4297`: [Migration Process and Schema](../specs/Migration%20Process%20and%20Schema.md)
- [x] `messages.stopped` column — moved up from 1b so a reply cut short can be kept (the partial save itself moved to 1b)
- [x] Single manually-created user row; no real auth yet (correctly deferred to Phase 6 / Stage B)
- [x] All routes move under `/api`
- [x] History moves server-side: `POST /api/chat` (optional `conversation_id`; creates the conversation on first send) replaces the stateless `POST /chat`; `GET /api/conversations/{id}` returns messages. Design: [Conversations and Chat](../specs/Conversations%20and%20Chat.md)
- [x] Frontend: conversation list, `/c/new` and `/c/{id}`, stop button (aborts the fetch); stops holding history in React state

Moved to 1b: the context middleware (its logs matter once replies run detached from requests), and the partial save on stop (needs explicit cancel to mean anything).

**Exit check**: reload the page and the conversation is still there, loaded from Postgres. **Passed (Oct 9, 2026).**

### 1b — Jobs, Stop & Context Budget

Built in this order; each step is testable in the browser before the next. Summarization was pulled forward from Phase 7: it needs a job to run in, but nothing from Phases 2–6, and with a 16–32k context real conversations hit the limit now.

- [x] **1.** Context middleware: `request_id`, `client_ip` in contextvars; `X-Request-ID` header; `request_id` / `job_id` on every log line ([Job Execution](../specs/Job%20Execution.md) §9). The stubbed `user_id` stays a `current_user_id` dependency
- [x] **2.** Replies as jobs: `jobs` table, `conversations.active_job_id`; detached `asyncio` tasks in an in-process registry; one active job per conversation (409); deadline, catch-all, shutdown and startup cleanup; backend runs one worker. Each job keeps an append-only log of its events; watchers read it from their own position. `POST /api/chat` still streams: it starts the job, watches it and relays its events as NDJSON, so the frontend is unchanged and step 2 is testable on its own (close the tab mid-reply, reopen, the reply is saved). Verified in the browser 2026-10-15: reply saved after the tab closed; a second send while busy gets 409 and saves nothing. Restart cleanup not yet tested by hand
- [x] **3.** `POST /api/chat` returns `{conversation_id, job_id}`; `GET /api/jobs/{id}/stream` (reusing step 2's `watch()`) — SSE with the log position as the event id, so a reconnect resumes where it left off; a late joiner gets the reply so far, then live events (`thinking` → `token` → `done`, then `end`); frontend follows the stream with `streamJob` in `lib/api`, which reconnects on its own, and opens it on conversation open
- [x] **4.** Explicit stop (`POST /api/jobs/{id}/cancel`), decoupled from disconnect; partial reply saved with `stopped = true`; regenerate an unanswered question; "stopped" marker and inline errors with Regenerate. Checked in a headless browser 2026-10-18 (stop while thinking → Regenerate; an unanswered question regenerated after a reload; a failed send → 409 → reload). Not yet checked by hand
- [x] **5.** `messages.truncated` and a truncated-reply marker. No `max_tokens`: the prompt is kept under `summary_trigger` × `n_ctx` and the reply uses the rest (decided Oct 18, 2026, over a fixed reply reserve)
- [x] **6.** Summarization: `conversations.summary` / `summarized_up_to_id`; `ensure_within_budget` (summarize at ~75% of `n_ctx` down to ~45%), called after every completed reply and, from an exact pre-request token count, before any request that won't fit. Drop-oldest only as the fallback when summarizing fails, with an "earlier messages not included" marker. A message too long to fit even with the history summarized is refused with 413 before it's saved. Thresholds in config ([Conversations and Chat](../specs/Conversations%20and%20Chat.md) §4)
- [x] **7.** Event log: one append-only `events` table (uuid7 ids made in app code, no foreign keys), written through `record_event` (queued, never blocks) and a single batch writer started and drained in `lifespan`; events recorded where they happen across the turn, job, reply, title, delete, cancel, middleware `http.error`, and step 6's summarize/413 events, each after the state write it describes commits; `GET /api/events` to read them, filtered and paged. Planned before step 6 but built after it, so step 6's events go into existing code ([Event Log](../specs/Event%20Log.md)). `LogEvent` model added to `models.py` Oct 29; migration `6eeb09fb7d34` applied Nov 1, and the events are recorded (Nov 1); `GET /api/events` built Nov 2, read through `/docs` until the jobs dashboard

**Exit check**: close the tab mid-reply, reopen, and it's still streaming; stop works and the partial reply survives a reload; a backend restart mid-reply shows an error state with regenerate; with lowered thresholds, a long conversation summarizes and the next reply still knows what was said early on. **Partly checked (Nov 1, 2026):** closing the tab mid-reply and stop + reload passed by hand. The restart and summarization checks were skipped, not passed; 1b is closed anyway and they're left to normal use and the event log.

### 1c — Orchestrator & Decision Log

Design: [Orchestrator](../specs/Orchestrator.md).

- [ ] Orchestrator loop wired to the real model (Qwen3.6-35B-A3B, non-thinking mode) through an OpenAI-compatible client (`openai` SDK, custom `base_url`) — serving backend stays a config value, emitting the structured decision object against real conversation context. Runs inside the job task
- [x] Part 1: show the form and save nothing: the decision call's output goes to the backend log and to a `decision` stream event, shown in a collapsed panel under the reply and gone on reload
- [x] Part 2: `decision_log` write: one row per round, keyed on `job_id` (`turn_id` = `job_id`). At this phase every turn has one round, so one row per turn. Table and migration `8f004f47bf34` applied Nov 2; first real rows Nov 3. A reload doesn't read them back yet, so the panel is still live only

**Exit criteria**: part 1: a chat message shows its form in the panel and the log, then gets the normal streamed reply, and a failed decision call doesn't cost the reply. Part 2: a chat message round-trips through the full loop, produces a synthesized streamed response, and leaves one real row in `decision_log` — with zero tools registered.

## Phase 2 — First Tool: `search_docs`

Design: [RAG](../specs/RAG.md). Planned in parallel; the loop is now being built first on live tools ([Agent Loop](../specs/Agent%20Loop.md)).

Low-risk on purpose — wraps already-working code rather than writing new retrieval logic.

- [ ] Migrate `documents`, `document_chunks` from `schema.sql`
- [ ] Migrate `db/qdrant.py` client wrapper as-is; apply the payload-vs-content split (point ID = `document_chunks.id`, payload holds filtering metadata only, content stays in Postgres)
- [ ] Migrate `core/ingestion.py` (chunking, embedding, Qdrant upsert) largely unchanged
- [ ] Wrap `core/rag.py`'s existing RRF fusion logic as `search_docs`, registered with `@tool(provenance="documented", mutating=False)`
- [ ] Apply the BM25 decision from "Decisions to Lock First" — carry over `rank-bm25` + `bm25_indexes`, or start the ParadeDB migration here
- [ ] Apply the document-scoping decision — tool parameter vs. context-compiler-level filtering

**Exit criteria**: a knowledge question resolves via one `search_docs` call, tagged `documented` provenance, with a `decision_log` row showing `tools_called: ["search_docs"]`.

## Phase 3 — Live Infrastructure Tools

Design: [Agent Loop](../specs/Agent%20Loop.md). Comes before Phase 2 as of Nov 4, 2026, to prove the loop without RAG. The backend runs on the Mac, so host and container tools need a source on central.

New build, not a migration — neither repo has this today. Small, high-value set first; expand later as real questions surface gaps.

- [ ] `get_service_status(service)`, `get_container_stats(service)` — Docker API
- [ ] `get_host_metrics()`, `get_gpu_metrics()` — gopsutil / pynvml, per the tools-&-resources list
- [ ] All registered `provenance="observed", mutating=False`
- [ ] A first read-only `tools/agents/github_agent` port from the `agents` repo's `tools/github.py`, wrapped to the new `ToolResult`/`ToolCallRecord` contract

**Exit criteria**: "is Immich running" and "what's using the most RAM" both resolve via a single live tool call, correctly tagged `observed`, never touching Qdrant.

## Phase 4 — Multi-Round Planner Loop

Where the loop actually becomes agentic — rounds 2+ trigger thinking mode, evidence accumulates with provenance, and the failure modes from the architecture doc get real implementations.

- [ ] `decision_log`: expand to one row per round, shared `turn_id` (= `job_id` — all of a turn's rounds run inside one job), `round` column
- [ ] Round cap: 6 (starting default)
- [ ] No-progress detection: strict equality check on `unknown` (and `known`) between consecutive rounds → routes to `Blocked` immediately
- [ ] `Blocked` state: round cap, no-progress, or low-confidence `next_action: null` with non-empty `unknown` → synthesis with incompleteness stated explicitly, never a confident-sounding guess
- [ ] `final_outcome` values: `resolved` / `blocked_cap` / `blocked_stalled` / `blocked_token_budget` / `action_pending`
- [ ] `mutating: true` tools trigger propose → approve → act → verify; each transition writes an `audit.*` row (even before Phase 6's full auth — the audit table and write sites can exist ahead of real device/session tracking)
- [ ] Investigation playbooks (service outage, high resource usage, network problem) as starting hypotheses fed into round 1, per the philosophy doc's section 12

**Exit criteria**: a multi-tool investigation (e.g. the Immich-RAM-diagnosis example) runs 2+ rounds, resolves or blocks correctly, and every round is a distinct, diffable `decision_log` row.

## Phase 5 — Topology & Graph Tools

Small by design — v1 skips a Postgres entities/relationships schema entirely.

- [ ] `config/services.yaml`: service name, `depends_on`, `uses`, `part_of` for the \~6-8 real homelab services
- [ ] `get_relationships(entity)`, `find_dependency_path(source, target)` — read the YAML directly, no DB
- [ ] Provenance: `documented` (it's declared config, not a live observation)

**Exit criteria**: "what would restarting Postgres affect" resolves via `find_dependency_path`, no graph database involved. Promote to real Postgres tables only if the topology outgrows a legible flat file — not before.

## Phase 6 — Stage B: Trust Layer

This is the original Stage B scope, resumed — it was paused specifically because it depended on an orchestrator that didn't exist yet. It does now.

- [ ] Replace `core/security.py` (JWT + bcrypt) with CLI-only account creation, passkey/TOTP, real session management
- [ ] `devices`, `sessions` tables; device tracking wired into the context middleware from Phase 1
- [ ] Postgres RLS on `conversations`, `messages`, `documents` (already have `user_id`, per athena's existing schema)
- [ ] `audit.*` writes already exist from Phase 4's propose/approve/act/verify — extend to login/session events (`login_success`, `login_failure`, `new_device`, `session_created`, `session_revoked`)
- [ ] New-device login alert (gate criterion: within a minute)
- [ ] Cross-user isolation tests (gate criterion)

**Exit criteria** (unchanged from original Stage B scope): accounts only creatable via CLI; cross-user isolation tests pass; a new-device login alerts within a minute.

## Phase 7 — Context Compiler & Provenance

Refinement pass once the pieces above are all producing real evidence to compile.

- [ ] Context compiler assembles conversation context (round 1 only, per the scoping decision) + accumulated evidence + known/unknown state, trimmed to token budget
- Rolling conversation summary — moved to 1b (step 6). This phase extends that budget to tool evidence
- [ ] Evidence token budget as a third `Blocked` trigger, alongside round cap and no-progress
- [ ] Synthesis thinking-mode heuristic validated against real latency/quality data (placeholder: `Blocked` or >2 rounds → thinking mode)
- [ ] `search_decision_log` / extended `search_previous_incidents` — lets the orchestrator query its own history as evidence

**Exit criteria**: a `decision_log` entry for any real turn shows a clean, inspectable trail of provenance-tagged evidence from request to synthesized answer.

## Phase 8 — Evaluation Harness

Not a v1 requirement — needs real usage to evaluate against, which only exists once Phases 1-7 have been running for a while.

- [ ] Test-set scenarios per the philosophy doc's section 17 ("Immich is slow", "why is my GPU at 100%", etc.), each with expected information avenues
- [ ] Measure: tool-selection accuracy, retrieval relevance, unnecessary tool calls, missing evidence, unsupported conclusions, verification behavior, action safety, final-answer accuracy
- [ ] `user_feedback` column on `decision_log` (thumbs up/down) — cheap to add to the frontend whenever it lands; the schema field should already exist from Phase 1/4

**Exit criteria**: agent quality is measured, not just "felt."

## Later / Parallel Tracks

Don't block the phases above on these — they either need infrastructure that doesn't exist yet, or real data that only exists once the phases above have been running.

- **Research / long-running jobs** — start on Phase 1b's in-process job registry and log, with their own event kinds. Once surviving a backend restart matters (a long job killed by every `fastapi dev` reload or deploy), first try resume-on-startup from the `jobs` table, then a separate worker process running the same code with Postgres as the queue. Celery + Redis is unlikely to be needed at single-user scale ([Job Execution](../specs/Job%20Execution.md) §10)
- **Scheduled jobs** (e.g. a web search on topic X every morning) — a new trigger, not a new mechanism: a small loop in the lifespan reads a `schedules` table and calls the same `start_job` an endpoint does. Unattended, so restart survival and retries matter more than live streaming; pairs with the item above
- **Context agent** — the step that decides what goes into a turn's context and fits it to the budget: the conversation's summary (1b step 6), relevant past conversations (new: embed messages or per-conversation summaries into Qdrant), documents (`search_docs`, Phase 2), past turns (`search_decision_log`, Phase 7) and memory (episodic, durable facts, preferences). Sits in step B of the orchestrator, ahead of round 1, and grows out of Phase 7's context compiler. Per-turn summaries, if wanted, belong here as memory, not in the budget. Two rules for it: what it adds goes with the current message, after the history, so llama-server's prompt cache survives (§4.2); and when over budget it cuts cheapest first, stopping once it fits: drop the weakest chunks, then shorten long ones at section boundaries, then compress. Retrieved passages are never summarized; summarizing pays off only for what's reused, like history ([Conversations and Chat](../specs/Conversations%20and%20Chat.md) §1, §4.2)
- **Edit & regenerate from any point** — edit a sent message, or regenerate a saved reply, and rerun the conversation from there. Same reply job as 1b's regenerate, started from an earlier point. The open decision is what happens to the messages after it: delete them (breaks `messages` being append-only) or branch (`messages.parent_id`, a tree with version arrows like ChatGPT/Claude; every history query then picks one path). Either way an edit before `summarized_up_to_id` invalidates the summary for that path. Worth settling before 1b step 6 if branching is likely, so the summary design accounts for it ([Conversations and Chat](../specs/Conversations%20and%20Chat.md) §5)
- **Jobs dashboard / running indicators** — sidebar spinners for conversations with a running reply, and a dashboard of running jobs (from the in-memory registry) with a one-line progress each, plus jobs that finished since you last looked (`jobs` table and a "seen" marker), each linking to its events. Polling `GET /api/jobs?state=active|unseen` first; a "jobs changed" push only if the lag matters ([Job Execution](../specs/Job%20Execution.md) §14, [Event Log](../specs/Event%20Log.md) §7)
- **Step away pond** — the ASCII koi pond from `~/projects/koi-pond` as a full-screen step-away view on Home. Frontend only. Design: [Step Away Pond](../specs/Step%20Away%20Pond.md).
- **Usage analytics** — page views and clicks, once there's more than one user or a reason to ask which features get used: a batched `track()` in the frontend, `POST /api/ui-events`, its own `ui_events` table through the event log's writer ([Event Log](../specs/Event%20Log.md) §8)
- **Library service** (separate Postgres DB, shared Qdrant instance with a distinct `library_ambient` collection, `search_library` tool, `documented`/`source: library` provenance) — starts once the library service's own design pass happens; not before. Questions for that pass: [Library Service](../specs/Library%20Service.md)
- **Inference gateway** — OpenAI-compatible surface for other projects (e.g. Tally) hitting the llama-server instances; scoped separately from Virgil's own orchestrator
- **Dedicated cross-service observability service** — only once there's more than one producer (Virgil + library service + inference gateway) writing logs
- **Deterministic pre-router** — mined from real `decision_log` patterns once there's real volume; never hand-built upfront
- **Distilled routing model / classifier** — trained on graded `(query_text, conversation_context, correct_route)` triples once `user_feedback` (Phase 8) has real volume; same recurrence-based, log-driven pattern as memory promotion, applied to routing
- **Public flip** (Stage F from the original roadmap) — gated and skippable, unrelated to this rebuild's sequencing

  **CI/CD pipeline** — tests-on-push, self-hosted runner or webhook-triggered deploy, container registry, rolling/blue-green deploys. Worth building once there's more than one contributor or an uptime expectation; manual `deploy.sh` is correct engineering for single-user scale until then.
