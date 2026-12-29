import type { TaskStatus } from "@/lib/api";

// What a stage tab shows: a ref, or a list with its filters. Never content: each
// renderer loads its own data (docs/specs/Core Model.md §5.1).
export type Target = { ref: string } | { list: "tasks"; project?: string; status?: TaskStatus[] };

// D-2, T-86, W-12, P-3.
const REF = /^[A-Z]{1,3}-[1-9]\d*$/;

const STATUSES: readonly TaskStatus[] = ["todo", "in_progress", "done", "dropped"];

// The form a target takes in the URL (?open=) and in storage: "D-2", "tasks",
// "tasks:Virgil", "tasks:Virgil:todo,in_progress", "tasks::done".
export function formatTarget(t: Target): string {
  if ("ref" in t) return t.ref;
  const parts = ["tasks", t.project ? encodeURIComponent(t.project) : "", t.status?.join(",") ?? ""];
  while (parts.length > 1 && !parts[parts.length - 1]) parts.pop();
  return parts.join(":");
}

// Anything malformed is null, so a hand-edited URL can't put junk on the stage.
export function parseTarget(s: string): Target | null {
  if (REF.test(s)) return { ref: s };
  const [kind, project, status, ...rest] = s.split(":");
  if (kind !== "tasks" || rest.length) return null;
  const t: Target = { list: "tasks" };
  if (project) {
    try {
      t.project = decodeURIComponent(project);
    } catch {
      return null;
    }
  }
  if (status) {
    const list = status.split(",");
    if (!list.every((x) => (STATUSES as readonly string[]).includes(x))) return null;
    t.status = list as TaskStatus[];
  }
  return t;
}

export function sameTarget(a: Target, b: Target): boolean {
  return formatTarget(a) === formatTarget(b);
}
