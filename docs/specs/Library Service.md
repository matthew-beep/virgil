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
- Decided outside this repo (the Homelab project's file architecture doc, Sep–Dec 2026), and to confirm in the design pass: Seafile is canonical for documents and Immich for photos and videos, one home per file; both are indexed into Qdrant through one shared `index_document()` that writes an LLM title, description and tags; documents Virgil creates are written to Seafile; the Files view searches both and links out to the native apps. This answers Q4 and Q5 provisionally.
- Roadmap order (Dec 8, 2026): Next step 8, after Phase 2's foundations, chat image captions and Users (6a).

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

## 3. Leads from image chat (Nov 8, 2026)

These are leads, not decisions. They come from planning image attachments in chat, which shares most of its machinery with the library. Checked on Nov 8, 2026: llama-server's `/props` reports `Qwen3.6-35B-A3B-UD-Q4_K_M.gguf` with `vision: true, video: true, audio: false`.

**Q11, which model captions images.** The Qwen3.6 already on central can, since vision is enabled; no second model is needed. Chat attachments need the same step (caption an image once, store the caption, send the caption instead of the image for older turns), so it should be one shared function, `describe_image(bytes) -> caption`, built for chat first. Chat use shows whether Qwen's captions are good enough before they run over a whole library.

**Audio and video.** The model takes no audio, and video input is frames only, so speech needs a separate transcription step (Whisper: `faster-whisper` or `whisper.cpp`). The same `transcribe(audio) -> text` serves chat video, voice notes, library video and RAG's deferred audio/video ingestion ([RAG](RAG.md) §6).

**Q4 and Q5, what goes in and whether to copy it.** Immich already runs CLIP smart search and face recognition over the photos and has a search API. For photos, the library may be able to query Immich and point at files where they live, rather than captioning and indexing them again. Captioning would then cover only what Immich doesn't: Seafile files, screenshots, documents. This needs checking against the actual Immich version and API before it is relied on, and it ties into Q13 (Immich has its own auth).

**Q10, where indexing runs.** Captioning a few chat images is cheap. A first pass over a library is thousands of vision calls on the GPU that also serves chat and Jellyfin, so it should be a low-priority batch job in idle hours, never on demand (see [Central Idle Freeze](../ops/Central%20Idle%20Freeze.md)). Leaning on Immich for photos (above) shrinks this job and keeps `library_ambient` smaller (Q12).

**Search, then look.** `search_library` finds an item by caption or embedding; for a detail no caption holds ("what's written on the sign?"), the agent then loads the actual image and looks at it. OpenAI-style tool results can't carry images, so the tool returns a reference and the [Agent Loop](Agent%20Loop.md) adds the image as a user-message part on the next round. That is a loop design point to settle when `search_library` is registered. Update Dec 1, 2026: the "look" half is being built for chat as `look_at_image` ([Vision Agent](agents/Vision%20Agent.md)). It returns text answers rather than putting the image in the main prompt, which sidesteps the tool-results-can't-carry-images problem. The library extends it to take a library item as well as a chat attachment.

**Chat attachments vs library items.** This is Q7 for images. Lean: chat attachments belong to a conversation and are stored in Virgil's database; library items are the collections on Immich and Seafile, indexed but not owned by Virgil. A "save to library" action can connect them later.

## 4. What comes first

- [RAG](RAG.md) settles the embedding model, the keyword search approach and the ingestion shape, all of which the library may reuse.
- The [Agent Loop](Agent%20Loop.md) gives `search_library` something to plug into.
- Image chat builds `describe_image`, `look_at_image` and later Whisper transcription, all of which the library reuses (§3). See [Image Chat](Image%20Chat.md).
- Phase 2's foundations, shared with RAG and chat images: background jobs with chat first (F1), the embedding model (F2), and Postgres and Qdrant kept in step on delete (F3). See [Image Chat](Image%20Chat.md) §9.
