# Core Model

Dec 19, 2026 · @Matthew Herradura

Status: draft for review. The shell (§5) and everything marked "new" isn't built. The §8 defaults were confirmed Dec 24, 2026.
Related: [Tasks](Tasks.md), [Projects](Projects.md), [Diagrams](Diagrams.md), [Playground](Playground.md), [Pages](Pages.md), [Agent Loop](Agent%20Loop.md), [Coding Agent](agents/Coding%20Agent.md)
Prototype: [From general chat to the stage](https://claude.ai/artifact/DAiEWEJuB2eHmHMdBD2zFR) (private to the owner; sample data)

What Virgil is made of, in one place. Two ideas carry most of it:

1. **Virgil makes things that last.** They are typed objects in Postgres, not text in a chat.
2. **The chat decides what's on screen.** A stage beside the chat shows those objects, and opens only when an ask needs it.

This doc owns the pattern and the shell. Each type's details stay in its own spec. Where this doc and [Pages](Pages.md) §6–7 or [Playground](Playground.md) §13 disagree, this doc wins.

## 1. Objects

An object is one thing Virgil or you made. Every type has the same five parts:

| Part | What it is | Tasks, as built |
|---|---|---|
| **Ref** | A short number that never changes | `T-42` |
| **Rules** | One module that every write goes through | `app/tasks.py` |
| **Tools** | Small named edits, shared by Virgil's agents and MCP. The page's API calls the same module | `app/tools/tasks.py`, `/api/tasks` |
| **Change log** | What each write changed, and whether it came from `agent`, `mcp`, `web` or `script` | `task_changes` |
| **Renderer** | A component that draws it, given its ref | Part of `/tasks` today; its own component in slice 1 |

| Type | Ref | State |
|---|---|---|
| Task | `T-42` | Built |
| Diagram | `D-7` | Specced in [Diagrams](Diagrams.md) |
| Code workspace | `W-12` | New (§6) |
| Page | `P-3` | Specced in [Pages](Pages.md) as a topic; the number is new |

A new type needs rules, tools and a renderer. It shouldn't need a new way to chat, open, save or undo.

## 2. Pages

**An object is content. A page is context.** An object answers "what is it?" A page answers "what are we working on, and what do we know?"

A page is stored like any other object, but it holds three kinds of thing:

| Holds | Example | Who owns it |
|---|---|---|
| **Blocks** | The brief, a checklist, a decision | The page |
| **Embeds** | `D-9`, `W-12` | The object stands alone; the page points at it |
| **Live lists** | Open tasks that link to this page | Nobody: it's a query, so it stays current by itself |

**Block or embed?** Small things that only make sense on that page are blocks. Anything with its own tools is an object the page embeds.

**A page doesn't own tasks.** It shows the ones that link to it ([Projects](Projects.md) §1). Checking one off on a page changes the same row that `/tasks` and MCP read.

**Pages and projects stay separate.** A project is an area: a task or chat belongs to at most one, and its context goes into that chat. A page is knowledge: it belongs to no project and can link to several.

## 3. Generated UI

Virgil can shape the screen at three levels. It uses the first one that works:

| Level | What the model produces | Example |
|---|---|---|
| **1. Choose** | Which object or list to show | "Show me the chat-turn diagram" opens `D-7` |
| **2. Arrange** | A layout, as data | A page's blocks, embeds and lists |
| **3. Generate** | New UI code, in a workspace | A VRAM calculator |

Levels 1 and 2 use built-in components, so they're quick, match the rest of Virgil, and ask little of the local model. Level 3 is for what no renderer covers. If the same kind of workspace keeps being asked for, build a renderer for it.

## 4. From chat to the stage

It's one conversation throughout:

1. **General chat.** No stage. "Is pgvector worth it?" gets an answer and opens nothing.
2. **A specific ask.** "Show me…", "build me…" or "bring up…" runs an agent as it does today. The result opens on a stage beside the chat.
3. **Follow-ups.** "Add a 12 GB line" while looking at `W-12` edits `W-12`. An unrelated question is still just chat.
4. **Closing.** Each opened thing is a tab. Close the last one and the chat takes the full width again.

```
message + what's on screen ─► orchestrator ─► agent ─► tools ─► objects (Postgres)
                                                  │                    │
                                                  └─ ui_action: open ─► stage ─► renderer
```

## 5. The shell (new)

### 5.1 The stage

- **It starts on `/c/[id]`**, beside the existing chat. Keeping the chat mounted while you move between other pages comes later (§7).
- **It holds tabs of refs and lists, never content.** Each renderer loads its own data, so a reload or an edit from Claude Code shows the current state.
- **It's made of panes.** Each pane has its own tabs and its own active tab, stacked top to bottom in the column beside the chat, so a diagram can sit above a task list. The model is panes from the start; the first build shows one pane, and the split (a second pane, a draggable divider, "Open below", dragging tabs between panes) follows once the task renderer exists. Two panes at most for now.

  ```ts
  type Stage = { panes: { tabs: Target[]; active: number }[]; sizes: number[] };
  // Target is { ref: "D-2" } or { list: "tasks", project?: string, status?: TaskStatus[] }
  ```

- **The URL names each pane's active tab**, top to bottom: `/c/abc?open=D-2&open=tasks:Virgil`. A link or a reload opens the same view. Changing tabs uses `router.replace`, so Back leaves the chat instead of stepping through tabs. The swap from `/c/new` to `/c/{id}` during the first reply keeps `?open=`. Closing the active tab moves `open` to the pane's next tab, or drops the pane.
- **Tabs belong to the conversation.** The URL holds the active tabs; the rest of each pane's tabs and the split sizes are kept in the browser per conversation, so slice 1 needs no migration.
- **Virgil opens things, you arrange them.** An `open` (§5.2) goes to the pane you last focused, or focuses the pane that already has it. Virgil never splits the stage or moves tabs. A split is a working view for this chat; one you rebuild often is a page waiting to be made (§2).
- **On a narrow screen** the stage covers the chat, with a way back, and shows one pane at a time.

### 5.2 Opening something: `ui_action`

A new event on the chat's existing SSE stream:

```json
{ "type": "ui_action", "action": "open", "target": { "ref": "D-7" } }
{ "type": "ui_action", "action": "open", "target": { "list": "tasks", "project": "Homelab", "status": ["todo", "in_progress"] } }
```

- **The model only says whether you asked to see it.** The orchestrator's decision form gains one yes/no field, `show`.
- **Code picks the target** from the tool calls that succeeded in that turn: the ref that was read or written, or the filters `list_tasks` was called with. A ref the model made up can't open.
- **If you didn't ask to see it**, the reply can carry an "Open D-7" button. Nothing opens by itself.
- **`action` is `open` or `offer`.** `open` when a decision said `show`, `offer` (the button) otherwise. The list is closed and grows one entry at a time; pinning and arranging come with pages.
- **Code picks the target in `app/stage_targets.py`.** Failed calls and kinds the stage can't render yet don't count, a write beats a read, and the latest wins. Each kind lists the tools that produce it, so a new panel is one entry.

Adding a field to the decision form can make the local model route worse. Run `app/scripts/decision_test.py` before and after.

### 5.3 What's on screen

Each message carries the active tab of the pane you last focused, and only that one, for example `"on_stage": { "ref": "W-12" }`. With two panes open, "this" means that tab, never everything on screen.

- The backend checks that the object exists and belongs to the user, then adds one line to the prompt: the ref, type and title.
- The line goes near the end of the prompt, so the model server can still reuse its cached prefix.
- It's a hint. The orchestrator decides whether the message is about it.
- Titles are data, not instructions, as with task text.

**A page does more than an object.** Having `D-7` open only tells Virgil what you're looking at. Opening a page also attaches the chat to it, so the page's brief and decisions go into the prompt.

## 6. Code workspaces (new)

A workspace is a small set of files in Postgres. The Playground becomes its renderer. `Workspaces.md` will hold the details; these are the parts that affect the model:

- **The database holds the files.** `coding_agent` loads a workspace by ref or creates one, edits it with the tools it has today, and saves.
- **Each save records whether the build passed.** The stage shows the last version that built, not a broken one halfway through an edit.
- **The Playground loses its own composer.** Follow-ups and **Fix error** go through the chat.
- **It replaces the single-file `artifacts` table** planned in [Playground](Playground.md) §13.

### 6.1 Research, then code, in one turn: needs a decision

"Look up X and build me Y" means `coding_agent` writes after another agent has read the web. [Tasks Agent](agents/Tasks%20Agent.md) §5 rule 2 forbids that for tasks: once any other agent has run in a turn, `tasks_agent` gets only its read tools, because a web page could carry instructions.

Proposed: **allow it for workspaces only**, with these limits:

- `coding_agent` has only workspace tools. It can't change tasks, pages or anything on central.
- After outside text it can write to a workspace it creates in that turn, or the one on stage. No others.
- The code runs only in the Playground's sandboxed iframe, which can't reach Virgil, and whose CSP blocks network requests.
- Every save can be undone.
- Findings reach it marked as data, within a token limit.

The rule for tasks doesn't change.

## 7. Build order

Each slice is useful alone. The riskiest part, Virgil updating pages by itself, comes last.

| Slice | What | Done when |
|---|---|---|
| **1. Shell, with tasks** | The stage on `/c/[id]`, `ui_action`, `on_stage`, and a task renderer for one task and for a list | "Show my open Virgil tasks" opens the list beside the chat. With a task open, "mark this done" changes that task, and the stage shows it |
| **2. Code workspaces** | Fix the coding loop's known gaps ([Playground](Playground.md) §12.5) and add tests. Then `Workspaces.md`, the tables, `coding_agent` on the shared `Agent` interface, the research handoff, and the Playground as a renderer | "Look up X and build me Y" opens a working `W-` beside the chat, and a follow-up edits it |
| **3. Diagrams** | [Diagrams](Diagrams.md) §10, opening on the stage | "Add a cache to D-3" changes the open diagram |
| **4. Pages** | [Pages](Pages.md) Slices 0–2, with blocks, embeds and live lists. Its evaluation gate (§9) still comes first. The chat stays mounted across the app | A page shows its linked tasks and an embedded diagram, and chatting on it uses its brief |

Slice 1 needs no new tables, because tasks already has every part except a standalone renderer.

This moves the chat widget and `ui_action` out of Pages Slice 3 and puts them first.

## 8. Defaults

All six confirmed as written, Dec 24, 2026. Slice 1 depends on 1–3.

| # | Question | Decision |
|---|---|---|
| 1 | Does Virgil open things without being asked? | No. It can offer a button |
| 2 | Are tabs kept per conversation? | Yes |
| 3 | Does an open object change what the chat is about? | Only a page does. Anything else is a hint |
| 4 | Can `coding_agent` write after research in the same turn (§6.1)? | Yes, within those limits |
| 5 | How does a task link to a page? | A link in its notes, found by text search. A `links` table when that gets slow ([Tasks](Tasks.md) §10) |
| 6 | What does that link look like? | `[[P-3]]`, like the other refs. Tasks and Projects currently sketch `[[Page:homelab-network]]`, which breaks if the page is renamed |

Open, and not blocking:

- **Is the project screen a page with a fixed layout?** [Projects](Projects.md) §4 sketches a screen of a project's chats, tasks and linked pages. It could reuse the same renderers and live lists.
- **May Virgil control the stage itself: close, focus, split, arrange?** §5.1 says no: Virgil opens, you arrange, and arranging lives in pages (§3, level 2). "Close the diagram" or "put tasks below it" touches no object, so no tool call gives a target. If yes: the model proposes a command (stage tools such as `close(target)` or `focus(pane)`), code checks it against what's on screen (`on_stage`, §5.3), and it goes out as one more `ui_action` action, through the frontend's one `stage.apply(command)`. Not more fields on the decision form: each one risks routing. A voice or gesture command could call `stage.apply` without the model.
- **May Claude Code write workspaces over MCP?** Decided yes for diagrams ([Diagrams](Diagrams.md) §6.1: own objects only, every change undoable, token required). Workspaces should get the same answer on the same grounds when Workspaces.md is written.
