"use client";

import { useHealth } from "@/hooks/useHealth";
import { NetworkError } from "@/lib/api";

import Rise from "../ui/Rise";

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

// What each service being down means, for Home's card.
const DOWN: Record<string, { name: string; means: string }> = {
  backend: { name: "The backend", means: "Nothing on this page can update until it’s back" },
  llm: { name: "The model", means: "Replies are paused until it’s back" },
  postgres: { name: "Postgres", means: "Conversations can’t load or save until it’s back" },
  qdrant: { name: "Qdrant", means: "Search over your files is off until it’s back" },
};

// Home's word on the services (canvas "Virgil — Smell cleanup", Home —
// proposed): nothing while they're all up; one card when any is down.
export function ServiceDown() {
  const services = useServiceStatuses();
  const { refetch, isFetching } = useHealth();
  const down = services.filter((s) => s.status !== undefined && s.status !== "ok");
  if (!down.length) return null;
  const one = down.length === 1 ? DOWN[down[0].name] : undefined;
  const title = one
    ? `${one.name} isn’t answering`
    : `${down.length} services aren’t answering`;
  const sub = one ? one.means : down.map((s) => DOWN[s.name]?.name ?? s.name).join(", ");
  return (
    <Rise className="card service-down" role="status" aria-label="Service down">
      <span className="dot attention" aria-hidden="true" />
      <span className="service-down-text">
        <span className="service-down-title">{title}</span>
        <span className="service-down-sub">{sub}</span>
      </span>
      <button type="button" className="btn" onClick={() => void refetch()} disabled={isFetching}>
        {isFetching ? "Checking…" : "Check again"}
      </button>
    </Rise>
  );
}
