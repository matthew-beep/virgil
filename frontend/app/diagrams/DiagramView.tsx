"use client";

// One diagram, watched live (docs/specs/Diagrams.md §8, slice 0). The backend
// holds it; this polls, lays it out with ELK when the version changes, and
// makes what the latest outside change touched glow in Virgil's blue. Dragging
// a node pins it on this page only: nothing here writes yet.
//
// `embedded` is the same view as a stage tab beside the chat (Core Model §5.1):
// the tab names it, so it drops the page header for one quiet line.

import {
  Background,
  BackgroundVariant,
  ReactFlow,
  useEdgesState,
  useNodesState,
  type Node,
  type ReactFlowInstance,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import { ArrowLeft, ArrowUpRight, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { EDGE_TYPES } from "@/components/graph/GraphEdges";
import { KIND_ICON, NODE_TYPES } from "@/components/graph/GraphNodes";
import { layoutDiagram, type BoxNode, type RoutedEdge } from "@/components/graph/layout";
import type { Diagram } from "@/components/graph/types";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import ScreenHeader from "@/components/ui/ScreenHeader";
import { useDiagram } from "@/hooks/useDiagrams";
import { ApiError } from "@/lib/api";
import { formatWhen } from "@/lib/format/formatWhen";

import "@/components/graph/Graph.css";
import "./Diagrams.css";

const GLOW_MS = 8000;

export default function DiagramView({
  diagramRef,
  embedded = false,
  actionsSlot = null,
}: {
  diagramRef: string;
  embedded?: boolean;
  actionsSlot?: HTMLElement | null;
}) {
  const query = useDiagram(diagramRef);
  const data = query.data;

  const [nodes, setNodes, onNodesChange] = useNodesState<BoxNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<RoutedEdge>([]);
  const flow = useRef<ReactFlowInstance<BoxNode, RoutedEdge> | null>(null);
  const pins = useRef(new Map<string, { x: number; y: number }>());
  const seenVersion = useRef<number | null>(null);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const [layoutError, setLayoutError] = useState<string | null>(null);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [showText, setShowText] = useState(false);

  // Lay out again only when the version moves, not on every poll.
  const version = data?.version;
  useEffect(() => {
    if (!data) return;
    const first = seenVersion.current === null;
    const glow =
      !first && data.last_change && data.last_change.version === data.version && data.last_change.source !== "web"
        ? new Set(data.last_change.touched)
        : new Set<string>();
    seenVersion.current = data.version;
    // Pins for nodes that are gone would only pile up.
    const keys = new Set(data.nodes.map((n) => n.key));
    for (const k of pins.current.keys()) if (!keys.has(k)) pins.current.delete(k);

    const diagram: Diagram = {
      title: data.title,
      direction: data.direction,
      nodes: data.nodes.map((n) => ({ ...n, pin: pins.current.get(n.key) })),
      edges: data.edges,
    };
    let cancelled = false;
    layoutDiagram(diagram, glow)
      .then(({ nodes: n, edges: e }) => {
        if (cancelled) return;
        setNodes(n);
        setEdges(e);
        setFresh(glow);
        setLayoutError(null);
        requestAnimationFrame(() => flow.current?.fitView({ padding: 0.12, duration: first ? 0 : 350 }));
      })
      .catch((err: unknown) => !cancelled && setLayoutError(String(err)));
    return () => {
      cancelled = true;
    };
    // `data` changes identity on every poll; `version` is what matters.
  }, [version, setNodes, setEdges]);

  // The glow fades once it's been seen for a while, without a new layout.
  useEffect(() => {
    if (fresh.size === 0) return;
    const t = setTimeout(() => {
      setFresh(new Set());
      setNodes((ns) => ns.map((n) => (n.data.fresh ? { ...n, data: { ...n.data, fresh: false } } : n)));
      setEdges((es) =>
        es.map((e) =>
          e.data?.fresh
            ? {
                ...e,
                className: e.className?.replace(" fresh", ""),
                data: { ...e.data, fresh: false },
                markerEnd: typeof e.markerEnd === "object" ? { ...e.markerEnd, color: "var(--muted)" } : e.markerEnd,
              }
            : e,
        ),
      );
    }, GLOW_MS);
    return () => clearTimeout(t);
  }, [fresh, setNodes, setEdges]);

  const onNodeDragStop = useCallback((_: unknown, node: Node) => {
    pins.current.set(node.id, { ...node.position });
  }, []);

  if (query.isError) {
    const missing = query.error instanceof ApiError && query.error.status === 404;
    return (
      <div className={embedded ? "diagram-embedded" : "stage diagram-page"}>
        {!embedded && <ScreenHeader title={diagramRef} />}
        <p className="diagrams-note diagrams-error">
          {missing ? `There’s no diagram ${diagramRef}.` : "Couldn’t load this diagram."}{" "}
          <Link href="/diagrams">All diagrams</Link>
        </p>
      </div>
    );
  }

  const selected = data?.nodes.find((n) => n.key === selectedKey) ?? null;
  const SelectedIcon = selected ? KIND_ICON[selected.kind] : null;
  const links = selected ? (data?.edges ?? []).filter((e) => e.from === selected.key || e.to === selected.key) : [];
  const panelOpen = selected !== null || showText;

  const mermaidToggle = (
    <Button size="sm" variant={showText ? "primary" : "ghost"} onClick={() => setShowText((s) => !s)}>
      Mermaid
    </Button>
  );

  const embeddedActions = (
    <>
      {mermaidToggle}
      <Link
        href={`/diagrams/${diagramRef}`}
        className="stage-action-link"
        aria-label="Open the full page"
        title="Open full page"
      >
        <ArrowUpRight size={14} strokeWidth={1.8} aria-hidden="true" />
      </Link>
    </>
  );

  const embeddedMeta = (
    <p className="diagram-meta">
      {data ? `version ${data.version}` : "Loading…"}
      {data?.last_change && ` · last change by ${data.last_change.source}, ${formatWhen(data.last_change.at)}`}
    </p>
  );

  return (
    <div className={embedded ? "diagram-embedded" : "stage diagram-page"}>
      {embedded ? (
        actionsSlot ? (
          createPortal(embeddedActions, actionsSlot)
        ) : (
          <div className="diagram-embedded-bar">
            {embeddedMeta}
            {embeddedActions}
          </div>
        )
      ) : (
        <>
          <ScreenHeader
            eyebrow={
              <Link href="/diagrams" className="diagram-back">
                <ArrowLeft size={13} strokeWidth={1.8} aria-hidden="true" /> Diagrams
              </Link>
            }
            title={data ? `${data.title}` : diagramRef}
            subtitle={data?.notes || undefined}
            actions={mermaidToggle}
          />
          {data && (
            <p className="diagram-meta">
              {data.ref} · version {data.version}
              {data.last_change && ` · last change by ${data.last_change.source}, ${formatWhen(data.last_change.at)}`}
            </p>
          )}
        </>
      )}
      {layoutError && <p className="diagrams-note diagrams-error">{layoutError}</p>}

      <div className="diagram-body">
        <Card className="diagram-canvas">
          {data && data.nodes.length === 0 && <p className="diagram-empty">Empty so far.</p>}
          <ReactFlow<BoxNode, RoutedEdge>
            nodes={nodes}
            edges={edges}
            nodeTypes={NODE_TYPES}
            edgeTypes={EDGE_TYPES}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onNodeDragStop={onNodeDragStop}
            onNodeClick={(_, n) => setSelectedKey(n.id)}
            onPaneClick={() => setSelectedKey(null)}
            onInit={(instance) => {
              flow.current = instance;
            }}
            nodesConnectable={false}
            deleteKeyCode={null}
            minZoom={0.2}
            maxZoom={2}
            fitView
            className="graph-canvas"
          >
            <Background variant={BackgroundVariant.Dots} gap={20} size={1.2} color="var(--dot-idle)" />
          </ReactFlow>
        </Card>

        {panelOpen && data && (
          <Card className="diagram-side">
            {selected && SelectedIcon && (
              <section>
                <div className="diagram-side-head">
                  <SelectedIcon size={16} strokeWidth={1.8} aria-hidden="true" />
                  <h2>{selected.label}</h2>
                  <Button size="sm" variant="ghost" aria-label="Close" onClick={() => setSelectedKey(null)}>
                    <X size={14} strokeWidth={1.8} />
                  </Button>
                </div>
                <p className="diagram-mono">
                  {selected.kind} · {selected.key}
                  {selected.group && ` · in ${selected.group}`}
                </p>
                {selected.notes && <p className="diagram-notes">{selected.notes}</p>}
                {links.length > 0 && (
                  <ul className="diagram-links">
                    {links.map((e) => (
                      <li key={`${e.from}->${e.to}:${e.label ?? ""}`} className="diagram-mono">
                        {e.from} → {e.to}
                        {e.label && ` · ${e.label}`}
                        {e.style && e.style !== "sync" && ` · ${e.style}`}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            )}
            {showText && (
              <section>
                <div className="diagram-side-head">
                  <h2>As Mermaid</h2>
                </div>
                <pre className="diagram-text">{data.mermaid}</pre>
              </section>
            )}
          </Card>
        )}
      </div>
      {embedded && actionsSlot && <footer className="diagram-embedded-foot">{embeddedMeta}</footer>}
    </div>
  );
}
