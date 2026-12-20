export type Due = { label: string; state: "overdue" | "today" | "later" };

// A due day ("2026-12-31") next to today, both in this browser's time zone:
// Today, Tomorrow, the weekday within a week, otherwise the date.
export function formatDue(day: string, now = new Date()): Due {
  const [y, m, d] = day.split("-").map(Number);
  const due = new Date(y, m - 1, d);
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  // Rounded: a day is 23 or 25 hours when the clocks change.
  const days = Math.round((due.getTime() - today.getTime()) / 86_400_000);
  if (days === 0) return { label: "Today", state: "today" };
  if (days === 1) return { label: "Tomorrow", state: "later" };
  if (days > 1 && days < 7) return { label: due.toLocaleDateString(undefined, { weekday: "short" }), state: "later" };
  const year = due.getFullYear() === today.getFullYear() ? undefined : "numeric";
  return {
    label: due.toLocaleDateString(undefined, { month: "short", day: "numeric", year }),
    state: days < 0 ? "overdue" : "later",
  };
}
