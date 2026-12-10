# Errands

Nov 17, 2026 · @Matthew Herradura

Status: draft, nothing built. The first jobs that aren't chat replies. The examples in §1 are placeholders until real ones replace them (§12); where results go (§5) is the main design choice.
Depends on: [Users](Users.md) (who an errand runs as, and which agents they may use), [Job Execution](Job%20Execution.md) (jobs, the trigger / job / runner split), the [Agent Loop](Agent%20Loop.md)
Related: [Connectors](Connectors.md) (the owner's tokens), [Pages](Pages.md) (living topics and tending), [Agent Loop](Agent%20Loop.md) §6 (`page_agent`) and §9 ("how errands are defined"), Phase 4 in the [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md) (propose → approve → act)

An errand is work Virgil does for one user without a chat open: on a schedule, or when they press Run. It runs as a job, as its owner, with only the agents its owner may use, and leaves its result where the owner will find it.

## 1. What it's for

Placeholders, chosen to use agents that exist:

| Errand | Owner | Agents | Schedule |
|---|---|---|---|
| "Check for new releases of Next.js, FastAPI, Postgres and llama.cpp. Say what changed that matters to me." | anyone | `web_search_agent` | Mondays 8:00 |
| "Summarize what changed in my repos since yesterday." | anyone with GitHub connected | `github_agent` | Weekdays 7:30 |
| "Is everything on central healthy? Only tell me if something isn't." | anyone | `services_agent` (Virgil's own services today; the household's later, Users §5) | Daily 7:00 |

The third shows something chat doesn't need: **a result that says nothing is wrong is often not worth showing** (§5).

What an errand is not:

- **Not a reminder or a timer.** It always does work with agents. "Tell me at 5 to call Mom" needs no model.
- **Not an action taken unattended.** Until approval exists, errands only read. After, they stop at a proposal (§6).

## 2. What exists today

- **Jobs already allow this.** `jobs.user_id` is required and `conversation_id` is nullable. `type` has no CHECK, so `errand` needs no migration for that. Job Execution §2 already separates the trigger (a request now; "a schedule or a button later") from the job and the runner.
- **The loop doesn't care who started it.** `run_turn` and `run_agent` take ids and a prompt. The trace, `decision_log` and citations all work per job.
- **What's missing:** something that stores an errand, something that wakes up and starts it, a user context with no request behind it, and a place for the result.

## 3. Storage

An `errands` table, in its own migration.

| Column | |
|---|---|
| `id` | UUID |
| `user_id` | FK `users.id`, on delete cascade |
| `title` | Shown in lists: "Weekly releases" |
| `instructions` | What to do, in the owner's words. This is the turn's question |
| `agents` | Text array: the agents it may use. Checked against the owner's allowed agents at each run, not just when saved (§6) |
| `schedule` | Cron expression, or null for Run-only |
| `timezone` | IANA name, e.g. `America/Los_Angeles`. Cron is read in it |
| `quiet_when_ok` | Bool. Don't notify when the run finds nothing to report (§5) |
| `enabled` | Bool |
| `conversation_id` | FK `conversations.id`, on delete set null: where results go (§5) |
| `next_run_at` | When the scheduler should start it next. Null when disabled or Run-only |
| `last_run_at`, `last_job_id`, `consecutive_failures` | |
| `created_at`, `updated_at` | |

Plus `jobs.errand_id` (nullable FK, on delete set null), so an errand's history is its jobs and a job knows it was an errand. Index on `(enabled, next_run_at)` for the scheduler.

**Cron, not a friendlier format.** A form can offer "daily / weekdays / weekly at …" and write cron underneath. `croniter` computes the next run, and handles timezones and daylight saving with `zoneinfo`.

## 4. A run

```
lifespan starts the scheduler ── every 60 s ──▶ due errands?
                                                  │ claim one (atomic UPDATE)
                                                  ▼
                                start_job(type="errand", user_id=owner, errand_id)
                                                  │ request_context.user_id = owner
                                                  ▼
                                run_turn(instructions, agents = errand's ∩ owner's)
                                                  │
                                                  ▼
                                result saved (§5), errand row updated, events recorded
```

- **The scheduler** is one `asyncio` task started and stopped in `lifespan`, like the event writer. Every minute it selects errands where `enabled AND next_run_at <= now()`.
- **Claiming is atomic.** `UPDATE errands SET next_run_at = :next, last_run_at = now() WHERE id = :id AND next_run_at = :seen` and start only if a row changed. A second worker, or a slow tick overlapping the next one, can't start it twice. The same pattern as `active_job_id` (Job Execution §4).
- **One run at a time per errand.** If the last run is still going, this one is skipped with an `errand.skipped` event.
- **The owner is set explicitly.** No request means no `current_user_id`, so the runner sets `request_context.user_id` before creating the task. Connectors, events and the agent check then see the owner, as in a chat turn.
- **Missed runs aren't replayed.** If central was down at 7:00, the errand runs once when the scheduler starts, then resumes its schedule. A week off doesn't produce seven runs.
- **Run now:** `POST /api/errands/{id}/run` starts the same job from a request. It returns the `job_id`, and the job stream works as for chat, so the trace can be watched live.
- **Deadline and caps:** the job deadline (`job_deadline_s`, 600 s) and the agent step caps apply unchanged. An errand that keeps failing is disabled after 3 failures in a row, with an `errand.disabled` event and a note where its results go.

## 5. Where results go

The main choice. Three options:

| Option | How | For | Against |
|---|---|---|---|
| **A conversation per errand** (proposed) | Each errand owns a conversation. A run appends a short user-side line ("Weekly releases · Mon Nov 23") and the reply | Reuses everything: the chat view, trace, citations, code excerpts, Regenerate. The owner can reply to follow up, with the earlier runs as context | A chat thread isn't the ideal reading view for a report. Summaries will eventually compress old runs |
| A page / topic per errand | Each run updates a living topic or emits an `unreviewed` ripple ([Pages](Pages.md)) | Matches the living-topics model: findings light up their topic on the Topic Field | Pages aren't built yet ([Pages](Pages.md) Slice 3) |
| A runs list | Results stored on the run, shown in an Errands view | Simple and separate | A new viewer for content the chat view already renders |

**Proposed: a conversation per errand now, pages later.** It ships with no new viewer, and a follow-up question works for free. When pages exist, `errands` gains an output kind, and the conversation stays as the run log.

- **The conversation is marked** as an errand's (`conversations.errand_id`, or read through `errands.conversation_id`), so the sidebar can group or label it and new runs can show as unread.
- **"Nothing to report."** With `quiet_when_ok`, the instructions get one more line: if there's nothing worth telling, reply with exactly `NOTHING_TO_REPORT`. The run saves that reply folded ("Checked, nothing to report") and doesn't mark the conversation unread. The decision trail still records what was checked.
- **Notifications outside Virgil** (push, email) are out of scope. Unread in the sidebar is the first version.

## 6. Permissions and safety

- **An errand runs as its owner, never as Virgil.** It uses the owner's connectors and nobody else's. Server-wide tokens stay out of errands (Connectors §8).
- **Its agents are checked at every run:** the errand's list ∩ what the owner may use now ([Users](Users.md) §5). If the owner lost admin, an admin-only agent such as `observability_agent` silently drops out of their errands. If that leaves no agents, the run fails with a clear message instead of answering from memory.
- **Read only until approval exists.** No agent with a mutating tool can be listed on an errand. Once Phase 4's propose → approve → act exists, a run that wants to act stops at the proposal and lands in the owner's "Needs you" list. An errand never acts while nobody's watching, by design rather than by default.
- **Fetched text stays data.** An errand's instructions are the owner's. A web page or a repo file it reads can't change its instructions, its agents or its schedule, because none of those are things a tool can write.
- **Who can edit:** only the owner. Admins can't see or edit other users' errands, as with conversations.

## 7. Sharing the model

Chat comes first. An errand can wait; a person typing can't ([Users](Users.md) §7).

- **One errand at a time across the whole server.** The scheduler doesn't start another while one is running; the next waits for the next tick.
- **Errands yield to chat.** If a chat turn is running, the scheduler waits. If a chat turn starts mid-errand, the errand isn't stopped (that would waste its work), but it should queue behind chat for its next model call, if Virgil queues model calls itself (Users §7).
- **Schedules get jitter.** A run starts up to a few minutes after its time, spread by errand id, so five 8:00 errands don't all wake at 8:00.

## 8. API

All under the current user. Not yours is 404.

| Endpoint | Does |
|---|---|
| `GET /api/errands` | The user's errands, each with `next_run_at`, `last_run_at` and the last run's outcome |
| `POST /api/errands` | Create. Checks the cron expression and that the agents are ones the user may use; 422 otherwise. Creates its conversation |
| `PATCH /api/errands/{id}` | Edit any field, including `enabled`. Recomputes `next_run_at` |
| `DELETE /api/errands/{id}` | Removes it. Its conversation stays, unmarked, as history |
| `POST /api/errands/{id}/run` | Run now. 409 if a run is going. Returns `{conversation_id, job_id}`, like chat |

Events: `errand.created`, `errand.updated`, `errand.deleted`, `errand.run_started`, `errand.run_finished` (with outcome and whether it was quiet), `errand.skipped`, `errand.disabled`.

## 9. Making one

1. **First, the API** through `/docs`, or a script, to try the runs before building any UI.
2. **Then a form** in an Errands section: title, instructions, agents (checkboxes for those the user may use), schedule (daily / weekdays / weekly at a time, or custom cron), quiet when OK.
3. **Later, from a chat:** "do this every Monday." The orchestrator would offer to save the turn's question as an errand, with the agents it used. That's a proposal the user confirms, never created silently.

## 10. Build order

| # | Step | How to check it |
|---|---|---|
| 1 | `errands` table, `jobs.errand_id`, migration | Rows insert; the cron and agents are only checked by the API |
| 2 | Run now: `POST /api/errands/{id}/run` starts an `errand` job as its owner, in its conversation | A web-search errand run from `/docs` answers in its conversation, with the trace and sources, and its events have the owner's `user_id` |
| 3 | The agent check (errand's ∩ owner's) | An errand listing `github_agent`, owned by a member, runs without it and says so |
| 4 | The scheduler: claim, jitter, skip-if-running, no replay of missed runs, one at a time, wait for chat | An errand set to every 2 minutes runs on time; a restart doesn't run it twice; a chat turn delays it |
| 5 | `quiet_when_ok` | A health check with everything up saves a folded "nothing to report" and doesn't mark unread |
| 6 | Unread and errand labels in the sidebar | A run while away shows as unread |
| 7 | Disable after 3 failures | Point one at a bad agent list; it disables itself and says so |
| 8 | The form (§9.2) | Create, edit and delete from the page |

Steps 1–3 are worth doing even before the Users spec's roles exist: with one user, every agent is allowed and the check is a no-op.

## 11. Alternatives considered

- **An external scheduler** (system cron calling an endpoint, or a job queue like Celery or arq). More moving parts, and the backend already runs one worker with an in-process job registry. Revisit if the backend ever runs several workers.
- **`apscheduler`.** It handles cron and timezones, but keeps its own state, and the atomic claim on `errands` already gives what's needed. A loop plus `croniter` is less to learn.
- **Storing results only on the job.** Loses the follow-up conversation, and needs a new viewer (§5).

## 12. Open questions

- **Real examples.** Two or three errands the owner would actually want, to replace §1's placeholders. They decide whether the conversation view (§5) is good enough.
- **Pages:** when [Pages](Pages.md) exist (Slice 3), should an errand update a living topic's view/state directly or land as an `unreviewed` blue surface / ripple?
- **Context in the errand's conversation:** should a run see earlier runs ("what's new since last week"), or start clean each time? Seeing them is free with a conversation, but grows the prompt until summarizing kicks in.
- **Timezone:** per errand, or from the user's preferences (Users §11)?
- **Notifications outside Virgil:** push to a phone, or email, once unread in the sidebar isn't enough.
- **Shared errands:** a household errand, and whose connectors it would use (Users §6).
