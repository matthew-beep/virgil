"use client";

// The stage beside the chat (docs/specs/Core Model.md §5.1): panes of tabs,
// each tab a ref or a list. Hidden while nothing is open.

import { ArrowLeft, X } from "lucide-react";
import { useState } from "react";

import Card from "@/components/ui/Card";
import { Tab, TabList, TabPanel, Tabs } from "@/components/ui/Tabs";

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
  const { apply, setFront } = useStage();
  const [actionsEl, setActionsEl] = useState<HTMLDivElement | null>(null);
  const active = pane.tabs[pane.active];
  const activeName = formatTarget(active);
  const { View } = rendererFor(active);
  return (
    <Tabs
      render={<section />}
      className="stage-pane"
      value={activeName}
      onValueChange={(value) => {
        const next = pane.tabs.findIndex((t) => formatTarget(t) === value);
        if (next >= 0) apply({ action: "select", pane: index, tab: next });
      }}
      onPointerDown={() => apply({ action: "focus", pane: index })}
    >
      <div className="stage-tabs">
        {/* Narrow screens only: the stage covers the chat (CSS). */}
        <button type="button" className="stage-back" aria-label="Back to chat" onClick={() => setFront("chat")}>
          <ArrowLeft size={14} strokeWidth={1.8} aria-hidden="true" />
        </button>
        <TabList className="stage-tab-strip">
          {pane.tabs.map((target, i) => {
            const { Title } = rendererFor(target);
            const name = formatTarget(target);
            return (
              <div key={name} role="presentation" className={i === pane.active ? "stage-tab active" : "stage-tab"}>
                <Tab value={name} className="stage-tab-label">
                  <span className="stage-tab-ref">{"ref" in target ? target.ref : "Tasks"}</span>
                  <span className="stage-tab-title">
                    <Title target={target} />
                  </span>
                </Tab>
                <button
                  type="button"
                  className="stage-tab-close"
                  aria-label={`Close ${name}`}
                  onClick={() => apply({ action: "close", pane: index, tab: i })}
                >
                  <X size={12} strokeWidth={1.8} aria-hidden="true" />
                </button>
              </div>
            );
          })}
        </TabList>
        <div className="stage-actions" ref={setActionsEl} />
      </div>
      <TabPanel key={activeName} value={activeName} className="stage-body">
        {/* Keyed so switching tabs starts the renderer fresh. */}
        <View target={active} actionsSlot={actionsEl} />
      </TabPanel>
    </Tabs>
  );
}
