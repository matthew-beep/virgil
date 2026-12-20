# Projects

Dec 15, 2026 · @Matthew Herradura

Status: projects and their tasks built Dec 19, 2026: `app/projects.py`, `/api/projects` and the `/projects` page (create, rename, archive, restore). Chats, jobs and context are slice 3 of the [tasks handoff](tasks-handoff.md); linking pages, files and workspaces comes later.
Related: [Tasks](Tasks.md), [Pages](Pages.md), [Conversations and Chat](Conversations%20and%20Chat.md) §4 (the prompt), [Job Execution](Job%20Execution.md)

A project is an optional umbrella over tasks, chats and jobs, with context Virgil follows in its chats. Virgil and Homelab are the first two.

## 1. How things relate

| Thing | Answers | Ends? | Project |
|---|---|---|---|
| Project | Which area is this, and what should Virgil know about it? | Rarely; it's archived | – |
| Task | What needs doing? | Done or dropped | One or none |
| Chat | How did we get there? | Goes quiet | One or none |
| Job | What ran? | When it finishes | Its chat's, when it started |
| [Page](Pages.md) | What do we know, or what did we decide? | No | Belongs to none, links to any number |

There are two kinds of relationship:

- **Belonging changes what Virgil knows.** A chat in a project gets that project's context. Nothing belongs to two projects, or it would be unclear whose context applies.
- **Linking only connects.** A Virgil task can mention a Homelab task, or a page two projects share, without bringing in anyone's context.

**Pages stay outside projects** because knowledge is shared: a 3D modeling page serves two WebGL projects. A page doesn't own tasks either; it shows the ones that link to it.

**Nothing needs a project.** In the app, a task without one is a General task.

## 2. Data

| When | Change |
|---|---|
| Slice 1 | `projects`: `id`, `user_id`, `name`, `archived_at`, `created_at`. `tasks.project_id`, nullable |
| Slice 3 | `projects.context`. A nullable `project_id` on `conversations` and `jobs` |

- **Names** are unique per user, ignoring case. `None`, `General` and anything that looks like a task ref (`T-5`) are refused.
- **Made on the `/projects` page**, or with `app/scripts/create_project.py`. Neither Claude Code nor Virgil's chat can create, rename or archive one.
- **Archiving** takes a project out of the pickers and leaves what's in it alone: its open tasks still show on `/tasks`, but nothing new can be filed in it until it's restored. There's no delete.
- **One list for every page**: `GET /api/projects`. `/api/tasks` gives each task's project name, not the list of projects.
- **A job keeps the project it started with**, even if its chat moves later.

## 3. Context (slice 3)

- **Only the owner writes it**, never Virgil or an MCP tool, because it steers every chat in the project.
- **Capped at about 4,000 characters** (roughly 1,000 tokens), because it's sent on every turn.
- **It goes into the system message**, before the conversation's summary, in `app/context.py`. The size check in `app/turns.py` has to count it.
- **Editing it costs one slow turn.** The model server reuses its cached prompt only up to the first change, and this sits near the top.
- **A link in it sends only its text.** `[[Page:rag-architecture]]` doesn't bring the page in.

## 4. Project page (concept)

A project's chats, tasks, context and linked pages in one place, with a box to start a chat in it. Mocked up as E in *Virgil Tasks — concept variations* (https://claude.ai/artifact/HXSe9RjjArcWfApjf3ZVWy).

## 5. Open questions

To settle before slice 3:

- [ ] **Do the specialist agents get the context?** Each has its own instructions and doesn't use the system message
- [ ] **What does linking a page do in chat?** Pages already plans a short digest of every active page in each prompt. Leaning: a linked page opens in full only when it's needed
- [ ] **Where the context goes among Pages' prompt layers** ([Pages](Pages.md) §5.1)
- [ ] **Memory**: short facts next to the context, each showing the chat it came from. Virgil suggests and the owner keeps or dismisses, so Virgil never edits the context itself. Leaning: facts the owner adds first, suggestions later
- [ ] **Showing what was sent**: the base prompt read-only, and which context a reply used
- [ ] **Renaming** breaks `[[Virgil]]` in notes, unless a rename updates them too
