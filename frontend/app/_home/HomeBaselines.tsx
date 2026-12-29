"use client";

import Link from "next/link";

import { useTasks } from "@/hooks/useTasks";
import type { Turn } from "@/lib/api";

import Card from "@/components/ui/Card";

function percentile(sorted: number[], p: number): number {
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.round((sorted.length - 1) * p)));
  return sorted[idx];
}

function formatSec(ms: number): string {
  return ms < 10_000 ? `${(ms / 1000).toFixed(1)}` : `${Math.round(ms / 1000)}`;
}

function clamp(n: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, n));
}

// Quiet secondary metrics for Home's right rail, grouped inside one card:
// recent turn latency distribution and task completion progress.
export default function HomeBaselines({ turns }: { turns: Turn[] }) {
  const tasksQuery = useTasks({ statuses: ["todo", "in_progress", "done"] });
  const tasks = tasksQuery.data?.tasks ?? [];

  const durations = turns
    .map((t) => t.duration_ms)
    .filter((d): d is number => typeof d === "number" && d > 0)
    .sort((a, b) => a - b);

  const hasLatency = durations.length > 0;
  const medMs = hasLatency ? percentile(durations, 0.5) : null;
  const lowMs = durations.length >= 4 ? percentile(durations, 0.2) : 1500;
  const highMs = durations.length >= 4 ? Math.max(percentile(durations, 0.8), lowMs + 1000) : 5000;
  const scaleMax = Math.max(highMs * 1.35, (medMs ?? 0) * 1.15, 6000);

  const bandLeft = clamp((lowMs / scaleMax) * 100, 4, 80);
  const bandWidth = clamp(((highMs - lowMs) / scaleMax) * 100, 12, 92 - bandLeft);
  const dotPos = medMs !== null ? clamp((medMs / scaleMax) * 100, 4, 96) : 50;

  const doneCount = tasks.filter((t) => t.status === "done").length;
  const openCount = tasks.filter((t) => t.status === "todo" || t.status === "in_progress").length;
  const totalTasks = doneCount + openCount;
  const showTasks = !tasksQuery.isPending && totalTasks > 0;
  const pct = totalTasks > 0 ? Math.round((doneCount / totalTasks) * 100) : 0;

  if (!hasLatency && !showTasks) return null;

  return (
    <Card className="baseline-card">
      {hasLatency && medMs !== null && (
        <div className="baseline-item">
          <div className="baseline-head">
            <h3 className="baseline-title">Turn latency</h3>
            <span className="meta">
              {durations.length} recent
            </span>
          </div>
          <div className="baseline-row">
            <div className="baseline-value">
              <span className="baseline-num">{formatSec(medMs)}</span>
              <span className="baseline-unit">s</span>
            </div>
            <div className="baseline-viz" aria-label={`Median ${formatSec(medMs)}s, range ${formatSec(lowMs)}s to ${formatSec(highMs)}s`}>
              <div className="baseline-track">
                <div className="baseline-band" style={{ left: `${bandLeft}%`, width: `${bandWidth}%` }} />
                <div className="baseline-dot" style={{ left: `${dotPos}%` }} />
              </div>
              <div className="baseline-labels">
                <span>{formatSec(lowMs)}s</span>
                <span>{formatSec(highMs)}s</span>
              </div>
            </div>
          </div>
        </div>
      )}

      {showTasks && (
        <div className="baseline-item">
          <div className="baseline-head">
            <Link className="baseline-title-link" href="/tasks">
              <h3 className="baseline-title">Tasks</h3>
            </Link>
            <span className="meta">
              {openCount === 0 ? "all done" : `${openCount} open`}
            </span>
          </div>
          <div className="baseline-row">
            <div className="baseline-value">
              <span className="baseline-num">{doneCount}</span>
              <span className="baseline-unit">/ {totalTasks}</span>
            </div>
            <div className="baseline-viz" aria-label={`${doneCount} done of ${totalTasks} tasks`}>
              <div className="baseline-track">
                <div className="baseline-progress" style={{ width: `${clamp(pct, 0, 100)}%` }} />
              </div>
              <div className="baseline-labels">
                <span>{doneCount} done</span>
                <span>{totalTasks} total</span>
              </div>
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
