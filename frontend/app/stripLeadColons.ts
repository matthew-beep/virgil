import type { Heading, Parent, PhrasingContent, Root, Strong } from "mdast";

// Bold lead-ins and headings carry no trailing colon: "**Note:** text" and
// "**Note**: text" both become "**Note** text", "## Steps:" becomes "## Steps".
export default function stripLeadColons() {
  return (tree: Root) => walk(tree);
}

function walk(node: Parent) {
  for (let i = 0; i < node.children.length; i++) {
    const child = node.children[i];
    if (child.type === "heading" || child.type === "strong") {
      trimEnd(child);
      const next = node.children[i + 1];
      // "**Note**: text": the colon is in the text after the bold.
      if (child.type === "strong" && next?.type === "text" && /^\s*:/.test(next.value)) {
        next.value = next.value.replace(/^\s*:/, "");
      }
    }
    if ("children" in child) walk(child as Parent);
  }
}

// Drop a colon at the end of the last text inside the node.
function trimEnd(node: Heading | Strong) {
  let last: PhrasingContent | undefined = node.children[node.children.length - 1];
  while (last && "children" in last) last = last.children[last.children.length - 1];
  if (last?.type === "text") last.value = last.value.replace(/\s*:\s*$/, "");
}
