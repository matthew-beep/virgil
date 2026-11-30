"use client";

import Link from "next/link";

import type { MonitorFeed } from "@/hooks/useMonitorFeed";

import { bufferCounts } from "./ServerCard";

// The header's way to every server line (Monitor §13.1): an icon in the corner,
// with a dot that's amber while there are warnings and red while there are errors.
export default function LogsKey({ feed }: { feed: MonitorFeed }) {
  const { warnings, errors } = bufferCounts(feed);
  const said = [errors && `${errors} ${errors === 1 ? "error" : "errors"}`, warnings && `${warnings} ${warnings === 1 ? "warning" : "warnings"}`]
    .filter(Boolean)
    .join(", ");
  return (
    <Link className="btn logs-key" href="/logs" title="Server logs" aria-label={said ? `Server logs, ${said}` : "Server logs"}>
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
        <path d="M4 6h16M4 10h10M4 14h16M4 18h8" />
      </svg>
      {(errors > 0 || warnings > 0) && <span className={`logs-key-dot ${errors ? "attention" : "warning"}`} aria-hidden="true" />}
    </Link>
  );
}
