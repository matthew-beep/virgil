# Library Service

Nov 4, 2026 · @Matthew Herradura

Status: stub. The design pass the roadmap requires hasn't happened, and most of this doc is questions. It starts after the [Agent Loop](Agent%20Loop.md) and [RAG](RAG.md).
Roadmap: Later / Parallel Tracks. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Related: [RAG](RAG.md), [Virgil Agentic Architecture — Consolidated Design](../planning/Virgil%20Agentic%20Architecture%20—%20Consolidated%20Design.md)

## 1. What's written down so far

This is everything the existing docs say about it:

- Its own Postgres database, and a shared Qdrant instance with a separate `library_ambient` collection.
- A `search_library` tool, with `documented` provenance and `source: library`.
- Its pipeline includes image captioning and file indexing, and it doesn't exist yet.
- Its inference logging is deliberately deferred, and a cross-service observability service only makes sense once there's more than one producer.
- It may be one consumer of a future inference gateway.

## 2. What it needs to answer

### Purpose

1. What is the library, in a sentence? What can you do with it that `search_docs` can't do?
2. What does "ambient" mean here? Is it indexing that happens on its own, rather than documents you choose to add?
3. Who else uses it besides Virgil? That decides whether it needs to be a separate service at all.

### Contents

4. What goes in: photos, files, media, notes? Immich and Seafile are on the homelab, but nothing says they're the sources.
5. Does it copy files, or point at them where they live?
6. How does it notice new, changed or deleted files?

### Boundary with RAG

7. How do you decide whether something belongs in `documents` or the library?
8. Is one search tool enough for the model, or are two tools a choice it will get wrong?
9. Can it reuse RAG's chunking, embedding and keyword search, or does a separate service mean duplicating them?

### Running it

10. Where does the indexing run, given that central's GPU is shared with the LLM and Jellyfin? Captioning is the expensive part.
11. Which model captions images, and can it run on what's already there?
12. How much data is there? That decides how long a first index takes and whether Qdrant's size becomes a concern.
13. How do permissions work? Immich and Seafile have their own auth, which the architecture doc leaves unresolved.

## 3. What comes first

- [RAG](RAG.md) settles the embedding model, the keyword search approach and the ingestion shape, all of which the library may reuse.
- The [Agent Loop](Agent%20Loop.md) gives `search_library` something to plug into.
