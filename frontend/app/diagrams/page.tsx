"use client";

import Link from "next/link";

import Card from "@/components/ui/Card";
import ScreenHeader from "@/components/ui/ScreenHeader";
import { useDiagrams } from "@/hooks/useDiagrams";
import { formatWhen } from "@/lib/format/formatWhen";

import "./Diagrams.css";

// /diagrams: the user's diagrams (docs/specs/Diagrams.md §8). In slice 0 they
// live in the backend's memory, so a restart empties this list.
export default function DiagramsPage() {
  const diagrams = useDiagrams();
  const list = diagrams.data?.diagrams ?? [];
  return (
    <div className="stage scrolls diagrams-page">
      <ScreenHeader
        title="Diagrams"
        subtitle="Drawn by Claude Code over MCP. Kept in memory for now, so a backend restart clears them."
      />
      <Card className="diagrams-list">
        {diagrams.isPending && <p className="diagrams-note">Loading…</p>}
        {diagrams.isError && <p className="diagrams-note diagrams-error">Couldn’t load diagrams.</p>}
        {diagrams.isSuccess && list.length === 0 && (
          <p className="diagrams-note">
            No diagrams yet. Ask Claude Code to draw one with <code>create_diagram</code>.
          </p>
        )}
        {list.map((d) => (
          <Link key={d.ref} href={`/diagrams/${d.ref}`} className="diagrams-row">
            <span className="diagrams-ref">{d.ref}</span>
            <span className="diagrams-title">{d.title}</span>
            <span className="diagrams-meta">
              {d.nodes} {d.nodes === 1 ? "node" : "nodes"} · {formatWhen(d.updated_at)}
            </span>
          </Link>
        ))}
      </Card>
    </div>
  );
}
