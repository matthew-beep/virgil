# Tasks

Dec 6, 2026 · @Matthew Herradura

Status: concept, nothing built. Records the idea and its shape so it can be specced properly later; the tables and endpoints below are a first sketch, not decided. The open questions are in §9.
Depends on: [Users](Users.md) (every task belongs to a user), [Agent Loop](Agent%20Loop.md) (`tasks_agent`), Phase 4 in the [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md) (propose → approve → act, for agent writes)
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

New tables, each with `user_id` (FK `users.id`, on delete cascade), every query filtered by it as Conversations and Chat §1 requires.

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
| **A — Tasks** | The tables except `time_entries`; CRUD endpoints; Inbox, Today and Project views; quick add | Day-to-day tasks can live in Virgil |
| **B — Time tracking** | `time_entries`, start / stop on a row and in the tracking card, the Worklog, Pomodoro and break reminders | A day's tracked time is right without editing it |
| **C — Day planning** | `planned_start`, the timeline, estimate against tracked, what's left today | A day can be planned on the timeline |
| **D — `tasks_agent`** | Read tools first ("what's on today", "where did my time go"); writes next (§6); errands on top | Virgil's suggestion card shows real suggestions |

## 6. Virgil's part

**`tasks_agent`**, a model-loop agent with its own spec under [agents/](agents/README.md) when Phase D starts.

- **Read tools**: tasks by day, project or tag; time by task, project and range.
- **Write tools**: create, plan, reschedule, complete. How these are allowed before Phase 4's approval exists is open (§9).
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
| Tasks, subtasks, projects, tags | A |
| Time tracking, worklog | B |
| Pomodoro, break reminders | B |
| Timeboxing / day schedule | C |
| Issue integrations | GitHub only, through the connector (§6). Jira, GitLab, CalDAV and others: not planned |
| Recurring tasks | Later |
| Attachments on tasks | Later; [Image Chat](Image%20Chat.md)'s attachments may serve |
| Sync (WebDAV, Dropbox) | Not needed: Virgil is the server |
| Import from SP's backup JSON | Optional, cheap; gives Phase A real data (§9) |

## 8. Where it goes in the roadmap

Not on the near-term Security and Accounts track. Tasks need only `user_id`, which exists, so Phase A could run alongside it; a productivity app holds personal data, which is another reason not to leave login (6b) long.

## 9. Open questions

- [ ] **When to start**: alongside the security track, or after the first deploy
- [ ] **Agent writes before approval**: allow them only when asked directly in chat ("add X to today") with errands read-only (leaning), or wait for Phase 4
- [ ] **Online-only** acceptable, with no offline or phone app
- [ ] **Import from Super Productivity**: is there real SP data worth importing
- [ ] **Which features matter most**, to order A–C: tasks, time tracking, timeboxing, Pomodoro
- [ ] **Project colors**: a fixed set that leaves out the Virgil blue; needs tokens (and Paper and Key §5) when decided
- [ ] **Subtask depth**: one level (as SP) or more
