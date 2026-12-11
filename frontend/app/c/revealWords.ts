import type { Element, ElementContent, Parent, Root } from "hast";

// Wraps each word of a reply that's arriving live in <span class="w">, so it can
// soften into place as it streams (globals.css, "Word reveal"). Code is left alone,
// and so is a very long word (a URL): it's an inline-block, so it couldn't break.
//
// React keeps the spans already on screen as text is appended (react-markdown keys
// children by position), so only words that just arrived animate.
const SKIP = new Set(["pre", "code", "svg", "math"]);
const LONGEST = 40;

export default function revealWords() {
  return (tree: Root) => walk(tree);
}

function walk(node: Parent) {
  const out: (typeof node.children)[number][] = [];
  for (const child of node.children) {
    if (child.type === "element") {
      if (!SKIP.has(child.tagName)) walk(child);
      out.push(child);
    } else if (child.type === "text") {
      out.push(...split(child.value));
    } else {
      out.push(child);
    }
  }
  node.children = out as typeof node.children;
}

function split(text: string): ElementContent[] {
  return text
    .split(/(\s+)/)
    .filter(Boolean)
    .map((part): ElementContent =>
      /\s/.test(part) || part.length > LONGEST
        ? { type: "text", value: part }
        : ({ type: "element", tagName: "span", properties: { className: ["w"] }, children: [{ type: "text", value: part }] } satisfies Element),
    );
}
