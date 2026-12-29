import type { DiagramEdge, DiagramNode, Direction } from "@/components/graph/types";

import type { ApiClient } from "./client";

// The user's diagrams (docs/specs/Diagrams.md §8). Claude Code draws and edits
// them over MCP; in slice 0 this page only watches. Typed by hand: the backend
// returns plain dicts while diagrams live in memory.

export type DiagramSource = "mcp" | "web" | "agent" | "script";

export type DiagramSummary = {
  ref: string;
  title: string;
  nodes: number;
  version: number;
  updated_at: string;
};

export type DiagramChange = {
  version: number;
  source: DiagramSource;
  // Node keys and edge ids (edgeId) the change added or altered.
  touched: string[];
  at: string;
};

export type DiagramDetail = {
  ref: string;
  title: string;
  notes: string;
  direction: Direction;
  nodes: DiagramNode[];
  edges: DiagramEdge[];
  mermaid: string;
  version: number;
  last_change: DiagramChange | null;
  created_at: string;
  updated_at: string;
};

export function listDiagrams(api: ApiClient, signal?: AbortSignal): Promise<{ diagrams: DiagramSummary[] }> {
  return api.json(`/api/diagrams`, { signal });
}

export function getDiagram(api: ApiClient, ref: string, signal?: AbortSignal): Promise<DiagramDetail> {
  return api.json(`/api/diagrams/${encodeURIComponent(ref)}`, { signal });
}
