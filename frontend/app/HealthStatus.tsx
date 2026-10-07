"use client";

import { useEffect, useState } from "react";

// The FastAPI backend — health is the first thing the frontend reads from it.
const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";
const POLL_MS = 15_000;

// Order shown in the bar; matches the keys GET /api/health returns.
const SERVICES = ["llm", "postgres", "qdrant"] as const;

type Health = Partial<Record<(typeof SERVICES)[number], string>>;

type State =
  | { kind: "loading" }
  | { kind: "down"; reason: string } // backend itself didn't answer
  | { kind: "up"; health: Health };

async function fetchHealth(): Promise<State> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/health`, {
      cache: "no-store",
      signal: AbortSignal.timeout(8_000),
    });
    // 503 still carries the per-service body — only a missing body means the backend is broken.
    return { kind: "up", health: await res.json() };
  } catch (err) {
    return { kind: "down", reason: (err as Error).name === "TimeoutError" ? "timed out" : "unreachable" };
  }
}

export default function HealthStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      // Skip polls while the tab is in the background; catch up when it's shown again.
      if (document.hidden) return;
      const next = await fetchHealth();
      if (!cancelled) setState(next);
    };

    poll();
    const id = setInterval(poll, POLL_MS);
    document.addEventListener("visibilitychange", poll);
    return () => {
      cancelled = true;
      clearInterval(id);
      document.removeEventListener("visibilitychange", poll);
    };
  }, []);

  return (
    <div className="health" aria-live="polite">
      <Item name="backend" status={state.kind === "down" ? state.reason : state.kind === "up" ? "ok" : undefined} />
      {SERVICES.map((name) => (
        <Item key={name} name={name} status={state.kind === "up" ? (state.health[name] ?? "missing") : undefined} />
      ))}
    </div>
  );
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
