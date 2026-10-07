"use client";

import { useHealth } from "@/hooks/useHealth";
import { NetworkError } from "@/lib/api";

// Order shown in the bar; matches the fields GET /api/health returns.
const SERVICES = ["llm", "postgres", "qdrant"] as const;

export default function HealthStatus() {
  const { data, error, isPending } = useHealth();

  // The backend's own status: unknown while loading, otherwise whether it answered.
  const backend = isPending ? undefined : error ? describe(error) : "ok";

  return (
    <div className="health" aria-live="polite">
      <Item name="backend" status={backend} />
      {SERVICES.map((name) => (
        // Unknown when the backend itself didn't answer — it can't report on the rest.
        <Item key={name} name={name} status={error ? undefined : data?.[name]} />
      ))}
    </div>
  );
}

function describe(error: Error): string {
  if (error instanceof NetworkError) return error.reason === "timeout" ? "timed out" : "unreachable";
  return "error";
}

// status undefined = not known yet (loading, or the backend is down so it can't say).
function Item({ name, status }: { name: string; status?: string }) {
  const tone = status === undefined ? "unknown" : status === "ok" ? "ok" : "bad";
  return (
    <span className="health-item" title={status ?? "unknown"}>
      <span className={`health-dot ${tone}`} />
      {name}
      {tone === "bad" && <span className="health-reason">{status}</span>}
    </span>
  );
}
