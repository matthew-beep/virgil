# Users

Nov 17, 2026 · @Matthew Herradura

Status: draft, nothing built. Decides who Virgil's users are, what each can reach, and how to prove one can't see another's data, ahead of real login (Phase 6). Who the users are was confirmed Nov 17, 2026 (§3).
Related: [Errands](Errands.md) (work that runs as a user with nobody signed in), [Connectors](Connectors.md) (per-user tokens), [Conversations and Chat](Conversations%20and%20Chat.md) §1 (every query filters by user), Phase 6 in the [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md)

## 1. What it covers

- **Who the users are**, and how an account comes to exist.
- **Roles:** what an admin can reach that others can't.
- **Which agents each user can use**, enforced in the loop, not just hidden in the UI.
- **What's private and what's shared.**
- **Checking isolation now**, with a second dev user, before login exists.

Not covered: how someone signs in (passkey or TOTP, sessions, devices). That's Phase 6, and it changes only the body of `current_user_id` (§9).

## 2. What exists today

The groundwork for more than one user is already in place:

- **Every table that holds a user's data has `user_id`:** `conversations`, `jobs`, `decision_log`, and `events` (nullable, with no foreign key). `messages` reach a user through their conversation.
- **Every query filters by it.** Something that isn't yours is 404, never 403 (Conversations and Chat §1).
- **One seam decides who's asking:** `current_user_id` in `app/auth.py`, which returns the `DEV_USERNAME` user looked up at startup.
- **The user follows the work.** The dependency sets `request_context.user_id`. A reply's job is an `asyncio` task, so it inherits that contextvar. Events and connectors read it from there.
- **Tools never take a user id as an argument** (Connectors §5), so a model can't ask for another user's data.

What's missing is everything that tells users apart: roles, a per-user agent list, and anything that checks for leaks.

## 3. Who the users are

**Decided Nov 17, 2026:** members of the household, and other people who already have access to the homelab (its services, such as Immich, Seafile and Jellyfin, over the tailnet). Not strangers, and not a public signup. Being on the tailnet is already the bar for reaching Virgil, so a user is someone who has already passed it.

This shapes the roles (§4): users rely on the homelab's services, so asking whether one is up is reasonable for anyone. Its internals (logs, other users' activity, Virgil's own code) are the owner's.

- **Accounts are created only from the command line** on central, as the roadmap already says: the existing `app/scripts/create_user.py`, given a `--role` flag. There's no signup page.
- **Removing a user** deletes their conversations, jobs, connectors and errands (each is `ON DELETE CASCADE` to `users`, or a script does it in order). Events keep their rows with `user_id` left as it was, since events have no foreign keys.
- **A user row gains** `role` and `display_name`. Login adds its own columns and tables in Phase 6.

## 4. Roles

Two roles, as a `users.role` column with a CHECK constraint: `admin` and `member`.

| Can | Admin | Member |
|---|---|---|
| Chat, with their own conversations | ✓ | ✓ |
| Their own connectors and errands | ✓ | ✓ |
| Agents marked for everyone (§5) | ✓ | ✓ |
| Agents marked admin-only: the homelab's internals, its logs, Virgil's own repo | ✓ | |
| Events with no `user_id` (`include_unowned`, B10 in Bugs and Issues) | ✓ | |
| The Monitor's server lines, which belong to no one ([Monitor](Monitor.md) §6) | ✓ | |
| Add or remove users | CLI only, on central | |

**Why two roles and not a permissions table.** For a few people, "owner" and "everyone else" covers it. A per-user allow list (§5) handles the exceptions. A full permissions model can come if the user list grows.

The check is one helper, `require_admin(user)`, used by endpoints and by the agent list. It raises 404 rather than 403, like ownership: a member shouldn't learn an admin-only thing exists.

## 5. Which agents a user can use

Each `Agent` declares who it's for:

```python
Agent(name="services_agent", ..., audience="everyone")
Agent(name="observability_agent", ..., audience="admin")
```

| Agent | Audience | Why |
|---|---|---|
| `services_agent` | everyone | Up or down for each service. Users rely on the homelab (§3), and "is it down?" reveals nothing they can't see by opening it. Two catches: today it covers only Virgil's own services (model server, Postgres, Qdrant), so "is Jellyfin down?" needs a status check for the household's services, kept to up or down per service, apart from `infra_agent`'s internals. And a failed check's reason is a short error string that can carry a host or port, so members should get "down" without the reason |
| `github_agent` | everyone | Each user's own GitHub connector, so they see only their own repos. Until connectors are per user it uses the owner's token, so admin until then |
| `web_search_agent` | everyone | Nothing private |
| `observability_agent` | admin | Server lines and other users' events |
| Later: `infra_agent`, `fix_agent` | admin | Container and host internals; `fix_agent` changes things |

**Enforced in two places.**

1. **The orchestrator only sees what the user may use.** `ACTIONS` and `AGENT_LIST` are built once at import today (`app/agents/orchestrator.py:49,64`). They become a function of the user, built at the start of each turn, so the decision schema can't name an agent the user can't use. This is cheap: a filter over a few agents.
2. **`run_agent` checks again**, so a bug in the list, or an errand saved before a role changed ([Errands](Errands.md) §6), can't run an agent the user isn't allowed. A refusal comes back as a failed result, like any tool failure.

**An agent whose connector is missing** stays visible and says "connect GitHub in Settings" (Connectors §5). Hiding it was deferred until there were several users; with the per-turn list from point 1 it's now cheap, so it's an open question (§11) which behaves better.

**Per-user exceptions** (a trusted member allowed `infra_agent`, say) are a nullable `users.agents` array that overrides the audience rule. Not built until a case comes up.

## 6. Private and shared

**Everything is private by default**, and stays that way in this spec: conversations, jobs, the decision trail, connectors, errands and their results.

Shared things come later and need their own design. The canvas already shows a "Household" owner chip on pages, so the likely shape is an owner that's a group rather than a person. That raises questions this spec doesn't answer: who can edit a shared page, whose connectors a shared errand uses, and whether a shared conversation exists at all. Listed in §11.

## 7. Two people, one model

There's one llama-server on central and one backend worker. With two users, two turns can arrive at once.

- **What happens today hasn't been measured.** It depends on llama-server's `--parallel` slots: with one slot, the second request waits in llama-server's queue; with several, both run, each slower, and the context is split between them. Check the setting on central and time two turns at once before deciding anything.
- **The user should see why it's slow.** If the second turn waits, the trace's working pill says "waiting for the model" rather than looking stuck. That needs Virgil to know it's waiting, which means queueing on our side (an `asyncio.Semaphore` around model calls, sized to llama-server's slots) instead of in llama-server's.
- **Chat comes before errands.** An errand can wait a minute; a person typing can't ([Errands](Errands.md) §7).

## 8. Checking isolation before login

The roadmap makes cross-user isolation tests a Phase 6 gate. They can be written now, because the only thing missing is a second user to be.

- **A second dev user**, created by the same CLI script.
- **A dev-only switch:** when the setting `DEV_USER_SWITCH` is true, `current_user_id` reads an `X-Dev-User: <username>` header and uses that user instead of `DEV_USERNAME`. Off by default and off on central. Central's `.env` should make that impossible to get wrong: a new `ENVIRONMENT` setting, and the app refuses to start with the switch on when it's `production`.
- **The tests**, with user B trying everything of user A's:

| What | Expected for B |
|---|---|
| `GET`, `DELETE /api/conversations/{a's id}` | 404 |
| `GET /api/jobs/{a's job}/stream`, `POST …/cancel` | 404 |
| `POST /api/chat` with A's `conversation_id` | 404, and nothing saved |
| `GET /api/conversations` | Only B's |
| `GET /api/events`, with and without `include_unowned` | Only B's; `include_unowned` ignored for a member |
| Saved decision rows for A's turns | Not returned |
| The Monitor stream, once built | Only B's events and steps; no server lines |
| An admin-only agent, as a member | Not in the decision schema; `run_agent` refuses it |
| B's GitHub turn, once connectors are per user | Uses B's token, or says it isn't connected; never A's |

These become `tests/test_isolation.py` and stay as the Phase 6 gate.

## 9. Login, later

Phase 6 replaces the body of `current_user_id`: it reads a session cookie, looks up the session and its user, and sets `request_context.user_id` as now. Nothing else changes for requests. Jobs inherit the user as they do today. Errands set it from their row ([Errands](Errands.md) §4), since no request starts them.

Before login exists, everyone on the tailnet is the dev user. So a second person shouldn't be given access until Phase 6 is in; the dev switch (§8) is for testing, not for sharing.

## 10. Build order

| # | Step | How to check it |
|---|---|---|
| 1 | `users.role`, `users.display_name`, migration; the owner row set to `admin`; `--role` on `create_user.py` | The script creates a member; `role` rejects anything else |
| 2 | `DEV_USER_SWITCH` and the header in `current_user_id`, with the production guard | A request as B gets B's empty conversation list |
| 3 | `tests/test_isolation.py`, the table in §8 minus what isn't built | Passes; fails if a filter is removed from one endpoint (try it once) |
| 4 | `audience` on agents; per-turn agent list; the check in `run_agent` | A member's decision schema has `services_agent` but no `github_agent` (until per-user connectors); asking about the repo as a member gets an answer without it |
| 5 | `require_admin` on `include_unowned` (fixes B10) | A member's `include_unowned=true` returns only their own events |
| 6 | Measure two turns at once (§7) | Times written here; decide whether to queue on our side |

## 11. Open questions

- **The household's services:** which ones members can ask about (Immich, Seafile, Jellyfin, …), and where their status comes from. The same source question as `infra_agent`'s (Agent Loop §7), but only up or down.
- **Missing connector: hide the agent or explain?** Explaining tells the user what to do. Hiding keeps the orchestrator from choosing an agent that can't work.
- **Shared things (§6):** whether pages, errands or conversations can belong to the household, and whose connectors a shared errand would use.
- **The model's slots (§7):** `--parallel` on central, and whether a second slot's smaller context is worth it.
- **Per-user preferences** the model sees (name, how to address them, units, timezone): a `users.preferences` JSONB the reply prompt reads, or part of the memory the architecture doc plans. Errands need a timezone either way.
