"use client";

// The node cards (docs/specs/Diagrams.md §8): Paper & Key glass, told apart by
// icon and a kind word, never by color. Virgil blue marks only what Virgil
// just changed (`fresh`).

import { createContext, useContext, useEffect, useRef, useState } from "react";
import { Handle, type NodeProps } from "@xyflow/react";
import {
  Boxes,
  Database,
  Globe,
  HardDrive,
  ListOrdered,
  Monitor,
  Server,
  StickyNote,
  Zap,
  type LucideIcon,
} from "lucide-react";

import { handlePositions, type BoxNode } from "./layout";
import type { NodeKind } from "./types";

export const KIND_ICON: Record<NodeKind, LucideIcon> = {
  service: Server,
  database: Database,
  queue: ListOrdered,
  cache: Zap,
  client: Monitor,
  external: Globe,
  storage: HardDrive,
  note: StickyNote,
  group: Boxes,
};

export const KIND_LABEL: Record<NodeKind, string> = {
  service: "Service",
  database: "Database",
  queue: "Queue",
  cache: "Cache",
  client: "Client",
  external: "External",
  storage: "Storage",
  note: "Note",
  group: "Group",
};

type GraphEditCallbacks = {
  onRename?: (key: string, label: string) => void;
};

export const GraphEditContext = createContext<GraphEditCallbacks>({});

function InlineLabel({
  nodeKey,
  label,
  className,
}: {
  nodeKey: string;
  label: string;
  className: string;
}) {
  const { onRename } = useContext(GraphEditContext);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(label);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!editing) return;
    inputRef.current?.focus();
    inputRef.current?.select();
  }, [editing]);

  const commit = () => {
    setEditing(false);
    const next = draft.trim();
    if (next && next !== label) onRename?.(nodeKey, next);
    else setDraft(label);
  };

  if (editing && onRename) {
    return (
      <input
        ref={inputRef}
        type="text"
        className="graph-inline-input nodrag nopan"
        aria-label="Rename node"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          e.stopPropagation();
          if (e.key === "Enter") commit();
          if (e.key === "Escape") {
            setDraft(label);
            setEditing(false);
          }
        }}
        onClick={(e) => e.stopPropagation()}
      />
    );
  }

  return (
    <span
      className={className}
      onDoubleClick={(e) => {
        if (!onRename) return;
        e.stopPropagation();
        setDraft(label);
        setEditing(true);
      }}
      title={onRename ? "Double-click to rename" : undefined}
    >
      {label}
    </span>
  );
}

export function BoxNodeView({ data, selected }: NodeProps<BoxNode>) {
  const Icon = KIND_ICON[data.kind];
  const { source, target } = handlePositions(data.vertical);
  const classes = ["graph-node", data.kind, selected ? "selected" : "", data.fresh ? "fresh" : "", data.pin ? "pinned" : ""]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={classes}>
      <Handle type="target" position={target} className="graph-handle" />
      <span className="graph-node-icon" aria-hidden="true">
        <Icon size={15} strokeWidth={1.8} />
      </span>
      <span className="graph-node-text">
        <InlineLabel nodeKey={data.key} label={data.label} className="graph-node-label" />
        <span className="graph-node-meta">
          {data.kind} · {data.key}
        </span>
      </span>
      <Handle type="source" position={source} className="graph-handle" />
    </div>
  );
}

export function GroupNodeView({ data, selected }: NodeProps<BoxNode>) {
  return (
    <div className={`graph-group${selected ? " selected" : ""}${data.fresh ? " fresh" : ""}`}>
      <div className="graph-group-head">
        <Boxes size={13} strokeWidth={1.8} aria-hidden="true" />
        <InlineLabel nodeKey={data.key} label={data.label} className="graph-group-label" />
      </div>
    </div>
  );
}

export const NODE_TYPES = { box: BoxNodeView, group: GroupNodeView };
