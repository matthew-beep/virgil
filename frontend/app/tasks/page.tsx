import { Suspense } from "react";

import TasksView from "./TasksView";

export default function TasksPage() {
  // TasksView reads the URL (?project=), which Next wants inside <Suspense>.
  return (
    <Suspense>
      <TasksView />
    </Suspense>
  );
}
