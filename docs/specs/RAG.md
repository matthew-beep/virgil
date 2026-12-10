# RAG

Nov 4, 2026 · @Matthew Herradura

Status: draft, nothing built. The decisions in §4 are open. Roadmap order (Dec 8, 2026): the shared foundations F1–F3 are Next step 4 and `search_docs` step 5, after the Pages slice.
Roadmap: Phase 2. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Depends on: [Agent Loop](Agent%20Loop.md) (to call it as a tool), [Job Execution](Job%20Execution.md) (ingestion as a job), [Migration Process and Schema](Migration%20Process%20and%20Schema.md)
Related: [Legacy Repos Reference](../reference/Legacy%20Repos%20Reference.md), [Library Service](Library%20Service.md)

Searching your own documents through a `search_docs` tool, built from athena's retrieval code.

## 1. Problem

Virgil can only answer from the conversation and what the model already knows. Questions about your own documents need a store of those documents and a way to find the relevant passages. athena already has both, on a different stack.

## 2. Where things stand

Checked Nov 4, 2026, from the dev machine:

| Piece | State |
|---|---|
| Qdrant on central | Up, with no collections |
| Embedding service (port 8083) | **Not reachable.** Noted as down since Oct 15 in [Central Idle Freeze](../ops/Central%20Idle%20Freeze.md), and it needs to start on boot |
| `pg_search` on central's Postgres | **Not available.** It's plain PostgreSQL 16, not ParadeDB (§4.1) |
| Document tables in Virgil | None yet |

The embedding service and keyword search have to be sorted out before any ingestion. The roadmap and Migration Process §4 both assume `pg_search`.

## 3. What carries over from athena

| athena | Size | Plan |
|---|---|---|
| `core/rag.py` | 274 lines | Keep `reciprocal_rank_fusion` and the shape of `retrieve`. Rewrite for SQLAlchemy and llama-server's `/v1/embeddings` |
| `core/ingestion.py` | 259 lines | Keep `chunk_text` (500 tokens, 50 overlap) and `extract_text` |
| `db/qdrant.py` | 95 lines | Keep, with a new collection name and the vector size from §4.2 |
| `tasks/ingestion.py` | 266 lines | **Replace:** it runs on Celery and Redis. Ingestion becomes a Virgil job |
| `documents`, `document_chunks`, `conversation_documents` | | Rewrite as SQLAlchemy models with UUID user ids, trimmed |

The architecture doc calls this pipeline "unchanged". That's optimistic: the database layer, embedding calls and task runner all change, though the retrieval logic carries over.

## 4. Decisions

From the roadmap's "Decisions to Lock First".

### 4.1 Keyword search

The roadmap frames this as `rank-bm25` or `pg_search`, but athena already moved to `pg_search` (Legacy Repos Reference). The real question is how to get keyword search on central, since `pg_search` isn't there:

| Option | Trade-off |
|---|---|
| **Add `pg_search` to central's Postgres** (leaning this way) | Matches athena's queries and the docs. Means changing the database image or installing the extension on the database holding all of Virgil's data, so it needs a backup and a tested path first |
| Postgres's built-in full-text search | Nothing to install. Weaker ranking than BM25, and athena's queries need rewriting |
| `rank-bm25` in the backend | Nothing to install. The index has to be kept in memory or cached, which athena moved away from |

### 4.2 Embedding model

Every Qdrant vector depends on this, so changing it later means re-embedding everything. Candidates: Qwen3-Embedding-0.6B, nomic-embed-text-v1.5 (athena's, 768 dimensions), bge-m3, EmbeddingGemma-300m.

Decide on recall@5 over about 30 real query and expected-chunk pairs, using hybrid search rather than vectors alone. That set also seeds Phase 8's retrieval evals. Store `embedding_model` per chunk, and keep the model name, chunk size and prefixes in one config module.

### 4.3 Document scoping

Is attaching a document to a conversation a `search_docs(query, document_ids=...)` argument, or a conversation setting applied before the tool runs?

athena skips search entirely unless documents are attached or `search_all` is set. That doesn't suit a tool the model chooses to call, so the default probably becomes searching everything, with attachments narrowing it.

### 4.4 Scope drop

Are quizzes, SM-2, the concept graph and `collections` dropped for good, or does `collections` survive as a way to organize documents? Dropping it means leaving `documents.collection_id` out.

## 5. The tool

```
search_docs(query, document_ids=None) → passages, each with its document and position
```

- Read-only, tagged `documented` provenance.
- The model's `query` has to stand alone, since the tool can't see the conversation.
- Vector and keyword results are merged with reciprocal rank fusion, trimmed to a token budget (athena's is 2000).
- Text stays in Postgres. Qdrant holds the vector and filtering metadata, and its point id is `document_chunks.id`.
- Results join the evidence at the end of the latest message, as in the [Agent Loop](Agent%20Loop.md).

## 6. Getting documents in

An ingestion job: extract, chunk, embed, write to Postgres and Qdrant, then mark the document ready. It runs through Virgil's job system, with its progress in the event log.

Updated Dec 2, 2026: chat images and the library ingest the same way, with a caption as an image's `extract_text`. So the background job (with chat first in front of llama-server), the embed server and model, and keeping Postgres and Qdrant in step on delete are built once, as Phase 2's foundations F1–F3, before this job. See [Image Chat](Image%20Chat.md) §9 and the roadmap's Phase 2.

A first version supports text, Markdown, PDF and DOCX only (proposed). athena's audio and video transcription (faster-whisper) and URL ingestion (Crawl4AI) each bring heavy dependencies and can wait.

## 7. Build order

1. Bring the embedding service back and make it start on boot.
2. Settle §4.1, then §4.3 and §4.4.
3. Models and migration for the document tables.
4. Ingestion with a placeholder embedding choice, on a few real documents.
5. Run the evaluation in §4.2 and lock the model, re-embedding if it changes.
6. `search_docs` as a standalone function, tested directly.
7. Register it with the loop.
8. Upload and document screens in the frontend.

Exit check (roadmap): a knowledge question resolves through one `search_docs` call, tagged `documented`, with a `decision_log` row showing the call.

## 8. Open questions

- **Which documents first?** Orchestrator §7.4 describes homelab documentation. This also decides the 30 evaluation queries.
- **How do documents get in before there's a screen?** A script or a bare endpoint would do.
- **Reranking:** llama-server offers `/v1/rerank`. The architecture doc adds it only if Phase 8's scores call for it.
- **Duplicate uploads:** athena stores a `content_hash`. Decide whether a repeat upload is refused or replaces the old one.
- **Deleting a document:** Postgres and Qdrant have to stay in step, and nothing makes the two writes atomic.
- **Boundary with the library:** see [Library Service](Library%20Service.md).
