import type { ApiClient } from "./client";
import type { ApiToken, ApiTokenCreated } from "./index";

// The user's active API tokens, oldest first. Only a prefix of each is known;
// the token itself is shown once, when it's made. See docs/specs/"MCP Server.md" §6.
export function listApiTokens(api: ApiClient, signal?: AbortSignal): Promise<ApiToken[]> {
  return api.json<ApiToken[]>("/api/tokens", { signal });
}

// A new token, returned this once. Any active token with the same name is
// revoked, so this is also Regenerate. ApiError 422 for an empty name.
export function createApiToken(api: ApiClient, name: string): Promise<ApiTokenCreated> {
  return api.json<ApiTokenCreated>("/api/tokens", { method: "POST", body: { name } });
}

// Switch a token off. ApiError 404 if it isn't the user's.
export function revokeApiToken(api: ApiClient, id: string): Promise<void> {
  return api.send(`/api/tokens/${encodeURIComponent(id)}`, { method: "DELETE" });
}
