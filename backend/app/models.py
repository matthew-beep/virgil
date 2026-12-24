"""Database tables, as SQLAlchemy models. This file is the schema.

Alembic diffs these classes against the live database to generate migrations,
so a change here only reaches Postgres once a migration is generated and applied.

Each phase adds its own tables and columns as a separate migration (jobs in 1b,
summaries and the event log later in 1b, auth in Phase 6).
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    LargeBinary,
    MetaData,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    # Deterministic constraint/index names, so Alembic can find them again when
    # a later migration needs to alter or drop one.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    # Python type -> Postgres type defaults: plain `str` is TEXT (no length
    # limits to pick), and every datetime is TIMESTAMPTZ.
    type_annotation_map = {
        str: Text,
        datetime: DateTime(timezone=True),
    }


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    # No password column — real auth (passkey/TOTP, sessions) is Phase 6.
    username: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Conversation(Base):
    __tablename__ = "conversations"
    # Sidebar query: one user's conversations, most recently active first.
    __table_args__ = (Index(None, "user_id", "updated_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Not automatic: whatever saves a message bumps this in the same transaction.
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # The job writing this conversation's next reply, null when idle. Set and
    # cleared atomically by app/jobs.py, so at most one runs per conversation.
    # use_alter: jobs also points back here, so this FK is added after both tables exist.
    active_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL", use_alter=True)
    )
    # Rolling summary of the messages up to summarized_up_to_id, for the model's
    # prompt only (app/context.py). Null until the conversation first outgrows
    # the prompt cap; the UI always shows every message.
    summary: Mapped[str | None]
    # The last message folded into `summary`. No FK: messages are only ever
    # deleted along with their conversation.
    summarized_up_to_id: Mapped[int | None] = mapped_column(BigInteger)
    last_summarized_at: Mapped[datetime | None]

    # lazy="raise": async code can't load this implicitly on attribute access, so
    # fail loudly instead — load it explicitly with selectinload() when needed.
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        order_by="Message.id",
        lazy="raise",
        # Postgres's ON DELETE CASCADE removes the messages; don't load them first.
        passive_deletes=True,
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        # The system prompt is the backend's, never stored.
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        # Loading a conversation's history in order.
        Index(None, "conversation_id", "id"),
    )

    # Ever-increasing, so it doubles as message order — no relying on timestamps.
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str]
    content: Mapped[str]
    # The model that wrote an assistant reply (llm.get_model_name()); null for user messages.
    model: Mapped[str | None]
    # True when the reply was cut short (stop, disconnect, model error) and
    # `content` is partial. Always false for user messages.
    stopped: Mapped[bool] = mapped_column(server_default=text("false"))
    # True when the reply ran out of room in the context window
    # (finish_reason "length") and `content` is partial. Always false for user messages.
    truncated: Mapped[bool] = mapped_column(server_default=text("false"))
    # On a reply: the stream's `done` event (timings, tokens, context use), for
    # the reply's details after a reload. Null for user messages, replies cut
    # short (they never got a `done`) and replies saved before this column.
    stats: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    conversation: Mapped[Conversation] = relationship(back_populates="messages", lazy="raise")
    attachments: Mapped[list["Attachment"]] = relationship(
        back_populates="message",
        order_by="Attachment.created_at",
        lazy="raise",
        # Postgres's ON DELETE CASCADE removes the attachments; don't load them first.
        passive_deletes=True,
    )


class Attachment(Base):
    """An image attached to a chat message. See docs/specs/"Image Chat.md" §3.

    Uploaded before the message is sent, so `message_id` is null until the
    message that claims it is saved; unclaimed rows are deleted at startup
    (app/attachments.py). Deleting a conversation removes its attachments
    through messages' cascade.
    """

    __tablename__ = "attachments"
    __table_args__ = (
        # Only what llama-server can decode (stb_image: no WebP). Uploads in
        # other formats are converted (app/attachments.py).
        CheckConstraint("mime IN ('image/png', 'image/jpeg')", name="mime"),
        # Loading a message's attachments, and the cascade from messages.
        Index(None, "message_id"),
    )

    # Must stay random (v4), never time-ordered (uuid7): the prompt names an image
    # by the first 8 hex characters of this id (Image Chat §4), which would
    # collide for images uploaded close together if they began with a timestamp.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    # The owner: the serving route checks it before the image is claimed by a message.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    message_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("messages.id", ondelete="CASCADE"))
    # What `image` is, after resizing.
    mime: Mapped[str]
    width: Mapped[int]
    height: Mapped[int]
    # Deferred, with raiseload: most code needs only the columns above and the
    # caption, so the bytes are left out of every SELECT unless a query asks for
    # them (select(Attachment.image), or .options(undefer(Attachment.image))).
    # Reading .image without asking raises instead of loading. See Image Chat §3.1.
    image: Mapped[bytes] = mapped_column(LargeBinary, deferred=True, deferred_raiseload=True)
    # What the image shows, for later turns' prompts (Image Chat §4). Null until
    # app/vision.py's describe_image has run.
    caption: Mapped[str | None]
    # What vision_agent found each time it looked again: "<question> → <answer>"
    # entries, one per line, oldest first, trimmed to the newest ~1,000
    # characters (app/tools/vision.py). Shown after the reference in later
    # prompts, so the same question doesn't need a second look.
    notes: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    message: Mapped[Message | None] = relationship(back_populates="attachments", lazy="raise")


class Job(Base):
    """Work that runs independently of the request that started it.

    See docs/specs/"Job Execution.md" §3. Progress lives in memory (the
    job's log in the registry), not here; this row is the job's final record.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'done', 'error', 'cancelled')", name="status"),
        # Deleting a conversation nulls its jobs' conversation_id; Postgres doesn't
        # index foreign keys on its own, so without this every delete scans jobs.
        Index(None, "conversation_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    # Every query filters by user, and not every job has a conversation.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    # 'chat_reply' for now. Unconstrained, so a new job type needs no migration.
    type: Mapped[str]
    # SET NULL, not CASCADE: a deleted conversation's jobs stay as history.
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(server_default=text("'running'"))
    # Safe to show the user; set when status = 'error'. Detail goes to the log.
    error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
    # When its owner saw the result. A finished job without it is unseen
    # (docs/specs/Monitor.md §13.1); a running one is never unseen.
    seen_at: Mapped[datetime | None]


class DecisionLog(Base):
    """One step a turn took: a decision (the form the model filled in) or a tool
    run. `decision["kind"]` says which; a row without it is a decision.

    See docs/specs/"Agent Loop.md" §3.6. Written as each step happens; the event
    log records what happened, this records the reasoning and the evidence.
    """

    __tablename__ = "decision_log"
    __table_args__ = (
        # Also what makes looking up a job's rows fast.
        UniqueConstraint("job_id", "round"),
        # Deleting a conversation nulls these two; Postgres doesn't index foreign
        # keys on its own, so without these every delete scans this table.
        Index(None, "conversation_id"),
        Index(None, "message_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    # The turn.
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"))
    # The step's order within the turn, counting decisions and tool runs alike.
    round: Mapped[int]
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    # SET NULL, not CASCADE: a deleted conversation's decisions stay as history.
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    # The question this turn answers. Regenerate gives two jobs the same one.
    message_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("messages.id", ondelete="SET NULL"))
    # The whole step as JSON, so changing the form or adding a kind needs no migration.
    decision: Mapped[dict] = mapped_column(JSONB)
    latency_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LogEvent(Base):
    """One thing that happened, for tracing a turn after the fact.

    See docs/specs/"Event Log.md". Append-only and best-effort: app/event_log.py
    writes it a moment after the event, so it's a record, not a source of truth.
    Named LogEvent because app/events.py already holds the SSE event types.
    """

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("level IN ('info', 'warning', 'error')", name="level"),
        Index(None, "job_id"),
        Index(None, "conversation_id"),
        Index(None, "request_id"),
        Index(None, "at"),
        # Finding errors: WHERE level = 'error' ORDER BY at DESC.
        Index(None, "level", "at"),
    )

    # uuid7, made by record_event: time-ordered, so ORDER BY id is time order,
    # and known before the insert. No server default; the app always sets it.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # When it happened, not when the writer inserted it.
    at: Mapped[datetime]
    # 'job.started', 'llm.call', … Unconstrained, so a new kind needs no migration.
    kind: Mapped[str]
    level: Mapped[str]
    # No foreign keys: the row is inserted a moment after the event, and outlives
    # what it describes (a deleted conversation keeps its history here).
    user_id: Mapped[uuid.UUID | None]
    conversation_id: Mapped[uuid.UUID | None]
    job_id: Mapped[uuid.UUID | None]
    # Same id as the log tag and X-Request-ID.
    request_id: Mapped[str | None]
    # The event's own fields (spec §4).
    data: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class SiteIcon(Base):
    """A site's icon, shown next to its citations. Shared by every user: an icon
    is public, and a host only ever reaches here once someone has cited it.

    See app/site_icons.py and docs/specs/agents/"Web Search Agent.md" §6.1. A
    row with no image is a miss (no icon found), kept so we don't ask again
    straight away.
    """

    __tablename__ = "site_icons"

    # Lowercase, without "www." (the same form the frontend asks for).
    host: Mapped[str] = mapped_column(primary_key=True)
    image: Mapped[bytes | None] = mapped_column(LargeBinary)
    content_type: Mapped[str | None]
    # When the image we hold was downloaded.
    fetched_at: Mapped[datetime | None]
    # Until then, answer from this row; after it, try the icon services again.
    check_after: Mapped[datetime]


class ProviderCall(Base):
    """One call to an outside service that costs money or spends a quota, cache
    hits included: the ledger the budget gate counts from.

    Generic on purpose: Monid is the first provider; a hosted LLM or another paid
    API writes here too. What a provider meters goes in `usage`; typed fields a
    provider needs indexed go in a one-to-one extension table keyed by this id,
    not in new columns. See app/provider_calls.py and
    docs/specs/research-sources.md, Milestone 2 §2.
    """

    __tablename__ = "provider_calls"
    __table_args__ = (
        # The budget gate: WHERE provider = ... AND created_at >= <an hour ago>.
        Index(None, "provider", "created_at"),
        # A job's calls, in the Monitor.
        Index(None, "job_id"),
    )

    # uuid7, made by record(): time-ordered, so ORDER BY id is time order.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # 'monid', later 'deepseek', ...
    provider: Mapped[str]
    # The endpoint path, or the model for an LLM.
    endpoint: Mapped[str]
    # sha256 of provider + endpoint + canonical input; also the cache key.
    input_hash: Mapped[str]
    # No foreign key, as in events: the row outlives its job.
    job_id: Mapped[uuid.UUID | None]
    # The service's own id for the call (Monid's runId, an LLM response id).
    external_id: Mapped[str | None]
    # Our outcome, not the provider's: provider_calls.STATUSES. Unconstrained,
    # so a new one needs no migration.
    status: Mapped[str]
    provider_http_status: Mapped[int | None]
    # Stored at call time, so a later price change doesn't rewrite history.
    # Null: the provider didn't say.
    cost_micro_usd: Mapped[int | None] = mapped_column(BigInteger)
    cache_hit: Mapped[bool] = mapped_column(server_default=text("false"))
    # What the provider meters: {"results": 6}; {"input_tokens": ..., ...}.
    usage: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    latency_ms: Mapped[int]
    # Why, when status isn't ok or empty. Short; detail goes to the log.
    error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class FetchCache(Base):
    """A fetcher's raw output for one call, kept until it expires, so asking
    again spends no quota and no time.

    Generic, like provider_calls: Monid writes here first; free fetchers (yt-dlp
    captions later) can too. Shared across users: every source so far returns
    public content. See app/fetch_cache.py and docs/specs/research-sources.md,
    Milestone 2 §3.
    """

    __tablename__ = "fetch_cache"
    __table_args__ = (
        # "Do we have this, from any provider?": by_resource().
        Index(None, "resource_key"),
    )

    # 'monid', later 'ytdlp', ...
    provider: Mapped[str] = mapped_column(primary_key=True)
    # The operation: a Monid endpoint path, or a fetcher's own name for it.
    endpoint: Mapped[str] = mapped_column(primary_key=True)
    # provider_calls.input_hash(): the same key the ledger records.
    input_hash: Mapped[str] = mapped_column(primary_key=True)
    # What was fetched, whoever fetched it: 'youtube:transcript:<video id>'.
    # Set by the tool, which knows the id. Null: no such identity (a search).
    resource_key: Mapped[str | None]
    # The raw output, before any adapter: only this provider's adapter reads it.
    # SQL NULL when empty, not JSON null.
    output: Mapped[dict | list | None] = mapped_column(JSONB(none_as_null=True))
    # The source answered with nothing (a 404, no records). Kept, so a deleted
    # post isn't asked for again until it expires.
    empty: Mapped[bool] = mapped_column(server_default=text("false"))
    # The fetcher's id for the call that filled this row (Monid's runId).
    external_id: Mapped[str | None]
    fetched_at: Mapped[datetime]
    expires_at: Mapped[datetime]


# Tasks (docs/specs/tasks-handoff.md, slice 1).


class Project(Base):
    """An optional umbrella over tasks; chats and jobs join in slice 3. See docs/specs/Projects.md."""

    __tablename__ = "projects"
    __table_args__ = (
        # One "Virgil" per user, however it's capitalised.
        Index("uq_projects_user_id_lower_name", "user_id", text("lower(name)"), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str]
    archived_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Task(Base):
    """One piece of work, shown as T-<number>. Never deleted, only dropped."""

    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("status IN ('todo', 'in_progress', 'done', 'dropped')", name="status"),
        # Named by hand: the convention would call it uq_tasks_user_id.
        UniqueConstraint("user_id", "external_ref", name="uq_tasks_user_id_external_ref"),
        # The list: one user's open tasks, in order.
        Index(None, "user_id", "status", "position"),
        # A task's subtasks.
        Index(None, "parent_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    # The 42 in T-42, numbered by Postgres. Never changes or gets reused.
    number: Mapped[int] = mapped_column(Identity(always=True), unique=True)
    # Null: the task belongs to no project.
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id"))
    # Null: a top-level task. One level deep; app/tasks.py enforces it.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    title: Mapped[str]
    notes: Mapped[str] = mapped_column(server_default=text("''"))
    status: Mapped[str] = mapped_column(server_default=text("'todo'"))
    # 1 low, 2 normal, 3 high. app/tasks.py holds the words and the allowed
    # values, so adding a level needs no migration.
    priority: Mapped[int] = mapped_column(SmallInteger, server_default=text("2"))
    # A day, with no time.
    due_date: Mapped[date | None]
    # Order among tasks with the same parent, across every project, after
    # priority and due date.
    position: Mapped[int]
    spec_path: Mapped[str | None]
    spec_section: Mapped[str | None]
    # Where an import found it ('bugs:B5'), so importing twice adds nothing.
    external_ref: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Not automatic: app/tasks.py bumps it with each change.
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
    done_at: Mapped[datetime | None]


class TaskChange(Base):
    """What one write changed, saved in the same transaction as the write."""

    __tablename__ = "task_changes"
    __table_args__ = (
        # agent: tasks_agent in chat (docs/specs/agents/Tasks Agent.md).
        CheckConstraint("source IN ('mcp', 'web', 'script', 'agent')", name="source"),
        # One task's history, in order.
        Index(None, "task_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    source: Mapped[str]
    # Changed fields only. A new task has an empty `before`.
    before: Mapped[dict] = mapped_column(JSONB)
    after: Mapped[dict] = mapped_column(JSONB)
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class ApiToken(Base):
    """A token a program sends to act as a user, over MCP for now.

    See docs/specs/"MCP Server.md" §6. Made and revoked with
    app/scripts/api_tokens.py; the token is shown once and only its SHA-256 is
    kept, so a leaked database doesn't leak working tokens.
    """

    __tablename__ = "api_tokens"
    __table_args__ = (Index(None, "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    # Removing a user removes their tokens (Users.md §3).
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # What it's for: "MacBook Claude Code".
    name: Mapped[str]
    # The token's first characters ("vgl_3f9c2a71"), to tell tokens apart in a list.
    prefix: Mapped[str]
    # SHA-256 of the whole token, hex. Enough for a long random token: nothing
    # can be guessed back from it.
    token_hash: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Updated at most once a minute, so each call doesn't write.
    last_used_at: Mapped[datetime | None]
    # Set by `revoke`; a revoked token is refused like an unknown one.
    revoked_at: Mapped[datetime | None]


class Diagram(Base):
    """A system design diagram, shown as D-<number>. See docs/specs/Diagrams.md §3.

    Identity only: everything you edit (title, notes, nodes, edges) is in its
    versions, and the latest version is the diagram. Never deleted: archived.
    """

    __tablename__ = "diagrams"
    # Fill number and created_at on insert, so a new diagram can be shown at once.
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    # The 7 in D-7, numbered by Postgres across all users, like tasks.
    number: Mapped[int] = mapped_column(Identity(always=True), unique=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id"))
    archived_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DiagramVersion(Base):
    """One saved state of a diagram: the whole graph, as app/diagrams.py holds it.

    Every create, edit and restore inserts one; nothing updates a row. Its id
    is the version the page polls for.
    """

    __tablename__ = "diagram_versions"
    __table_args__ = (
        CheckConstraint("source IN ('mcp', 'web', 'agent', 'script')", name="source"),
        # One diagram's history, in order; the latest is the diagram.
        Index(None, "diagram_id", "id"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    diagram_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("diagrams.id", ondelete="CASCADE"))
    source: Mapped[str]
    # The batch as sent; null on a create or a restore, which aren't made by ops.
    ops: Mapped[list | None] = mapped_column(JSONB)
    # {"title", "notes", "direction", "nodes": [...], "edges": [...]}
    graph: Mapped[dict] = mapped_column(JSONB)
    at: Mapped[datetime] = mapped_column(server_default=func.now())
