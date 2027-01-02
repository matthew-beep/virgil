import type { ApiClient } from "./client";
import type { PageCheckResult } from "./index";

// Every problem with a page and its tables (docs/specs/Page Format.md), from
// app/pages.py, the same rules saving will use. Nothing is saved.
export function checkPage(api: ApiClient, page: unknown, tables: unknown[], signal?: AbortSignal): Promise<PageCheckResult> {
  return api.json<PageCheckResult>("/api/pages/check", { method: "POST", body: { page, tables }, signal });
}
