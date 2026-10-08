# Bugs and Fixes

Oct 7, 2026 · @Matthew Herradura

Known bugs and small fixes, grouped by area. Check an item off once the fix is in; larger work belongs in the [Roadmap](Virgil%20Rebuild%20Roadmap.md) instead.

## Conversations

- [x] **Malformed conversation ids show "Couldn't load"**: `/c/hello` got a 422 from `GET /api/conversations/{id}` (the path param was typed `UUID`), so the client retried twice and showed the load-error message instead of not-found. Now `parse_conversation_id` parses the id on `GET`/`DELETE /{conversation_id}` and returns 404 when it isn't a UUID. `POST /api/chat` keeps its 422 (the id is in the body, sent by the app).
- [x] **Uppercase conversation ids hung on "Loading…"**: `/c/3F2A…` loaded, but the server returns the id lowercased and `useChat` compared `data.id === shownId`, so the messages were never shown (and the sidebar lost its highlight). Now `useActiveConversationId` reads the route id lowercased, for both `ChatView` and `Sidebar`. The address bar still shows the uppercase URL; a `proxy.ts` redirect could fix that if it matters.
- [ ] **Stopped or failed reply leaves the question unanswered**: the question is saved before streaming, the reply only on success, so the next turn sends the model two user messages in a row and a reload shows the question with no reply. Fix with stop: save the partial reply with `messages.stopped = true` on disconnect, inside a shielded cancel scope.
- [x] **Stale messages after a failed refetch**: reopening a cached conversation whose refetch failed showed the old cached copy, which could differ from the history the model sees. Now `useChat` also waits for `!error` before showing saved messages, so a failed refetch shows "Couldn't load".
- [ ] **Thinking panel closes on its own**: `<details open={streaming && !msg.content}>` collapses when the first answer token arrives, even if the user opened it. Optional: track the user's toggle in state.
- [x] **Redundant sidebar CSS**: `a.sb-new-btn` was set to `display: block` and then overridden with `flex`; dropped from both rules (`.sb-new-btn` already sets `flex`).
- [x] **Auto-scroll fought the user**: every token started a smooth `scrollIntoView` and jumped to the bottom even when scrolled up. Now `.messages` follows new tokens only while within 80px of the bottom, and snaps back on send or switching conversations.
