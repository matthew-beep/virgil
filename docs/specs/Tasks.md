# Tasks

Dec 6, 2026 · @Matthew Herradura

Status: nothing built. Phase A1 (§5.1) is specced and next to build, on its own branch: a task list Claude Code can use over MCP, holding Virgil's own roadmap work. Everything after A1 is still a concept; its tables and endpoints are a first sketch, not decided. The open questions are in §9.
Updated Dec 14, 2026: Phase A split into A1 (MCP first) and A2 (the rest).
Updated Dec 15, 2026: a task's project is optional, and tasks are numbered `T-42`. Dec 17: `T-42` comes from an identity column rather than a per-user counter, `doing` became `in_progress`, and a later cleanup script may delete old finished tasks. A1 is described in full, with its tests, in the [handoff](tasks-handoff.md).
Depends on: [Users](Users.md) (every task belongs to a user), [MCP Server](MCP%20Server.md) §4.4 and §5 (the task tools, and the exception that lets them write), [Agent Loop](Agent%20Loop.md) (`tasks_agent`), Phase 4 in the [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md) (propose → approve → act, for agent writes)
Related: [Projects](Projects.md) (what a project is), [Errands](Errands.md) (morning plan, weekly review), [Connectors](Connectors.md) (GitHub issues as tasks), [Paper and Key](Paper%20and%20Key.md) (how it looks), [Monitor](Monitor.md) (Home)
Mockup: *Virgil Tasks — Paper & Key* (https://claude.ai/artifact/K5c29kXUkTaWWxcdgpuiFC), the Today screen in the current tokens

Turn Virgil into a personal productivity app in the spirit of [Super Productivity](https://github.com/johannesjo/super-productivity) (MIT): tasks, time tracking and day planning, built into Virgil with its own tables and pages, so the agents work on data Virgil owns instead of reading someone else's.

## 1. Why build it in

Three ways were weighed (Dec 6, 2026):

| Option | Verdict |
|---|---|
| Connect to Super Productivity (read its sync file or write a plugin) | Least work, but depends on SP's data format and plugin API, and writing to a sync file SP has open risks conflicts |
| Fork Super Productivity and add Virgil's AI | Rejected: a large Angular codebase next to a Next.js frontend, and a fork of an active project to maintain |
| **Build the features into Virgil** | **Chosen.** One app, one database, per-user through [Users](Users.md), and agents can act safely once approval exists. Costs the most: a deliberately smaller feature set than SP's |

SP is MIT-licensed, so ideas, the data model and specific logic can be borrowed; copied code keeps its license notice.

## 2. What it is

- **Tasks** with subtasks, projects and tags, a due date, a planned day and an estimate.
- **Time tracking**: one running timer per user; tracked against estimate.
- **Day planning**: tasks placed on a timeline for the day (timeboxing).
- **Focus**: Pomodoro and break reminders.
- **Virgil on top**: a `tasks_agent` that reads tasks and time, suggests plans, and later changes them with approval; errands that use it.

What it is not, at first:

- **Not offline or mobile-native.** Virgil runs on central behind Tailscale; Tasks is online-only like the rest of Virgil (§9).
- **Not a sync client** for Todoist, Jira, CalDAV and the like. GitHub issues come through the existing connector (§6).

## 3. The screens

From the mockup. Paper & Key throughout: the main container, glass cards, the sidebar's sliding key on Tasks.

| Screen | What it shows |
|---|---|
| **Today** | Header with planned and tracked time and a done count; Inbox / Today / Week tabs; Add task (the primary key). The tracking card: current task, a running clock, tracked against estimate. Tasks grouped Now, Later today and Done, each row with a checkbox, project tag, timebox time, "tracked / estimate" and a play key. A quick-add well. Beside it: Virgil's suggestion card and the day's timeline with a now line |
| **Inbox** | Tasks with no planned day |
| **Week** | The next seven days, for moving tasks between days |
| **Project** | One project's tasks, from the sidebar's Projects list |
| **Worklog** | Tracked time by day and week (Phase B) |

Rules the mockup follows, from Paper and Key §2:

- **Blue is Virgil's only**: the suggestion card. Projects get their own dot colors, and none may be the Virgil blue (§9).
- **Virgil's suggestions** are Newsreader with the margin rule and a mono line naming the agent.
- **Over estimate is amber** (`--slow`), not alarm: running long isn't a failure.
- **Numbers and times are mono.**

## 4. Data (sketch)

The full sketch; §5.1 has the exact subset A1 builds, and wins where the two differ. New tables, each with `user_id` (FK `users.id`, on delete cascade), every query filtered by it as Conversations and Chat §1 requires.

| Table | Columns |
|---|---|
| `projects` | `id`, `user_id`, `name`, `color`, `position`, `archived_at` |
| `tasks` | `id`, `user_id`, `project_id` (nullable), `parent_id` (subtasks; one level), `title`, `notes` (markdown), `due_date`, `planned_for` (a date), `planned_start` (a time on that day, for the timeline), `estimate_minutes`, `position`, `done_at`, `source` (`manual`, `github`, `agent`), `external_ref` |
| `tags`, `task_tags` | A user's tags and the join |
| `time_entries` | `id`, `user_id`, `task_id`, `started_at`, `ended_at` (null while running). A partial unique index allows one running entry per user |

Tracked time is summed from `time_entries`, never stored on the task.

## 5. Build order

| Phase | What | Exit |
|---|---|---|
| **A1 — Task list over MCP** (§5.1) | `projects`, `tasks`, `task_changes`; the MCP task tools; the roadmap imported; a plain `/tasks` page | Roadmap status lives in Virgil, and Claude Code reads and updates it |
| **A2 — Tasks** | Tags, due dates, `planned_for`; Inbox, Today and Project views | Day-to-day tasks can live in Virgil |
| **B — Time tracking** | `time_entries`, start / stop on a row and in the tracking card, the Worklog, Pomodoro and break reminders | A day's tracked time is right without editing it |
| **C — Day planning** | `planned_start`, the timeline, estimate against tracked, what's left today | A day can be planned on the timeline |
| **D — `tasks_agent`** | Read tools first ("what's on today", "where did my time go"); writes next (§6); errands on top | Virgil's suggestion card shows real suggestions |

### 5.1 Phase A1: a task list over MCP

Claude Code is the first user: it can ask what's next, and mark work done as it finishes it. The first project is Virgil itself, but a task doesn't need one.

This is slices 1 and 2 of the [handoff](tasks-handoff.md), plus the `/tasks` page. The handoff has the detail and wins where the two differ.

**What moves out of the docs**

| Moves to tasks | Stays in git |
|---|---|
| Roadmap checkboxes, specs' build-order steps, open items in [Bugs and Issues](Bugs%20and%20Issues.md) | The specs: design, reasons, decisions, exit criteria |

Status has one home. Once an item is a task, its checkbox or status leaves the doc, which links to the project instead. A bug keeps its id (`B5`) in the task's title, since code and commits refer to it.

**Tables**

| Table | Columns |
|---|---|
| `projects` | `id`, `user_id`, `name` (unique per user, ignoring case), `archived_at`, `created_at` |
| `tasks` | `id`, `user_id`, `number` (identity, unique), `project_id` (nullable), `parent_id` (one level), `title`, `notes` (markdown), `status`, `position`, `spec_path`, `spec_section`, `external_ref`, `created_at`, `updated_at`, `done_at` |
| `task_changes` | `id`, `user_id`, `task_id`, `source` (`mcp` / `web` / `script`), `before` and `after` (JSONB, only the fields that changed), `at` |

- **`T-42`** is the task's number, numbered by Postgres (an identity column, like `messages.id`). It's what Claude, links and commits use, and it survives moving between projects. It's never reused, even after a delete; a failed insert can leave a gap, which is harmless.
- **The project is optional.** A task without one is a General task. A subtask always has its parent's project and moves with it.
- **`status`** is `todo`, `in_progress`, `done` or `dropped`, with a CHECK. The app shows `in_progress` as "In progress". `done_at` is set when it becomes `done` and cleared if it's reopened.
- **No deletes from Claude or the app.** Work that won't happen is `dropped`, with the reason in its notes. A later owner-run cleanup script may export and delete old finished tasks; `task_changes` and subtasks cascade with them.
- **`task_changes` is what makes a bad write undoable.** Each row is written in the same transaction as its change. The event log doesn't fit: it writes in batches after the fact.
- **`external_ref`** says where an imported task came from (`roadmap:phase-2:F1`, `bugs:B5`), unique per user. Creating a task whose ref exists returns the existing one, so an import can be re-run.
- **`spec_path` and `spec_section`** are plain text (`docs/specs/RAG.md`, `§8`). Claude Code opens the file itself; Virgil doesn't read it.
- **What a task waits on** goes in its notes for now.
- **`position`** is one order across all of a user's tasks, so filtering by project keeps it. Subtasks are ordered within their parent.

**Build order**

| # | Step | How to check it |
|---|---|---|
| 1 | Tables, migration and `app/tasks.py`: the queries and writes that the MCP tools and the endpoints share | Tests: the handoff's list, against a separate `virgil_test` database |
| 2 | `McpAuth` with per-user API tokens ([MCP Server](MCP%20Server.md) §6, §9 step 2) | As listed there. No task tool is served before this |
| 3 | The four task tools (MCP Server §4.4) and the adapter's write list (§5) | From Claude Code: create a task, mark it done, see both in `task_changes`. Test: a mutating tool that isn't on the list still stops startup |
| 4 | `app/scripts/export_tasks.py`: every task as markdown in `docs/planning/`, committed like any doc | The export of a test project matches its tasks |
| 5 | Import: Claude Code reads the roadmap, then Bugs and Issues, and creates the tasks through the tools | The owner reviews the list. Running it again creates nothing |
| 6 | Remove the moved checkboxes from the docs | Only after step 5's review and a committed export (step 4) |
| 7 | `GET` / `POST` / `PATCH /api/tasks` and a `/tasks` page: list by project and status, check off, reorder, quick add | A task made by Claude Code shows on the page; one checked off there reads as done over MCP |

**Limits to know about**

- **It works only while a backend is running.** Until the first deploy that's the dev backend on the Mac, so Claude Code has no tasks when it's down.
- **Postgres becomes the only place status lives**, which is why the export comes before anything leaves the docs. It's a readable copy, not a backup of the database.

## 6. Virgil's part

**`tasks_agent`**, a model-loop agent with its own spec under [agents/](agents/README.md) when Phase D starts.

- **Read tools**: tasks by day, project or tag; time by task, project and range.
- **Write tools**: create, plan, reschedule, complete. Before Phase 4's approval exists, they're allowed under the rules in [Tasks Agent](agents/Tasks%20Agent.md) §5 (decided Dec 18, 2026): only in a chat turn the user started, and never after another tool in the same turn.

**A first `tasks_agent` comes before Phase D** ([Tasks Agent](agents/Tasks%20Agent.md)): the four A1 tools, so chat can read and change the list now. Phase D grows it with day planning and time.
- **Suggestions**: the card on Today. A suggestion names what it would change and offers it ("Move them" / "Not now"); accepting is the user's action, not the agent's.

**Errands** ([Errands](Errands.md)) that use it:

| Errand | Schedule |
|---|---|
| Morning plan: today's tasks, what's overdue, a suggested order | Weekdays |
| Weekly review: tracked time by project, what slipped | Fridays |
| GitHub issues assigned to me → Inbox, through `github_agent` and the GitHub connector | Daily |

## 7. Super Productivity features

What to take, and when.

| Feature | Plan |
|---|---|
| Tasks, subtasks, projects | A1 |
| Tags | A2 |
| Time tracking, worklog | B |
| Pomodoro, break reminders | B |
| Timeboxing / day schedule | C |
| Issue integrations | GitHub only, through the connector (§6). Jira, GitLab, CalDAV and others: not planned |
| Recurring tasks | Later |
| Attachments on tasks | Later; [Image Chat](Image%20Chat.md)'s attachments may serve |
| Sync (WebDAV, Dropbox) | Not needed: Virgil is the server |
| Import from SP's backup JSON | Optional, cheap; gives Phase A real data (§9) |

## 8. Where it goes in the roadmap

A1 is next, decided Dec 14, 2026, on its own branch, `feat/tasks`, from whichever branch holds the latest migration (the handoff says which). It needs only `user_id`, which exists, and MCP step 2. A2 onward isn't on the near-term track; a productivity app holds personal data, which is another reason not to leave login (6b) long.

## 9. Open questions

- [x] **When to start**: A1 now (Dec 14, 2026). A2 onward: still open
- [x] **Claude Code's writes before approval**: allowed for the task tools only (Dec 14, 2026; MCP Server §5)
- [x] **Virgil's agents' writes before approval**: allowed when asked directly in chat, with errands and `ask_virgil` read-only, and never after outside text in the same turn (Dec 18, 2026; [Tasks Agent](agents/Tasks%20Agent.md) §5)
- [ ] **Online-only** acceptable, with no offline or phone app
- [ ] **Import from Super Productivity**: is there real SP data worth importing
- [ ] **Which features matter most**, to order A2–C: tasks, time tracking, timeboxing, Pomodoro
- [ ] **Project colors**: a fixed set that leaves out the Virgil blue; needs tokens (and Paper and Key §5) when decided
- [x] **Subtask depth**: one level, as SP (§5.1)
- [x] **Does a task need a project**: no, and it has one at most (Dec 15, 2026)
- [ ] **Links between tasks, projects and pages** (§10): whether to start without the `links` table. Finding `[[T-37]]` in notes by text search gives backlinks with nothing to keep in sync; the table can come when that's slow or links need to be made outside a note. Leaning yes
- [ ] **How a note says one task waits on another** (§10's `blocks`): a plain `[[T-37]]` only mentions it. Leaning: a line that starts `Waits on [[T-37]]`, which needs no new MCP arguments


---

## 10. Exploration Notes: Vault Linking, General vs. Project Tasks & UI Patterns (Dec 15, 2026)

> *Added separately as design exploration notes for future sessions (including Claude Code). Does not change or override anything above or in [tasks-handoff.md](tasks-handoff.md) Slice 1.*
> *Interactive concept mockup:* [tasks-handoff-concept.html](mockups/tasks-handoff-concept.html)

### Data model direction: Tasks + Projects + Obsidian-style Vault Links

To support **general tasks** (`project_id IS NULL`), **project tasks** (`project_id IS NOT NULL`), **1-level subtasks**, and **Obsidian-style notes that link to each other across the vault** (tasks, projects, [Pages](Pages.md) topics, and git specs):

- **Core entities:**
  - **Projects** (`projects`): optional umbrella over tasks (and later chats/jobs), with an owner-maintained markdown context/overview note.
  - **General Tasks** (`tasks` where `project_id IS NULL`): standalone/inbox tasks that don't require a project, still supporting 1-level subtasks and markdown notes.
  - **Project Tasks** (`tasks` where `project_id IS NOT NULL`): tasks inside one project, with 1-level subtasks that inherit and move with their parent's project.
  - **Pages / Living Topics** (`topics` from [Pages](Pages.md)): independent living subjects (no single `project_id`) that can link to 0, 1, or many projects and tasks via `links` (e.g., a `3d-modeling` Page linked to two separate WebGL projects).
- **Vault linking table (`links` — future additive table, zero changes to Slice 1 MCP tools):**
  - Columns: `id`, `user_id`, `source_kind` (`task | project | topic`), `source_id`, `target_kind` (`task | project | topic | spec`), `target_id` (nullable for specs), `target_ref` (e.g. `T-37`, `homelab-network`, `docs/specs/RAG.md#§8`), `relation` (`mentions | blocks | relates_to`), `excerpt` (surrounding line for backlink previews), `origin` (`wikilink | explicit`).
  - **How it works with MCP & markdown notes:** Writing `[[T-37]]`, `[[Virgil]]`, or `[[Page:homelab-network]]` inside `tasks.notes` stays plain markdown (so Claude Code's `create_tasks` / `update_task` need no extra arguments). On save, a small parser syncs `origin = 'wikilink'` rows in `links` within the same transaction, giving instant **clickable wikilinks**, **automatic Backlinks (Linked Mentions)**, and a **1-hop local graph** with no manual two-way upkeep. Distinct from [Pages](Pages.md)'s `topic_edges` (which track Virgil's async unreviewed ripples between topics), though the two can stay separate or unify when Pages is built.

### UI & interaction patterns researched (Linear, Things 3, Apple Reminders, Super Productivity)

- **Navigation & Project Home:** Sidebar splits **All Tasks**, **General / Inbox** (`project_id IS NULL`), **Projects** (with Things 3–style miniature progress rings), and **Linked Pages**. Selecting a Project shows a collapsible **Project Note / Context** banner above its tasks; **All Tasks** supports toggling between `Group: Status` (`Doing` / `Todo`) and `Group: Project` (`General` vs. each project).
- **Calm rows & progressive disclosure (Things 3 + Linear):** Rows stay quiet — status toggle, `T-*` ref, title, inline subtask count (`1/2`) with collapsible `▸` chevron, and a subtle `⇄ N` link count cue. `Alt+Click` (or `X`) marks a task `dropped` (never deleted).
- **Obsidian-style right pane:** Clicking a task (or pressing `Space`) slides open a note pane with compact frontmatter properties (`status`, `project`, `parent`, `spec`), an editable Markdown Note with clickable `[[wikilink]]` chips, inline 1-level subtasks, **Backlinks (Linked Mentions)** with sentence excerpts, a **1-hop Local Graph**, and a separate **History** tab for `task_changes`.
- **Keyboard ergonomics & quick-add (Linear + Super Productivity):** `J`/`K` navigation, `Space`/`Enter` peek drawer, `S` cycle status, `→`/`←` expand/collapse subtasks, `C` quick-add with Super Productivity–style `+Project` inline parsing (e.g. `+Virgil Check migration` vs. plain text for a General task), `/` filter, `?` shortcuts modal.
- **Later (Phases A2–C from Super Productivity):** Worth keeping in mind for time tracking and day planning: configurable logical day rollover (for late-night work), active-timer-only break reminders, and an optional per-project Backlog toggle.
