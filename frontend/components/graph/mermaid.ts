// The diagram as Mermaid flowchart text: the form models read it in
// (docs/specs/Diagrams.md §5.2). Writing only; the parser comes with the backend.

import type { Diagram, DiagramNode, NodeKind } from "./types";

const SHAPE: Partial<Record<NodeKind, [string, string]>> = {
  database: ["[(", ")]"],
  storage: ["[(", ")]"],
  queue: ["[/", "/]"],
  client: ["([", "])"],
  external: ["{{", "}}"],
  note: [">", "]"],
};

function quote(label: string): string {
  return /^[\w .-]+$/.test(label) ? label : `"${label.replace(/"/g, "#quot;")}"`;
}

function nodeLine(n: DiagramNode): string {
  const [open, close] = SHAPE[n.kind] ?? ["[", "]"];
  return `${n.key}${open}${quote(n.label)}${close}:::${n.kind}`;
}

export function toMermaid(d: Diagram): string {
  const lines = [`flowchart ${d.direction === "down" ? "TD" : "LR"}`];
  const groups = d.nodes.filter((n) => n.kind === "group");
  for (const g of groups) {
    lines.push(`  subgraph ${g.key} [${quote(g.label)}]`);
    for (const n of d.nodes.filter((m) => m.group === g.key)) lines.push(`    ${nodeLine(n)}`);
    lines.push("  end");
  }
  for (const n of d.nodes.filter((m) => m.kind !== "group" && !m.group)) lines.push(`  ${nodeLine(n)}`);
  for (const e of d.edges) {
    const arrow = e.style === "async" ? "-.->" : e.style === "data" ? "==>" : "-->";
    lines.push(`  ${e.from} ${arrow}${e.label ? `|${quote(e.label)}|` : ""} ${e.to}`);
  }
  return lines.join("\n");
}
