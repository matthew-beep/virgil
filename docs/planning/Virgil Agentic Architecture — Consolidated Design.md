# Virgil Agentic Architecture — Consolidated Design

Sep 22, 2026 · @Matthew Herradura

> **Status (Dec 8, 2026): design record.** The reasoning below still holds; several specifics were settled differently while building. The [Rebuild Roadmap](Virgil%20Rebuild%20Roadmap.md) and the specs are current. Read these as superseded:
> - **Scope.** "Infrastructure operating agent" was the Sep framing. Virgil is now a general assistant with pages ([Pages](../specs/Pages.md)), documents (RAG) and a household library, and infra tools are one agent among several. The quiz/SM-2 drop is still an open decision ([RAG](../specs/RAG.md) §4.4).
> - **Structure.** The orchestrator calls **agents**, and each agent calls its own tools ([Agent Loop](../specs/Agent%20Loop.md) §3.1). Tools are a plain registry list, not an `@tool` decorator (§3.4). The folder layout below wasn't followed: `app/` has `agents/`, `tools/` and `mcp/`.
> - **Loop limits.** 3 orchestrator decisions per turn and 6 steps per agent, not a round cap of 6. `Blocked` states and no-progress detection aren't built (Roadmap Phase 4).
> - **Background work.** The in-process job registry, not Celery or Celery Beat ([Job Execution](../specs/Job%20Execution.md)). Summaries run inside the turn's budget (Roadmap 1b step 6).
> - **Model.** Qwen3.6-35B-A3B on llama-server, confirmed (Model & Hardware Plan below). Jellyfin no longer runs, so VRAM headroom for transcoding is moot. A Qwen4-35B-A3B swap is being evaluated.
> - **Sequencing.** The list at the end is replaced by the Roadmap's "Next".

Consolidated architecture for Virgil's rebuild: the agent framework (router/planner/execution loop) as the spine, with RAG, live infrastructure tools, and file services integrated as tool capabilities rather than separate apps.

## Vision & Scope

Virgil is an **infrastructure operating agent** for the homelab — not a conventional chatbot, and not a personal learning platform. It should understand a request, determine what information it needs, retrieve or inspect that information, reason over relationships between services, recall relevant history, act through controlled tools, and verify results before reporting back.

**Explicitly dropped**, not deferred: the original chat/RAG repo's learning-platform framing — quiz generation, SM-2 spaced repetition, concept-mastery graph, promotion-suggestion pipeline. These do not carry into the rebuild.

**Kept and central**: the context-type taxonomy that resolves how different kinds of information get handled:

- Conversation context — recent messages, passed directly
- Knowledge (RAG) — stable documentation, semantic + keyword hybrid retrieval
- Live infrastructure state — never stored in a vector DB; always a live tool call (Docker API, host/GPU metrics)
- Structured topology — service dependencies and relationships
- Memory — conversation summary, episodic memory, durable facts, user preferences, each with provenance

Every piece of evidence the agent gathers carries a provenance tag: `observed` (live tool), `documented` (RAG), `historical` (past incident/decision), `user_statement`, or `model_inference`. This prevents speculation from being presented as fact.

## Repo Consolidation

The agent framework (router/planner/execution loop) is the **spine** of the rebuild. RAG/knowledge retrieval is integrated as a tool capability, not a separate chat app — there is no separate "chat endpoint" vs. "agent endpoint"; a plain conversational message is just the case where the router decides no tool call is needed.

What carries over from the old chat/RAG repo: the ingestion pipeline (chunking, embedding, Qdrant writes) becomes `tools/knowledge/search_docs()`. Conversation and document tables migrate as data-layer pieces, not structural core.

What carries over from the old agents repo: `router.py` / `planner.py` / execution loop becomes `orchestrator/`. Individual agents (e.g. GitHub agent) become entries under `tools/agents/`, called the same way as any other tool.

```
virgil/
  backend/app/
    orchestrator/
      router.py          # LLM router (non-thinking mode), deterministic router added later from logs
      planner.py          # multi-step investigation loop, bounded rounds
      context_compiler.py # assembles tagged context sections
    tools/
      infra/              # get_service_status, get_container_stats, get_host_metrics
      knowledge/          # search_docs (existing RAG pipeline; optional rerank stage after RRF if Phase 8 retrieval scores warrant it), search_decision_log
      graph/              # get_relationships, find_dependency_path (reads config/services.yaml)
      agents/             # github_agent etc., wrapped as callable tools
    memory/                # conversation, episodic, durable_facts, preferences
    ingestion/             # existing chunk/embed pipeline, unchanged
    models/, db/
  config/
    services.yaml          # static topology — v1, no graph DB
  frontend/                 # Next.js, unchanged
```

Topology (`services.yaml`): v1 skips a Postgres entities/relationships schema in favor of a static YAML file read by `get_relationships()` — the homelab has \~6-8 services with a known dependency graph; promote to real tables only if the topology outgrows a legible flat file.

## Request Lifecycle

There is one decision-emission step, not a separate router-then-planner split. Round 1 of the planner loop *is* the router — it always emits the same structured object (`objective`, `known`, `unknown`, `next_action`, `confidence`, `round`). What looked like five route categories fall out of what that object contains, not a pre-chosen path:

- `next_action: null`, high confidence → straight to synthesis (was "general\_chat")
- `next_action` names a read tool, resolves in round 1-2 → was "one tool call" / simple knowledge\_query
- confidence stays low or `unknown` isn't empty → loop continues; this is what "agentic\_investigation" meant all along, not a separately-chosen branch
- `next_action` names a *mutating* tool → triggers the propose/approve wrap, because that's a property of the tool itself, not a classification decided upfront

```mermaid
flowchart TD
    A[Request lands: request_id, origin, auth] --> B[Pull conversation context: token-budget walk-back + rolling summary]
    B --> C[Emit structured decision: non-thinking mode]
    C --> D{next_action?}
    D -->|null, high confidence| H[Context Compiler]
    D -->|read tool| E[Execute tool, tag provenance]
    D -->|mutating tool| F[Propose state]
    D -->|null, low confidence, unknown not empty| BL[Blocked]
    E -->|success or failure, tagged as evidence either way| G{confidence high & unknown empty?}
    G -->|yes| H
    G -->|no, round < cap| C2[Emit next decision: thinking mode]
    G -->|no, round = cap| BL
    C2 --> D
    BL --> H2[Synthesis: partial answer, incompleteness stated explicitly]
    F --> P[Return pending action to user]
    P -->|user approves, new request| F2[Approve -> Act -> Verify]
    F2 --> I[audit.* row per transition]
    H --> J[Synthesis: thin recent-message slice + plan/evidence, streamed]
    J --> K[decision_log write]
    H2 --> K
```

**Tool failure vs. genuinely blocked — not the same path.** A single tool erroring or returning empty isn't a dead end; it's new evidence ("tool X unavailable", "search returned nothing") fed into the *next* decision, and the model tries a different avenue — this is the tool-selection feedback loop from the original doc (choose, execute, inspect, useful?, no → try another). **Blocked** is narrower: either the round cap is hit, or the model itself emits `next_action: null` with low confidence and a non-empty `unknown` (distinct from `next_action: null` + high confidence, which means resolved, not stuck). Either blocked case falls through to synthesis as normal, but with the incompleteness stated in the answer rather than presented as a confident conclusion — answer as best it can from the evidence gathered, and say plainly what it couldn't determine. No separate "ask a clarifying question and wait" state for v1; that's just what a blocked synthesis produces when the missing piece is something only the user could supply.

**Conversation context scope**: consumed once, at round 1, to resolve ambiguity ("it's been running for two hours" needs the prior message to know what "it" is). The resulting decision object is the compressed carry-forward — subsequent rounds work off `objective` + accumulating evidence, not re-sent conversation history. Exception: synthesis keeps a *thin* slice of the last message or two, not for reasoning but so the response reads as a continuation of the conversation rather than a bolted-on report. This scoping applies to the investigation/action branches only — plain `general_chat` never forms a plan, so conversation context stays primary all the way to the response there.

**Context-window overflow** (long conversations, not any single turn): the token-budget walk-back is a property of step B, not something re-run per round — walk backward from the most recent message, sum tokens, stop at budget; older history is represented by a rolling summary regenerated off the hot path (Celery Beat, same pattern as memory promotion) once canonical history crosses a size threshold. Only user message + final synthesized response persist to canonical history (scratchpad/canonical split) — a turn's intermediate tool-call evidence never bloats future turns' context regardless of how many rounds it took.

**Key decisions locked in:**

- Conversation history is pulled server-side from Postgres, not sent by the client — the server writes both sides of every turn to canonical history anyway, so this is not an extra round trip, and it keeps history authoritative across devices and trustworthy for anything touching `action_request`.
- No deterministic pre-router in v1. Every message goes through the LLM decision step. A hand-built keyword table on day one would violate the "real usage data is a prerequisite" principle; deterministic short-circuiting (bypassing the LLM call entirely) gets added later, mined from `decision_log` patterns once there's real volume.
- The propose → approve → act → verify state machine is where Stage B's audit log gets its real payload — every transition writes a row.
- A blocked loop (round cap hit, or a low-confidence `next_action: null` with unresolved unknowns) never silently produces a confident-sounding answer — it synthesizes the best answer the gathered evidence supports and states the incompleteness explicitly. `final_outcome` in `decision_log` should distinguish this case from a clean resolution.

**Open, not yet decided:**

- Round cap for the planner loop (a real number, not "reasonable")
- `decision_log` granularity: one row per completed turn vs. one row per round + a parent turn row
- Rolling summary regeneration: incremental (cheaper, compounds drift over cycles) vs. full regeneration from a lookback window (more reliable, costs more per run) — leaning full regeneration on a token-threshold trigger since it's off the hot path either way, not yet locked in

## Structured Decision Schema

The orchestrator emits a structured JSON object at each step rather than exposing private reasoning — this doubles as the payload written to `app.decision_log`, so it's inspectable during dev and durable afterward. Qwen3.6-35B-A3B's native JSON mode / structured output produces this directly; a malformed response is a serving-layer error, not an application parsing bug.

```json
{
  "objective": "diagnose high Immich memory usage",
  "known": ["user is performing a large photo import"],
  "unknown": ["which container is consuming memory", "whether GPU/ML processing is involved"],
  "next_action": {"tool": "get_host_metrics", "reason": "need current memory usage by process/container"},
  "confidence": 0.8,
  "round": 2
}
```

- `confidence` replicates the "below 0.7 → fallback" pattern from the philosophy doc without a separate classifier call.
- `round` gives `round_count` for free — count emitted decisions per turn.
- Every tool result gets provenance-tagged (`observed` / `documented` / `historical` / `user_statement` / `model_inference`) before joining the evidence set the context compiler assembles.

### Tool Contract

`provenance` and `mutating` are static registration metadata, not per-call return values — a given tool's category never varies call to call, so the decorator stamps it rather than the tool author handling it on every return:

```python
@tool(description="...", provenance="observed", mutating=False)
def get_service_status(service: str) -> ToolResult: ...

@tool(description="...", provenance="documented", mutating=False)
def search_docs(query: str) -> ToolResult: ...

@tool(description="...", provenance="observed", mutating=True)
def restart_service(service: str) -> ToolResult: ...
```

`mutating` is what the orchestrator reads to decide whether a `next_action` gets wrapped in propose/approve — not a separately maintained list, a property of the tool definition itself.

Two layers, not one: what the tool returned vs. how the call went — the evidence set wants the former, `decision_log` wants the latter.

```python
class ToolResult(BaseModel):
    success: bool
    data: dict | None
    error: str | None
    error_type: Literal["not_found", "timeout", "invalid_args", "permission_denied", "internal"] | None = None

class ToolCallRecord(BaseModel):  # built by the decorator wrapper, not the tool function
    tool_name: str
    args: dict
    provenance: Literal["observed", "documented", "historical", "user_statement", "model_inference"]
    result: ToolResult
    latency_ms: int
    round: int
```

`error_type` feeds the no-progress/retry logic: `timeout` should prompt a retry or a different avenue, `permission_denied` should not be retried at all — a plain string error can't drive that distinction without the model parsing prose.

`success: true` + empty `data` (ran fine, found nothing) ≠ `success: false` (the call itself broke) ≠ the no-progress case (identical result twice running). An empty-but-valid result is still evidence and still counts toward `unknown` shrinking if it's informative ("confirmed: no errors in the last hour" rules something out).

## Model & Hardware Plan

**Model**: Qwen3.6-35B-A3B — MoE, 35B total / 3B active params per token, 256 routed experts, native tool-calling + JSON mode, built-in thinking/non-thinking mode switch. One model, two modes, rather than a separate small dense model for routing:

- Non-thinking mode for the LLM router's structured decision output (fast path)
- Thinking mode for the planner loop's multi-step investigation reasoning

Reasoning for not standing up a second dense orchestrator model: active-param cost (3B) on this MoE model is already comparable to a dedicated small dense model; a second resident model competes for VRAM/RAM against Jellyfin transcoding and Qdrant/Postgres on the same box; model-swap latency between two models would cost more than any theoretical routing-speed gain.

**Hardware fit — RTX 5060 Ti, 16GB VRAM, 96GB system RAM:**

None of the common quants (Q4\_K\_M \~20.6GB, IQ4\_XS \~18GB, Q8\_0 \~35GB) fit whole on 16GB VRAM — hybrid CPU/GPU offload is required. The split that makes this work is *within* each layer, not between layers: the **backbone** (attention, embeddings, shared expert, norms — computed every token) stays resident on GPU for every layer; the **routed experts** (only a sparse few selected per token, different experts each time) go to system RAM, computed on CPU when selected. There is no fixed "active expert" subset to pin to GPU — which experts fire changes every token — but leftover VRAM can hold the experts of *some* layers whole, which is faster than all-experts-in-RAM.

**Serving: `llama-server` (llama.cpp), not Ollama.** Ollama offloads whole layers (`num_gpu`) — each layer's experts land wherever its backbone does, so the GPU fills with mostly-idle experts while the backbone of every non-fitting layer runs on CPU. llama-server exposes the within-layer split directly: `-ngl 99` puts every layer's backbone on GPU, then `--n-cpu-moe N` moves the experts of the first N layers back to CPU. `N` is the VRAM dial — raise it for more Jellyfin headroom, lower it for speed. (`--override-tensor` regex, e.g. `blk\.(1[0-9]|[23][0-9])\.ffn_.*_exps=CPU`, or `--fit` / `--fit-target` do the same at finer or automatic granularity.) The orchestrator talks to it through an OpenAI-compatible client (`/v1/chat/completions`), so the serving backend is a config value, not a code dependency.

Starting config (tune `--n-cpu-moe`, context and batch size against `nvidia-smi` with Jellyfin running):

```bash
llama-server \
  -m /models/Qwen3.6-35B-A3B-UD-Q8_K_XL.gguf \
  --no-mmproj -ngl 99 --n-cpu-moe 32 \
  -np 1 -c 32768 -fa on -ctk q8_0 -ctv q8_0 \
  --jinja --reasoning-format auto --reasoning-budget -1 \
  -t <physical cores> -b 2048 -ub 2048 \
  --cache-reuse 256 \
  --host <tailscale-ip> --port 8081 --api-key "$LLM_API_KEY"
```

- `--reasoning-format auto` returns thinking as `reasoning_content`, separate from `content` — the JSON decision object stays clean. Thinking stays enabled server-side (`--reasoning-budget -1`) and is switched **per request** via `chat_template_kwargs: {"enable_thinking": false}` — that's the one-model/two-modes switch above.
- `--cache-reuse 256` reuses the KV cache for a shared prompt prefix — the system prompt + tool schemas are identical on every decision call, so keep them as a stable prefix and put per-call content (conversation, evidence) last. This directly targets the prompt-processing bottleneck below.
- Sampling flags are server defaults only; decision calls pass a lower `temperature` per request.
- `-np 1` = one request slot; concurrent callers (rolling-summary jobs, a future inference gateway) queue. Fine for single-user v1.
- Bound to the Tailscale IP with `--api-key`, never `0.0.0.0`. Load a pinned local GGUF (`-m`), not `-hf` download-on-launch.

**Embeddings** run on a second llama-server instance (`--embedding`, `-ngl 0`, CPU-only — keeps it off the VRAM budget). One tool used twice rather than Ollama + llama-server: one flag set and placement model to maintain, and llama-server also exposes a `--reranking` endpoint (`/v1/rerank`) that Ollama lacks, should a rerank stage be added later. Embedding model choice is still open (see Open Questions).

Estimated GPU footprint with all experts on CPU: backbone (\~2-3GB at Q4) + KV cache (\~1-3GB for interactive context) + CUDA overhead (\~1GB) ≈ 4-7GB, leaving \~9-12GB for Jellyfin, part of which `--n-cpu-moe` can trade back to experts for speed. **Architecture-based estimate, not yet benchmarked on this exact card.**

**Community reports**: 22-29 tok/s generation on 12GB VRAM (RTX 3060) + 64-128GB RAM with CPU expert offload (r/LocalLLM); \~65 tok/s on a 5070 Ti (16GB) + 64GB DDR5 with `--n-cpu-moe 30` at UD-Q8\_K\_XL. The 5060 Ti has the same 16GB but roughly half the 5070 Ti's memory bandwidth, and CPU-side experts are bound by system RAM bandwidth — expect somewhere between those figures (rough guess 35-50 tok/s). Tool-calling reliability at Q4-class quant confirmed in practice (multi-step agentic coding workflows, zero failed tool calls on i1-Q4\_K\_S).

**Benchmark before finalizing**, via `llama-bench` + `nvidia-smi`:

- Tune `--n-cpu-moe` for the chosen quant: VRAM used vs. tok/s, with Jellyfin headroom held back
- Check **prompt processing** speed specifically, not just token generation — pp is the bottleneck that matters most for decision calls (full prompt + tool schemas must process before any generation starts); measure with `--cache-reuse` warm and cold
- Quant: compare UD-Q8\_K\_XL against Q4\_K\_M. 96GB RAM holds Q8 comfortably, and "structured output degrades first under quantization" is a locked-in principle — but Q8 doubles the bytes read per CPU-side expert, so it costs speed. Don't go below Q4\_K\_M.
- **Thinking mode + `response_format` JSON schema in the same call** — llama.cpp has had issues applying the grammar while the model is still reasoning. Rounds 2+ depend on this; if it fails, fall back to thinking without the schema + Pydantic validation and retry.
- Thinking-mode latency per round (tokens of reasoning × tok/s) against the round cap of 6

**Later**: once `decision_log` has real volume with `user_feedback`, a distilled classifier/LoRA trained on graded `(query_text, conversation_context, correct_route)` triples — same recurrence-based, log-driven pattern already used for memory promotion, applied to routing quality. Not a v1 requirement.

## Observability & Audit Schema

Two Postgres schemas, not one — different retention needs and sensitivity:

**`app` schema — application telemetry:**

- `decision_log`: `request_id`, `service` (always `'virgil'` for now, future-proofed for the planned cross-service observability service), `tools_called`, `tool_args`, `round_count`, `final_outcome`, `agent_id`, `session_id`/`conversation_id`, `timestamp`, `latency_ms`, the structured decision objects as JSONB, nullable `user_feedback`
- Serves three consumers from one source of truth: binary classifier / distilled router training, memory promotion (recurrence × stability), and trend dashboards
- `search_decision_log` / extended `search_previous_incidents` tool lets the agent itself query past decisions as evidence during investigation, not just offline grading

**`audit` schema — security telemetry, append-only:**

- `event_type` (login\_success, login\_failure, new\_device, session\_created, session\_revoked, permission\_denied, action\_proposed, action\_approved, action\_executed, action\_verified), `user_id`, `device_id`, `origin`/`ip`, `request_id`, `timestamp`, `metadata` (jsonb)
- This is what the "new-device login alert within a minute" gate criterion queries against
- Every propose→approve→act→verify state transition writes a row here

**Scoped to Virgil only** for this stage — not a homelab-wide logging system. Immich/Seafile have their own separate auth and aren't unified into Virgil's auth here; that's a Stage E (file UI integration) question, not now. Library inference logging (image captioning, file indexing runs) is explicitly deferred — the library service pipeline doesn't exist yet, so a logging schema for it now would be guessing at a system not yet designed. A dedicated cross-service observability service (handling Virgil + library service + inference gateway) is the eventual consolidation point, not something to build before there's more than one producer.

**Field added for cheap future-proofing**: `service` column on both schemas, even though it's always `'virgil'` today — when the library service and inference gateway exist, they can write into the same tables tagged by service, or a collector can tail each service's structured logs, without a schema rewrite.

## Open Questions & Next Steps

**Not yet decided:**

**Resolved since first draft:**

- Round cap for the planner loop: **6**, a starting default — revisit once `decision_log` has real rounds-to-resolution data
- `decision_log` granularity: **one row per round**, shared `turn_id`, tagged with `round` — required by no-progress detection (below), so "one row per turn" was never actually viable once that need existed
- No-progress detection: strict equality check on `unknown` (and ideally `known`) between consecutive rounds, independent of whether `next_action`/tool varied — catches oscillation (different tool each round, no shrinking `unknown`), not just exact repeats. Routes to `Blocked` immediately, doesn't wait for round cap.
- `Blocked` state: triggered by round cap, no-progress detection, or a low-confidence `next_action: null` with non-empty `unknown`. Always falls through to synthesis — best answer from gathered evidence, incompleteness stated explicitly, never presented as a confident conclusion. `final_outcome` distinguishes `resolved` / `blocked_cap` / `blocked_stalled` / `blocked_token_budget` / `action_pending`.
- Tool contract: see Tool Contract subsection above

**Still open:**

- [ ] Synthesis thinking-mode heuristic — placeholder: thinking mode only if the turn passed through `Blocked` or exceeded 2 rounds; not yet validated against real latency/quality tradeoffs
- [ ] Embedding model — not needed until Phase 2 ingestion; selection criteria and candidates tracked in the Roadmap's "Decisions to Lock First"
- [ ] `services.yaml` shape and location — not needed until sequencing step 5 (graph tools)
- [ ] Rolling summary regeneration: incremental vs. full — not needed until conversations are long enough to hit overflow; leaning full regeneration on a token-threshold trigger
- [ ] Evidence token budget as a third `Blocked` trigger, alongside round cap and no-progress — mentioned but not yet wired into the diagram/schema

**Sequencing** (Stage B trust-layer work resumes once the orchestrator exists to instrument):

1. Repo skeleton + core/conversation/knowledge schema, chat+RAG working end-to-end in the new repo
2. Live infra tools (service status, container stats, host metrics)
3. LLM router (non-thinking mode) — no deterministic pre-router in v1
4. Agent loop / planner, GitHub agent wrapped as a tool
5. `services.yaml` + relationship tools
6. **Stage B resumes**: decision log + audit log instrumentation, auth/RLS/device-tracking against the new schema
7. Context compiler refinement, provenance tagging end-to-end
8. Evaluation harness — once there's real usage to evaluate against
9. (Later, log-driven) Deterministic router additions mined from `decision_log`; distilled routing model once `user_feedback` volume supports it

**Superseded by this doc**: the original Stage B plan that assumed the existing (unmerged) chat/RAG + agents repos as the target. This doc reflects the decision to restart the codebase with the agent framework as spine and RAG as a tool capability.
