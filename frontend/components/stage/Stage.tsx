"use client";

// The stage beside the chat (docs/specs/Core Model.md §5.1): panes of tabs,
// each tab a ref or a list. Hidden while nothing is open.

import { ArrowLeft, X } from "lucide-react";

import Card from "@/components/ui/Card";

import { rendererFor } from "./renderers";
import { useStage, type Pane } from "./StageProvider";
import { formatTarget } from "./targets";

import "./Stage.css";

export default function Stage() {
  const { stage } = useStage();
  if (stage.panes.length === 0) return null;
  return (
    <Card className="stage-card" aria-label="Stage">
      {stage.panes.map((pane, i) => (
        <StagePane key={i} index={i} pane={pane} />
      ))}
    </Card>
  );
}

function StagePane({ index, pane }: { index: number; pane: Pane }) {
  const { select, close, focus, setFront } = useStage();
  const active = pane.tabs[pane.active];
  const { View } = rendererFor(active);
  return (
    <section className="stage-pane" onPointerDown={() => focus(index)}>
      <div className="stage-tabs">
        {/* Narrow screens only: the stage covers the chat (CSS). */}
        <button type="button" className="stage-back" aria-label="Back to chat" onClick={() => setFront("chat")}>
          <ArrowLeft size={14} strokeWidth={1.8} aria-hidden="true" />
        </button>
        <div className="stage-tab-strip" role="tablist">
          {pane.tabs.map((target, i) => {
            const { Title } = rendererFor(target);
            const name = formatTarget(target);
            return (
              <div key={name} className={i === pane.active ? "stage-tab active" : "stage-tab"}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={i === pane.active}
                  className="stage-tab-label"
                  onClick={() => select(index, i)}
                >
                  <span className="stage-tab-ref">{"ref" in target ? target.ref : "Tasks"}</span>
                  <span className="stage-tab-title">
                    <Title target={target} />
                  </span>
                </button>
                <button
                  type="button"
                  className="stage-tab-close"
                  aria-label={`Close ${name}`}
                  onClick={() => close(index, i)}
                >
                  <X size={12} strokeWidth={1.8} aria-hidden="true" />
                </button>
              </div>
            );
          })}
        </div>
      </div>
      <div className="stage-body" role="tabpanel">
        {/* Keyed so switching tabs starts the renderer fresh. */}
        <View key={formatTarget(active)} target={active} />
      </div>
    </section>
  );
}
