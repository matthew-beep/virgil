import type { ApiClient } from "./client";
import type { ProjectList, ProjectRow, ProjectUpdate } from "./index";

// The user's projects (docs/specs/Projects.md), for every page that shows or
// picks one. Archived ones are included, marked.
export function listProjects(api: ApiClient, signal?: AbortSignal): Promise<ProjectList> {
  return api.json<ProjectList>("/api/projects", { signal });
}

// ApiError 422 for a name that's taken or reserved.
export function createProject(api: ApiClient, name: string): Promise<ProjectRow> {
  return api.json<ProjectRow>("/api/projects", { method: "POST", body: { name } });
}

// Rename, archive or restore: only the fields given change.
export function updateProject(api: ApiClient, id: string, changes: ProjectUpdate): Promise<ProjectRow> {
  return api.json<ProjectRow>(`/api/projects/${encodeURIComponent(id)}`, { method: "PATCH", body: changes });
}
