import { Suspense } from "react";

import LogsView from "./LogsView";

// /logs: every server line (docs/specs/Monitor.md §13.1). LogsView reads
// ?turn= from the URL, so it renders inside <Suspense> (Next's rule).
export default function LogsPage() {
  return (
    <Suspense fallback={null}>
      <LogsView />
    </Suspense>
  );
}
