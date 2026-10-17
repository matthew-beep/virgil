import type { ApiClient } from "./client";
import type { ChatRequest, ChatStarted } from "./index";

// Send a message and start the reply. Returns as soon as the reply job has
// started; follow it with streamJob(api, job_id) (./jobs.ts).
//
// Throws ApiError for 404 (conversation not found), 409 (a reply is already
// running in it) and 422, NetworkError if the backend can't be reached.
export function sendMessage(api: ApiClient, body: ChatRequest): Promise<ChatStarted> {
  return api.json<ChatStarted>("/api/chat", { method: "POST", body });
}
