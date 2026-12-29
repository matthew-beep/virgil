// Lays a diagram out with ELK's layered algorithm, in a web worker, and returns
// React Flow nodes and edges (docs/specs/Diagrams.md §4). Groups are compound
// nodes, so their children come back positioned inside them, which is what
// React Flow's parentId expects. A pinned node keeps its pin.

import type { ElkExtendedEdge, ElkNode } from "elkjs/lib/elk-api";
import { MarkerType, Position, type Edge, type Node } from "@xyflow/react";

import { edgeId, type Diagram, type DiagramNode } from "./types";

export const NODE_W = 196;
export const NODE_H = 60;
const NOTE_W = 176;

export type BoxData = DiagramNode & { fresh: boolean; vertical: boolean };
export type BoxNode = Node<BoxData, "box" | "group">;

type Point = { x: number; y: number };
// ELK's route, in flow coordinates, used until either end is dragged.
export type RoutedData = { label?: string; points: Point[] | null; labelAt: Point | null; fresh: boolean };
export type RoutedEdge = Edge<RoutedData, "routed">;

const LABEL_H = 18;
const labelWidth = (text: string) => Math.ceil(text.length * 6.6) + 14;

let worker: Worker | null = null;
let nextId = 0;
const waiting = new Map<number, { resolve: (n: ElkNode) => void; reject: (e: Error) => void }>();

function getWorker(): Worker {
  if (!worker) {
    worker = new Worker(new URL("./layout.worker.ts", import.meta.url), { type: "module" });
    worker.onmessage = (event: MessageEvent<{ id: number; result?: ElkNode; error?: string }>) => {
      const { id, result, error } = event.data;
      const job = waiting.get(id);
      if (!job) return;
      waiting.delete(id);
      if (result) job.resolve(result);
      else job.reject(new Error(error ?? "Layout failed"));
    };
  }
  return worker;
}

function runElk(graph: ElkNode): Promise<ElkNode> {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject });
    getWorker().postMessage({ id, graph });
  });
}

export async function layoutDiagram(
  diagram: Diagram,
  fresh: ReadonlySet<string> = new Set(),
): Promise<{ nodes: BoxNode[]; edges: RoutedEdge[] }> {
  const vertical = diagram.direction === "down";
  const groups = diagram.nodes.filter((n) => n.kind === "group");
  const leaves = diagram.nodes.filter((n) => n.kind !== "group");

  // One port in and one out, in the middle of the sides React Flow's handles
  // sit on, so ELK's routes end where the handles are.
  const elkLeaf = (n: DiagramNode): ElkNode => {
    const w = n.kind === "note" ? NOTE_W : NODE_W;
    return {
      id: n.key,
      width: w,
      height: NODE_H,
      layoutOptions: { "elk.portConstraints": "FIXED_POS" },
      ports: vertical
        ? [
            { id: `${n.key}:in`, x: w / 2, y: 0, width: 0, height: 0 },
            { id: `${n.key}:out`, x: w / 2, y: NODE_H, width: 0, height: 0 },
          ]
        : [
            { id: `${n.key}:in`, x: 0, y: NODE_H / 2, width: 0, height: 0 },
            { id: `${n.key}:out`, x: w, y: NODE_H / 2, width: 0, height: 0 },
          ],
    };
  };

  const root: ElkNode = {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": vertical ? "DOWN" : "RIGHT",
      // Edges between nodes in different groups are laid out together.
      "elk.hierarchyHandling": "INCLUDE_CHILDREN",
      // Every edge's route in the root's coordinates, wherever its ends are.
      "elk.json.edgeCoords": "ROOT",
      "elk.edgeRouting": "ORTHOGONAL",
      "elk.layered.spacing.nodeNodeBetweenLayers": "64",
      "elk.layered.spacing.edgeNodeBetweenLayers": "20",
      "elk.spacing.nodeNode": "28",
      "elk.spacing.edgeNode": "18",
      "elk.spacing.edgeEdge": "12",
      "elk.spacing.edgeLabel": "4",
      "elk.edgeLabels.placement": "CENTER",
      "elk.layered.nodePlacement.strategy": "BRANDES_KOEPF",
      "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
    },
    children: [
      ...groups.map((g) => ({
        id: g.key,
        layoutOptions: { "elk.padding": "[top=44,left=20,bottom=20,right=20]" },
        children: leaves.filter((n) => n.group === g.key).map(elkLeaf),
      })),
      ...leaves.filter((n) => !n.group || !groups.some((g) => g.key === n.group)).map(elkLeaf),
    ],
    edges: diagram.edges.map(
      (e): ElkExtendedEdge => ({
        id: edgeId(e),
        sources: [`${e.from}:out`],
        targets: [`${e.to}:in`],
        // Sized so ELK leaves room for the label between layers.
        labels: e.label ? [{ text: e.label, width: labelWidth(e.label), height: LABEL_H }] : [],
      }),
    ),
  };

  const laid = await runElk(root);
  const byKey = new Map(diagram.nodes.map((n) => [n.key, n]));
  const nodes: BoxNode[] = [];

  // Parents before children: React Flow needs a parent to come first.
  for (const child of laid.children ?? []) {
    const n = byKey.get(child.id);
    if (!n) continue;
    const isGroup = n.kind === "group";
    nodes.push({
      id: n.key,
      type: isGroup ? "group" : "box",
      position: n.pin ?? { x: child.x ?? 0, y: child.y ?? 0 },
      data: { ...n, fresh: fresh.has(n.key), vertical },
      ...(isGroup ? { style: { width: child.width, height: child.height } } : {}),
      // Groups sit behind their nodes and are dragged by their header.
      ...(isGroup ? { zIndex: -1, dragHandle: ".graph-group-head" } : {}),
    });
    for (const inner of child.children ?? []) {
      const m = byKey.get(inner.id);
      if (!m) continue;
      nodes.push({
        id: m.key,
        type: "box",
        parentId: n.key,
        // Dragging past the edge grows the group rather than stopping the node.
        expandParent: true,
        position: m.pin ?? { x: inner.x ?? 0, y: inner.y ?? 0 },
        data: { ...m, fresh: fresh.has(m.key), vertical },
      });
    }
  }

  const routes = new Map((laid.edges ?? []).map((e) => [e.id, e as ElkExtendedEdge]));
  const edges: RoutedEdge[] = diagram.edges.map((e) => {
    const style = e.style ?? "sync";
    const id = edgeId(e);
    const routed = routes.get(id);
    const section = routed?.sections?.[0];
    const label = routed?.labels?.[0];
    return {
      id,
      source: e.from,
      target: e.to,
      type: "routed",
      className: `graph-edge ${style}${fresh.has(id) ? " fresh" : ""}`,
      markerEnd: {
        type: MarkerType.ArrowClosed,
        width: 16,
        height: 16,
        color: fresh.has(id) ? "var(--virgil)" : "var(--muted)",
      },
      data: {
        fresh: fresh.has(id),
        label: e.label,
        points: section ? [section.startPoint, ...(section.bendPoints ?? []), section.endPoint] : null,
        labelAt:
          label && label.x !== undefined && label.y !== undefined
            ? { x: label.x + (label.width ?? 0) / 2, y: label.y + (label.height ?? 0) / 2 }
            : null,
      },
    };
  });

  return { nodes, edges };
}

export function handlePositions(vertical: boolean): { source: Position; target: Position } {
  return vertical
    ? { source: Position.Bottom, target: Position.Top }
    : { source: Position.Right, target: Position.Left };
}
