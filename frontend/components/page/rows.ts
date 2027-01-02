// Reading rows for a block: where, sort, limit, and formatting a value.
// In the sandbox this runs in the browser over example rows. Once pages are
// saved, the server does the filtering in SQL (Page Format §5) and these
// stay for formatting.

import type { Field, Row, Table, Value, Where } from "./types";

// A local day as YYYY-MM-DD, `days` from today.
export function isoDay(days = 0): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function matches(row: Row, where: Where | undefined, table: Table): boolean {
  if (!where) return true;
  for (const [key, want] of Object.entries(where)) {
    if (key === "last_days") {
      const date = table.fields.find((f) => f.kind === "date");
      const got = date ? row.values[date.key] : null;
      if (typeof got !== "string" || got < isoDay(-(want as number))) return false;
    } else if (row.values[key] !== want) {
      return false;
    }
  }
  return true;
}

// Newest first by the table's first date field (a log). A table without a
// date, like a plan or a list, stays in the order it was entered.
export function newestFirst(rows: Row[], table: Table): Row[] {
  const date = table.fields.find((f) => f.kind === "date");
  if (!date) return rows;
  return [...rows].reverse().sort((a, b) => String(b.values[date.key] ?? "").localeCompare(String(a.values[date.key] ?? "")));
}

export function sortRows(rows: Row[], field: string, dir: "asc" | "desc" = "asc"): Row[] {
  const sign = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = a.values[field];
    const y = b.values[field];
    if (x == null) return 1;
    if (y == null) return -1;
    if (typeof x === "number" && typeof y === "number") return (x - y) * sign;
    return String(x).localeCompare(String(y)) * sign;
  });
}

const DAY = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

export function formatValue(value: Value | undefined, field: Field): string {
  if (value == null || value === "") return "–";
  switch (field.kind) {
    case "yes_no":
      return value ? "Yes" : "No";
    case "number":
      return field.unit ? `${value} ${field.unit}` : String(value);
    case "date": {
      if (value === isoDay()) return "Today";
      const d = new Date(`${value}T12:00:00Z`);
      return Number.isNaN(d.getTime()) ? String(value) : DAY.format(d);
    }
    default:
      return String(value);
  }
}
