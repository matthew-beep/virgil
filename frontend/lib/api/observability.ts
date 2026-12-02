import type { ApiClient } from "./client";
import type { Agent, EventOut, EventPage, MarkedSeen, MarkSeen, Timeline, Turn } from "./index";

// The dashboard's reads (backend/app/api/events.py, jobs.py, agents.py), all
// thin wrappers over app/observability.py. docs/specs/Monitor.md §10–11.

export type EventFilters = {
  level?: EventOut["level"];
  kind?: string[];
  job_id?: string;
  request_id?: string;
  text?: string;
  // At or after this time (ISO, with an offset).
  since?: string;
  // Rows with no user: a crash before auth ran.
  include_unowned?: boolean;
  // Older than this event's id: the next page.
  before?: string;
  limit?: number;
};

// Newest first, one page at a time.
export function listEvents(api: ApiClient, filters: EventFilters = {}, signal?: AbortSignal): Promise<EventPage> {
  return api.json<EventPage>(`/api/events${query(filters)}`, { signal });
}

// Recent turns, newest first: what each was asked, what it ran, how long it took.
export function listTurns(
  api: ApiClient,
  filters: { status?: Turn["status"]; state?: "unseen"; conversation_id?: string; limit?: number } = {},
  signal?: AbortSignal,
): Promise<Turn[]> {
  return api.json<Turn[]>(`/api/jobs${query(filters)}`, { signal });
}

// Mark finished jobs seen: some by id, a conversation's, or all
// (docs/specs/Monitor.md §13.1). Running ones and seen ones are left alone.
export function markSeen(api: ApiClient, target: MarkSeen, signal?: AbortSignal): Promise<MarkedSeen> {
  return api.json<MarkedSeen>("/api/jobs/seen", { method: "POST", body: target, signal });
}

// One turn start to finish. Throws ApiError 404 if it doesn't exist or isn't yours.
export function getTimeline(api: ApiClient, jobId: string, signal?: AbortSignal): Promise<Timeline> {
  return api.json<Timeline>(`/api/jobs/${encodeURIComponent(jobId)}/timeline`, { signal });
}

export function listAgents(api: ApiClient, signal?: AbortSignal): Promise<Agent[]> {
  return api.json<Agent[]>("/api/agents", { signal });
}

// ?a=1&kind=x&kind=y, leaving out what's unset.
function query(params: Record<string, string | number | boolean | string[] | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === "") continue;
    for (const v of Array.isArray(value) ? value : [value]) search.append(key, String(v));
  }
  const s = search.toString();
  return s ? `?${s}` : "";
}
