"use client";

import { createContext, useContext } from "react";

import type { ApiClient } from "@/lib/api";

// Hooks get the API client from context rather than importing one, so they never
// depend on how it's configured (Next env vars here; something else in React Native).
const ApiContext = createContext<ApiClient | null>(null);

export function ApiProvider({ client, children }: { client: ApiClient; children: React.ReactNode }) {
  return <ApiContext.Provider value={client}>{children}</ApiContext.Provider>;
}

export function useApi(): ApiClient {
  const client = useContext(ApiContext);
  if (!client) throw new Error("useApi must be used inside <ApiProvider>");
  return client;
}
