import { ensureOk, type ApiClient } from "./client";
import type { Health, ModelInfo } from "./index";

// Per-service status. A 503 still carries the full body ("backend up, a
// dependency down"), so only a non-JSON or other error status throws.
export async function getHealth(api: ApiClient, signal?: AbortSignal): Promise<Health> {
  const res = await api.request("/api/health", { signal, timeoutMs: 8_000 });
  if (res.status === 503) return (await res.json()) as Health;
  return (await (await ensureOk(res)).json()) as Health;
}

export function getModel(api: ApiClient, signal?: AbortSignal): Promise<ModelInfo> {
  return api.json<ModelInfo>("/api/model", { signal });
}
