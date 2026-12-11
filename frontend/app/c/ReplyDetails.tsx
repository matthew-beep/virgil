"use client";

import type { TurnStep } from "@/hooks/useChat";
import type { DoneEvent } from "@/lib/api";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/Popover";
import { agentName } from "@/lib/format/liveLabel";

// One stretch of the turn, for the bar: its stage colour is the job view's
// (StageBar): deciding, an agent, writing the reply.
type Part = { label: string; ms: number; kind: "decision" | "agent" | "reply" };

// What a reply cost, behind a key in its toolbar (canvas "Virgil — Smell
// cleanup", Reply — proposed): where the time went, then first word, speeds and
// context used. Replaces the stats line that sat under every reply.
export default function ReplyDetails({
  stats,
  steps,
  open,
  onOpenChange,
}: {
  stats: DoneEvent;
  steps: TurnStep[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const parts = timeParts(stats, steps);
  const total = parts.reduce((n, p) => n + p.ms, 0);
  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger className="msg-action" aria-label="Reply details" title="Reply details">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <path d="M5 20V12M12 20V5M19 20v-5" />
        </svg>
      </PopoverTrigger>
      <PopoverContent align="start" sideOffset={6} className="reply-details">
        <div className="reply-details-head">
          <span className="reply-details-title">Where the time went</span>
          <span className="reply-details-num">{seconds(total)}</span>
        </div>
        <span className="reply-details-bar" aria-hidden="true">
          {parts.map((p, i) => (
            <span key={i} className={`stage-bar-seg ${p.kind}`} style={{ flexGrow: p.ms }} />
          ))}
        </span>
        <ul className="reply-details-key">
          {parts.map((p, i) => (
            <li key={i}>
              <span className={`stage-bar-seg ${p.kind}`} aria-hidden="true" />
              {p.label} {seconds(p.ms)}
            </li>
          ))}
        </ul>
        <dl className="reply-details-stats">
          {stats.ttft_ms != null && (
            <>
              <dt>First word</dt>
              <dd>{seconds(stats.ttft_ms)}</dd>
            </>
          )}
          {stats.gen_per_sec != null && (
            <>
              <dt>Writing</dt>
              <dd>
                {stats.gen_per_sec.toFixed(0)} tok/s{stats.gen_tokens != null && <span> · {stats.gen_tokens.toLocaleString()}</span>}
              </dd>
            </>
          )}
          {stats.prompt_per_sec != null && (
            <>
              <dt>Reading the prompt</dt>
              <dd>
                {stats.prompt_per_sec.toFixed(0)} tok/s{stats.prompt_tokens != null && <span> · {stats.prompt_tokens.toLocaleString()}</span>}
              </dd>
            </>
          )}
          {stats.ctx_used != null && (
            <>
              <dt>Context used</dt>
              <dd>
                {stats.ctx_used.toLocaleString()}
                {stats.ctx_max ? <span> / {stats.ctx_max.toLocaleString()}</span> : null}
              </dd>
            </>
          )}
        </dl>
        {stats.ctx_used != null && !!stats.ctx_max && (
          <span className="reply-details-ctx" aria-hidden="true">
            <span style={{ width: `${Math.min(100, (stats.ctx_used / stats.ctx_max) * 100)}%` }} />
          </span>
        )}
      </PopoverContent>
    </Popover>
  );
}

// The orchestrator's decisions, then each agent (its own decisions and tools),
// in the order they first ran, then the reply call. `total_ms` is the reply
// call alone (backend/app/events.py); `decision_ms` is used only when the
// steps carry no orchestrator decision.
function timeParts(stats: DoneEvent, steps: TurnStep[]): Part[] {
  let deciding = 0;
  const agents = new Map<string, number>();
  for (const s of steps) {
    const agent = s.kind === "tool" ? s.agent : s.decision.agent;
    if (agent) agents.set(agent, (agents.get(agent) ?? 0) + s.latency_ms);
    else deciding += s.latency_ms;
  }
  if (!deciding) deciding = stats.decision_ms ?? 0;
  const parts: Part[] = [];
  if (deciding) parts.push({ label: "Deciding", ms: deciding, kind: "decision" });
  for (const [name, ms] of agents) parts.push({ label: capital(agentName(name)), ms, kind: "agent" });
  if (stats.total_ms) parts.push({ label: "Writing", ms: stats.total_ms, kind: "reply" });
  return parts;
}

function capital(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function seconds(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`;
}
