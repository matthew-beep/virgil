import type { ApiClient } from "./client";
import type { Attachment } from "./index";

// Upload one image for a message not sent yet. The backend checks it is a PNG,
// JPEG or WebP, resizes it and strips its metadata; send its id with the
// message (ChatRequest.attachment_ids). See docs/specs/"Image Chat.md" §5.
//
// Throws ApiError for 413 (over 10 MB or too many pixels) and 415 (not an
// image it accepts), NetworkError if the backend can't be reached.
export function uploadAttachment(api: ApiClient, file: Blob, filename = "image"): Promise<Attachment> {
  const form = new FormData();
  form.append("file", file, filename);
  // Generous: a phone photo over a slow link, then decoding and resizing.
  return api.json<Attachment>("/api/attachments", { method: "POST", body: form, timeoutMs: 60_000 });
}

// Where the browser loads an attachment's image from (an <img src>).
export function attachmentUrl(api: ApiClient, id: string): string {
  return api.url(`/api/attachments/${encodeURIComponent(id)}`);
}
