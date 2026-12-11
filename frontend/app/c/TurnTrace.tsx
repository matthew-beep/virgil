import { useEffect, useId, useState } from "react";

import type { DecisionStep, ToolStep, TurnStep } from "@/hooks/useChat";

import Orb from "@/components/ui/Orb";
import { agentName, liveLabel, liveOrb } from "@/lib/format/liveLabel";
import "./TurnTrace.css";

// The work behind one reply, as one block above it: who decided what, which
// agent ran which tool, what came back. Always one line, folded unless the
// reader opens it; opened mid-turn, the steps can be watched landing. The
// round 3 design in the "Virgil — Conversation view" canvas;
// docs/specs/"Agent Loop.md" §3.7.
//
// One renderer per step kind; a kind it doesn't know never reaches here
// (useChat skips it). Indent shows who did the work: the orchestrator at the
// rule, an agent's steps one level in.
export default function TurnTrace({
  steps,
  working,
  writing,
  status,
  startedAt,
}: {
  steps: TurnStep[];
  // The turn is still deciding or running agents: the reply hasn't started.
  working: boolean;
  // The reply itself is streaming in: the head says so until it's done.
  writing: boolean;
  // What it's doing right now ("Deciding…", "services_agent running…").
  status?: string;
  // When the job started (epoch ms), so rejoining a running reply keeps its time.
  startedAt?: number;
}) {
  const [userOpen, setUserOpen] = useState(false);
  const id = useId();
  const busy = working || writing;
  const elapsed = useElapsed(busy, startedAt);
  // Folded unless the reader opens it, working or not.
  const open = userOpen;

  const total = steps.reduce((sum, s) => sum + s.latency_ms, 0);
  const agents = [...new Set(steps.filter(isTool).map((s) => s.agent))];
  // Agents that made their own decisions: their tools sit under those, a level deeper.
  const modelLoop = new Set(
    steps.flatMap((s) => (s.kind === "decision" && s.decision.agent ? [s.decision.agent] : [])),
  );
  const summary = agents.length ? `Checked ${agents.map(agentName).join(", ")} ·` : "Planned in";

  return (
    <div className={`trace${open ? " open" : ""}`}>
      <button
        type="button"
        className="trace-head"
        // Tells ChatViewport the block's height change is a toggle, not a scroll.
        data-toggle
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setUserOpen((o) => !o)}
      >
        <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" aria-hidden="true">
          <path d="M9 6l6 6-6 6" />
        </svg>
        {busy && <Orb kind={working ? liveOrb(steps, status) : "composing"} size={16} className="trace-orb" />}
        <span className={busy ? "trace-working trace-shimmer" : undefined}>
          {working ? liveLabel(steps, status) : writing ? "Writing…" : summary}
        </span>
        <span className="trace-time">{formatMs(busy ? elapsed : total)}</span>
      </button>
      <div className="trace-body" id={id} inert={!open}>
        <div>
          <ol className="trace-steps">
            {steps.map((step, i) =>
              step.kind === "decision" ? (
                <DecisionRow key={i} step={step} first={i === 0} />
              ) : (
                <ToolRow key={i} step={step} depth={modelLoop.has(step.agent) ? 2 : 1} />
              ),
            )}
            {working && status && (
              <li className="trace-step trace-pending" data-depth={status.endsWith(" running…") ? 1 : 0}>
                <Orb kind={liveOrb(steps, status)} size={14} className="trace-orb" />
                <span className="trace-shimmer">{status}</span>
              </li>
            )}
          </ol>
        </div>
      </div>
    </div>
  );
}

// A decision: who made it, then where it led. Only the first one says what the
// turn is after; later ones restate it, so they show just their next move.
function DecisionRow({ step, first }: { step: DecisionStep; first: boolean }) {
  const { objective, next_action, agent, calls, outcome } = step.decision;
  return (
    <li className="trace-step" data-depth={agent ? 1 : 0}>
      <span className="trace-actor">
        <span className={agent ? "trace-name mono" : "trace-name"}>{agent ?? "Orchestrator"}</span>
        <span className="trace-time">{formatMs(step.latency_ms)}</span>
      </span>
      {first && objective && <span className="trace-text">{objective}</span>}
      <span className="trace-arrow">
        <span className="mono" aria-hidden="true">
          →
        </span>
        {next_action === "ask_user" ? (
          // The reply asks you (Bugs and Issues B8).
          "asks you"
        ) : next_action ? (
          <>
            asks <span className="trace-chip">{next_action}</span>
          </>
        ) : agent && calls?.length ? (
          <>
            calls{" "}
            {calls.map((c, i) => (
              <span key={i} className="trace-tag">
                {c.name}
              </span>
            ))}
          </>
        ) : agent ? (
          outcome === "not_found" ? "couldn't find it" : outcome === "partial" ? "reports back, in part" : "reports back"
        ) : (
          "answers"
        )}
      </span>
    </li>
  );
}

// A tool an agent ran, and what came back.
function ToolRow({ step, depth }: { step: ToolStep; depth: number }) {
  return (
    <li className="trace-step" data-depth={depth}>
      <span className="trace-tool">
        <span className="trace-name mono">{step.agent}</span>
        ran
        <span className="trace-tag">{step.name}</span>
        <span className="trace-time">{formatMs(step.latency_ms)}</span>
      </span>
      {step.ok ? (
        step.result && <ResultItems result={step.result} />
      ) : (
        <span className="trace-items">
          <span className="trace-item bad">
            <span className="trace-dot" aria-hidden="true" />
            <span className="trace-value">{step.error ?? "failed"}</span>
          </span>
        </span>
      )}
    </li>
  );
}

// A result's `checks` (name → "ok" or a reason) get green and red dots, always
// in view; the rest is what the tool returned, folded until opened: a file's
// lines can run to hundreds. See ToolResult in app/tools/base.py.
function ResultItems({ result }: { result: Record<string, unknown> }) {
  const { checks, ...rest } = result;
  const statuses = isStringMap(checks) ? Object.entries(checks) : [];
  const facts = Object.entries(isStringMap(checks) ? rest : result).filter(([, v]) => v != null);
  return (
    <>
      {statuses.length > 0 && (
        <span className="trace-items">
          {statuses.map(([name, status]) => (
            <span key={name} className={`trace-item ${status === "ok" ? "good" : "bad"}`}>
              <span className="trace-dot" aria-hidden="true" />
              <span className="trace-key">{name}</span>
              <span className="trace-value">{status}</span>
            </span>
          ))}
        </span>
      )}
      {facts.length > 0 && (
        <details className="trace-result">
          <summary>result</summary>
          <dl>
            {facts.map(([name, value]) => (
              <div key={name}>
                <dt className="trace-key">{name}</dt>
                <dd className="trace-value">
                  {typeof value === "object" ? JSON.stringify(value, null, 2) : String(value)}
                </dd>
              </div>
            ))}
          </dl>
        </details>
      )}
    </>
  );
}

// Milliseconds since `running` turned on, ticking while it stays on.
// Time since `startedAt` (when the job started), or since `running` turned on
// when that isn't known.
function useElapsed(running: boolean, startedAt?: number): number {
  const [start, setStart] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (!running) return;
    const begun = Date.now();
    setStart(startedAt ?? begun);
    setNow(begun);
    const timer = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(timer);
  }, [running, startedAt]);
  return start === null ? 0 : Math.max(0, now - start);
}

function isTool(step: TurnStep): step is ToolStep {
  return step.kind === "tool";
}

function isStringMap(value: unknown): value is Record<string, string> {
  return typeof value === "object" && value !== null && Object.values(value).every((v) => typeof v === "string");
}

function formatMs(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`;
}
