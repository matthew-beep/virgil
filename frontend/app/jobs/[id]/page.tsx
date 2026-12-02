"use client";

import { use } from "react";

import { useSeeWhileOpen } from "@/hooks/useTurns";

import JobView from "../JobView";

// /jobs/{id}: one turn as the story of what it did (docs/specs/Monitor.md §9.1).
export default function JobPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  useSeeWhileOpen({ jobId: id });
  return <JobView jobId={id} />;
}
