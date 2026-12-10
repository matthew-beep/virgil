# Pages (Living Topics)

Dec 9, 2026 · @Matthew Herradura

Status: vision + architecture draft, nothing built. Replaces the Dec 8 CRUD stub (on `docs/roadmap-cleanup-dec8`) and the older doc-plus-chat-sidebar framing in [Pages-first — Canvas vs Style Guide](../archive/Pages-first%20%E2%80%94%20Canvas%20vs%20Style%20Guide.md) (archived). Open questions are in §11.
Roadmap: tracked in [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Related: [Agent Loop](Agent%20Loop.md) §6 (`page_agent`), [Conversations and Chat](Conversations%20and%20Chat.md), [Job Execution](Job%20Execution.md), [Monitor](Monitor.md), [Errands](Errands.md) §5, [Paper and Key](Paper%20and%20Key.md), [Frontend Architecture](Frontend%20Architecture.md), [Playground](Playground.md)

## 1. Problem

Discrete chat threads force the user to manage context boundaries manually. Work on one topic fractures across six chats, decisions get buried in scrollback, and a change made in one place (`k8s-migration`) never ripples to the topic it affects (`homelab-network`).

A **Page** (a living topic) is the continuous space where work on one subject accumulates. Conversations still exist underneath as the append-only trace of how the topic evolved, never as the primary surface you have to scroll through.

## 2. Core Principles

1. **One continuous space, not discrete chats.** No "start new chat" ritual. You open a map of active topics and either enter one or type into a universal omnibar that routes you where the thought belongs.
2. **Topic Field as primary surface.** Home shows what's active, what's connected, what's drifted, and where Virgil has something to flag — not a sidebar list of chats.
3. **LLM as router and connective tissue.** Every turn on one topic is aware of every other active topic via a compact digest. When a decision ripples elsewhere, Virgil bridges it; when an off-topic remark lands in the wrong place, Virgil offers to file it.
4. **Structured spine over opaque markdown.** A topic's canonical state (current brief, active decisions, open questions, cross-topic impact edges, and typed views) lives in Postgres rows so cross-topic ripples and direct UI manipulation work without re-parsing prose on every load.
5. **Dynamic UI via typed View Primitives.** Inside a topic, the surface adapts to the work (comparison table, migration checklist, topology diagram, editorial prose, live infra probe) using native Paper & Key components — not chat-as-interface and not raw HTML codegen per turn.
6. **Paper & Key visual rules still hold.** Warm glass, calm by default. Virgil writes in Newsreader with a margin rule and mono meta line; `--virgil` blue is strictly for suggestions, fresh changes, offers, and unreviewed cross-topic impacts.

## 3. Prior Art & Design Lineage

Each architectural layer borrows from a proven pattern rather than inventing from scratch:

| Layer | Prior art | What Virgil adopts (and skips) |
|---|---|---|
| **Always-in-context digest + async tending** | **Letta (MemGPT) — Sleep-Time Compute** | Splits live interaction (reading always-in-context memory blocks) from an asynchronous background agent that consolidates and rewrites blocks during idle gaps. Direct inspiration for Virgil's World Digest prefix + debounced `tend` job (§5). |
| **Decision supersession & history** | **Zep / Graphiti (Temporal Knowledge Graph)** | Keeps raw episodes immutable while invalidating superseded facts (`supersedes_id` / status) instead of overwriting or letting contradictions coexist. Uses plain Postgres tables rather than adding Neo4j/FalkorDB. |
| **Compiled topic pages** | **Karpathy's "LLM Wiki" pattern** | Compiles evolving knowledge into maintained topic pages instead of relying on raw vector search over chat logs, extended here with structured Postgres state and interactive UI. |
| **Dynamic UI via typed catalog** | **Google A2UI**, **Vercel Labs `json-render`**, **CopilotKit** | The LLM emits structured JSON conforming to a developer-owned catalog of typed UI primitives instead of freeform HTML/React per turn. Fits Virgil's existing Pydantic → OpenAPI pipeline ([Frontend Architecture](Frontend%20Architecture.md)). |
| **Spatial, non-chat workspaces** | **Ink & Switch** (*Malleable Software*), **Heptabase**, **Tana**, **Mem.ai** | Takes spatial topic navigation and typed objects without Heptabase's manual card chore, Tana's schema ceremony, or Mem.ai's opaque cloud box. |

## 4. Data Model (The Living Spine)

Replacing an opaque markdown blob with three typed tables keeps Postgres simple while making decisions, cross-topic impacts, and dynamic views first-class.

**Key integration seam:** each `Topic` owns one canonical `Conversation` row (`trace_conversation_id`), so 100% of Virgil's existing `messages`, `attachments`, `jobs`, `decision_log`, rolling summarization (`backend/app/context.py`), and SSE streaming (`backend/app/turns.py`) keep working untouched as the topic's underlying trace.

| Table | Columns (sketch) | Role |
|---|---|---|
| `topics` | `id`, `user_id`, `slug`, `title`, `subtitle`, `status` (`active \| resting \| archived`), `digest` (text, ~80–120 tokens), `digest_updated_at`, `trace_conversation_id` (FK `conversations.id`), `pos_x`, `pos_y`, `last_active_at`, `created_at` | One living topic. `digest` is the compact snapshot loaded into the cross-topic prompt prefix (§5); `trace_conversation_id` binds the existing chat/job/summary pipeline. |
| `topic_items` | `id`, `topic_id`, `kind` (`decision \| open_question \| view \| note`), `view_kind` (nullable: `comparison \| checklist \| diagram \| prose \| live_probe \| artifact`), `status` (`proposed \| active \| superseded \| resolved`), `title`, `payload` (JSONB), `supersedes_id` (nullable self-FK), `source_message_id` (nullable FK `messages.id`), `created_at`, `updated_at` | Structured state inside a topic. Decisions carry provenance and supersession chains; `view` items hold Pydantic-validated payloads rendered on the Working Table (§7). |
| `topic_edges` | `id`, `user_id`, `source_topic_id`, `target_topic_id`, `source_item_id` (nullable FK `topic_items.id`), `kind` (`impacts \| depends_on \| relates_to`), `summary`, `status` (`unreviewed \| acknowledged \| resolved`), `created_at` | Directed cross-topic links. An `unreviewed` `impacts` edge surfaces automatically on `target_topic_id` without an LLM call on page load. |

**Concrete flow (the Talos ripple):**
1. On `k8s-migration`, you say *"hey I think we should switch to Talos."*
2. Virgil reads `k8s-migration`'s full state + the World Digest (§5), sees `homelab-network` uses MetalLB L2 / VLAN 20, renders a `comparison` view, and flags the CNI/load-balancer tradeoff.
3. You say *"yeah let's go with that"* (or click **Adopt Talos** on the comparison card).
4. Virgil commits a `decision` row on `k8s-migration` (superseding the prior OS decision) and creates an `unreviewed` `impacts` edge to `homelab-network`.
5. Days later, opening `homelab-network` reads its incoming `unreviewed` edges straight from Postgres and displays a blue Virgil margin banner: *"Remember when you switched `k8s-migration` to Talos? This changes how we handle the load balancer."*

## 5. Two-Tier Cross-Topic Context & Backend Execution (`llama-server` Friendly)

Loading 20 full pages into every prompt would blow past the 32k context window and invalidate `--cache-reuse` on every edit. Cross-topic awareness is therefore split into a fast hot path and an asynchronous cold path that respect Virgil's single-slot (`-np 1`) local model.

### 5.1 Prompt Stack in `backend/app/context.py` (KV-Cache Order)
`build_prompt()` stacks three layers in strict stability order so `llama-server --cache-reuse 256` stays warm:

1. **Prefix 1 (cached across *every* topic):** `SYSTEM_PROMPT` + `<world_digest>` — all active topics sorted deterministically by `slug` (~80–120 tokens each; 25 topics ≈ 2,500 tokens). Only changes when a topic's canonical state changes.
2. **Prefix 2 (cached across turns inside the *same* topic):** Active `decisions`, `open_questions`, incoming `unreviewed` `topic_edges`, and compact summaries of the topic's current `views`.
3. **Live tail:** Rolling summary + recent unsummarized `messages` from `topic.trace_conversation_id` + current user input + orchestrator evidence.

### 5.2 Hot Path (Interactive Turn in `backend/app/turns.py`)
1. **Omnibar routing (if sent from the Topic Field with `topic_id=None`):** one fast non-thinking structured call against the warm World Digest picks `{action: "open_topic" | "new_sprout", topic_slug, confidence}` and binds the turn to that topic's `trace_conversation_id`.
2. **Orchestrator (`gather_evidence`):** sees the World Digest on Round 1. If it spots a cross-topic collision and needs full detail, it calls `page_agent` (`read_topic(slug)`) on demand via [Agent Loop](Agent%20Loop.md).
3. **Reply & optional inline view update:** streams Newsreader prose over the existing job SSE stream, plus an optional `topic_update` SSE event carrying a typed view payload (`comparison`, `checklist`, etc.) saved into `topic_items`.

### 5.3 Cold Path (Async Tending Pass — `type="tend"`)
- Scheduled via a debounced `asyncio` timer when `run_turn()` settles (30–60 s quiet, or immediately on topic switch / direct **Adopt** click), so rapid back-and-forth never queues redundant work.
- Runs as a real `jobs` row (`type="tend"`), waiting behind an interactive-chat priority gate so it yields to `chat_reply` turns on `-np 1` (same rule as [Errands](Errands.md) §7).
- Makes one structured-output call (`response_format=TendResult`) seeing `[World Digest] + [Current Topic State] + [Messages since last tend]`:
  ```python
  class TendResult(BaseModel):
      decisions_to_propose: list[ProposedDecision]
      decisions_to_supersede: list[UUID]
      impact_edges: list[ProposedImpactEdge]  # target_slug, summary, confidence
      filing_offer: FilingOffer | None        # target_slug, excerpt, reason
      new_digest: str | None                  # None if canonical state unchanged
  ```
- Persists high-confidence rows to Postgres, updates `topics.digest` **only** when `new_digest` is non-null, and broadcasts `topic.tended` over the existing [Monitor](Monitor.md) SSE hub (`app/monitor.py`) so blue Virgil indicators light up live on the Topic Field with zero polling.

## 6. Surfaces & Concept Mockups

### Home: The Topic Field
Replaces the conversation list as the primary mental space (evolving the `RecentRing` seed noted in [Paper and Key](Paper%20and%20Key.md) §3):
- **Spatially stable atlas** rather than a drifting force-directed hairball — topics keep consistent neighborhoods so spatial memory works past 15+ topics.
- **Calm visual encoding**: weight/warmth reflects recency and momentum; `--virgil` blue highlights unreviewed incoming impacts, pending filing offers, or fresh errand updates; edges stay quiet until hovered or flagged.
- **Universal bottom omnibar**: typing directly on the Field routes straight into the matching topic, opens a cross-topic bridge view, or starts an unfiled **sprout** that later offers to merge into or graduate into a topic.

![Topic Field concept mockup](mockups/pages-topic-field.png)

### Inside a Topic: The Working Table
Replaces the old `720px doc + 380px chat sidebar` split with a single living workspace:
1. **Living State header**: topic title, momentum, incoming cross-topic impact banners (`--virgil` left rule, inspect / acknowledge / jump to source), active Decisions strip, and Open Questions chips.
2. **Dynamic Stage (Active Lens)**: renders the current `view` primitive(s) matching the mode of work (§7).
3. **Contextual Composer + Ephemeral Synthesis Strip**: docked at the bottom. Replies appear as crisp Newsreader synthesis with Virgil's margin rule + mono provenance line, paired with live stage updates highlighted in the "just changed" tint with one-click Undo.
4. **Trace Drawer**: collapsible chronological record of turns, tool calls, and `decision_log` steps — always inspectable ("Why is this here?"), never dominating the default screen.

![Working Table concept mockup](mockups/pages-working-table.png)

### Cross-Topic Ripple & Resolution
When a decision committed on one topic (`k8s-migration`) emits an `unreviewed` `impacts` edge onto another (`homelab-network`), opening the affected topic surfaces the ripple immediately from Postgres — no LLM round-trip on load — alongside the relevant topology or checklist view.

![Cross-topic ripple concept mockup](mockups/pages-cross-topic-ripple.png)

## 7. Dynamic UI: Typed View Primitives & Direct Manipulation

Instead of generating fragile raw HTML/React on every turn, topics render a small vocabulary of **native, bidirectional Paper & Key primitives** backed by Pydantic discriminated unions in `backend/app/schemas.py` and generated TypeScript types ([Frontend Architecture](Frontend%20Architecture.md) §2):

| Primitive | When Virgil selects it | Direct user interaction (REST mutation, no LLM wait) |
|---|---|---|
| `prose` | Synthesis, framing, architectural notes | Inline edit, highlight to ask |
| `comparison` | Evaluating options / tradeoffs | `POST /api/topics/{id}/items/{item_id}/adopt` → commits a `decision`, supersedes prior choice, triggers `tend` |
| `decision_log` | Canonical choices over time | Supersede, annotate, jump to source turn, `POST /api/topics/{id}/undo` |
| `checklist` | Migrations, runbooks, multi-step plans | `PATCH /api/topics/{id}/items/{item_id}` → instant toggle/reorder via TanStack Query |
| `diagram` | Service / network topology (structured graph / Mermaid) | Click a node to navigate to its linked topic |
| `open_questions` | Unresolved tensions | Click to seed the contextual composer |
| `live_probe` | Checking homelab reality | Binds to `services_agent` / `infra_agent` (`observed`) |
| `artifact` *(optional)* | Bespoke one-off interactive widgets | Reuses [Playground](Playground.md)'s offline `previewFrame.ts` sandbox |

## 8. Trust Contract (Three Tiers of Agency)

To keep tending useful without feeling presumptuous or noisy:

| Tier | Behavior | Examples |
|---|---|---|
| **1. Silent (reversible)** | Automatic, no interruption | Refreshing a topic's 100-token `digest`, linking raw turns, updating momentum/drift |
| **2. Soft Blue Surface** | Non-blocking `--virgil` pill or banner, one-click dismiss (`PATCH /api/topic-edges/{id}`) | Incoming cross-topic impact flags, "File under X?" offers, suggested open questions |
| **3. Explicit Commit** | Confirmed by click or natural-language assent (*"yeah let's go with that"*), shown with "just changed" tint + Undo | Creating/superseding a canonical `decision`, creating a new topic from a sprout, running mutating tools |

## 9. De-risking Before Slice 1 (`tend_eval.py`)

The Postgres tables, debounced jobs, Monitor SSE push, and typed React primitives are straightforward engineering on Virgil's existing stack. The real risk is **local-model judgment quality** on Qwen3.6 / Qwen4:

1. **Tending precision vs. noise:** catching genuine ripples (`k8s-migration` Talos → `homelab-network` MetalLB) without inventing bogus cross-topic links on routine messages.
2. **Structured JSON & latency:** emitting clean `TendResult` and View Primitive payloads without breaking schema validation or blowing `-np 1` latency.

**Gate before Slice 1:** write `backend/app/scripts/tend_eval.py` (modeled on `decision_test.py`) with 12–15 synthetic scenarios against a 10-topic World Digest — including negative cases that must emit zero edges and `new_digest: null` — and measure precision, false-positive rate, JSON validity, and KV-cache prefill latency against `llama-server`.

## 10. Build Slices

Designed so Slice 1 already proves the living cross-topic loop instead of stopping at static CRUD:

| Slice | Scope | Exit check |
|---|---|---|
| **Slice 0 — Eval Gate** | `backend/app/scripts/tend_eval.py` against live `llama-server` with 10-topic digest + positive/negative scenarios | High precision on real ripples, near-zero false positives on routine turns, warm `--cache-reuse` confirmed |
| **Slice 1 — Living Spine & Tending** | Alembic migration (`topics`, `topic_items`, `topic_edges`); REST API + direct mutation/undo endpoints; 3-layer World Digest prompt in `context.py`; debounced `tend` job + `topic.tended` Monitor SSE event | Confirming a decision on `k8s-migration` writes a `decision` row, creates an `unreviewed` impact edge visible on `homelab-network`, pushes live over Monitor SSE, and keeps `cache_n` warm |
| **Slice 2 — Topic Field & Working Table** | Home Topic Field view; Topic Working Table with Living State header, Trace drawer, and first 4 primitives (`prose`, `comparison`, `decision_log`, `checklist`); direct UI mutations + Undo | Navigate from Field → `k8s-migration` → adopt option on a comparison table → follow blue impact banner onto `homelab-network` without opening a chat sidebar |
| **Slice 3 — Continuous Routing & Agents** | Universal omnibar routing (no "New Chat" required); `page_agent` (`list_topics`, `read_topic`, `propose_update`, `link_topics`) registered in [Agent Loop](Agent%20Loop.md); `diagram` + `live_probe` primitives; [Errands](Errands.md) writing updates and ripples into topics | Type an unrouted prompt from the Field and land in the right topic; an errand finding lights up its topic on the Field |

## 11. Open Questions

- **Confidence threshold for `topic_edges`:** what minimum confidence in `TendResult` suppresses noisy false-positive ripples without missing real dependencies? To be tuned empirically with `tend_eval.py` (§9).
- **Migration path from existing conversations:** keep `/c/{id}` working during Slice 1–2 as legacy chats with an opt-in "graduate to topic" action, or cluster existing chats into initial topics automatically?
- **Spatial layout persistence on the Topic Field:** deterministic affinity layout vs. user-draggable `pos_x`/`pos_y` coordinates stored per user in `topics`?
- **Multi-user / household topics:** `topics.user_id` starts single-owner; shared household topics wait for [Users](Users.md) (Phase 6a).
- **Topic scaling past ~30 active topics:** resting topics drop out of the World Digest prefix and are searched on demand through Phase 2's `search_docs` / `page_agent`.
