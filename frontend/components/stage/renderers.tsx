"use client";

// What each kind of target looks like on the stage. A renderer loads its own
// data, so a reload, or an edit from Claude Code, shows the current state.
// Adding a kind here is all it takes for its refs to become chips in replies.

import { useMemo } from "react";

import DiagramView from "@/app/diagrams/DiagramView";
import { useDiagrams } from "@/hooks/useDiagrams";

import { formatTarget, type Target } from "./targets";

type Renderer = {
  // The tab's label beside the ref.
  Title: React.FC<{ target: Target }>;
  View: React.FC<{ target: Target; actionsSlot?: HTMLElement | null }>;
};

const RENDERERS: Record<string, Renderer> = {
  D: {
    Title: function DiagramTitle({ target }) {
      // The list, not the diagram: one poll covers every diagram tab.
      const title = useDiagrams().data?.diagrams.find((d) => d.ref === refOf(target))?.title;
      return title ?? null;
    },
    View: function DiagramTab({ target, actionsSlot }) {
      return <DiagramView diagramRef={refOf(target)} embedded actionsSlot={actionsSlot} />;
    },
  },
};

const UNKNOWN: Renderer = {
  Title: () => null,
  View: function Unknown({ target }) {
    return <p className="stage-note">Can&apos;t show {formatTarget(target)} here yet.</p>;
  },
};

// The ref prefixes the stage can show: chips are made for these only.
export const STAGE_PREFIXES = Object.keys(RENDERERS);

// Which refs exist, so a chip is only made for a real one: "D-99" the model
// made up, or "a D-1 visa", stays text. Until the list loads, none do.
export function useKnownRefs(): (ref: string) => boolean {
  const diagrams = useDiagrams({ poll: false }).data?.diagrams;
  return useMemo(() => {
    const refs = new Set(diagrams?.map((d) => d.ref));
    return (ref: string) => refs.has(ref);
  }, [diagrams]);
}

export function rendererFor(target: Target): Renderer {
  if ("ref" in target) return RENDERERS[target.ref.split("-")[0]] ?? UNKNOWN;
  return UNKNOWN;
}

function refOf(target: Target): string {
  return "ref" in target ? target.ref : "";
}
