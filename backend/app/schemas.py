"""Request and response bodies for the HTTP API, as Pydantic models.

This file is the API contract: what the frontend sends and gets back. It is
kept apart from `models.py` (the database tables) on purpose — the two diverge
as columns get added that must never reach the browser, or responses gain
fields that aren't stored.

FastAPI publishes these in its OpenAPI spec, which the frontend's TypeScript
types are generated from (`python -m app.scripts.gen_openapi`, then
`npm run gen:api`). The SSE stream events from GET /api/jobs/{id}/stream live
in `events.py`; the script adds them to the spec.
"""

from datetime import date, datetime
from typing import Annotated, Any, Literal, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class Decision(BaseModel):
    """The form a turn's decision call fills in, as saved and streamed. The call
    itself uses a stricter subclass that limits next_action to real agents; what
    each field means is in the instructions (app/agents/orchestrator.py). See
    docs/specs/Orchestrator.md §3."""

    objective: str
    known: list[str] = Field(max_length=8)
    unknown: list[str] = Field(max_length=8)
    # An agent's name, "ask_user", or None. A plain string here because saved rows
    # outlive the agent list; which names the model may choose is set on the
    # decision call itself (app/agents/orchestrator.py), from the registry.
    next_action: str | None
    # What the chosen agent is asked: standing alone, since the agent can't see
    # the conversation. None when no agent is chosen, and on rows saved before it
    # existed. The decision call requires the field (it may be null).
    query: str | None = None
    confidence: float
    # Whether the user asked to see what this turn reads or makes ("show me
    # D-2", "make a diagram of X"), not just to hear about it. Code picks what
    # opens, from the turn's tool calls (Core Model §5.2). False on rows saved
    # before it existed; the decision call requires it.
    show: bool = False


# Images on one message (Image Chat §1): four at ~1,000 tokens each already
# take a quarter of a 16k context.
MAX_ATTACHMENTS = 4


class ChatRequest(BaseModel):
    """Send one message, or regenerate: answer the conversation's unanswered
    last question again without saving a new one. History is never sent — the
    backend loads it."""

    # Omitted → start a new conversation. Given but not found (or not yours) → 404.
    conversation_id: UUID | None = None
    # Stripped, then non-empty. The character cap only stops a pasted megabyte
    # before it reaches the database or the model; whether a message fits the
    # context window is the token-based size check's job (413, app/turns.py). Set
    # above anything that could fit even at 32k context (~23k tokens).
    # Required unless regenerating or sending images, and must be omitted when
    # regenerating. An image-only message is saved with empty content.
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200_000)] | None = None
    # Images uploaded with POST /api/attachments, sent with this message: the
    # caller's, not yet sent with another, at most MAX_ATTACHMENTS (400 otherwise,
    # app/turns.py). The model sees them on this turn (Image Chat §4).
    attachment_ids: list[UUID] = Field(default=[], max_length=MAX_ATTACHMENTS)
    think: bool = False
    # Needs conversation_id. 409 if the last message isn't the user's.
    regenerate: bool = False

    @model_validator(mode="after")
    def _content_or_regenerate(self) -> "ChatRequest":
        if len(set(self.attachment_ids)) != len(self.attachment_ids):
            raise ValueError("attachment_ids has duplicates")
        if self.regenerate:
            if self.conversation_id is None:
                raise ValueError("regenerate needs conversation_id")
            if self.content is not None:
                raise ValueError("regenerate takes no content")
            if self.attachment_ids:
                raise ValueError("regenerate takes no attachment_ids: the question keeps its own")
        elif self.content is None and not self.attachment_ids:
            raise ValueError("content is required unless there are attachment_ids")
        return self


class ChatStarted(BaseModel):
    """The reply is running: follow it at GET /api/jobs/{job_id}/stream."""

    conversation_id: UUID
    job_id: UUID


# --- System ------------------------------------------------------------------


class Health(BaseModel):
    """Per-dependency status: "ok", or a short reason. Returned with 503 when any isn't ok."""

    llm: str
    postgres: str
    qdrant: str


class ModelInfo(BaseModel):
    """What llama-server is serving. Both null if it's down or still loading."""

    name: str | None
    ctx_max: int | None


# --- Attachments -------------------------------------------------------------


class AttachmentOut(BaseModel):
    """An uploaded image. The image itself is at GET /api/attachments/{id}."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    # What's stored, after resizing: PNG or JPEG, whatever was uploaded.
    mime: Literal["image/png", "image/jpeg"]
    width: int
    height: int
    # What the image shows, once described (Image Chat §4); null until then.
    caption: str | None = None
    # What vision_agent found when it looked again: "<question> → <answer>"
    # lines, oldest first (Vision Agent §3); null until it has looked.
    notes: str | None = None


# --- Conversations -----------------------------------------------------------
# from_attributes: built straight from the SQLAlchemy rows, keeping only the
# fields declared here — a column added to models.py never leaks by accident.


class DecisionOut(BaseModel):
    """One saved decision_log row. `decision` stays a plain dict: rows keep the
    form's shape from when they were written, and an old row mustn't fail
    validation and stop its conversation from loading."""

    model_config = ConfigDict(from_attributes=True)

    decision: dict[str, Any]
    latency_ms: int


class ReplyStats(TypedDict, total=False):
    """A reply's stats: what the `done` event carries (app/events.py DoneEvent),
    also saved on the reply. From llama-server's `timings` block; any field can
    be missing if the server didn't report it."""

    finish_reason: str  # "stop" = natural end, "length" = ran out of context
    ctx_used: int  # tokens now occupying the context window (history + reply)
    ctx_max: int  # the server's context size (-c)
    ttft_ms: int  # request start -> first thinking/token chunk
    total_ms: int  # the reply call only; the decision call is decision_ms
    decision_ms: int  # the turn's decision call. Absent if it failed
    prompt_tokens: int  # prompt tokens actually processed (cache hits excluded)
    prompt_per_sec: float
    gen_tokens: int
    gen_per_sec: float
    # Oldest messages left out of the prompt because summarizing failed. Absent
    # when none were.
    dropped_messages: int


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: Literal["user", "assistant"]
    content: str
    model: str | None
    stopped: bool
    truncated: bool
    # On a reply that finished: the `done` event it ended with, so its details
    # survive a reload. Null otherwise.
    stats: ReplyStats | None = None
    created_at: datetime
    # On a user message: its images, without the image itself (GET
    # /api/attachments/{id}). Loaded by GET /api/conversations/{id}.
    attachments: list[AttachmentOut] = []
    # On a reply: the decisions of the turn that wrote it. Not a column, filled in
    # by GET /api/conversations/{id}.
    decisions: list[DecisionOut] = []
    # On a reply: what its turn's tool calls would put on the stage, so the
    # "Open D-2" button survives a reload (app/stage_targets.py). Worked out from
    # `decisions` on load, never saved; a reload only offers, never opens.
    stage_target: dict[str, Any] | None = None


class ConversationSummary(BaseModel):
    """One sidebar entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str | None
    updated_at: datetime
    # The reply job running in this conversation, null when idle. On the list
    # too, for the sidebar's spinner (docs/specs/Monitor.md §14 step 0).
    active_job_id: UUID | None
    # Its finished jobs not yet seen, for the sidebar's unread dot (Monitor
    # §13.1). Counted on the list only; opening a conversation sees them.
    unseen: int = 0


class ConversationDetail(ConversationSummary):
    messages: list[MessageOut]


class EventOut(BaseModel):
    """One event-log row (docs/specs/"Event Log.md" §2). `data` holds the
    event's own fields, which differ by kind (§4)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    at: datetime
    kind: str
    level: Literal["info", "warning", "error"]
    # None only for rows with no owner (?include_unowned=true).
    user_id: UUID | None
    conversation_id: UUID | None
    job_id: UUID | None
    request_id: str | None
    data: dict


class EventPage(BaseModel):
    """Newest first. Pass `next_before` as ?before= for the next page; None on the last."""

    events: list[EventOut]
    next_before: UUID | None


# ---- The Monitor's read endpoints (docs/specs/Monitor.md §9–11) ----


class TurnTool(BaseModel):
    agent: str | None
    name: str | None
    ok: bool
    latency_ms: int


class StageItem(BaseModel):
    """One call within a stage: a model call, a tool call, or one of the reply's events."""

    kind: Literal["llm", "tool", "event"]
    # The llm.call's name, the tool's, or the event's kind.
    name: str
    # When it finished, ms from the job's start.
    end_ms: int
    # How long it took; None where the event doesn't say.
    ms: int | None
    # skipped: a tool call over the per-step limit, not run.
    status: Literal["ok", "error", "skipped"]
    error: str | None
    # The event's own fields: tokens, cache, timings.
    data: dict


class Stage(BaseModel):
    """A decision, an agent's run, the reply, or summarizing (app/stages.py)."""

    n: int
    kind: Literal["decision", "agent", "reply", "summary"]
    # The agent's name; "decision", "chat_reply" or "summarize" otherwise.
    name: str
    start_ms: int
    ms: int
    status: Literal["ok", "error", "running", "cancelled"]
    # Decisions only: what it chose (an agent, "ask_user", or None to answer).
    next_action: str | None
    confidence: float | None
    llm_calls: int
    # Tool calls run; skipped ones are counted apart.
    tool_calls: int
    failed: int
    skipped: int
    items: list[StageItem]


class TurnStage(BaseModel):
    """A stage for the turns list: its bar, and where its calls failed."""

    kind: Literal["decision", "agent", "reply", "summary"]
    name: str
    start_ms: int
    ms: int
    status: Literal["ok", "error", "running", "cancelled"]
    next_action: str | None
    # Tool calls run (skipped ones aren't counted).
    tool_calls: int
    fail_ms: list[int]


class TurnOut(BaseModel):
    """One job in the turns list (GET /api/jobs), newest first."""

    job_id: UUID
    type: str
    conversation_id: UUID | None
    conversation_title: str | None
    # The user message it answered, cut to 300 characters.
    question: str | None
    status: Literal["running", "done", "error", "cancelled"]
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    # False once it finishes, until its owner sees it (Monitor §13.1). A
    # running job is always seen.
    seen: bool
    duration_ms: int | None
    # The agents the orchestrator chose, in order.
    agents: list[str]
    tools: list[TurnTool]
    # The reply call's timings, from its llm.call event.
    ttft_ms: int | None
    gen_per_sec: float | None
    stages: list[TurnStage]


class MarkSeen(BaseModel):
    """POST /api/jobs/seen: which finished jobs to mark seen. Exactly one of
    the three (Monitor §13.1)."""

    # Up to a page of turns at once.
    job_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)] | None = None
    # All of a conversation's: opening it, or its Details.
    conversation_id: UUID | None = None
    # Every unseen job: "Mark all seen". Must be said; an empty body marks nothing.
    all: bool = False

    @model_validator(mode="after")
    def _exactly_one(self) -> "MarkSeen":
        given = (self.job_ids is not None) + (self.conversation_id is not None) + self.all
        if given != 1:
            raise ValueError("give exactly one of job_ids, conversation_id or all")
        return self


class MarkedSeen(BaseModel):
    # How many jobs changed: 0 when they were seen already, or aren't yours.
    marked: int


class TimelineEntry(BaseModel):
    """An event, a step (decision_log row) or a server line."""

    source: Literal["event", "step", "line"]
    at: datetime
    # An event's kind; a step's (decision, agent_decision, tool); a line's logger.
    kind: str
    level: str
    # Steps only.
    latency_ms: int | None
    data: dict


class TimelineOut(BaseModel):
    """GET /api/jobs/{id}/timeline: a turn start to finish, oldest first."""

    job_id: UUID
    type: str
    conversation_id: UUID | None
    request_id: str | None
    status: Literal["running", "done", "error", "cancelled"]
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    entries: list[TimelineEntry]
    stages: list[Stage]


class AgentToolOut(BaseModel):
    name: str
    description: str
    mutating: bool
    provenance: str


class AgentOut(BaseModel):
    """One agent the orchestrator can choose (GET /api/agents)."""

    name: str
    description: str
    # fixed: picks its tool calls in code; model_loop: the model decides each step.
    kind: Literal["fixed", "model_loop"]
    max_steps: int
    tools: list[AgentToolOut]


class ApiTokenOut(BaseModel):
    """One API token, without the token itself (only its hash is stored).
    See docs/specs/"MCP Server.md" §6."""

    id: UUID
    name: str
    # Its first characters ("vgl_3f9c2a71"), to tell tokens apart.
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiTokenCreate(BaseModel):
    """POST /api/tokens. Replaces the user's active tokens with this name."""

    name: str = Field(min_length=1, max_length=100)


class ApiTokenCreated(ApiTokenOut):
    """The new token, shown this once."""

    token: str
    # How many active tokens with this name it replaced (revoked).
    replaced: int


# --- Tasks (docs/specs/Tasks.md §5.1, step 7) ---------------------------------
# The /tasks page's view of app/tasks.py. A task is named by its ref ("T-42"),
# never its id, the same as over MCP.

class ProjectRow(BaseModel):
    id: UUID
    name: str
    archived: bool


class ProjectListRow(ProjectRow):
    # Top-level tasks that are to do or in progress.
    open_tasks: int


class ProjectList(BaseModel):
    projects: list[ProjectListRow]


class ProjectCreate(BaseModel):
    """POST /api/projects."""

    name: str


class ProjectUpdate(BaseModel):
    """PATCH /api/projects/{id}. Only the fields sent change."""

    name: str | None = None
    # true archives it, false restores it.
    archived: bool | None = None


TaskStatus = Literal["todo", "in_progress", "done", "dropped"]
TaskPriority = Literal["low", "normal", "high"]


class TaskRow(BaseModel):
    """One task in a list. A subtask comes straight after its parent."""

    ref: str
    title: str
    status: TaskStatus
    priority: TaskPriority
    # A day, with no time.
    due_date: date | None
    # None for a General task.
    project: str | None
    # The parent's ref, for a subtask.
    parent: str | None
    spec_path: str | None
    spec_section: str | None


class TaskList(BaseModel):
    tasks: list[TaskRow]
    # More tasks matched than `limit`.
    more: bool


class TaskSubtask(BaseModel):
    ref: str
    title: str
    status: TaskStatus


class TaskDetail(TaskRow):
    """Everything on one task, as it is after a create or a change."""

    notes: str
    external_ref: str | None
    subtasks: list[TaskSubtask]
    created_at: datetime
    updated_at: datetime
    done_at: datetime | None
    # After a PATCH: the fields that changed.
    changed: list[str] = []
    # After finishing or dropping a task whose subtasks are still open.
    open_subtasks: list[TaskSubtask] = []


class TaskCreate(BaseModel):
    """POST /api/tasks: one task, added at the end of its level."""

    title: str = Field(min_length=1, max_length=500)
    # A project's name; left out for a General task.
    project: str | None = None
    # A ref, to add a subtask. It takes its parent's project.
    parent: str | None = None
    priority: TaskPriority = "normal"
    due_date: date | None = None
    notes: str = ""


class TaskUpdate(BaseModel):
    """PATCH /api/tasks/{ref}. Only the fields sent change. `project: null`
    makes it a General task; leaving `project` out leaves it alone. `parent`
    works the same way."""

    title: str | None = Field(default=None, min_length=1, max_length=500)
    notes: str | None = None
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    # null removes it.
    due_date: date | None = None
    project: str | None = None
    # A ref, to make it that task's subtask; null makes it top-level again.
    parent: str | None = None
    # A ref to move after, or "top". It stays on its level.
    move_after: str | None = None


class PageCheck(BaseModel):
    """POST /api/pages/check: a page and the tables it may use (docs/specs/Page Format.md).

    Both are loose JSON on purpose: app/pages.py checks them and says what's
    wrong, which a schema here would reject before it could.
    """

    page: Any
    tables: list[Any] = []


class PageCheckResult(BaseModel):
    ok: bool
    # Every problem, each naming the block or table it's in.
    errors: list[str]
