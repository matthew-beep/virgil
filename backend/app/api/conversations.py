"""/api/conversations — list, open, and delete the user's conversations.

Sending a message (which also creates a conversation) is POST /api/chat. Every
query filters by user_id; a conversation that isn't yours is 404, the same as
one that doesn't exist. See docs/specs/"Conversations and Chat.md".
"""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth import CurrentUserId
from app.db import SessionDep
from app.models import Conversation
from app.schemas import ConversationDetail, ConversationSummary

router = APIRouter(prefix="/conversations", tags=["conversations"])

# Listed in the OpenAPI spec so generated clients know these routes can 404.
NOT_FOUND = {status.HTTP_404_NOT_FOUND: {"description": "Conversation not found, or not yours"}}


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
        query = query.options(selectinload(Conversation.messages))
    conversation = await session.scalar(query)
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conversation


@router.get("")
async def list_conversations(session: SessionDep, user_id: CurrentUserId) -> list[ConversationSummary]:
    rows = await session.scalars(
        select(Conversation)
        .where(Conversation.user_id == user_id)
        # id breaks ties so the order is stable.
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return [ConversationSummary.model_validate(row) for row in rows]


@router.get("/{conversation_id}", responses=NOT_FOUND)
async def get_conversation(
    conversation_id: UUID, session: SessionDep, user_id: CurrentUserId
) -> ConversationDetail:
    conversation = await get_owned_conversation(session, conversation_id, user_id, with_messages=True)
    return ConversationDetail.model_validate(conversation)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT, responses=NOT_FOUND)
async def delete_conversation(conversation_id: UUID, session: SessionDep, user_id: CurrentUserId) -> Response:
    # One statement, ownership in the WHERE. Postgres's ON DELETE CASCADE removes
    # the messages.
    result = await session.execute(
        delete(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
    )
    if result.rowcount == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
