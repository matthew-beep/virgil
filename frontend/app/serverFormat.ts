// Formatting shared by the Server card, sheet and turn view.

export function levelTone(level: string): string {
  switch (level.toUpperCase()) {
    case "ERROR":
    case "CRITICAL":
      return "attention";
    case "WARNING":
      return "warning";
    default:
      return "";
  }
}

// 18:04:09, in the browser's time zone.
export function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

// The clock, with the date in front when it isn't today.
export function when(iso: string): string {
  const at = new Date(iso);
  if (at.toDateString() === new Date().toDateString()) return clock(iso);
  return `${at.toLocaleDateString(undefined, { month: "short", day: "numeric" })} ${clock(iso)}`;
}

// The data's short fields, as `key=value`; long text (a traceback) stays in the details.
export function summarize(data: Record<string, unknown>): string {
  return Object.entries(data)
    .filter(([, v]) => v !== null && v !== undefined && typeof v !== "object" && !(typeof v === "string" && v.length > 80))
    .slice(0, 6)
    .map(([k, v]) => `${k}=${typeof v === "number" && !Number.isInteger(v) ? v.toFixed(1) : v}`)
    .join("  ");
}

// 840 ms, 4.3 s, 2 m 22 s.
export function seconds(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  return `${Math.floor(ms / 60_000)} m ${Math.round((ms % 60_000) / 1000)} s`;
}

// What the sheet highlights: one turn, by its job id or the request that
// started it (docs/specs/Monitor.md §9: the request's access line and
// message.sent carry only the request id).
export type Highlight = { job: string; hex: string; request: string | null };

export function highlightOf(job: string | null, request: string | null | undefined): Highlight | null {
  return job ? { job, hex: job.replace(/-/g, ""), request: request ?? null } : null;
}

// Server lines carry ids as hex; the API wants the dashed form.
export function dashed(hex: string): string {
  const h = hex.replace(/-/g, "");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
