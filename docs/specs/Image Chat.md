# Image Chat

Dec 1, 2026 · @Matthew Herradura

Status: step 1 done Dec 1, 2026 (§2.1: vision confirmed, image cost measured); steps 2–5 not built. Lets you attach images to a chat message so the model can read them: screenshots, photos, error dialogs, diagrams.
Related: [Library Service](Library%20Service.md) §3 (the leads this comes from; `describe_image` is shared with it), [Conversations and Chat](Conversations%20and%20Chat.md) §4 (the prompt and context budget this changes), [Migration Process and Schema](Migration%20Process%20and%20Schema.md), [Orchestrator](Orchestrator.md) (decision calls see the prompt too), [Virgil Design System](Virgil%20Design%20System.md) (the attachment chip)

## 1. What it covers

- **Attach images to a message.** You can use the paperclip, paste from the clipboard or drag and drop. PNG, JPEG and WebP only, up to 4 per message.
- **The model reads them** on the turn they're sent, through the Qwen3.6 already on central. Its vision projector is loaded (`/props` on Nov 8, 2026: `vision: true`), so no second model is needed.
- **They stay in the conversation.** Reopening a conversation shows the thumbnails, and later turns can still refer to the images through their captions (§4).

Not covered yet: video and audio (they need Whisper, Library Service §3), PDFs and documents (those go to [RAG](RAG.md)), images coming back from tools or agents (an [Agent Loop](Agent%20Loop.md) question), "save to library", and the library service itself.

## 2. Prerequisite: vision stays on

[LLM Server Baseline](../ops/LLM%20Server%20Baseline.md) "Change now" recommends `--no-mmproj`, on the grounds that nothing uses image input. That stops being true here. Before step 1:

- Check `/props` on central and confirm `vision: true`.
- Update the baseline doc: drop `--no-mmproj` from the recommended command, and replace "nothing lost" in the VRAM table with the 0.6–0.9 GB the projector costs.
- ~~Check `/props`~~ and ~~update the baseline doc~~: done Dec 1 (§2.1).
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
| `mime` | `text` | `image/png`, `image/jpeg` or `image/webp`, after resizing |
| `width`, `height` | `int` | For layout without loading the image |
| `bytes` | `bytea` | The resized image (§5) |
| `caption` | `text`, nullable | Set by `describe_image` (§4); null until then |
| `created_at` | `timestamptz` | |

Index on `message_id`.

**Why Postgres rather than disk:** backups and deletes come from what's already there (deleting a conversation cascades), there's no second store to keep in step, and resized chat images are about 100–400 KB. If attachments ever grow into the gigabytes, the `bytes` column moves to disk or object storage behind the same serving route, and nothing else changes.

`Message` gains a relationship, `attachments`, loaded explicitly where it's needed. It keeps `lazy="raise"` like the others.

## 4. What the model sees

**The newest user message sends its images. Older messages send captions.**

- **This turn:** the latest user message's `content` becomes a list of parts, the text followed by one `{"type": "image_url", "image_url": {"url": "data:<mime>;base64,..."}}` per image. llama-server takes the OpenAI format as is, so `llm.stream_chat` doesn't change.
- **After the reply:** follow-up work in the job, like titling, calls `describe_image(bytes) -> caption` for each image without one and saves the caption. It is one non-thinking vision call per image, prompted to describe the image plainly and copy any visible text word for word.
- **Older turns:** an image is sent as text, `[Image: <caption>]`, after the message's own text. With no caption yet (captioning failed or is still running), it is sent as `[Image: not described]`.
- **Summaries:** `_fold` sees the same text form, so the summary can mention what an image showed.

Why: on a 32k context, a few screenshots sent on every turn would push out most of the history. A caption costs tens of tokens, against several hundred to a couple of thousand for the image itself. The cost is that a later question about a detail the caption missed gets a worse answer. You can re-attach the image, and a later "look again" tool can be added in the Agent Loop (Library Service §3, "Search, then look").

`describe_image` lives in `app/vision.py`, apart from chat, so the library can reuse it (Library Service §3, Q11).

### 4.1 Code that assumes `content` is a string

Each of these needs a change:

| Where | Today | Change |
|---|---|---|
| `context.build_prompt` | `{"role", "content": m.content}` | Build parts for the latest user message when it has attachments, and the caption form for older ones. Takes the attachments as an argument, so it stays a pure function |
| `context.load_prompt`, `_unsummarized` | Loads messages | Also loads their attachments, in one extra query by `message_id IN (...)` |
| `orchestrator.with_evidence` | `last["content"] + text` | When `content` is a list, append the evidence to the text part |
| `turns._check_size` | Counts the text | Adds `image_tokens(w, h)` per attached image |
| `llm.count_prompt` | `/apply-template` + `/tokenize` | Image parts can't be tokenized as text. Count the prompt with each image part removed, then add `image_tokens(w, h)` per image. Still exact (§2.1) |
| `ensure_within_budget`, `drop_oldest` | `count_text(message.content)` | Count the caption form, which is what older messages send |
| `scripts/decision_test.py` | `build_prompt(None, [...])` | Pass no attachments |

`image_tokens(w, h) = ceil(w/32) * ceil(h/32) + 2`, in `app/vision.py`, measured in §2.1. Re-check it if the model or the llama.cpp build changes. A test pins it against a recorded `prompt_n`.

### 4.2 Decision calls

The orchestrator's decision calls get the same prompt, images included. A screenshot of an error should be able to steer it toward the Observability Agent. llama-server encodes an image once per request, so decisions plus the reply means two to four encodes of the same image. That should be measured in step 2. If it's slow, the decision calls fall back to the text form, `[Image attached]`, and only the reply sees the image (Q2).

## 5. API

**`POST /api/attachments`**: multipart, one file per call, uploaded when you attach it rather than when you send. Returns `{id, mime, width, height}`.

- Checks the type by the file's bytes rather than its name or header, using Pillow. Anything other than PNG, JPEG or WebP is 415.
- 10 MB cap on the upload (413), then Pillow resizes to at most 1568 px on the long edge **and** at most `IMAGE_MAX_PIXELS` (default 1,000,000, about 980 tokens; Q5), drops EXIF (location data included) and applies its orientation, and saves as JPEG q85. PNGs with transparency or under 1568 px stay PNG.
- Saved with `message_id` null. Unclaimed rows older than a day are deleted at startup, next to the existing startup cleanup in `jobs.py`. There's no periodic job yet, and a restart now and then is enough for a single user.

**`POST /api/chat`**: `ChatRequest` gains `attachment_ids: list[UUID] = []` (at most 4).

- Each id must be the caller's and unclaimed, or the request is 400. Claimed in the same transaction that saves the user message.
- `content` may be empty when there's at least one attachment. The model then gets just the images, which in practice means "what is this?".
- Not allowed when regenerating, since a regenerate reuses the saved message and its attachments.

**`GET /api/attachments/{id}`**: the image, with its owner checked (404 for someone else's) and `Cache-Control: private, max-age=31536000, immutable`, since an attachment never changes.

**`GET /api/conversations/{id}`**: `MessageOut` gains `attachments: list[AttachmentOut]` (`id`, `mime`, `width`, `height`, `caption`). The frontend builds the URL from the id.

**Events**: `attachment.uploaded` (size before and after, mime), `attachment.rejected` (reason), and `vision.caption` (attachment id, latency, tokens, or the error). They show in the Monitor like the rest.

## 6. Frontend

- **Composer**: a paperclip button, paste (`onPaste` reading image files from `clipboardData`) and drag and drop onto the chat. Each image uploads straight away and shows as an attachment chip (Design System: raised glass, `--r-xs`, ✕) with a thumbnail and a spinner while uploading. Send waits for uploads in progress, and a failed upload shows on its chip.
- **Message bubble**: thumbnails above the user message's text, sized from `width` and `height` so nothing shifts while they load. Clicking one opens it full size in a simple lightbox.
- **Caption**: shown as the image's `alt` text, and in the lightbox under a "What Virgil saw" line, so you can see what later turns will be working from.
- Not here: editing a sent message's images, or reordering them.

## 7. Build order

| # | Step | How to check it |
|---|---|---|
| 1 ✅ | §2: confirm vision on central and update the baseline doc. Measure what an image costs | Done Dec 1: §2.1 |
| 2 | Migration for `attachments`, `POST/GET /api/attachments`, resizing, cleanup | Upload a 6 MB phone photo: it comes back at 1568 px with no EXIF; a `.txt` renamed to `.png` is 415; another user's id is 404 |
| 3 | `attachment_ids` on `POST /api/chat`, `build_prompt` parts, `with_evidence`, counting (§4.1) | Tests: a prompt with an attachment has parts on the last message only; evidence lands in the text part; `_check_size` counts the estimate. Manually: "what does this error say?" with a screenshot answers from its text |
| 4 | `app/vision.py` `describe_image`, captions after the reply, the text form for older turns, `vision.caption` events | Ask a follow-up about the image two turns later and it answers from the caption; the second turn's prompt has no image part |
| 5 | Frontend: composer, chips, thumbnails, lightbox | Paste a screenshot, send, reload: the thumbnail and caption are still there |

Steps 1 to 3 already give you "upload an image and the model reads it", with older turns sending `[Image: not described]` until step 4.

## 8. Open questions

1. **Caption for older turns, or resend the images?** Leaning caption (§4). Resending is simpler but costs most of the context after a few screenshots.
2. **Images in decision calls?** Leaning yes, as long as step 2's measurement shows the repeated encodes are cheap (§4.2).
3. **Thinking mode with images.** Does the thinking budget need raising on image turns, since reading a dense screenshot takes reasoning? Check once step 3 is built.
4. **Retention.** Attachments live as long as their conversation. Is that enough, or should there be a per-user size total?
5. **Pixel cap.** At 16k context, 1568×1568 (2.4k tokens) is too much to allow four of. Leaning toward a 1 MP cap (~980 tokens), which still reads a full-screen screenshot's text. Check that in step 3 with a real dense screenshot, and raise the cap once the server moves to 32k.
