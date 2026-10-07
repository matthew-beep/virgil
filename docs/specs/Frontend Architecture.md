# Frontend Architecture

Oct 6, 2026 · @Matthew Herradura

Status: Convention. Applies from the Phase 1a conversation frontend onward; nothing built yet
Roadmap: Phase 1a — Persistence (first use). See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Related: [Conversations and Chat](Conversations%20and%20Chat.md) (the first endpoints built this way), [Virgil Design System](Virgil%20Design%20System.md) (how it looks)

How clients are split from the backend, and how the Next.js frontend is layered so its API and state code could be reused by a React Native iOS app.

## 1. Rule: business logic lives in the backend

If two clients (web, a React Native app) would both have to implement something, it belongs in the backend. Clients render, collect input, and manage screen state — nothing else.

| Backend | Client |
|---|---|
| Creating a conversation on first send | Showing a blank chat before it |
| Titles (placeholder, generated) | Showing the title it's given |
| History, system prompt, the prompt the model sees | Sending only the new message |
| Saving replies, deciding `stopped` | A "stopped" marker when `stopped` is true |
| Ownership, 404 rules, validation | Showing "not found" / an error |
| Sort order | Rendering in the order received |
| What `done` / `error` mean | Accumulating streamed tokens into the message on screen |
| | Routing, scroll, input, the stop button |

Check: a client never derives data. If a client would need a fallback ("no title → show the first message"), the backend should return the right value instead.

## 2. The contract

Two parts, both owned by the backend:

1. **HTTP bodies** — Pydantic models in `backend/app/schemas.py`, published at `/openapi.json`. The frontend's types are generated from it with `openapi-typescript`, never hand-written.
2. **Stream events** — `backend/app/events.py`. Not part of OpenAPI. Planned: convert them to Pydantic models and export a JSON Schema so their types are generated too (do it when `POST /api/chat` changes `events.py` anyway).

API conventions:

- Every route under `/api` (see Conversations and Chat §2).
- JSON field names are snake_case; generated types keep them as-is (no camelCase mapping layer).
- UUIDs as strings; timestamps ISO 8601 with time zone; errors in FastAPI's `{"detail": "…"}` shape.
- Status codes: 200 with a body, 204 for a delete, 404 for missing *or not yours* (never 403), 422 for validation.
- List endpoints return a bare JSON array. If one ever needs pagination, that's a deliberate contract change.
- Each router has `tags` (groups `/docs`). Operation ids stay FastAPI's defaults — `openapi-typescript` keys types by path, so they only matter if a code generator ever writes the client functions.

## 3. Layers

```
frontend/
  lib/api/                 plain TypeScript — no React, no Next, no DOM
    client.ts              createApiClient({ baseUrl, fetch }); JSON; non-2xx → ApiError(status, detail)
    types.ts               GENERATED from /openapi.json — never edited by hand
    events.ts              stream event types (generated once events are Pydantic)
    conversations.ts       listConversations(), getConversation(id), deleteConversation(id)
    chat.ts                streamChat(body, { signal }): AsyncIterable<ChatEvent> — NDJSON parsing
  hooks/                   React state — no fetch, no URLs
    queryKeys.ts           every TanStack Query key, in one place
    useConversations.ts
    useConversation.ts
    useDeleteConversation.ts
    useChat.ts
  app/                     Next routes and components — render + call hooks
```

| Layer | Owns | Must not |
|---|---|---|
| `lib/api` | URLs, request/response shapes, error mapping, stream parsing | Import React, `next/*`, `window`/`document`, or read `process.env` |
| `hooks/` | Server state (cached queries), screen state (streaming status, in-progress message), actions (`send`, `stop`, `delete`) | Call `fetch` or build URLs |
| Components | Layout and rendering | Import from `lib/api` |

### Portability

`lib/api` and `hooks/` are written so they could move into a shared package used by a React Native app without changes:

- **Configuration is injected.** The base URL and the `fetch` implementation are passed to `createApiClient`; the Next app reads `NEXT_PUBLIC_BACKEND_URL` once, at the edge, and passes it in.
- **Streaming is the one platform difference.** React Native's built-in `fetch` can't read a response body as a stream; Expo provides one that can (`expo/fetch`). Because `fetch` is injected, `streamChat` and its NDJSON parsing are shared — only the `fetch` passed in differs.
- **Navigation stays in components.** `useChat` reports a new conversation through an `onCreated(id)` callback; the Next page calls `window.history.replaceState`, a React Native screen would navigate its own way.
- **TanStack Query** works the same in React Native; there its focus manager is wired to `AppState` instead of window focus.

## 4. Hooks conventions

- **TanStack Query for server state.** Query keys live only in `queryKeys.ts`:
  ```ts
  export const queryKeys = {
    conversations: ["conversations"] as const,
    conversation: (id: string) => ["conversations", id] as const,
  };
  ```
- **Mutations invalidate; components don't coordinate.** "Refetch the sidebar" is `queryClient.invalidateQueries({ queryKey: queryKeys.conversations })` inside the hook that caused the change (`useChat` on the `conversation` event and when the stream closes, `useDeleteConversation` on success) — never state passed between components.
- **`useChat` is hand-written**, on top of `streamChat` — a stream isn't a request/response query. It holds `status` (`idle | streaming | stopped | error`), the in-progress message, and the `AbortController`, and exposes `send(content, think)` and `stop()`.
- **`done` / `error` end the reply; the stream closing ends the request.** The backend may keep the stream open briefly after `done` (title generation). `useChat` sets `status` back to `idle` at `done`, and invalidates the list when the stream closes.
- **When a stream ends, the server's copy wins.** `useChat` invalidates the conversation query; the refetched, saved messages replace the in-progress one. No client-side bookkeeping of what was saved.
- **Unmounting doesn't abort.** Only `stop()` aborts the request (Conversations and Chat §5).
- **Hooks contain no business rules** — no trimming history, choosing titles, or deciding `stopped`.

## 5. Build steps

1. [ ] `lib/api/client.ts` + `openapi-typescript` script generating `lib/api/types.ts` from the running backend
2. [ ] `lib/api/conversations.ts`, `lib/api/chat.ts`
3. [ ] TanStack Query provider in `app/layout.tsx`; `hooks/` per §4
4. [ ] Move the existing `page.tsx` / `HealthStatus.tsx` fetches into `lib/api` + hooks
5. [ ] Conversation UI per Conversations and Chat §5

## 6. Open questions

- Shared package for `lib/api` + `hooks/` — only once a React Native app exists; until then the rules above keep the move cheap.
- Generating types: from a running backend (`/openapi.json`), or a script that dumps the spec without starting the server (no database needed)? The second works offline and in CI.
