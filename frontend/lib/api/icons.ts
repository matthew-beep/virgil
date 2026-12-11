import type { ApiClient } from "./client";

// Where the browser loads a cited site's favicon from (app/api/icons.py).
export function iconUrl(api: ApiClient, host: string): string {
  return api.url(`/api/icons/${encodeURIComponent(host)}`);
}
