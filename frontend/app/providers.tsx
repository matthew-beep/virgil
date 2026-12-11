"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "motion/react";
import { useState } from "react";

import { ApiProvider } from "@/hooks/ApiProvider";
import { createApiClient } from "@/lib/api";

import { AppearanceProvider } from "@/components/shell/Appearance";
import { StepAwayProvider } from "@/components/shell/StepAway";

// The one place the backend URL is read. Everything below gets the client from
// context (hooks/ApiProvider.tsx).
const api = createApiClient({
  baseUrl: process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000",
});

export default function Providers({ children }: { children: React.ReactNode }) {
  // One QueryClient per browser session; useState keeps it stable across renders.
  const [queryClient] = useState(() => new QueryClient());
  return (
    <QueryClientProvider client={queryClient}>
      <ApiProvider client={api}>
        {/* "user": with reduced motion on, Motion components skip movement. */}
        <MotionConfig reducedMotion="user">
          <AppearanceProvider>
            <StepAwayProvider>{children}</StepAwayProvider>
          </AppearanceProvider>
        </MotionConfig>
      </ApiProvider>
    </QueryClientProvider>
  );
}
