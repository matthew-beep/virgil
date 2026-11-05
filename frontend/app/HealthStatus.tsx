"use client";

import { useHealth } from "@/hooks/useHealth";
import { NetworkError } from "@/lib/api";

import Rise from "./Rise";

// Order shown in the list; matches the fields GET /api/health returns.
const SERVICES = ["llm", "postgres", "qdrant"] as const;

// Every status to show: undefined means not known yet (loading, or the backend is
// down so it can't say).
export function useServiceStatuses(): { name: string; status?: string }[] {
  const { data, error, isPending } = useHealth();
  // The backend's own status: unknown while loading, otherwise whether it answered.
  const backend = isPending ? undefined : error ? describe(error) : "ok";
  return [
    { name: "backend", status: backend },
    // Unknown when the backend itself didn't answer — it can't report on the rest.
    ...SERVICES.map((name) => ({ name, status: error ? undefined : data?.[name] })),
  ];
}

export default function HealthStatus() {
  const services = useServiceStatuses();
  const known = services.filter((s) => s.status !== undefined);
  const down = known.filter((s) => s.status !== "ok").length;

  return (
    <section className="section" aria-labelledby="system-health">
      <div className="section-head">
        <h2 className="section-title" id="system-health">
          System health
        </h2>
        <span className="status-line">
          {known.length === 0 ? "CHECKING" : down ? `${down} DOWN` : `${known.length} OK`}
        </span>
      </div>
      <Rise className="card health-card">
        <ul className="health" aria-live="polite">
          {services.map((s) => (
            <Item key={s.name} {...s} />
          ))}
        </ul>
      </Rise>
    </section>
  );
}

function describe(error: Error): string {
  if (error instanceof NetworkError) return error.reason === "timeout" ? "timed out" : "unreachable";
  return "error";
}

function Item({ name, status }: { name: string; status?: string }) {
  const tone = status === undefined ? "" : status === "ok" ? "done" : "attention";
  return (
    <li className="health-item">
      <span className={`dot ${tone}`} />
      {name}
      <span className={`pill ${tone}`} title={status}>
        {status ?? "unknown"}
      </span>
    </li>
  );
}
