import type { ApiClient } from "./client";
import type { TaskCreate, TaskDetail, TaskList, TaskStatus, TaskUpdate } from "./index";

// The user's task list (docs/specs/Tasks.md §5.1, step 7). The same tasks Claude
// Code reads and changes over MCP; writes from here are recorded as "web".

export type TaskFilters = {
  // A project's name, "none" for General tasks, or left out for all.
  project?: string;
  // Left out: the open ones (todo and in progress).
  statuses?: TaskStatus[];
  text?: string;
};

export function listTasks(api: ApiClient, filters: TaskFilters, signal?: AbortSignal): Promise<TaskList> {
  const params = new URLSearchParams();
  if (filters.project) params.set("project", filters.project);
  for (const s of filters.statuses ?? []) params.append("status", s);
  if (filters.text?.trim()) params.set("text", filters.text.trim());
  const query = params.toString();
  return api.json<TaskList>(`/api/tasks${query ? `?${query}` : ""}`, { signal });
}

export function getTask(api: ApiClient, ref: string, signal?: AbortSignal): Promise<TaskDetail> {
  return api.json<TaskDetail>(`/api/tasks/${encodeURIComponent(ref)}`, { signal });
}

// One task, added at the end of its level. ApiError 422 for an unknown project.
export function createTask(api: ApiClient, task: TaskCreate): Promise<TaskDetail> {
  return api.json<TaskDetail>("/api/tasks", { method: "POST", body: task });
}

// Change only the fields given. `project: null` makes it a General task.
export function updateTask(api: ApiClient, ref: string, changes: TaskUpdate): Promise<TaskDetail> {
  return api.json<TaskDetail>(`/api/tasks/${encodeURIComponent(ref)}`, { method: "PATCH", body: changes });
}
