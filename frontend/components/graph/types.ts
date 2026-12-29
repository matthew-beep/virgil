// A diagram as Virgil stores it (docs/specs/Diagrams.md §3): named nodes and
// edges, no coordinates except where the user pinned a node. Layout is worked
// out in the browser (layout.ts).

export const NODE_KINDS = [
  "service",
  "database",
  "queue",
  "cache",
  "client",
  "external",
  "storage",
  "note",
] as const;

export type NodeKind = (typeof NODE_KINDS)[number] | "group";

export type EdgeStyle = "sync" | "async" | "data";

export type Direction = "right" | "down";

export type DiagramNode = {
  // Never changes: tools and edges refer to it.
  key: string;
  label: string;
  kind: NodeKind;
  // The key of a group node; one level deep.
  group?: string;
  notes?: string;
  // Set only when the user dragged it.
  pin?: { x: number; y: number };
};

export type DiagramEdge = {
  from: string;
  to: string;
  label?: string;
  style?: EdgeStyle;
};

export type Diagram = {
  title: string;
  direction: Direction;
  nodes: DiagramNode[];
  edges: DiagramEdge[];
};

export function edgeId(e: DiagramEdge): string {
  return `${e.from}->${e.to}:${e.label ?? ""}`;
}
