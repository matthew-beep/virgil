// edit_diagram's operations (docs/specs/Diagrams.md §5.1), applied in the
// browser for the example page. All or nothing: the first bad op throws and
// the diagram is unchanged. app/diagrams.py will hold the real rules.

import { edgeId, type Diagram, type DiagramEdge, type DiagramNode, type EdgeStyle, type NodeKind } from "./types";

export type DiagramOp =
  | { op: "add_node"; key: string; label: string; kind: NodeKind; group?: string; notes?: string }
  | { op: "update_node"; key: string; label?: string; kind?: NodeKind; group?: string | null; notes?: string }
  | { op: "remove_node"; key: string }
  | { op: "connect"; from: string; to: string; label?: string; style?: EdgeStyle }
  | { op: "update_edge"; from: string; to: string; label?: string; newLabel?: string; style?: EdgeStyle }
  | { op: "disconnect"; from: string; to: string; label?: string };

export type Applied = {
  diagram: Diagram;
  // Keys of nodes and ids of edges that were added or changed.
  touched: Set<string>;
};

export function applyOps(start: Diagram, ops: DiagramOp[]): Applied {
  let nodes: DiagramNode[] = start.nodes.map((n) => ({ ...n }));
  let edges: DiagramEdge[] = start.edges.map((e) => ({ ...e }));
  const touched = new Set<string>();
  const has = (key: string) => nodes.some((n) => n.key === key);
  const need = (key: string, i: number) => {
    if (!has(key)) throw new Error(`op ${i + 1}: no node "${key}". Keys: ${nodes.map((n) => n.key).join(", ")}`);
  };

  ops.forEach((o, i) => {
    switch (o.op) {
      case "add_node":
        if (has(o.key)) throw new Error(`op ${i + 1}: "${o.key}" already exists`);
        if (o.group) need(o.group, i);
        nodes.push({ key: o.key, label: o.label, kind: o.kind, group: o.group, notes: o.notes });
        touched.add(o.key);
        break;
      case "update_node": {
        need(o.key, i);
        if (o.group) need(o.group, i);
        nodes = nodes.map((n) =>
          n.key !== o.key
            ? n
            : {
                ...n,
                ...(o.label !== undefined && { label: o.label }),
                ...(o.kind !== undefined && { kind: o.kind }),
                ...(o.notes !== undefined && { notes: o.notes }),
                ...(o.group !== undefined && { group: o.group ?? undefined, pin: undefined }),
              },
        );
        touched.add(o.key);
        break;
      }
      case "remove_node":
        need(o.key, i);
        nodes = nodes.filter((n) => n.key !== o.key).map((n) => (n.group === o.key ? { ...n, group: undefined } : n));
        edges = edges.filter((e) => e.from !== o.key && e.to !== o.key);
        break;
      case "connect": {
        need(o.from, i);
        need(o.to, i);
        const edge: DiagramEdge = { from: o.from, to: o.to, label: o.label, style: o.style };
        if (edges.some((e) => edgeId(e) === edgeId(edge))) throw new Error(`op ${i + 1}: that edge already exists`);
        edges.push(edge);
        touched.add(edgeId(edge));
        break;
      }
      case "update_edge": {
        const idx = edges.findIndex(
          (e) => e.from === o.from && e.to === o.to && (o.label === undefined || (e.label ?? "") === o.label),
        );
        if (idx === -1) throw new Error(`op ${i + 1}: no edge ${o.from} → ${o.to}`);
        const prev = edges[idx];
        const nextLabel = o.newLabel !== undefined ? (o.newLabel.trim() || undefined) : prev.label;
        const next: DiagramEdge = {
          ...prev,
          label: nextLabel,
          ...(o.style !== undefined && { style: o.style }),
        };
        if (edges.some((e, j) => j !== idx && edgeId(e) === edgeId(next))) {
          throw new Error(`op ${i + 1}: an edge with that label already exists`);
        }
        edges[idx] = next;
        touched.add(edgeId(next));
        break;
      }
      case "disconnect": {
        const before = edges.length;
        edges = edges.filter((e) => !(e.from === o.from && e.to === o.to && (o.label === undefined || e.label === o.label)));
        if (edges.length === before) throw new Error(`op ${i + 1}: no edge ${o.from} → ${o.to}`);
        break;
      }
    }
  });

  return { diagram: { ...start, nodes, edges }, touched };
}
