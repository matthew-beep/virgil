# Virgil tasks: handoff

Dec 15, 2026 · @Matthew Herradura

Status: slice 1 built, and checked from Claude Code over MCP Dec 19, 2026. The `/tasks` and `/projects` pages are built too; slices 2 and 3 aren't. Written to be picked up cold, by a person or a new Claude Code session.
Related: [Tasks](Tasks.md) (the larger idea), [Projects](Projects.md) (what a project is, and slice 3), [MCP Server](MCP%20Server.md), [Pages](Pages.md), [Migration Process and Schema](Migration%20Process%20and%20Schema.md)

**Where this doc and the specs disagree, this doc wins.** [Tasks](Tasks.md) §5.1 and [MCP Server](MCP%20Server.md) §4.4 were brought in line with it on Dec 15, 2026.

## Goal

A task list inside Virgil that Claude Code can read and update over MCP. Its first job is to hold Virgil's own roadmap, so status lives in one place instead of in checkboxes across several docs.

It works when these do, from Claude Code:

- "Add this to my tasks"
- "What's next on Virgil?"
- "Mark T-42 done"

## The three slices

| Slice | What | Done when |
|---|---|---|
| **1. Tasks from Claude Code** | Tables, shared code, MCP token, four tools | The three requests above work |
| **2. Move the roadmap in** | Markdown export, then an import of the roadmap and open bugs | The owner has reviewed the list and used it for about a week; only then do checkboxes leave the docs |
| **3. Projects in chat** | Projects get context; chats and jobs can belong to one | A chat in a project follows its context |

A `/tasks` page (all tasks, with a project filter) comes before or after slice 3, whichever is missed first. Each slice is useful alone, and only slice 1 is specified in full here.

## Decisions

**Settled with the owner**

- **Claude Code may write tasks without an approval step.** This is the only exception to MCP being read-only. It covers `create_tasks` and `update_task`, nothing else.
- **A task doesn't have to belong to a project.**
- **Projects will also apply to chats and jobs**, each project with its own context, as in Claude and ChatGPT.

**Confirmed Dec 15, 2026**

| Decision | Why |
|---|---|
| One project at most per task, chat or job | With two, it's unclear whose context applies to a chat. Tags can cover overlap later |
| A short number per task: `T-42`, auto-numbered by Postgres | The ref survives moving between projects. Decided Dec 17, 2026, in place of a per-user counter: one user, so a shared count and the odd gap after a failed insert cost nothing |
| Per-user API tokens, made by a script, instead of one `MCP_TOKEN`. Decided Dec 18, 2026 | Each machine gets its own token, revocable alone; nothing secret to copy between `.env.local` files; the token says whose it is, so nothing changes when more users come. With no tokens, every call is 401 |
| A project is an optional umbrella over tasks, chats and jobs (Virgil, Homelab). A [Pages](Pages.md) topic belongs to no project and can link to any number of them | Shared knowledge, such as 3D modeling across two WebGL projects, shouldn't be locked to one project. The owner maintains a project's context; Virgil maintains a topic's |
| Only the owner edits a project's context, never an MCP tool | It steers every chat in the project |

## Context: Virgil today

As of `6e2f3fe` on `feat/research-sources`. If the repo has moved on, the repo wins.

- **Branch from `feat/research-sources`, not `main`.** The dev database is at migration `9acf77959201`. That migration and the one before it (`cf36bf9fe532`) aren't on `main`, so Alembic run from `main` won't recognise the database's version. If the branch has since been merged, `main` is fine.
- **Both dev machines share one database**, on central over Tailscale. Applying a migration changes it for both.
- **MCP already runs** at `/api/mcp` (`app/mcp/`), with one read-only tool and no token. `build_server()` in `app/mcp/adapter.py` refuses any mutating tool, and marks every tool read-only for the client.
- **Tools are `Tool` objects** (`app/tools/base.py`) run through `run_tool`, which turns any exception into an error result. The list MCP serves is `app/mcp/tools.py`.
- **The current user** comes from `request_context.user_id`. FastAPI's `CurrentUserId` sets it, but the MCP route skips FastAPI dependencies, so nothing sets it there yet.
- **Tests don't use a real database.** They use fakes.
- **Virgil isn't deployed.** The task tools work only while a backend is running, which today means on the Mac.

## Slice 1 in detail

### Tables

New tables only. Nothing existing changes until slice 3.

| Table | Columns |
|---|---|
| `projects` | `id`, `user_id`, `name` (unique per user, ignoring case; some names are refused, below), `archived_at`, `created_at` |
| `tasks` | `id`, `user_id`, `number` (identity, unique), `project_id` (nullable), `parent_id` (nullable), `title`, `notes` (markdown), `status`, `priority`, `due_date`, `position`, `spec_path`, `spec_section`, `external_ref`, `created_at`, `updated_at`, `done_at` |
| `task_changes` | `id`, `user_id`, `task_id` (on delete cascade), `source` (`mcp` / `web` / `script`; `agent` added for [Tasks Agent](agents/Tasks%20Agent.md)), `before`, `after` (JSONB, changed fields only), `at` |

**Rules**

- **Status** is `todo`, `in_progress`, `done` or `dropped`, with a CHECK. The app shows `in_progress` as "In progress". `done_at` is set on `done` and cleared when a task is reopened.
- **No deletes from Claude or the app.** Work that won't happen is `dropped`, with the reason in its notes. The schema still allows a later cleanup script the owner runs: `task_changes.task_id` and `tasks.parent_id` are `ON DELETE CASCADE`, so deleting a task removes its history and subtasks. Numbers are never reused.
- **Subtasks go one level deep** and always share their parent's project. Moving a parent moves them in the same transaction. Moving a subtask on its own is an error.
- **One order for all of a user's tasks.** `position` isn't per project, so filtering by project keeps the order and moving a task between projects doesn't change it. Subtasks are ordered within their parent. New tasks go last, in the order given.
- **A task can move under another** (`parent` on `update_task`, or by dragging on `/tasks`; added Dec 19, 2026). It goes last among the parent's subtasks and takes its project. Refused if it has subtasks of its own or the parent is a subtask. `parent: null` makes it top-level again, last in line, keeping its project.
- **Priority and due date** (added Dec 19, 2026). Priority is stored as a number (1 low, 2 normal, 3 high) and is a word everywhere else; `app/tasks.py` maps the two, so a new level needs no migration. `due_date` is a day with no time. Lists sort by priority, then due date (none last), then `position`. A subtask's own values only sort it within its parent. A model sets either only when the user asks.
- **Finishing or dropping a parent leaves its subtasks alone.** It's allowed while some are open, and `update_task` lists the ones that still are.
- **Project names that would be ambiguous are refused**, ignoring case: `None` (what `list_tasks` uses for tasks without a project), `General` (what the app calls them), and anything that looks like a task ref (`T-5`).
- **Every write adds a `task_changes` row in the same transaction.** That makes a bad edit recoverable by hand; there's no undo tool. Don't use the event log for this: it writes in batches after the fact.
- **`external_ref`** records where an imported task came from (`roadmap:phase-2:F1`, `bugs:B5`). It's unique per user, so an import can be re-run safely.
- **Archiving a project** leaves its tasks alone.

**Numbers and duplicates**

- **No counter.** `number` is an identity column, so overlapping creates can't share one and there's no counter to lock. `create_tasks` checks every item before inserting, so a bad item uses up no numbers, and inserts with `ON CONFLICT (user_id, external_ref) DO NOTHING` so a re-run adds nothing.

**One trap**

- **Constraint names.** The naming convention in `models.py` names a unique constraint after its first column only, so `(user_id, external_ref)` would become `uq_tasks_user_id`. Name it explicitly.

### API tokens

A table, a script and `McpAuth`, a small ASGI layer around the MCP route ([MCP Server](MCP%20Server.md) §3, §6, which has the details):

- **`api_tokens`**: `id`, `user_id`, `name`, `prefix`, `token_hash` (SHA-256, unique), `created_at`, `last_used_at`, `revoked_at`. The token is never stored.
- **`python -m app.scripts.api_tokens create <username> "<name>"`** prints a new `vgl_...` token once. `rotate` swaps one for a new one with the same name; `list` and `revoke <prefix>` do the rest. Settings → API tokens does the same for the current user (MCP Server.md §6).
- **`McpAuth`** reads `Authorization: Bearer <token>`, hashes it and looks it up. Missing, unknown or revoked is 401. Otherwise it sets `request_context.user_id` to the token's user, and `last_used_at` at most once a minute. A test must confirm that a tool sees the user, since the MCP SDK runs each call in its own task.
- Records `mcp.call` (tool, status, time, client) and `mcp.rejected`, never the arguments or the token.

### Tools

In `app/tools/tasks.py`, over functions in `app/tasks.py` that the web endpoints will share later. `task` is a ref such as `T-42`; `project` is a project's name.

| Tool | Arguments | Returns | Writes |
|---|---|---|---|
| `list_tasks` | optional `project` (a name, or `none` for tasks without one), `status` (default `todo` and `in_progress`), `text` (searches titles and notes), `due_by` (a day: due then or earlier), `limit` (default 50, max 200) | Ref, title, status, project, parent and spec link, in order; `more: true` when cut short; the names of active projects | No |
| `get_task` | `task` | Everything on it, with notes and subtasks | No |
| `create_tasks` | up to 50 of `title`, with optional `project`, `priority` (`low`, `normal`, `high`), `due_date`, `notes`, `parent`, `spec_path`, `spec_section`, `external_ref` | Each ref, and whether it was created or already existed | Yes |
| `update_task` | `task`, and any of `title`, `notes`, `status`, `priority`, `due_date` (`null` removes it), `project` (`null` removes it), `parent` (a ref, or `null` for top-level), `spec_path`, `spec_section`, `move_after` (a ref, or `top`) | The task after the change, and any subtasks still open if it was finished or dropped | Yes |

- **`create_tasks` is all or nothing.** One bad item and none are saved, with an error naming it.
- **`update_task` changes only the fields it's given**, so a missing `project` and `project: null` must be told apart.
- **`move_after` stays on one level.** A task moves after another task, a subtask after another subtask of the same parent. Anything else is an error.
- **Notes are replaced whole.** The description tells Claude to read the task first.
- **Claude names the task in plain words before writing** ("Marking *Add the MCP token check* as done"), and asks when more than one task could match. The owner talks about tasks by what they are, not by ref, so this sentence is what they check in Claude Code's approval prompt. The tool descriptions say so.
- **An unknown project is an error** listing the real names. Claude never creates a project by mistyping one.
- **Projects are made with a script** for now (`python -m app.scripts.create_project <username> "Virgil"`), like users are.

### Safety

- **Writes are an explicit list.** `MCP_WRITE_TOOLS = {"create_tasks", "update_task"}`, and the server refuses to start if any other mutating tool is listed.
- **The client is told the truth**: write tools have `read_only_hint` false, so Claude Code can ask before a call.
- **That prompt is the confirm gate.** Keep Claude Code asking before each task write; don't allowlist `create_tasks` or `update_task`. There's no preview-then-confirm step in Virgil: the same Claude would send both calls, so it would only confirm itself.
- **Of Virgil's own agents, only `tasks_agent` gets the write tools** (changed Dec 18, 2026), under the limits in [Tasks Agent](agents/Tasks%20Agent.md) §5. A test checks that no other agent does.
- **Task text is data, not instructions.** It's read back into later sessions, so the tool descriptions say so.

### Build order

| # | Step | Check |
|---|---|---|
| 1 | Update Tasks and MCP Server to match this doc; write a one-page [Projects](Projects.md). Written Dec 15, 2026 | **Owner reviews** |
| 2 | Models and the generated migration | **Owner reviews before `alembic upgrade head`** |
| 3 | `app/tasks.py`, tested against a separate `virgil_test` database | Tests below pass |
| 4 | `api_tokens` (a migration: **owner reviews before applying**), the token script and `McpAuth` | 401 without a token, with an unknown one and with a revoked one; a good call reaches the tool as the token's user |
| 5 | The tools, `MCP_WRITE_TOOLS` and the adapter change. Built Dec 18, 2026 (`app/tools/tasks.py`, `app/scripts/create_project.py`) | Try the three requests in Goal from Claude Code |

After the migration, run `python -m app.scripts.gen_schema_docs` and commit `docs/schema/database.md` with it.

### Tests

These need real Postgres, so they run on `virgil_test` and must never fall back to the dev database:

- [ ] Overlapping creates get different numbers
- [ ] Deleting a task (as the cleanup script would) removes its `task_changes` rows and its subtasks
- [ ] Re-running a create with the same `external_ref`s adds nothing
- [ ] One bad item in `create_tasks` saves none of them
- [ ] Another user's task, project or parent is "Not found"
- [ ] A subtask can't have subtasks, and moves with its parent
- [ ] Every write leaves one `task_changes` row per task changed, with the old values
- [ ] `done_at` is set and cleared with status
- [ ] Filtering by project keeps the overall order, and moving a task between projects doesn't change its place
- [ ] Finishing a parent leaves its subtasks as they were and lists the open ones
- [ ] `None`, `General` and `T-5` are refused as project names, in any case

These don't:

- [ ] No token and a wrong token are 401; a blank setting is 503
- [ ] A tool called through `McpAuth` sees the token's user
- [ ] A revoked token is 401, and the token itself appears in no event
- [ ] A mutating tool outside `MCP_WRITE_TOOLS` stops startup, and no agent lists one inside it
- [ ] `mcp.call` holds no arguments

## Slice 2: move the roadmap in

1. **Export script** (`app/scripts/export_tasks.py`): every task as markdown in `docs/planning/`, committed to git. It's a readable copy, not a database backup.
2. **Import**: Claude Code reads the [roadmap](../planning/Virgil%20Rebuild%20Roadmap.md), then [Bugs and Issues](Bugs%20and%20Issues.md), and creates tasks in a "Virgil" project. Only open work moves. Bugs keep their id (`B5`) in the title, because code and commits refer to it.
3. **Owner reviews the list**, then uses it for about a week.
4. **Remove the moved checkboxes**, with a fresh export committed first.

The specs stay in git. Tasks hold status; docs hold design, reasons and exit criteria.

## Slice 3: projects in chat

An outline only; [Projects](Projects.md) holds the design and gets the rest of the detail when this starts.

- `projects.context`: text the owner writes, capped at around 4,000 characters because it's sent on every turn.
- A nullable `project_id` on `conversations` and `jobs`. A job takes its chat's project when it starts and keeps it if the chat later moves.
- The context goes into the system message in `app/context.py`, before the conversation's summary. The size check in `app/turns.py` has to count it.
- Check whether the specialist agents need the context too: each has its own instructions and doesn't use that system message.

## Not in this handoff

- Time tracking, tags, due dates, day planning and the Today view ([Tasks](Tasks.md) A2 onward)
- Virgil's own agents reading or changing tasks
- Sharing chat history or files between chats in a project
- Claude on the web or phone, which can't reach the tailnet
- A cleanup script (later, owner-run): export finished and dropped tasks older than a chosen age to markdown in `docs/planning/`, delete them, and optionally trim `task_changes` older than a year for tasks that are kept
- Deleting anything

## Claude Code prompt

```markdown
Read docs/specs/tasks-handoff.md. It describes a task list in Virgil that Claude Code uses over MCP. Where it disagrees with Tasks.md or MCP Server.md, the handoff wins. Where it disagrees with the code, the code wins; tell me where.

Before changing anything, check which branch holds the latest migration and compare it with the dev database (`alembic heads` and `alembic current`). Branch feat/tasks from there.

Step 1 of slice 1 (the specs) is written. Do step 2 only: the models and the generated migration. Then stop for my review.

Throughout: don't apply a migration, import tasks or remove anything from the docs until I say go.
```
