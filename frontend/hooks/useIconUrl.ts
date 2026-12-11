"use client";

import { iconUrl } from "@/lib/api";

import { useApi } from "./ApiProvider";

// Backend URL for a cited site's favicon, keeping URL construction out of components.
export function useIconUrl(host: string): string {
  return iconUrl(useApi(), host);
}
