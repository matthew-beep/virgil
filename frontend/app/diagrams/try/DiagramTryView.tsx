"use client";

// Interactive concept of the Diagrams canvas (docs/specs/Diagrams.md §8):
// hard-coded diagrams, laid out by ELK in a worker, drawn with React Flow.
// Nothing is saved. Every gesture (add, connect, rename, edit, remove) applies
// an edit_diagram op batch in the browser; "Simulate Virgil's edit" shows the
// reflow and the blue glow for what Virgil just changed.

import {
  Background,
  BackgroundVariant,
  ReactFlow,
  useEdgesState,
  useNodesState,
  type Connection,
  type Node,
  type ReactFlowInstance,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import { Trash2, Undo2, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { EDGE_TYPES } from "@/components/graph/GraphEdges";
import { GraphEditContext, KIND_ICON, KIND_LABEL, NODE_TYPES } from "@/components/graph/GraphNodes";
import { layoutDiagram, type BoxNode, type RoutedEdge } from "@/components/graph/layout";
import { toMermaid } from "@/components/graph/mermaid";
import { applyOps, type DiagramOp } from "@/components/graph/ops";
import {
  edgeId,
  NODE_KINDS,
  type Diagram,
  type Direction,
  type EdgeStyle,
  type NodeKind,
} from "@/components/graph/types";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import ScreenHeader from "@/components/ui/ScreenHeader";
import SegmentedControl from "@/components/ui/SegmentedControl";

import { EXAMPLES } from "./examples";
import "@/components/graph/Graph.css";
import "./DiagramTry.css";

type Pins = Map<string, { x: number; y: number }>;

const PALETTE_KINDS: readonly NodeKind[] = [...NODE_KINDS, "group"];

const EDGE_STYLES = [
  { value: "sync" as const, label: "Sync" },
  { value: "async" as const, label: "Async" },
  { value: "data" as const, label: "Data" },
];

function nextKeyFor(kind: NodeKind, existing: ReadonlySet<string>): string {
  if (!existing.has(kind)) return kind;
  let n = 2;
  while (existing.has(`${kind}_${n}`)) n++;
  return `${kind}_${n}`;
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
}

export default function DiagramTryView() {
  const [exampleId, setExampleId] = useState(EXAMPLES[0].id);
  const example = EXAMPLES.find((e) => e.id === exampleId) ?? EXAMPLES[0];
  const [diagram, setDiagram] = useState<Diagram>(example.diagram);
  const [history, setHistory] = useState<Diagram[]>([]);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  // Read by the layout, so a change to it alone doesn't lay out again.
  const freshRef = useRef<Set<string>>(new Set());
  const [edited, setEdited] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [layoutMs, setLayoutMs] = useState<number | null>(null);
  const [selectedNodeKey, setSelectedNodeKey] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [showText, setShowText] = useState(false);
  // Pins live apart from the diagram so dragging doesn't re-run the layout.
  const pins = useRef<Pins>(new Map());
  const [pinCount, setPinCount] = useState(0);

  const [nodes, setNodes, onNodesChange] = useNodesState<BoxNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<RoutedEdge>([]);
  const flow = useRef<ReactFlowInstance<BoxNode, RoutedEdge> | null>(null);

  const applyUserOps = useCallback((ops: DiagramOp[]): Set<string> | null => {
    let touched: Set<string> | null = null;
    setDiagram((prev) => {
      try {
        const res = applyOps(prev, ops);
        touched = res.touched;
        setHistory((h) => [...h.slice(-29), prev]);
        setError(null);
        return res.diagram;
      } catch (err) {
        setError(String(err));
        return prev;
      }
    });
    return touched;
  }, []);

  // Lay out whenever the diagram's structure changes.
  useEffect(() => {
    let cancelled = false;
    const withPins: Diagram = {
      ...diagram,
      nodes: diagram.nodes.map((n) => ({ ...n, pin: pins.current.get(n.key) })),
    };
    const start = performance.now();
    layoutDiagram(withPins, freshRef.current)
      .then(({ nodes: n, edges: e }) => {
        if (cancelled) return;
        setLayoutMs(Math.round(performance.now() - start));
        setNodes(n);
        setEdges(e);
        setError(null);
        requestAnimationFrame(() => flow.current?.fitView({ padding: 0.12, duration: 350 }));
      })
      .catch((err: unknown) => !cancelled && setError(String(err)));
    return () => {
      cancelled = true;
    };
  }, [diagram, setNodes, setEdges]);

  // Virgil's blue fades once it's been seen for a while, without a new layout.
  useEffect(() => {
    freshRef.current = fresh;
    if (fresh.size === 0) return;
    const t = setTimeout(() => {
      freshRef.current = new Set();
      setFresh(new Set());
      setNodes((ns) => ns.map((n) => (n.data.fresh ? { ...n, data: { ...n.data, fresh: false } } : n)));
      setEdges((es) =>
        es.map((e) => ({
          ...e,
          className: e.className?.replace(" fresh", ""),
          data: e.data ? { ...e.data, fresh: false } : e.data,
          markerEnd: typeof e.markerEnd === "object" ? { ...e.markerEnd, color: "var(--muted)" } : e.markerEnd,
        })),
      );
    }, 8000);
    return () => clearTimeout(t);
  }, [fresh, setNodes, setEdges]);

  const pickExample = (id: string) => {
    const next = EXAMPLES.find((e) => e.id === id) ?? EXAMPLES[0];
    pins.current = new Map();
    setPinCount(0);
    setExampleId(id);
    setDiagram(next.diagram);
    setHistory([]);
    freshRef.current = new Set();
    setFresh(new Set());
    setEdited(false);
    setSelectedNodeKey(null);
    setSelectedEdgeId(null);
    setError(null);
  };

  const setDirection = (direction: Direction) => {
    pins.current = new Map();
    setPinCount(0);
    setDiagram((d) => ({ ...d, direction }));
  };

  const tidy = () => {
    pins.current = new Map();
    setPinCount(0);
    setDiagram((d) => ({ ...d }));
  };

  const undo = useCallback(() => {
    setHistory((h) => {
      if (h.length === 0) return h;
      const prev = h[h.length - 1];
      setDiagram(prev);
      setError(null);
      return h.slice(0, -1);
    });
  }, []);

  const simulateEdit = () => {
    try {
      const { diagram: next, touched } = applyOps(diagram, example.edit.ops);
      setHistory((h) => [...h.slice(-29), diagram]);
      freshRef.current = touched;
      setFresh(touched);
      setDiagram(next);
      setEdited(true);
      setError(null);
    } catch (err) {
      setError(String(err));
    }
  };

  const addNode = (kind: NodeKind) => {
    const keys = new Set(diagram.nodes.map((n) => n.key));
    const key = nextKeyFor(kind, keys);
    const selectedNode = diagram.nodes.find((n) => n.key === selectedNodeKey);
    const targetGroup =
      kind === "group"
        ? undefined
        : selectedNode?.kind === "group"
          ? selectedNode.key
          : selectedNode?.group;
    applyUserOps([
      {
        op: "add_node",
        key,
        label: KIND_LABEL[kind],
        kind,
        ...(targetGroup ? { group: targetGroup } : {}),
      },
    ]);
    setSelectedEdgeId(null);
    setSelectedNodeKey(key);
  };

  const handleRename = useCallback(
    (key: string, label: string) => {
      applyUserOps([{ op: "update_node", key, label }]);
    },
    [applyUserOps],
  );

  const handleConnect = useCallback(
    (conn: Connection) => {
      if (!conn.source || !conn.target || conn.source === conn.target) return;
      const src = diagram.nodes.find((n) => n.key === conn.source);
      const dst = diagram.nodes.find((n) => n.key === conn.target);
      if (!src || !dst || src.kind === "group" || dst.kind === "group") return;
      applyUserOps([{ op: "connect", from: conn.source, to: conn.target }]);
      setSelectedNodeKey(null);
      setSelectedEdgeId(edgeId({ from: conn.source, to: conn.target }));
    },
    [diagram.nodes, applyUserOps],
  );

  const selectedNode = diagram.nodes.find((n) => n.key === selectedNodeKey) ?? null;
  const selectedEdge = diagram.edges.find((e) => edgeId(e) === selectedEdgeId) ?? null;

  const removeSelected = useCallback(() => {
    if (selectedNode) {
      pins.current.delete(selectedNode.key);
      setPinCount(pins.current.size);
      applyUserOps([{ op: "remove_node", key: selectedNode.key }]);
      setSelectedNodeKey(null);
    } else if (selectedEdge) {
      applyUserOps([
        { op: "disconnect", from: selectedEdge.from, to: selectedEdge.to, label: selectedEdge.label },
      ]);
      setSelectedEdgeId(null);
    }
  }, [selectedNode, selectedEdge, applyUserOps]);

  // Keyboard shortcuts: Delete/Backspace removes selection; Cmd/Ctrl+Z undoes.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (isEditableTarget(e.target)) return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z" && !e.shiftKey) {
        e.preventDefault();
        undo();
        return;
      }
      if (e.key === "Delete" || e.key === "Backspace") {
        if (selectedNode || selectedEdge) {
          e.preventDefault();
          removeSelected();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [undo, removeSelected, selectedNode, selectedEdge]);

  const onNodeDragStop = useCallback((_: unknown, node: Node) => {
    pins.current.set(node.id, { ...node.position });
    setPinCount(pins.current.size);
  }, []);

  const mermaid = useMemo(() => toMermaid(diagram), [diagram]);
  const panelOpen = selectedNode !== null || selectedEdge !== null || showText;

  // The side panel narrows the canvas: fit again once it has.
  useEffect(() => {
    const t = setTimeout(() => flow.current?.fitView({ padding: 0.12, duration: 300 }), 60);
    return () => clearTimeout(t);
  }, [panelOpen]);

  const groups = useMemo(() => diagram.nodes.filter((n) => n.kind === "group"), [diagram.nodes]);
  const SelectedIcon = selectedNode ? KIND_ICON[selectedNode.kind] : null;
  const links = selectedNode
    ? diagram.edges.filter((e) => e.from === selectedNode.key || e.to === selectedNode.key)
    : [];

  const editCtx = useMemo(() => ({ onRename: handleRename }), [handleRename]);

  return (
    <div className="stage diagram-try">
      <ScreenHeader
        title={diagram.title}
        subtitle="Drag a node to pin it, drag from a handle to connect, double-click to rename, or press Delete to remove."
        actions={
          <Button variant="primary" disabled={edited} onClick={simulateEdit}>
            Simulate Virgil’s edit
          </Button>
        }
      />

      <div className="diagram-try-toolbar">
        <SegmentedControl
          aria-label="Example"
          size="sm"
          options={EXAMPLES.map((e) => ({ value: e.id, label: e.name }))}
          value={exampleId}
          onChange={pickExample}
        />
        <SegmentedControl
          aria-label="Direction"
          size="sm"
          options={[
            { value: "right", label: "Left to right" },
            { value: "down", label: "Top down" },
          ]}
          value={diagram.direction}
          onChange={setDirection}
        />
        <Button size="sm" onClick={tidy} disabled={pinCount === 0}>
          Tidy{pinCount > 0 ? ` (${pinCount} pinned)` : ""}
        </Button>
        <Button size="sm" onClick={() => flow.current?.fitView({ padding: 0.12, duration: 300 })}>
          Fit
        </Button>
        <Button size="sm" variant="ghost" onClick={undo} disabled={history.length === 0} title="Undo (⌘Z)">
          <Undo2 size={13} strokeWidth={1.8} aria-hidden="true" />
          Undo
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setShowText((s) => !s)} aria-pressed={showText}>
          {showText ? "Hide" : "Show"} Mermaid
        </Button>
        <span className="diagram-try-meta">
          {diagram.nodes.length} nodes · {diagram.edges.length} edges
          {layoutMs !== null && ` · layout ${layoutMs} ms`}
        </span>
      </div>

      {edited && (
        <p className="diagram-try-ask">
          <span className="diagram-try-ask-who">Virgil</span> {example.edit.ask}: {example.edit.ops.length} operations.
        </p>
      )}
      {error && <p className="diagram-try-error">{error}</p>}

      <div className="diagram-try-body">
        <Card className="diagram-try-canvas">
          <GraphEditContext.Provider value={editCtx}>
            <ReactFlow<BoxNode, RoutedEdge>
              nodes={nodes}
              edges={edges}
              nodeTypes={NODE_TYPES}
              edgeTypes={EDGE_TYPES}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={handleConnect}
              onNodeDragStop={onNodeDragStop}
              onNodeClick={(_, n) => {
                setSelectedEdgeId(null);
                setSelectedNodeKey(n.id);
              }}
              onEdgeClick={(_, e) => {
                setSelectedNodeKey(null);
                setSelectedEdgeId(e.id);
              }}
              onPaneClick={() => {
                setSelectedNodeKey(null);
                setSelectedEdgeId(null);
              }}
              onInit={(instance) => {
                flow.current = instance;
              }}
              nodesConnectable
              deleteKeyCode={null}
              minZoom={0.2}
              maxZoom={2}
              fitView
              className="graph-canvas"
            >
              <Background variant={BackgroundVariant.Dots} gap={20} size={1.2} color="var(--dot-idle)" />
            </ReactFlow>
          </GraphEditContext.Provider>

          <div className="diagram-palette" role="toolbar" aria-label="Add node">
            <span className="diagram-palette-label">Add</span>
            {PALETTE_KINDS.map((kind) => {
              const Icon = KIND_ICON[kind];
              return (
                <button
                  key={kind}
                  type="button"
                  className="diagram-palette-btn"
                  onClick={() => addNode(kind)}
                  title={`Add ${KIND_LABEL[kind]}`}
                >
                  <Icon size={14} strokeWidth={1.8} aria-hidden="true" />
                  <span>{KIND_LABEL[kind]}</span>
                </button>
              );
            })}
          </div>
        </Card>

        {panelOpen && (
          <Card className="diagram-try-side">
            {selectedNode && SelectedIcon && (
              <section className="diagram-try-detail">
                <div className="diagram-try-detail-head">
                  <SelectedIcon size={16} strokeWidth={1.8} aria-hidden="true" />
                  <h2>{selectedNode.label}</h2>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="diagram-try-close"
                    aria-label="Close inspector"
                    onClick={() => setSelectedNodeKey(null)}
                  >
                    <X size={14} strokeWidth={1.8} />
                  </Button>
                </div>
                <p className="diagram-try-mono">
                  {selectedNode.kind} · {selectedNode.key}
                  {selectedNode.group && ` · in ${selectedNode.group}`}
                  {pins.current.has(selectedNode.key) && " · pinned"}
                </p>

                <div className="diagram-try-fields">
                  <label className="diagram-try-field">
                    <span>Label</span>
                    <input
                      type="text"
                      value={selectedNode.label}
                      onChange={(e) => {
                        const val = e.target.value;
                        setDiagram((d) => ({
                          ...d,
                          nodes: d.nodes.map((n) => (n.key === selectedNode.key ? { ...n, label: val } : n)),
                        }));
                      }}
                    />
                  </label>

                  {selectedNode.kind !== "group" && (
                    <div className="diagram-try-field-row">
                      <label className="diagram-try-field">
                        <span>Kind</span>
                        <select
                          value={selectedNode.kind}
                          onChange={(e) =>
                            applyUserOps([
                              { op: "update_node", key: selectedNode.key, kind: e.target.value as NodeKind },
                            ])
                          }
                        >
                          {NODE_KINDS.map((k) => (
                            <option key={k} value={k}>
                              {KIND_LABEL[k]}
                            </option>
                          ))}
                        </select>
                      </label>

                      <label className="diagram-try-field">
                        <span>Group</span>
                        <select
                          value={selectedNode.group ?? ""}
                          onChange={(e) =>
                            applyUserOps([
                              { op: "update_node", key: selectedNode.key, group: e.target.value || null },
                            ])
                          }
                        >
                          <option value="">None</option>
                          {groups.map((g) => (
                            <option key={g.key} value={g.key}>
                              {g.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                  )}

                  <label className="diagram-try-field">
                    <span>Notes</span>
                    <textarea
                      rows={3}
                      placeholder="Add notes…"
                      value={selectedNode.notes ?? ""}
                      onChange={(e) => {
                        const val = e.target.value;
                        setDiagram((d) => ({
                          ...d,
                          nodes: d.nodes.map((n) => (n.key === selectedNode.key ? { ...n, notes: val } : n)),
                        }));
                      }}
                    />
                  </label>
                </div>

                {links.length > 0 && (
                  <div className="diagram-try-links-wrap">
                    <h3 className="diagram-try-side-title">Connections</h3>
                    <ul className="diagram-try-links">
                      {links.map((e) => {
                        const id = edgeId(e);
                        return (
                          <li key={id} className="diagram-try-link-row">
                            <button
                              type="button"
                              className="diagram-try-link-pick"
                              onClick={() => {
                                setSelectedNodeKey(null);
                                setSelectedEdgeId(id);
                              }}
                            >
                              {e.from} → {e.to}
                              {e.label && ` · ${e.label}`}
                              {e.style && e.style !== "sync" && ` · ${e.style}`}
                            </button>
                            <button
                              type="button"
                              className="diagram-try-link-del"
                              aria-label={`Disconnect ${e.from} to ${e.to}`}
                              onClick={() =>
                                applyUserOps([{ op: "disconnect", from: e.from, to: e.to, label: e.label }])
                              }
                            >
                              <X size={12} strokeWidth={1.8} />
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                )}

                <div className="diagram-try-detail-foot">
                  <Button size="sm" variant="ghost" className="diagram-try-danger" onClick={removeSelected}>
                    <Trash2 size={13} strokeWidth={1.8} aria-hidden="true" />
                    Remove node
                  </Button>
                </div>
              </section>
            )}

            {selectedEdge && (
              <section className="diagram-try-detail">
                <div className="diagram-try-detail-head">
                  <h2>Connection</h2>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="diagram-try-close"
                    aria-label="Close inspector"
                    onClick={() => setSelectedEdgeId(null)}
                  >
                    <X size={14} strokeWidth={1.8} />
                  </Button>
                </div>
                <p className="diagram-try-mono">
                  {selectedEdge.from} → {selectedEdge.to}
                </p>

                <div className="diagram-try-fields">
                  <label className="diagram-try-field">
                    <span>Label</span>
                    <input
                      type="text"
                      placeholder="e.g. HTTPS, events…"
                      value={selectedEdge.label ?? ""}
                      onChange={(e) => {
                        const nextLabel = e.target.value;
                        const nextId = edgeId({ ...selectedEdge, label: nextLabel.trim() || undefined });
                        applyUserOps([
                          {
                            op: "update_edge",
                            from: selectedEdge.from,
                            to: selectedEdge.to,
                            label: selectedEdge.label ?? "",
                            newLabel: nextLabel,
                          },
                        ]);
                        setSelectedEdgeId(nextId);
                      }}
                    />
                  </label>

                  <div className="diagram-try-field">
                    <span>Style</span>
                    <SegmentedControl<EdgeStyle>
                      aria-label="Edge style"
                      size="sm"
                      options={EDGE_STYLES}
                      value={selectedEdge.style ?? "sync"}
                      onChange={(style) =>
                        applyUserOps([
                          {
                            op: "update_edge",
                            from: selectedEdge.from,
                            to: selectedEdge.to,
                            label: selectedEdge.label ?? "",
                            style,
                          },
                        ])
                      }
                    />
                  </div>
                </div>

                <div className="diagram-try-detail-foot">
                  <Button size="sm" variant="ghost" className="diagram-try-danger" onClick={removeSelected}>
                    <Trash2 size={13} strokeWidth={1.8} aria-hidden="true" />
                    Disconnect
                  </Button>
                </div>
              </section>
            )}

            {showText && (
              <section>
                <h3 className="diagram-try-side-title">As the model reads it</h3>
                <pre className="diagram-try-mermaid">{mermaid}</pre>
              </section>
            )}
          </Card>
        )}
      </div>
    </div>
  );
}
