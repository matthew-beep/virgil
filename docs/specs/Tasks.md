# Tasks

Dec 6, 2026 · @Matthew Herradura

Status: nothing built. Phase A1 (§5.1) is specced and next to build, on its own branch: a task list Claude Code can use over MCP, holding Virgil's own roadmap work. Everything after A1 is still a concept; its tables and endpoints are a first sketch, not decided. The open questions are in §9.
Updated Dec 14, 2026: Phase A split into A1 (MCP first) and A2 (the rest).
Depends on: [Users](Users.md) (every task belongs to a user), [MCP Server](MCP%20Server.md) §4.4 and §5 (the task tools, and the exception that lets them write), [Agent Loop](Agent%20Loop.md) (`tasks_agent`), Phase 4 in the [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md) (propose → approve → act, for agent writes)
Related: [Errands](Errands.md) (morning plan, weekly review), [Connectors](Connectors.md) (GitHub issues as tasks), [Paper and Key](Paper%20and%20Key.md) (how it looks), [Monitor](Monitor.md) (Home)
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
| `tasks` | `id`, `user_id`, `project_id` (nullable: Inbox), `parent_id` (subtasks; one level), `title`, `notes` (markdown), `due_date`, `planned_for` (a date), `planned_start` (a time on that day, for the timeline), `estimate_minutes`, `position`, `done_at`, `source` (`manual`, `github`, `agent`), `external_ref` |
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

Claude Code is the first user: it can ask what's next, and mark work done as it finishes it. The first project is Virgil itself.

**What moves out of the docs**

| Moves to tasks | Stays in git |
|---|---|
| Roadmap checkboxes, specs' build-order steps, open items in [Bugs and Issues](Bugs%20and%20Issues.md) | The specs: design, reasons, decisions, exit criteria |

Status has one home. Once an item is a task, its checkbox or status leaves the doc, which links to the project instead. A bug keeps its id (`B5`) in the task's title, since code and commits refer to it.

**Tables**

| Table | Columns |
|---|---|
| `projects` | `id`, `user_id`, `key` (`VIR`, unique per user), `name`, `next_number`, `archived_at`, `created_at` |
| `tasks` | `id`, `user_id`, `project_id` (required), `number` (unique per project), `parent_id` (one level), `title`, `notes` (markdown), `status`, `position`, `spec_path`, `spec_section`, `external_ref`, `created_at`, `updated_at`, `done_at` |
| `task_changes` | `id`, `user_id`, `task_id`, `source` (`web` / `mcp`), `before` and `after` (JSONB, only the fields that changed), `at` |

- **`VIR-42`** is the project's key plus the task's number. It's what people and commits use. The number comes from `projects.next_number`, taken in the same transaction as the insert, and is never reused.
- **`status`** is `todo`, `doing`, `done` or `dropped`, with a CHECK. `done_at` is set when it becomes `done` and cleared if it's reopened.
- **No deletes.** Work that won't happen is `dropped`, with the reason in its notes.
- **`task_changes` is what makes a bad write undoable.** Each row is written in the same transaction as its change. The event log doesn't fit: it writes in batches after the fact.
- **`external_ref`** says where an imported task came from (`roadmap:phase-2:F1`, `bugs:B5`), unique per user. Creating a task whose ref exists returns the existing one, so an import can be re-run.
- **`spec_path` and `spec_section`** are plain text (`docs/specs/RAG.md`, `§8`). Claude Code opens the file itself; Virgil doesn't read it.
- **What a task waits on** goes in its notes for now. `position` holds the order.

**Build order**

| # | Step | How to check it |
|---|---|---|
| 1 | Tables, migration and `app/tasks.py`: the queries and writes that the MCP tools and the endpoints share | Tests: numbers don't collide when two creates overlap; another user's task is "Not found"; a subtask can't have subtasks; every write leaves a `task_changes` row |
| 2 | `McpAuth` with `MCP_TOKEN` ([MCP Server](MCP%20Server.md) §9 step 2) | As listed there. No task tool is served before this |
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
- **Write tools**: create, plan, reschedule, complete. How these are allowed before Phase 4's approval exists is open (§9). A1's MCP exception doesn't cover them: it's for Claude Code, not Virgil's agents.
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

A1 is next, decided Dec 14, 2026, on its own branch off `main`. It needs only `user_id`, which exists, and MCP step 2. A2 onward isn't on the near-term track; a productivity app holds personal data, which is another reason not to leave login (6b) long.

## 9. Open questions

- [x] **When to start**: A1 now (Dec 14, 2026). A2 onward: still open
- [x] **Claude Code's writes before approval**: allowed for the task tools only (Dec 14, 2026; MCP Server §5)
- [ ] **Virgil's agents' writes before approval**: allow them only when asked directly in chat ("add X to today") with errands read-only (leaning), or wait for Phase 4
- [ ] **Online-only** acceptable, with no offline or phone app
- [ ] **Import from Super Productivity**: is there real SP data worth importing
- [ ] **Which features matter most**, to order A2–C: tasks, time tracking, timeboxing, Pomodoro
- [ ] **Project colors**: a fixed set that leaves out the Virgil blue; needs tokens (and Paper and Key §5) when decided
- [x] **Subtask depth**: one level, as SP (§5.1)
