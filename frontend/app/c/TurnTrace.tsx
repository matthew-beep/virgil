import { useEffect, useState } from "react";

import type { DecisionStep, ToolStep, TurnStep } from "@/hooks/useChat";

import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@/components/ui/Collapsible";
import Orb from "@/components/ui/Orb";
import {
  describeToolStep,
  liveLabel,
  liveOrb,
  turnSummary,
  type StepIconKind,
} from "@/lib/format/liveLabel";
import "./TurnTrace.css";

// The work behind one reply, as a quiet editorial activity thread above it:
// folded to one plain line by default, opening into human-readable steps with
// soft icons and inline previews rather than raw orchestrator/tool logs.
// Full technical details remain available in /jobs/[id].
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
  const busy = working || writing;
  const elapsed = useElapsed(busy, startedAt);
  const open = userOpen;

  const total = steps.reduce((sum, s) => sum + s.latency_ms, 0);
  const toolSteps = steps.filter(isTool);
  const firstObjective = steps.find(isDecision)?.decision.objective;
  const summary = turnSummary(steps);

  return (
    <Collapsible open={open} onOpenChange={setUserOpen} className={`trace${open ? " open" : ""}`}>
      <CollapsibleTrigger
        className="trace-head"
        // Tells ChatViewport the block's height change is a toggle, not a scroll.
        data-toggle
      >
        <svg
          width="11"
          height="11"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.4"
          strokeLinecap="round"
          aria-hidden="true"
        >
          <path d="M9 6l6 6-6 6" />
        </svg>
        {busy && <Orb kind={working ? liveOrb(steps, status) : "composing"} size={15} className="trace-orb" />}
        <span className={busy ? "trace-working trace-shimmer" : undefined}>
          {working ? liveLabel(steps, status) : writing ? "Writing a reply…" : summary}
        </span>
        <span className="trace-time">· {formatMs(busy ? elapsed : total)}</span>
      </CollapsibleTrigger>

      <CollapsiblePanel keepMounted className="trace-body" inert={!open}>
        <div>
          <ol className="activity-steps">
            {toolSteps.map((step, i) => (
              <ToolActivityRow key={i} step={step} />
            ))}

            {!toolSteps.length && !working && (
              <li className="activity-step">
                <div className="activity-row static">
                  <span className="activity-left">
                    <span className="activity-ico done">
                      <StepIcon kind="check" />
                    </span>
                    <span className="activity-sentence">
                      {firstObjective || "Answered directly without extra lookups"}
                    </span>
                  </span>
                </div>
              </li>
            )}

            {working && (
              <li className="activity-step">
                <div className="activity-row static">
                  <span className="activity-left">
                    <Orb kind={liveOrb(steps, status)} size={14} className="trace-orb" />
                    <span className="activity-sentence trace-shimmer">{liveLabel(steps, status)}</span>
                  </span>
                </div>
              </li>
            )}
          </ol>
        </div>
      </CollapsiblePanel>
    </Collapsible>
  );
}

function ToolActivityRow({ step }: { step: ToolStep }) {
  const info = describeToolStep(step);
  const detail = extractDetail(step);
  const hasDetail = detail !== null;
  const [expanded, setExpanded] = useState(
    () => detail?.kind === "checks" && detail.items.some((c) => !c.ok),
  );

  const content = (
    <>
      <span className="activity-left">
        <span className={`activity-ico ${info.tone}`}>
          <StepIcon kind={info.icon} />
        </span>
        <span className="activity-sentence">
          {info.lead}
          {info.subject ? <> <em>{info.subject}</em></> : null}
          {info.tail ? ` ${info.tail}` : null}
        </span>
      </span>
      {info.outcome && (
        <span className={`activity-outcome ${info.tone}`}>{info.outcome}</span>
      )}
    </>
  );

  return (
    <li className={`activity-step${expanded ? " expanded" : ""}`}>
      {hasDetail ? (
        <button
          type="button"
          className="activity-row"
          data-toggle
          aria-expanded={expanded}
          onClick={() => setExpanded((e) => !e)}
        >
          {content}
        </button>
      ) : (
        <div className="activity-row static">{content}</div>
      )}

      {expanded && detail && <StepDetailPanel detail={detail} />}
    </li>
  );
}

type StepDetail =
  | { kind: "error"; message: string }
  | { kind: "checks"; items: { name: string; label: string; ok: boolean }[] }
  | { kind: "links"; items: { title: string; sub?: string }[]; more: number }
  | { kind: "facts"; items: { label: string; value: string }[] };

function extractDetail(step: ToolStep): StepDetail | null {
  if (!step.ok) {
    return { kind: "error", message: step.error ?? "Something went wrong while running this step." };
  }
  const result = step.result;
  if (!result) return null;

  // 1. Service health checks -> soft status pills
  const checks = result.checks;
  if (isStringMap(checks)) {
    const items = Object.entries(checks).map(([name, status]) => ({
      name,
      ok: status === "ok",
      label: status === "ok" ? `${friendlyName(name)} healthy` : `${friendlyName(name)} · ${status}`,
    }));
    if (items.length) return { kind: "checks", items };
  }

  // 2. Lists of titled results / threads / commits / tasks
  const listKey = ["results", "items", "tasks", "created", "commits", "repos"].find((k) =>
    Array.isArray(result[k]),
  );
  if (listKey) {
    const raw = result[listKey] as unknown[];
    const items: { title: string; sub?: string }[] = [];
    for (const entry of raw.slice(0, 5)) {
      if (!entry || typeof entry !== "object") continue;
      const obj = entry as Record<string, unknown>;
      const title =
        firstString(obj, ["title", "name", "message", "path", "ref"]) ??
        (typeof obj.url === "string" ? shortHost(obj.url) : undefined);
      if (!title) continue;
      const sub =
        (typeof obj.url === "string" ? shortHost(obj.url) : undefined) ??
        firstString(obj, ["project", "status", "subreddit", "author"]);
      items.push({ title: truncate(title, 88), sub });
    }
    if (items.length) {
      return { kind: "links", items, more: Math.max(0, raw.length - items.length) };
    }
  }

  // 3. Compact human-readable facts fallback
  const facts: { label: string; value: string }[] = [];
  for (const [k, v] of Object.entries(result)) {
    if (v == null || k === "ok" || k === "checks") continue;
    if (typeof v === "string" && v.trim()) {
      facts.push({ label: friendlyName(k), value: truncate(v.trim(), 220) });
    } else if (typeof v === "number" || typeof v === "boolean") {
      facts.push({ label: friendlyName(k), value: String(v) });
    }
    if (facts.length >= 4) break;
  }
  return facts.length ? { kind: "facts", items: facts } : null;
}

function StepDetailPanel({ detail }: { detail: StepDetail }) {
  if (detail.kind === "error") {
    return <div className="activity-note is-error">{detail.message}</div>;
  }

  if (detail.kind === "checks") {
    return (
      <div className="activity-note">
        <div className="activity-pills">
          {detail.items.map((item) => (
            <span key={item.name} className={`activity-pill${item.ok ? "" : " down"}`}>
              <span className="activity-pill-dot" aria-hidden="true" />
              {item.label}
            </span>
          ))}
        </div>
      </div>
    );
  }

  if (detail.kind === "links") {
    return (
      <div className="activity-note">
        <div className="activity-sources">
          {detail.items.map((item, i) => (
            <div key={i} className="activity-source-row">
              <span className="activity-source-title">{item.title}</span>
              {item.sub && <span className="activity-source-sub">{item.sub}</span>}
            </div>
          ))}
          {detail.more > 0 && <div className="activity-source-more">+{detail.more} more</div>}
        </div>
      </div>
    );
  }

  return (
    <div className="activity-note">
      <dl className="activity-facts">
        {detail.items.map((f) => (
          <div key={f.label}>
            <dt>{f.label}</dt>
            <dd>{f.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function StepIcon({ kind }: { kind: StepIconKind }) {
  const common = {
    width: 14,
    height: 14,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 2,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };

  switch (kind) {
    case "search":
      return (
        <svg {...common}>
          <circle cx="11" cy="11" r="7" />
          <path d="M20 20l-3.5-3.5" />
        </svg>
      );
    case "video":
      return (
        <svg {...common}>
          <polygon points="6 4 20 12 6 20 6 4" />
        </svg>
      );
    case "globe":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="9" />
          <path d="M3.6 9h16.8M3.6 15h16.8M12 3a13 13 0 0 1 0 18M12 3a13 13 0 0 0 0 18" />
        </svg>
      );
    case "file":
      return (
        <svg {...common}>
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <polyline points="14 2 14 8 20 8" />
        </svg>
      );
    case "git":
      return (
        <svg {...common}>
          <circle cx="6" cy="6" r="2.5" />
          <circle cx="18" cy="6" r="2.5" />
          <circle cx="6" cy="18" r="2.5" />
          <path d="M6 8.5v7M18 8.5c0 4-3 5.5-12 5.5" />
        </svg>
      );
    case "pulse":
      return (
        <svg {...common}>
          <polyline points="22 12 18 12 15 20 9 4 6 12 2 12" />
        </svg>
      );
    case "task":
      return (
        <svg {...common}>
          <rect x="4" y="4" width="16" height="16" rx="4" />
          <path d="M9 12l2 2 4-4" />
        </svg>
      );
    case "image":
      return (
        <svg {...common}>
          <rect x="3" y="4" width="18" height="16" rx="3" />
          <circle cx="8.5" cy="9.5" r="1.5" />
          <path d="M21 16l-5-5-6 6" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <polyline points="20 6 9 17 4 12" />
        </svg>
      );
  }
}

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

function isDecision(step: TurnStep): step is DecisionStep {
  return step.kind === "decision";
}

function isStringMap(value: unknown): value is Record<string, string> {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    Object.values(value).every((v) => typeof v === "string")
  );
}

function firstString(obj: Record<string, unknown>, keys: string[]): string | undefined {
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "string" && v.trim()) return v.trim();
  }
  return undefined;
}

function shortHost(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function friendlyName(key: string): string {
  const spaced = key.replace(/[_-]+/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function truncate(s: string, max: number): string {
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

function formatMs(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`;
}
