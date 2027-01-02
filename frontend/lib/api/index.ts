// Public surface of lib/api. Import from "@/lib/api", not from the files inside.

export { ApiError, NetworkError, createApiClient, errorText, type ApiClient } from "./client";
export { attachmentUrl, uploadAttachment } from "./attachments";
export { iconUrl } from "./icons";
export { sendMessage } from "./chat";
export { deleteConversation, getConversation, listConversations } from "./conversations";
export {
  getDiagram,
  listDiagrams,
  type DiagramChange,
  type DiagramDetail,
  type DiagramSource,
  type DiagramSummary,
} from "./diagrams";
export { StreamError, cancelJob, streamJob, type StreamJobOptions } from "./jobs";
export {
  streamMonitor,
  type MonitorEvent,
  type MonitorGap,
  type MonitorJob,
  type MonitorLog,
  type MonitorMessage,
  type MonitorStep,
  type MonitorTopic,
  type StreamMonitorOptions,
} from "./monitor";
export { getTimeline, listAgents, listEvents, listTurns, markSeen, type EventFilters } from "./observability";
export {
  streamPlayground,
  type PlaygroundBuildError,
  type PlaygroundDoneEvent,
  type PlaygroundEvent,
  type PlaygroundRequest,
  type PlaygroundStepEvent,
} from "./playground";
export { getHealth, getModel } from "./system";
export { checkPage } from "./pages";
export { createProject, listProjects, updateProject } from "./projects";
export { createTask, getTask, listTasks, updateTask, type TaskFilters } from "./tasks";
export { createApiToken, listApiTokens, revokeApiToken } from "./tokens";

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
export type Attachment = Schemas["AttachmentOut"];
export type Health = Schemas["Health"];
export type ModelInfo = Schemas["ModelInfo"];
export type EventOut = Schemas["EventOut"];
export type EventPage = Schemas["EventPage"];
export type Turn = Schemas["TurnOut"];
// POST /api/jobs/seen: exactly one of job_ids, conversation_id or all.
export type MarkSeen = { job_ids: string[] } | { conversation_id: string } | { all: true };
export type MarkedSeen = Schemas["MarkedSeen"];
export type Timeline = Schemas["TimelineOut"];
export type TimelineEntry = Schemas["TimelineEntry"];
export type Stage = Schemas["Stage"];
export type StageItem = Schemas["StageItem"];
export type TurnStage = Schemas["TurnStage"];
export type Agent = Schemas["AgentOut"];
export type ApiToken = Schemas["ApiTokenOut"];
export type ApiTokenCreated = Schemas["ApiTokenCreated"];
export type PageCheckResult = Schemas["PageCheckResult"];
export type ProjectRow = Schemas["ProjectRow"];
export type ProjectListRow = Schemas["ProjectListRow"];
export type ProjectList = Schemas["ProjectList"];
export type ProjectUpdate = Schemas["ProjectUpdate"];
export type TaskPriority = Schemas["TaskRow"]["priority"];
export type TaskStatus = Schemas["TaskRow"]["status"];
export type TaskRow = Schemas["TaskRow"];
export type TaskList = Schemas["TaskList"];
export type TaskDetail = Schemas["TaskDetail"];
// The generator marks a field with a default as required; left out, it's normal.
export type TaskCreate = Omit<Schemas["TaskCreate"], "priority"> & { priority?: TaskPriority };
export type TaskUpdate = Schemas["TaskUpdate"];
