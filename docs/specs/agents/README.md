# Agents

One spec per agent. The loop that runs them, and what every agent and tool is, is in [Agent Loop](../Agent%20Loop.md) §3. These docs cover what each agent is *for*, its tools, and how to tell it works.

| Agent | Kind | Status | Spec |
|---|---|---|---|
| `services_agent` | Fixed | Built (slice 1) | [Agent Loop](../Agent%20Loop.md) §4 |
| `github_agent` | Model loop | Built (Nov 8, 2026) | [GitHub Agent](GitHub%20Agent.md) |
| `web_search_agent` | Model loop | Built (Nov 9–11, 2026); a real chat with the Sources list and the decision re-test remain | [Web Search Agent](Web%20Search%20Agent.md) |
| `observability_agent` | Model loop | Built (Dec 27, 2026), routing checked against the live model; the real-chat check remains. Read-only. Its tools go over MCP later | [Observability Agent](Observability%20Agent.md) |
| `vision_agent` | Fixed | Built (Dec 6, 2026; step 5 of [Image Chat](../Image%20Chat.md)) | [Vision Agent](Vision%20Agent.md) |
| `coding_agent` | Model loop | Built for `/playground` only (Dec 10, 2026; virtual file space + write/edit/check loop); not wired to the orchestrator | [Coding Agent](Coding%20Agent.md) |
| `tasks_agent` | Model loop | Built (Dec 18, 2026); the real-model check remains. The first agent that writes | [Tasks Agent](Tasks%20Agent.md) |
| `diagrams_agent` | Model loop | Built (Dec 21, 2026), checked once against the live model. Writes diagrams, under the same limits as tasks | [Diagrams Agent](Diagrams%20Agent.md) |

Later agents (`infra_agent`, `docs_agent`, `page_agent` and others) are proposed in [Agent Loop](../Agent%20Loop.md) §6, and get a doc here when they're next.

## What an agent spec covers

1. **What it's for:** the questions it should answer, as real examples. These double as the test set.
2. **Its source:** the API or service behind the tools, with the limits that shape them (rate limits, size caps, auth).
3. **Its tools:** each one's name, arguments, what it returns, and how big results are cut down. Tools live in `app/tools/` grouped by what they touch, so another agent can share them.
4. **The agent:** its description (the line the orchestrator chooses from), its instructions if it's a model loop, its step cap, and what its findings look like.
5. **Safety:** whether anything it can do changes something, and what in its results is untrusted.
6. **Build order and exit check**, as in Agent Loop §4.1 and §4.4.
