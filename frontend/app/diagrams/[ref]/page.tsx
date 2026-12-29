"use client";

import { use } from "react";

import DiagramView from "../DiagramView";

// /diagrams/{ref}: one diagram, read-only, redrawn as Claude Code changes it.
export default function DiagramPage({ params }: { params: Promise<{ ref: string }> }) {
  const { ref } = use(params);
  return <DiagramView diagramRef={ref} />;
}
