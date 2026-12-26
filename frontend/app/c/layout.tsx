"use client";

import { Suspense } from "react";

import Stage from "@/components/stage/Stage";
import StageProvider, { useStage } from "@/components/stage/StageProvider";

import ChatView from "./ChatView";

// Every /c/... URL shares this layout, and Next keeps a layout mounted while
// navigating between its pages. ChatView lives here rather than in the page so
// the URL can change from /c/new to /c/{id} while the first reply is still
// streaming without remounting it. The pages themselves render nothing.
//
// The stage sits beside the chat (docs/specs/Core Model.md §5.1). It reads
// ?open= from the URL, hence the Suspense boundary (useSearchParams).
export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense>
      <StageProvider>
        <Workspace />
        {children}
      </StageProvider>
    </Suspense>
  );
}

function Workspace() {
  const { stage, front } = useStage();
  const open = stage.panes.length > 0;
  return (
    <div className={open ? "stage bare workspace has-stage" : "stage bare workspace"} data-front={front}>
      <ChatView />
      <Stage />
    </div>
  );
}
