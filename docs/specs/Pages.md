# Pages

Dec 8, 2026 · @Matthew Herradura

Status: stub. Scopes the minimal slice (§3); nothing built. Fill in §4's decisions before P1.
Roadmap: Next step 3. See [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md).
Related: [Conversations and Chat](Conversations%20and%20Chat.md), [Paper and Key](Paper%20and%20Key.md), [Pages-first — Canvas vs Style Guide](Pages-first%20%E2%80%94%20Canvas%20vs%20Style%20Guide.md), [Agent Loop](Agent%20Loop.md) §6 (`page_agent`), [Errands](Errands.md) §5. The full vision (living pages, tending, playbooks, the engine) lives in the Homelab project doc `claude/virgil_pages_vision.md`.

## 1. Problem

Work on one topic gets scattered across many chats, and you're the one stitching it back together. A page is one place per topic: chats feed it, and the chats stay as the record of how it came to be.

## 2. Rules carried over from the vision

- A page is about a **topic**; conversations stay, as the trace of how the page came to be.
- Any chat can become a page; a chat can be added to an existing page.
- If something from a conversation is worth keeping, it belongs on a page.
- Virgil writes in normal ink. What it wrote is marked by a meta line, not color.

## 3. Minimal slice

| Step | What | Done when |
|---|---|---|
| P1 | `pages` (id, owner, title, body as markdown, timestamps) and `page_conversations` (page, conversation, added_at); one migration | Rows round-trip; deleting a page leaves its conversations alone |
| P2 | API: create, read, update, list, delete. `POST /api/pages/from-conversation`: the model writes a title and a markdown draft from the conversation, run as a job | A conversation becomes a page with a sensible title and body |
| P3 | UI: pages in the sidebar above conversations; a page view in Paper & Key with **Page \| Conversations** tabs; a plain markdown editor | You can read, edit and save a page, and open its chats |
| P4 | "Add to page" on a conversation: the model appends a section to an existing page, and the chat is linked | A second chat folds into a page and shows under its Conversations tab |

**Slice exit check:** start a chat, make it a page, fold in a second chat; both chats show under the page's Conversations tab, and a `decision_log` / job row shows the model's writes.

## 4. Decisions to make before P1

- **Write path.** A direct endpoint calling the model (simplest), or a `page_agent` the orchestrator can call (fits [Agent Loop](Agent%20Loop.md) §6, more work). Leaning: endpoint now, agent later.
- **Append, not rewrite.** Does "Add to page" only append a section, or may it revise what's there? Leaning: append only in the slice, so Virgil never changes text the user wrote.
- **Owner.** `owner` is the user id now; household sharing waits for Users (6a).

## 5. Out of the slice

Blocks as rows, suggestions on the user's text, undo history, the automatic "file it under X?" offer, tending, playbooks, page search through RAG, a `page_agent`. These are the vision doc's §2–§4, to plan once the slice is used for a while.
