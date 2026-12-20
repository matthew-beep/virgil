// Hard-coded diagrams for the example page, each with one edit that plays the
// part of a change from Virgil (an edit_diagram batch).

import type { DiagramOp } from "@/components/graph/ops";
import type { Diagram } from "@/components/graph/types";

export type Example = { id: string; name: string; diagram: Diagram; edit: { ask: string; ops: DiagramOp[] } };

const virgil: Diagram = {
  title: "Virgil: a chat turn",
  direction: "right",
  nodes: [
    { key: "browser", label: "Web app", kind: "client", notes: "Next.js on the Mac; chat streams over SSE." },
    { key: "claude_code", label: "Claude Code", kind: "client", notes: "Reaches the task tools over MCP with an API token." },
    { key: "backend", label: "Backend (FastAPI)", kind: "group" },
    { key: "api", label: "API", kind: "service", group: "backend", notes: "/api/chat, /api/tasks, /api/jobs…" },
    { key: "mcp", label: "MCP server", kind: "service", group: "backend", notes: "/api/mcp; per-user tokens." },
    { key: "jobs", label: "Job runner", kind: "service", group: "backend", notes: "One job per turn; events to the log." },
    { key: "orchestrator", label: "Orchestrator", kind: "service", group: "backend", notes: "Decides which agent runs next." },
    { key: "agents", label: "Agents", kind: "service", group: "backend", notes: "web_search, github, tasks, vision…" },
    { key: "central", label: "Central", kind: "group" },
    { key: "llm", label: "Qwen4 on Basalt", kind: "service", group: "central", notes: ":8081, thinking off." },
    { key: "searxng", label: "SearXNG", kind: "service", group: "central" },
    { key: "postgres", label: "Postgres", kind: "database", notes: "Conversations, jobs, decision_log, tasks." },
    { key: "web", label: "The web", kind: "external" },
    { key: "github", label: "GitHub", kind: "external" },
  ],
  edges: [
    { from: "browser", to: "api", label: "HTTPS + SSE" },
    { from: "claude_code", to: "mcp", label: "MCP" },
    { from: "api", to: "jobs", style: "async", label: "start turn" },
    { from: "mcp", to: "postgres" },
    { from: "jobs", to: "orchestrator" },
    { from: "orchestrator", to: "agents" },
    { from: "orchestrator", to: "llm", label: "decide" },
    { from: "agents", to: "llm" },
    { from: "agents", to: "searxng" },
    { from: "agents", to: "web" },
    { from: "agents", to: "github" },
    { from: "jobs", to: "postgres", style: "data", label: "events" },
  ],
};

const webApp: Diagram = {
  title: "A small web app",
  direction: "right",
  nodes: [
    { key: "client", label: "Browser", kind: "client" },
    { key: "cdn", label: "CDN", kind: "external" },
    { key: "backend", label: "Backend", kind: "group" },
    { key: "api", label: "API", kind: "service", group: "backend" },
    { key: "worker", label: "Worker", kind: "service", group: "backend" },
    { key: "queue", label: "Job queue", kind: "queue", group: "backend" },
    { key: "db", label: "Postgres", kind: "database" },
    { key: "files", label: "Object storage", kind: "storage" },
  ],
  edges: [
    { from: "client", to: "cdn", label: "static" },
    { from: "client", to: "api", label: "HTTPS" },
    { from: "api", to: "db" },
    { from: "api", to: "queue", style: "async", label: "enqueue" },
    { from: "queue", to: "worker", style: "async" },
    { from: "worker", to: "db" },
    { from: "worker", to: "files", style: "data" },
  ],
};

export const EXAMPLES: Example[] = [
  {
    id: "virgil",
    name: "Virgil",
    diagram: virgil,
    edit: {
      ask: "Add diagrams_agent next to the other agents",
      ops: [
        { op: "add_node", key: "diagrams_agent", label: "diagrams_agent", kind: "service", group: "backend", notes: "Reads and edits diagrams (Diagrams.md §7)." },
        { op: "connect", from: "orchestrator", to: "diagrams_agent" },
        { op: "connect", from: "diagrams_agent", to: "llm" },
        { op: "connect", from: "diagrams_agent", to: "postgres", label: "edit_diagram" },
      ],
    },
  },
  {
    id: "webapp",
    name: "Web app",
    diagram: webApp,
    edit: {
      ask: "Put a Redis cache between the API and Postgres",
      ops: [
        { op: "add_node", key: "cache", label: "Redis", kind: "cache", group: "backend" },
        { op: "disconnect", from: "api", to: "db" },
        { op: "connect", from: "api", to: "cache" },
        { op: "connect", from: "cache", to: "db", label: "on miss" },
      ],
    },
  },
];
