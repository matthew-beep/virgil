import type { Link, Parent, PhrasingContent, Root, Text } from "mdast";

import type { Citation } from "@/hooks/useChat";

// The same pattern as the backend's (app/agents/citations.py): [3] or [1, 4].
const CITE = /\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]/g;

// [n] in the reply becomes a small link to page n, when the turn cited one.
// Text nodes only, so code (`arr[1]`) is never touched; an [n] with no page
// stays as written.
export default function linkCitations({ citations }: { citations: Citation[] }) {
  const byN = new Map(citations.map((c) => [c.n, c]));
  return (tree: Root) => {
    if (byN.size) walk(tree, byN);
  };
}

function walk(node: Parent, byN: Map<number, Citation>) {
  for (let i = 0; i < node.children.length; i++) {
    const child = node.children[i];
    if (child.type === "text") {
      const parts = split(child, byN);
      if (parts) {
        node.children.splice(i, 1, ...(parts as typeof node.children));
        i += parts.length - 1;
      }
    } else if (child.type !== "link" && "children" in child) {
      walk(child as Parent, byN);
    }
  }
}

function split(text: Text, byN: Map<number, Citation>): PhrasingContent[] | null {
  const out: PhrasingContent[] = [];
  let last = 0;
  for (const match of text.value.matchAll(CITE)) {
    const numbers = match[1].split(",").map((n) => Number(n.trim()));
    // All or nothing: "[2, 9]" with no page 9 stays as written.
    if (!numbers.every((n) => byN.has(n))) continue;
    if (match.index > last) out.push({ type: "text", value: text.value.slice(last, match.index) });
    for (const n of numbers) out.push(link(byN.get(n)!));
    last = match.index + match[0].length;
  }
  if (!out.length) return null;
  if (last < text.value.length) out.push({ type: "text", value: text.value.slice(last) });
  return out;
}

function link(c: Citation): Link {
  return {
    type: "link",
    url: c.url,
    title: c.title ?? c.url,
    children: [{ type: "text", value: String(c.n) }],
    data: { hProperties: { className: ["cite"], target: "_blank", rel: ["noreferrer"] } },
  };
}
