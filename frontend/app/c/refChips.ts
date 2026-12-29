import type { Link, Parent, PhrasingContent, Root, Text } from "mdast";

// A ref in a reply (D-2) that the stage can show becomes a chip: a link to
// #open=D-2, which ChatView's markdown renders as a button that opens it beside
// the chat. Virgil offers; nothing opens until it's clicked (Core Model §8, 1).
// Text, and inline code that is nothing but a ref (`D-2`, as models often write
// it); code blocks, other code and existing links, inline ([x](y)) or by
// reference ([x][1]), are never touched. Only refs that `known` says exist
// become chips.
export const OPEN_HASH = "#open=";

type Options = { prefixes: string[]; known: (ref: string) => boolean };

export default function refChips({ prefixes, known }: Options) {
  const ref = `(?:${prefixes.join("|")})-[1-9]\\d*`;
  const pattern = new RegExp(`(?<![\\w-])${ref}(?![\\w-])`, "g");
  const whole = new RegExp(`^${ref}$`);
  return (tree: Root) => {
    if (prefixes.length) walk(tree, pattern, whole, known);
  };
}

function walk(node: Parent, pattern: RegExp, whole: RegExp, known: Options["known"]) {
  for (let i = 0; i < node.children.length; i++) {
    const child = node.children[i];
    if (child.type === "text") {
      const parts = split(child, pattern, known);
      if (parts) {
        node.children.splice(i, 1, ...(parts as typeof node.children));
        i += parts.length - 1;
      }
    } else if (child.type === "inlineCode" && whole.test(child.value.trim()) && known(child.value.trim())) {
      node.children[i] = chip(child.value.trim()) as (typeof node.children)[number];
    } else if (child.type !== "link" && child.type !== "linkReference" && "children" in child) {
      walk(child as Parent, pattern, whole, known);
    }
  }
}

function split(text: Text, pattern: RegExp, known: Options["known"]): PhrasingContent[] | null {
  const out: PhrasingContent[] = [];
  let last = 0;
  for (const match of text.value.matchAll(pattern)) {
    if (!known(match[0])) continue;
    if (match.index > last) out.push({ type: "text", value: text.value.slice(last, match.index) });
    out.push(chip(match[0]));
    last = match.index + match[0].length;
  }
  if (!out.length) return null;
  if (last < text.value.length) out.push({ type: "text", value: text.value.slice(last) });
  return out;
}

function chip(ref: string): Link {
  return {
    type: "link",
    url: OPEN_HASH + ref,
    children: [{ type: "text", value: ref }],
  };
}
