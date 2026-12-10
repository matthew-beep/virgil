# Image Chat

Dec 1, 2026 · @Matthew Herradura

Status: steps 1–5 done (Dec 1–6, 2026: vision confirmed and image cost measured, §2.1; storage and upload; images in the prompt, §7; the frontend, §6; `vision_agent` and notes, [Vision Agent](agents/Vision%20Agent.md) §6.1). The frontend's "What's known" (§6) followed the same day: notes as `alt` text and under the image in the lightbox. They show once the conversation is loaded again, not during the turn that wrote them. Updated Dec 2, 2026: older images reach the model as a reference, and the [Vision Agent](agents/Vision%20Agent.md) looks at the real image when a question needs it (§4). Captions moved to a background job that waits on Phase 2's shared foundations (§9). Lets you attach images to a chat message so the model can read them: screenshots, photos, error dialogs, diagrams.
Related: [Library Service](Library%20Service.md) §3 (the leads this comes from; `describe_image` is shared with it), [Conversations and Chat](Conversations%20and%20Chat.md) §4 (the prompt and context budget this changes), [Migration Process and Schema](Migration%20Process%20and%20Schema.md), [Orchestrator](Orchestrator.md) (decision calls see the prompt too), [Vision Agent](agents/Vision%20Agent.md) (looks at an earlier image again), [Paper and Key](Paper%20and%20Key.md) (the attachment chip)

## 1. What it covers

- **Attach images to a message.** You can use the paperclip, paste from the clipboard or drag and drop. PNG, JPEG and WebP only, up to 4 per message.
- **The model reads them** on the turn they're sent, through the Qwen3.6 already on central. Its vision projector is loaded (`/props` on Nov 8, 2026: `vision: true`), so no second model is needed.
- **They stay in the conversation.** Reopening a conversation shows the thumbnails. Later turns see a reference to each image, plus whatever `vision_agent` has already found in it. When a question needs more, the agent looks at the image again (§4.3).

Not covered yet: video and audio (they need Whisper, Library Service §3), PDFs and documents (those go to [RAG](RAG.md)), images made by tools or agents (proposed first for web screenshots: [Web Search Agent](agents/Web%20Search%20Agent.md) §11, which adds `attachments.job_id` and `source`), "save to library", and the library service itself.

## 2. Prerequisite: vision stays on

[LLM Server Baseline](../ops/LLM%20Server%20Baseline.md) "Change now" recommends `--no-mmproj`, on the grounds that nothing uses image input. That stops being true here. Before step 1:

- ✅ Check `/props` on central and confirm `vision: true` (Dec 1, §2.1).
- ✅ Update the baseline doc: `--no-mmproj` dropped from the recommended command, and the VRAM table corrected (Dec 1).
- Startup: the health check (or `llm.get_model_name()`'s `/props` read) records whether vision is available. When it isn't, the chat endpoint refuses attachments with a clear 503 instead of the model replying "I can't see images".

### 2.1 Measured, Dec 1, 2026

Central: build b11206, `Qwen3.6-35B-A3B-UD-Q4_K_M`, `modalities: {vision: true, video: true, audio: false}`, **`n_ctx` 16384**, since the baseline's 32k change hasn't been applied yet. Non-thinking, `cache_prompt: false`, the same question with and without each image:

| Image | Size | File | Image tokens | Prefill |
|---|---|---|---|---|
| Synthetic terminal screenshot (6 lines of an OOM error) | 1568×980 PNG | 47 KB | 1,521 | 2.2 s |
| Photo (macOS wallpaper), resized as §5 | 1568×1568 JPEG q85 | 143 KB | 2,403 | 3.4 s |

**The cost is exact, not an estimate: `ceil(w/32) × ceil(h/32) + 2` tokens** (49×31+2 = 1,521; 49×49+2 = 2,403). That's one token per 32×32 patch, plus two markers around the image. Since `attachments` stores `width` and `height`, counting stays exact (§4.1).

Both replies were right. The screenshot's six lines came back word for word, including `1.42 GiB` and `exit code 137`; the photo got an accurate description and "no visible text".

**What this means at 16k:** a square image at 1568 px costs 15% of the window, and four of them cost 60%. Hence Q5: cap by pixel count, not just the long edge.

## 3. Storage

**A new table, `attachments`, with the image bytes in Postgres.**

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` | Primary key, also used in the URL |
| `message_id` | `bigint` → `messages.id`, `ON DELETE CASCADE` | Null until the message is saved (§5); then always set |
| `user_id` | `uuid` → `users.id` | The owner, for the serving route's check |
| `mime` | `text` | `image/png` or `image/jpeg`, after resizing. Never WebP: llama-server decodes images with stb_image, which can't read it, so WebP uploads are converted |
| `width`, `height` | `int` | For layout without loading the image |
| `image` | `bytea`, **deferred** (§3.1) | The resized image (§5) |
| `caption` | `text`, nullable | Set by the background image job's `describe_image` (§9, after Phase 2's F1); null until then, which is normal |
| `created_at` | `timestamptz` | |

Index on `message_id`.

**Why Postgres rather than disk:** backups and deletes come from what's already there (deleting a conversation cascades), there's no second store to keep in step, and resized chat images are about 100–400 KB. If attachments ever grow into the gigabytes, the `image` column moves to disk or object storage behind the same serving route, and nothing else changes.

`Message` gains a relationship, `attachments`, loaded explicitly where it's needed. It keeps `lazy="raise"` like the others, and `passive_deletes=True` like `Conversation.messages`: Postgres's cascade removes the rows, so SQLAlchemy never loads them first.

### 3.1 Loading rows without the image

Most code needs an attachment's id, size and caption, not its bytes. That covers the conversation endpoint, older messages in the prompt, and the cleanup. So the column is deferred:

```python
image: Mapped[bytes] = mapped_column(LargeBinary, deferred=True, deferred_raiseload=True)
```

- `deferred=True` leaves `image` out of the `SELECT` unless a query asks for it. Postgres stores large values apart from the row (TOAST), so a query that doesn't select it doesn't read those bytes from disk either.
- `deferred_raiseload=True` makes reading `.image` without asking an immediate, clear error, rather than an implicit load. In async SQLAlchemy that would fail anyway, with a confusing `MissingGreenlet`. It's the same rule as `lazy="raise"`: nothing loads implicitly.

Code that needs the bytes asks for them explicitly: `select(Attachment.mime, Attachment.image)` in the serving route, and `.options(undefer(Attachment.image))` elsewhere.

| Path | Loads `image` |
|---|---|
| `GET /api/conversations/{id}` | No |
| `GET /api/attachments/{id}` | Yes, one row |
| Prompt: the newest user message | Yes, at most 4 rows |
| Prompt: older messages (captions) | No |
| The image job's `describe_image` (§9) | Yes, each uncaptioned image once |
| `look_at_image` ([Vision Agent](agents/Vision%20Agent.md)) | Yes, the one image it looks at |
| Startup cleanup, deleting a conversation | No: plain SQL `DELETE`s, nothing loaded into Python |

### 3.2 Deleting

Deleting a conversation needs no new code. `delete_conversation` is one SQL `DELETE`, and the cascades go conversation → messages → attachments in the same statement. A delete is refused while a reply is running (409), so it can't race a turn claiming its attachments. Attachments not yet sent have no message, and the startup cleanup removes them (§5). The browser may keep a cached copy (`private, immutable`), which only that user can see and nothing links to any more.

Events and `decision_log` rows outlive a deleted conversation (`ON DELETE SET NULL`), so **no event records a caption, a filename or a `look_at_image` answer**, only ids, sizes, latencies and token counts. Otherwise a description of a deleted image would stay in the logs. The decision log does hold `look_at_image` results, like every tool result; deleting the conversation sets their `conversation_id` to null the same way it does today. Q6.

## 4. What the model sees

**The newest user message sends its images. Older messages send a reference.**

- **This turn:** the latest user message's `content` becomes a list of parts, the text followed by one `{"type": "image_url", "image_url": {"url": "data:<mime>;base64,..."}}` per image. llama-server takes the OpenAI format as is, so `llm.stream_chat` doesn't change.
- **Older turns:** an image is sent as text after the message's own text: `[Image img_7f3a91c2, not shown]`. The id is the first 8 hex characters of the attachment's uuid, so `vision_agent` can be pointed at it (§4.3). "Not shown" tells both the decision calls and the reply that they haven't seen it. Once there's something known about the image, it follows: `[Image img_7f3a91c2, not shown. Known: <notes>; <caption>]`. Notes are what `vision_agent` found when it looked (step 5); the caption comes from the background image job (§9, later).
- **Summaries:** `_fold` sees the same text form, so the summary keeps whatever is known about an image.

Why: at 16k context (32k later), a few screenshots sent on every turn would push out most of the history. A reference costs about 15 tokens, against about a thousand for the image itself (§2.1). Usually nothing more is needed: Virgil's own reply on the turn the image was sent tends to say what's in it ("the error is CUDA out of memory…"), and that reply stays in the history. When a question needs more, `vision_agent` (§4.3) looks at the real image in its own call, so the main prompt never carries an old image.

Considered and dropped:
- **Resending the last image-bearing message's images for a couple of turns.** It covered only recent images, made the prompt depend on a window, and cost about a thousand tokens per image per turn.
- **Captioning every image inside the reply's job, after the reply.** It kept the conversation busy for about 3–6 s per image, so sending the next message was blocked. Captions now come from a background job that doesn't hold the conversation (§9), and nothing depends on them: a missing caption just means the agent looks.

### 4.1 Code that assumes `content` is a string

Each of these needs a change:

| Where | Today | Change |
|---|---|---|
| `context.build_prompt` | `{"role", "content": m.content}` | Build parts for the last message when it's the user's and has attachments, and the reference form for every other message's images. Takes the attachments and image bytes as arguments, so it stays a pure function |
| `context.load_prompt`, `_unsummarized` | Loads messages | Also loads their attachments without bytes, in one extra query by `message_id IN (...)`, and the bytes (`undefer`) only for the last message's images |
| `orchestrator.with_evidence`, `orchestrator.decide` | `last["content"] + text` | Both through one helper, `context.append_text`: when `content` is a list, append to its text part |
| `turns._check_size` | Counts the text | Adds `image_tokens(w, h)` per attached image |
| `llm.count_prompt` | `/apply-template` + `/tokenize` | Image parts can't be tokenized as text: `/apply-template` swaps each for a random marker (`<__media_…__>`, about 30 text tokens; checked Dec 2). Count the prompt with image parts removed, then add `image_tokens(w, h)` per image, read from the image's header. Still exact (§2.1) |
| `ensure_within_budget`, `_batches`, `_fold` | `message.content` | `context.message_text(message, attachments)`: the content plus its images' reference form, which is what older messages send. `drop_oldest` goes through `count_prompt` and needs nothing |
| `scripts/decision_test.py` | `build_prompt(None, [...])` | Pass no attachments |
| `turns.start_turn` | Saves the message | Checks the `attachment_ids` (the caller's, unsent, at most 4) before the transaction, counts them in `_check_size`, and claims them in the same transaction as the message: an `UPDATE … WHERE message_id IS NULL` that must change every row, or it rolls back with 400 |
| `titles.placeholder_title` | First line of the content | An image-only message has no content: falls back to "Image" |
| `api/conversations.py` | Loads messages | `selectinload(Message.attachments)` for `MessageOut.attachments`; never loads bytes |

`image_tokens(w, h) = ceil(w/32) * ceil(h/32) + 2`, in `app/vision.py`, measured in §2.1. Re-check it if the model or the llama.cpp build changes. A test pins it against a recorded `prompt_n`.

### 4.2 Decision calls

The orchestrator's decision calls get the same prompt, images included. A screenshot of an error should be able to steer it toward the Observability Agent. llama-server encodes an image once per request, so decisions plus the reply means two to four encodes of the same image. That gets measured in step 3. If it's slow, the decision calls fall back to the text form, `[Image attached]`, and only the reply sees the image (Q2).

### 4.3 Looking again: `vision_agent`

When a question needs something about an older image that the conversation doesn't already say ("what's the label on the connector?"), the orchestrator chooses `vision_agent`. It's a fixed agent with one tool, `look_at_image(image, question)`, which loads that one image, asks the model the question with the image attached, and returns the answer as findings. The reply then answers from those findings like from any other agent's.

- Only the agent's own call carries the image. The main prompt keeps the reference.
- **Its answers are kept** as notes on the attachment, so later turns see them in the reference (§4) and the same question doesn't need a second look. The notes build up into a description of what you actually asked about.
- Any image in the conversation, however old, and only this conversation's (scoped by `request_context.conversation_id`, set in `run_turn`; built with the agent).
- Costs nothing on turns that don't need it. On turns that do, it adds one vision call (≈1–3 s prefill, §2.1).
- The same tool is the "look" in the library's "Search, then look" (Library Service §3).

Its description, tool, test questions and build steps are in [Vision Agent](agents/Vision%20Agent.md).

## 5. API

**`POST /api/attachments`**: multipart, one file per call, uploaded when you attach it rather than when you send. Returns `{id, mime, width, height}`.

- Checks the type by the file's bytes rather than its name or header, using Pillow. Anything other than PNG, JPEG or WebP is 415.
- 10 MB cap on the upload (413). An image claiming over 50 MP is refused from its header, before decoding (413: decompression bombs). Then Pillow applies the EXIF orientation, resizes to at most 1568 px on the long edge **and** at most 1,000,000 pixels (about 980 tokens; Q5), and saves with no metadata at all (EXIF, GPS, ICC). Stored as PNG when it has transparency, or when it was a PNG that stays under 1.5 MB (sharp screenshot text); otherwise JPEG q85. WebP is accepted and converted, never stored (§3).
- Saved with `message_id` null. Unclaimed rows older than a day are deleted at startup, next to the existing startup cleanup in `jobs.py`. There's no periodic job yet, and a restart now and then is enough for a single user.

**`POST /api/chat`**: `ChatRequest` gains `attachment_ids: list[UUID] = []` (at most 4).

- Each id must be the caller's and unclaimed, or the request is 400. Claimed in the same transaction that saves the user message.
- `content` may be empty when there's at least one attachment. The model then gets just the images, which in practice means "what is this?".
- Not allowed when regenerating, since a regenerate reuses the saved message and its attachments.

**`GET /api/attachments/{id}`**: the image, with its owner checked (404 for someone else's) and `Cache-Control: private, max-age=31536000, immutable`, since an attachment never changes.

**`GET /api/conversations/{id}`**: `MessageOut` gains `attachments: list[AttachmentOut]` (`id`, `mime`, `width`, `height`, `caption`). The frontend builds the URL from the id.

**Events**: `attachment.uploaded` (bytes and dimensions before and after, mime), `attachment.rejected` (reason), and `vision.caption` (attachment id, latency, tokens, or the error). Never the caption text or the filename (§3.2). They show in the Monitor like the rest.

## 6. Frontend

- **Composer**: a paperclip button, paste (`onPaste` reading image files from `clipboardData`) and drag and drop onto the chat. Each image uploads straight away and shows as an attachment chip (Paper & Key: the existing `.chip`, `--r-status`, ✕) with a thumbnail and a spinner while uploading. Send waits for uploads in progress, and a failed upload shows on its chip.
- **Message bubble**: thumbnails above the user message's text, sized from `width` and `height` so nothing shifts while they load. Clicking one opens it full size in a simple lightbox.
- **What's known**: the image's notes (and caption, once §9's job writes them) as its `alt` text, and in the lightbox under a "What Virgil has looked at" line, so you can see what later turns will be working from.
- Not here: editing a sent message's images, or reordering them.

## 7. Build order

| # | Step | How to check it |
|---|---|---|
| 1 ✅ | §2: confirm vision on central and update the baseline doc. Measure what an image costs | Done Dec 1: §2.1 |
| 2 ✅ | `pillow` dependency; `Attachment` model (deferred `image`, `passive_deletes`) and migration; `app/attachments.py` (`prepare`, `delete_unclaimed`); `image_tokens` in `app/vision.py`; `POST/GET /api/attachments`; startup cleanup; `attachment.*` events | Upload a 6 MB phone photo: it comes back within 1568 px and 1 MP, upright, with no EXIF; a `.txt` renamed to `.png` is 415; 11 MB is 413; another user's id is 404. Tests: `prepare` (resize, EXIF and GPS stripped, orientation, PNG with transparency stays PNG, non-image refused); `image_tokens(1568, 980) == 1521`; reading `.image` on a normally loaded row raises; deleting a conversation removes its attachments |
| 3 ✅ | `attachment_ids` on `POST /api/chat`; image parts in the prompt; references for older images; `append_text`, `message_text`; exact counting; `MessageOut.attachments` (§4.1) | Tests: image parts on the last user message only; the reference form, with its 8-character id, everywhere else; no image parts when the last message is the assistant's; evidence lands in the text part; counting strips image parts and adds `image_tokens`; `ChatRequest` validation; the "Image" title. Manually: "what does this error say?" with a screenshot answers from its text; the follow-up's prompt has only the reference; a dense full-screen screenshot at 1 MP still reads word for word (Q5); `prompt_ms` across the decision calls and the reply (Q2) |
| 4 ✅ | Frontend: composer, chips, thumbnails, lightbox | Paste a screenshot, send, reload: the thumbnail is still there |
| 5 ✅ | `vision_agent` and `look_at_image`, with answers kept as notes on the attachment (`attachments.notes`, a migration) ([Vision Agent](agents/Vision%20Agent.md) §6) | A follow-up about a detail nothing in the conversation says is answered correctly, with `vision_agent` in the trace; asked again, it answers from the notes without looking; one the earlier reply already answers doesn't run it |

Step 2 checked Dec 1, 2026 against `fastapi dev` and central's Postgres. A 4032×3024 JPEG tagged "rotate 90°" with GPS EXIF came back 866×1154, upright, 63 KB, with no EXIF. The 1568×980 screenshot from §2.1 was stored as a 1264×790 PNG. A text file named `.png` got 415, 11 MB got 413, and an unknown id got 404. Against the database, in a rolled-back transaction: another user's id returns nothing; reading `.image` on a normally loaded row raises; deleting the conversation removed the attachment. 26 tests in `tests/test_attachments.py`. Not done yet: `MessageOut.attachments` (step 3) and regenerating the frontend's API types (step 5).

Step 3 checked Dec 2–3, 2026, against `fastapi dev` with test conversations that were then deleted (their `events`, `jobs` and `decision_log` rows remain, as for any deleted conversation):
- **A screenshot and a question:** the OOM error came back quoted exactly.
- **Q5, dense text at the 1 MP cap:** a generated 1920×1080 `docker ps` table with 28 rows, stored at 1333×750. Asked for rows 7, 15 and 23, the model copied every value correctly; only the column spacing collapsed. The cap holds.
- **Q2, images in decision calls:** the image is encoded once. The decision call took ~5 s with `prompt_n` ~1,700, and the reply that followed took ~2 s total, reusing the prompt cache. Decisions keep seeing images.
- **Refusals:** an id already sent and an unknown id both got 400.
- **Counting:** `/apply-template` swaps an image for a random `<__media_…__>` marker (~30 text tokens), confirming why `count_prompt` takes image parts out (§4.1).
- 21 tests in `tests/test_image_prompt.py`; 279 in all.

Found while checking, open (Q7, Q8):
- **Image-only messages.** With no text, the decision call read a question into the image: a table of containers became a `services_agent` health check, and the reply reported service health. `context.IMAGE_ONLY` now fills the empty text part ("[The user sent only this, with no message. Say what it shows…]"), and replies describe the image. The decision call still chose `services_agent` on 2 of 3, and one reply mixed its result in.
- **A follow-up chose `ask_user`.** After the OOM screenshot, "How would I fix it?" got clarifying questions instead of an answer, though the error was in the history (the reply quoting it).

Step 4 checked Dec 3, 2026 by hand in the app: paperclip, paste and drop upload with a chip each; send waits for uploads in progress; thumbnails stay after a reload and open in the lightbox. The "What's known" part of §6 (`alt` text, the lightbox line) waits for step 5's notes.

Steps 1 to 3 give you "upload an image and the model reads it". Steps 4 and 5 can come in either order. With all three, Image Chat needs nothing from Phase 2: captions and image search (§9) make it better, not usable.

## 8. Open questions

1. ~~**Caption for older turns, or resend the images?**~~ Decided Dec 2: neither. A reference, notes from `vision_agent`, and captions later from a background job (§4, §9).
2. ~~**Images in decision calls?**~~ Yes: measured cheap in step 3 (§7), the reply reuses the prompt cache.
3. **Thinking mode with images.** Does the thinking budget need raising on image turns, since reading a dense screenshot takes reasoning? Check once step 3 is built.
4. **Retention.** Attachments live as long as their conversation. Is that enough, or should there be a per-user size total?
5. **Pixel cap.** Built at 1 MP (~980 tokens) in step 2; a dense full-screen table stays readable at it (step 3, §7). Raise it once the server moves to 32k.
6. **Look-again answers in the decision log.** `look_at_image` results are kept in `decision_log` like every tool result, and outlive the conversation with `conversation_id` null. Fine for one user. Revisit when deleting a conversation should remove its turns' logs too, which applies to every agent, not only this one.

## 9. How this lines up with RAG and the Library

Chat images, [RAG](RAG.md) and the [Library](Library%20Service.md) follow one shape: **ingest once as a background job → text in Postgres, vectors in Qdrant → a tool finds it → look at the original.** For images, a caption is the `extract_text`: once an image has text, it goes through the same chunk, embed and search as a document.

| | RAG (documents) | Library (Immich, Seafile) | Chat images |
|---|---|---|---|
| Runs as | Ingestion job (RAG §6) | Off-hours batch job (Library §3) | Image job after a reply |
| Text from | `extract_text` | `describe_image` | `describe_image` |
| Then | Chunk, embed | Embed the caption | Embed the caption |
| Stored in | `document_chunks` + Qdrant | Its own database + `library_ambient` | `attachments` + Qdrant |
| Found by | `search_docs` | `search_library` | The reference in the prompt; later, search |
| Original via | The chunk text | `look_at_image` | `look_at_image` |

So the pieces they share are built once, at the start of Phase 2 ([Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md), "Phase 2 foundations"):

- **F1. Background jobs that don't hold a conversation, with chat first** in front of llama-server's single slot. Captions, RAG ingestion and library batches all compete with chat for one GPU.
- **F2. The embed server and the embedding model.** Every vector in every collection depends on it.
- **F3. Postgres and Qdrant kept in step on delete** (RAG §8). Today a conversation's images go with Postgres's cascade alone; once captions are embedded, their Qdrant points won't, and chat images use whatever RAG settles.
- **F4. `app/vision.py`**: `image_tokens` (built), `look_at_image` (step 5), `describe_image` (with the image job).

Built on them, in this order:

1. **The image job: captions.** After a reply, a background job (F1) runs `describe_image` on each new image and stores `attachments.caption`. It doesn't hold the conversation, so the next message can be sent at once; a turn that starts before the caption exists just sees the reference, and the agent can still look. `vision.caption` events (latency, tokens; never the text, §3.2).
2. **RAG ingestion and `search_docs`**, Phase 2 proper.
3. **Embedding chat image captions** with RAG's model and code (F2, F3), so "find that screenshot from last week" works across conversations. Which collection, and whether a shared one with a `source` field, is for RAG's and the Library's design passes.
4. **The Library**: its design pass, then the off-hours batch, `search_library`, and "search, then look" with `look_at_image`. Also needs 6a (whose library it is) and Immich's own auth (Library Q13).
5. **"Save to library"** on a chat image, opt-in: most chat images are error screenshots that don't belong in a photo library.
7. **Image-only messages in the decision call** (§7, step 3 findings). A line in the decision instructions: an image with no message is asking what the image shows; choose an agent only if the image itself asks for live data. Check with the three image-only cases from step 3.
8. **`ask_user` on follow-ups about an image.** Whether "how would I fix it?" after a screenshot should answer from the history. May not be image-specific: check the same follow-up after a pasted error in text. Belongs with the decision instructions, not Image Chat.
