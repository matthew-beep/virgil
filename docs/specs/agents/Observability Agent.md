# Observability Agent

Nov 9, 2026 · @Matthew Herradura

Status: steps 1–3 built Dec 27, 2026 (§8): the four tools in `app/tools/observability.py`, `{time}` in agent instructions (`fill_instructions` in `app/agents/base.py`, in the user's zone), and the agent in `app/agents/observability.py` with a rule of its own in the orchestrator's instructions. Tests: `tests/test_observability_tools.py`, `tests/test_observability_agent.py`; `app/scripts/decision_test.py` routes all eight of its cases (§1 and its near misses) correctly, one run, Dec 27. Next: step 4, the §1 questions in a real chat. Not in `MCP_TOOLS` yet: decided Dec 27 to build the agent in Virgil first, MCP after (§10). Updated Nov 30, 2026: the same tools can also reach Claude over MCP, as another approach (§10).
Depends on: [Monitor](../Monitor.md) (`app/observability.py`, the server-line buffer and log file), [Event Log](../Event%20Log.md), [Agent Loop](../Agent%20Loop.md) (`run_agent`, `decision_log`), the model-loop machinery from the [GitHub Agent](GitHub%20Agent.md)
Related: `services_agent` (live service status), `github_agent` (Virgil's code)

`observability_agent` answers questions about what Virgil itself did: what's in the logs, what went wrong, how a turn went and why. It reads the event log, the turns' steps and the server's log lines, and reports what they show with the ids and times to find them. A model loop: which turn or time range to look at depends on what the first query returned.

## 1. What it's for

These double as the test set (§8).

| Question | Likely path |
|---|---|
| "Show me the last 50 lines of the server log" | `server_lines(last_n=50)` |
| "Any errors since yesterday?" | `search_events(since=…, level="error")` → `server_lines(job_id=…)` for a traceback |
| "What happened on that last turn?" / "Why did you pick github_agent?" | `turn_timeline("previous")` |
| "Why was the reply before this one so slow?" | `turn_timeline("previous")` (its `llm.call` ttft and tok/s, each step's latency) |
| "What failed today?" | `recent_turns(since=today, status="error")` → `turn_timeline(job_id)` |
| "Logs from Tuesday afternoon around the title failure" | `search_events(since=…, until=…, kind="title.failed")` → `server_lines(since=…, until=…)` |
| "How fast have replies been this morning?" | `search_events(kind="llm.call", since=…)` |

Not for: whether a service is up right now (`services_agent`), how Virgil's code works or what changed in it (`github_agent`). It can say *that* something failed and with what error; *why the code does that* is the GitHub agent's.

## 2. Its source

No outside API: the functions in `app/observability.py` (Monitor §10), the same ones the dashboard's endpoints use.

| Source | Reaches back | Notes |
|---|---|---|
| `events` | forever | lifecycle, timings, errors with tracebacks (`job.error`, `http.error`) |
| `decision_log` | forever | decisions, agent decisions, tool runs |
| `jobs` | forever | each turn's status, error, start and finish |
| server lines | buffer: minutes when busy; file: 7 days | everything the terminal printed, incl. tracebacks and httpx calls |

Everything is scoped to the user, like the endpoints. Server lines are the whole server's (Monitor §11).

## 3. Tools

In `app/tools/observability.py`. All read-only (`mutating=False`), `provenance="observed"`. Each wraps one function in `app/observability.py` and shapes its output for a model (§5).

### `search_events`

`since`, `until` (ISO times), `level`, `kind` (one or a list), `text` (matched in `data`), `job_id`, `conversation`, `limit` (default 30, max 100).

Returns events newest first, one line each: time, level, kind, short job id, and a one-line summary of `data` by kind (`llm.call` → name, status, total_ms, ttft_ms, gen_per_sec; `http.error` → method, path, status). Errors carry the last ~15 traceback lines. `more: true` when the limit cut it short.

### `recent_turns`

`since`, `until`, `conversation`, `status` (`done` / `error` / `cancelled`), `limit` (default 10, max 30).

Returns turns newest first: job id, conversation title, the question (first ~120 characters), the agent chosen, tools run with ok/failed, total time, status and error.

### `turn_timeline`

`turn`: a job id, or `"previous"` (the turn before this one in this conversation), or `"last_error"`. `lines` (default true).

Returns the turn start to finish (Monitor §9): each entry one line. Decisions show `next_action` and `query`; tool runs show name, args, ok, latency; `llm.call` shows name, ms, tokens; server lines show level, logger, message. Tool results are left out (the trace has them); a traceback keeps its last ~15 lines.

### `server_lines`

`last_n` (default 50, max 200), or `since` / `until`; `level` (minimum), `logger` (prefix), `text`, `job_id`, `request_id`.

Returns lines oldest first: time, level, logger, short ids, message; tracebacks cut to their last ~15 lines. Says when the range starts before the file reaches (`"earliest available: …"`).

## 4. "This turn", "this conversation"

An agent sees only its standalone query, not the conversation. The tools don't need it to:

- The agent's own job runs with `job_id` in `request_context`, so a tool looks up the current job, and from it the conversation, itself. `turn="previous"` and `conversation="current"` resolve there. No change to the agent framework.
- The orchestrator's query should still carry what it knows ("the turn before this one", "the conversation about Qwen 4"), so the agent knows what to resolve.
- **Never reading itself**: every tool leaves out the current job's events, steps and lines. Otherwise "what happened on the last turn" describes this run.

## 5. Keeping results small

The model has a 16k window and tool results are capped at ~9,000 characters (Agent Loop; `MAX_RESULT_CHARS`). Logs are the opposite of small, so each tool:

- defaults to a modest limit and says `more: true` rather than overflowing;
- writes one line per entry, never raw JSON `data`;
- cuts tracebacks to their last ~15 lines, where the cause is;
- leaves out tool results and reply text;
- shortens ids to 8 characters (the same as the log tags), and accepts the short form back.

## 6. The agent

**Description** (what the orchestrator chooses from):

> What Virgil itself did and what went wrong: its server logs, event log, errors and tracebacks, and how a past turn went (which agent it chose and why, the tools it ran, how long each part took). Not whether services are up now, and not how Virgil's code works.

**Instructions** (sketch): you investigate Virgil's own logs. Today is `{date}` and the time is `{time}` (needs a `{time}` substitution beside `{date}`; "the last hour" needs it). Start narrow: the turn or time range the question names. Prefer events and timelines to raw lines; go to lines for a traceback or what events don't record. Report what happened in order with times and short job ids, and quote error messages exactly. Say what you couldn't see (lines older than the file reaches).

**Step cap**: 4. A typical answer is one or two calls; an error hunt is list → timeline → lines.

**Findings**: what happened, with times and ids; `PARTIAL` when the range reached past the file or a limit cut it short; `NOT FOUND` when nothing matched.

## 7. Safety

Read-only: nothing it can call changes anything. Logs can hold tracebacks, request paths and tool arguments, and all of it stays on central (the model is local). Log lines include text from outside (search results, page titles, error bodies), so a result can contain instruction-like text: treated as data, like `web_search_agent`'s pages. Admin-only once Phase 6 brings more users, like the lines on the Monitor page.

## 8. Build order

1. Tools over `app/observability.py` (Monitor steps 4–5 are done), with shaping tests: sizes stay under the cap, tracebacks are cut, the current job is excluded, `previous` resolves from the job's context.
2. `{time}` in agent instructions.
3. The agent: description, instructions, registry entry; routing checks against `services_agent` and `github_agent` (the questions in §1 and the "Not for" ones).
4. Exit check: every question in §1 answered in a real chat, with the trace showing the expected path.

## 9. Open questions

- **Time zone.** Decided Dec 27, 2026: a `TIMEZONE` setting (an IANA name; blank is the machine's own zone, `app.config.local_zone()`). The tools print times in it, say which zone in `times_in`, and read a time without an offset as in it. The `{time}` substitution (§8 step 2) uses the same zone.
- **Lines in a table later?** If `text` search over 7 days of the file is too slow, or the agent needs more than time and id filters.
- **Overlap with `services_agent`.** "Is Qdrant OK?" is services; "why did Qdrant fail earlier?" is this one. If the orchestrator confuses them, merge the descriptions' wording, or let this agent call `services_agent`'s checks.

## 10. Another approach: Claude reads the logs over MCP

Instead of, or before, a local agent: expose this spec's four tools (§3) through the [MCP Server](../MCP%20Server.md) (its §4.3), and let Claude Code read Virgil's logs directly. The tools are the same `Tool` objects either way (MCP Server §4.1), so building them is never wasted.

| | `observability_agent` (this spec) | Claude over MCP |
|---|---|---|
| Who asks | You, in Virgil's chat | You, in Claude Code |
| Model | Local, 16k window; results cut to ~9,000 chars | Claude; bigger results, longer investigations |
| What it can do with the answer | Report it | Report it, then open the code and fix it in the same session |
| Data leaves central | No | Yes: log lines go to Anthropic's API |
| Extra work beyond the tools | Description, instructions, `{time}`, routing checks against `services_agent` / `github_agent` | The MCP adapter and its API tokens (MCP Server steps 1–2) |
| "The previous turn" | Resolved from the agent's own job (§4) | No job to resolve from: takes ids and times; `"previous"` fails clearly |
| Safety | Read-only end to end | Read-only on Virgil's side; Claude Code can act, and log lines hold outside text (MCP Server §5) |

**Where it fits.** Debugging (why a tool keeps failing, what a traceback means, what to change) is mostly done next to the code, which is where Claude Code already is. The agent fits quick questions inside Virgil ("anything fail today?") and keeps logs on central.

**Suggested order.** Build the tools (§8 step 1) as MCP Server step 3 and use them from Claude Code first. Build the agent (§8 steps 2–4) if asking from inside Virgil turns out to be wanted. The tests in §8 step 1 cover both, except that `previous` is checked both with a job (agent) and without one (MCP).

**Data leaving central.** §7 says the logs stay on central because the model is local. Over MCP that stops being true: tracebacks, tool arguments, search queries and page titles go to Anthropic's API whenever Claude reads them. For a one-person homelab that's likely fine, but it's a choice; the tools could also have an option to leave out tool arguments.
