"""POST /api/chat — send a message and start the reply as a job.

Omit conversation_id to start a new conversation; `regenerate` answers its
unanswered last question again. HTTP only: the turn itself
(saving, streaming, titles) lives in app/turns.py and runs as a job. Returns
right away with the ids; the client follows the reply at
GET /api/jobs/{job_id}/stream (app/api/jobs.py). Closing that stream doesn't
stop the job: it runs on and saves the reply.
"""

from fastapi import APIRouter, HTTPException, status

from app.auth import CurrentUserId
from app.config import get_settings
from app.jobs import ConversationBusy, start_job
from app.schemas import ChatRequest, ChatStarted
from app.turns import MessageTooLong, NothingToRegenerate, run_turn, start_turn

router = APIRouter(tags=["chat"])


@router.post(
    "/chat",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"description": "conversation_id not found, or not yours"},
        409: {
            "description": "This conversation already has a reply running, or (regenerate) its last message already has a reply"
        },
        413: {"description": "The message can't fit the context window even with the conversation summarized"},
    },
)
async def chat(body: ChatRequest, user_id: CurrentUserId) -> ChatStarted:
    try:
        turn = await start_turn(body, user_id)
    except ConversationBusy:
        raise HTTPException(status.HTTP_409_CONFLICT, "A reply is already running in this conversation") from None
    except NothingToRegenerate:
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to regenerate: the last message already has a reply") from None
    except MessageTooLong:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, "This message is too long for the model's context window."
        ) from None
    start_job(
        turn.job_id,
        user_id=user_id,
        conversation_id=turn.conversation_id,
        body=run_turn(turn),
        deadline_s=get_settings().job_deadline_s,
    )
    return ChatStarted(conversation_id=turn.conversation_id, job_id=turn.job_id)
