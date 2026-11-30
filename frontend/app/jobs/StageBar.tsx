import type { TurnStage } from "@/lib/api";

// A turn's stages as one thin bar, each segment as long as it took, with a
// tick where a call failed (docs/specs/Monitor.md §9.1). Home's Turns list and
// its running card use it; the job page draws the same colours row by row.
export default function StageBar({ stages, total }: { stages: TurnStage[]; total: number }) {
  const span = Math.max(1, total);
  const pct = (ms: number) => `${Math.min(100, (ms / span) * 100)}%`;
  return (
    <span className="stage-bar" aria-hidden="true">
      {stages.map((s, i) => (
        <span key={i} className={`stage-bar-seg ${s.kind} ${s.status}`} style={{ left: pct(s.start_ms), width: pct(s.ms) }} />
      ))}
      {stages.flatMap((s, i) => s.fail_ms.map((at, j) => <span key={`${i}-${j}`} className="stage-bar-fail" style={{ left: pct(at) }} />))}
    </span>
  );
}

// The bar's length: the turn's own duration, or (while running) to the end of
// its last stage.
export function stagesTotal(stages: TurnStage[], durationMs: number | null): number {
  const end = stages.reduce((m, s) => Math.max(m, s.start_ms + s.ms), 0);
  return Math.max(durationMs ?? 0, end);
}

// What ran, in a few words: "2 agents · 26 tools · 1 failed", or "answered directly".
// Tool calls skipped for the per-step limit aren't counted.
export function ranSummary(stages: TurnStage[]): string {
  const agents = stages.filter((s) => s.kind === "agent").length;
  const tools = stages.reduce((n, s) => n + s.tool_calls, 0);
  const failed = stages.reduce((n, s) => n + s.fail_ms.length, 0);
  const parts = [];
  if (agents) parts.push(`${agents} ${agents === 1 ? "agent" : "agents"}`);
  if (tools) parts.push(`${tools} ${tools === 1 ? "tool" : "tools"}`);
  if (!parts.length) parts.push("answered directly");
  if (failed) parts.push(`${failed} failed`);
  return parts.join(" · ");
}

// The orchestrator's last decision asked you something.
export function askedYou(stages: TurnStage[]): boolean {
  return stages.filter((s) => s.kind === "decision").at(-1)?.next_action === "ask_user";
}
