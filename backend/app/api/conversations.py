"""/api/conversations — list, open, and delete the user's conversations.

Sending a message (which also creates a conversation) is POST /api/chat. Every
query filters by user_id; a conversation that isn't yours is 404, the same as
one that doesn't exist. See docs/specs/"Conversations and Chat.md".
"""

from collections.abc import Iterable
from itertools import pairwise
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth import CurrentUserId
from app.db import SessionDep
from app.event_log import record_event
from app.models import Conversation, DecisionLog, Job, Message
from app.observability import UNSEEN
from app.schemas import ConversationDetail, ConversationSummary, DecisionOut, MessageOut
from app.stage_targets import stage_target

router = APIRouter(prefix="/conversations", tags=["conversations"])

# Listed in the OpenAPI spec so generated clients know these routes can 404.
NOT_FOUND = {status.HTTP_404_NOT_FOUND: {"description": "Conversation not found, or not yours"}}


def parse_conversation_id(conversation_id: str) -> UUID:
    """The path id as a UUID. An id that isn't one names no conversation: 404,
    not FastAPI's 422, so the client shows not-found instead of a load error.
    """
    try:
        return UUID(conversation_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found") from None


# Reads the {conversation_id} path segment: the dependency's parameter has its name.
ConversationIdPath = Annotated[UUID, Depends(parse_conversation_id)]


async def get_owned_conversation(
    session: AsyncSession,
    conversation_id: UUID,
    user_id: UUID,
    *,
    with_messages: bool = False,
) -> Conversation:
    """The conversation if it exists and belongs to user_id, otherwise 404.

    The one place the ownership check lives — POST /api/chat uses it too.
    """
    query = select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
    if with_messages:
        # messages is lazy="raise": load it here, in one extra query, or not at all.
        # Their attachments in one more; `image` is deferred, so never the bytes.
        query = query.options(selectinload(Conversation.messages).selectinload(Message.attachments))
    conversation = await session.scalar(query)
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conversation


@router.get("")
async def list_conversations(session: SessionDep, user_id: CurrentUserId) -> list[ConversationSummary]:
    unseen = (
        select(func.count())
        .where(Job.conversation_id == Conversation.id, UNSEEN)
        .correlate(Conversation)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(Conversation, unseen)
        .where(Conversation.user_id == user_id)
        # id breaks ties so the order is stable.
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return [
        ConversationSummary.model_validate(row).model_copy(update={"unseen": count}) for row, count in rows
    ]


@router.get("/{conversation_id}", responses=NOT_FOUND)
async def get_conversation(
    conversation_id: ConversationIdPath, session: SessionDep, user_id: CurrentUserId
) -> ConversationDetail:
    conversation = await get_owned_conversation(session, conversation_id, user_id, with_messages=True)
    detail = ConversationDetail.model_validate(conversation)
    rows = await session.scalars(
        select(DecisionLog)
        .where(DecisionLog.conversation_id == conversation_id, DecisionLog.message_id.is_not(None))
        .order_by(DecisionLog.created_at, DecisionLog.round)
    )
    _attach_decisions(detail.messages, rows)
    return detail


def _attach_decisions(messages: list[MessageOut], rows: Iterable[DecisionLog]) -> None:
    """Give each reply the decisions of the turn behind it. `rows` is oldest first.

    A row points at the question, so a reply takes the rows of the message before
    it. A regenerated question has rows from several turns: its reply came from
    the newest, so the older ones are left out. They stay in the table.
    """
    by_question: dict[int, list[DecisionLog]] = {}
    for row in rows:
        by_question.setdefault(row.message_id, []).append(row)

    for question, reply in pairwise(messages):
        turn = by_question.get(question.id)
        if turn and reply.role == "assistant":
            newest_job = turn[-1].job_id
            reply.decisions = [DecisionOut.model_validate(row) for row in turn if row.job_id == newest_job]
            reply.stage_target = stage_target(d.decision for d in reply.decisions)


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**NOT_FOUND, status.HTTP_409_CONFLICT: {"description": "A reply is running in this conversation"}},
)
async def delete_conversation(conversation_id: ConversationIdPath, session: SessionDep, user_id: CurrentUserId) -> Response:
    # One statement, ownership in the WHERE, and only while no reply is running:
    # a running reply would go on to save into the deleted conversation. Stop it
    # first. Postgres's ON DELETE CASCADE removes the messages.
    result = await session.execute(
        delete(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.active_job_id.is_(None),
        )
    )
    if result.rowcount == 0:
        # Not deleted: either it isn't there (or isn't yours), or it's busy.
        await get_owned_conversation(session, conversation_id, user_id)
        record_event("conversation.delete_refused", "warning", user_id=user_id, conversation_id=conversation_id, status=409)
        raise HTTPException(status.HTTP_409_CONFLICT, "A reply is running in this conversation. Stop it first.")
    await session.commit()
    record_event("conversation.deleted", user_id=user_id, conversation_id=conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
