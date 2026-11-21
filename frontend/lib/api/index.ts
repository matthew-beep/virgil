// Public surface of lib/api. Import from "@/lib/api", not from the files inside.

export { ApiError, NetworkError, createApiClient, type ApiClient } from "./client";
export { sendMessage } from "./chat";
export { deleteConversation, getConversation, listConversations } from "./conversations";
export { cancelJob, streamJob, type StreamJobOptions } from "./jobs";
export {
  streamMonitor,
  type MonitorJob,
  type MonitorMessage,
  type MonitorTopic,
  type StreamMonitorOptions,
} from "./monitor";
export { getHealth, getModel } from "./system";

import type { components } from "./types";

// Short names for the generated types (lib/api/types.ts — run `npm run gen:api`).
type Schemas = components["schemas"];
export type ChatRequest = Schemas["ChatRequest"];
export type ChatStarted = Schemas["ChatStarted"];
export type ChatEvent = Schemas["ChatEvent"];
export type Decision = Schemas["Decision"];
export type DoneEvent = Schemas["DoneEvent"];
export type ToolCallEvent = Schemas["ToolCallEvent"];
export type AgentName = Schemas["AgentName"];
// Each tool's arguments, by tool name.
export type ToolArgs = Schemas["ToolArgs"];
export type ConversationSummary = Schemas["ConversationSummary"];
export type ConversationDetail = Schemas["ConversationDetail"];
export type Message = Schemas["MessageOut"];
export type Health = Schemas["Health"];
export type ModelInfo = Schemas["ModelInfo"];
