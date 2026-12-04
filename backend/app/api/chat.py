"""POST /api/chat — send a message and start the reply as a job.

Omit conversation_id to start a new conversation; `regenerate` answers its
unanswered last question again. HTTP only: the turn itself
(saving, streaming, titles) lives in app/turns.py and runs as a job. Returns
right away with the ids; the client follows the reply at
GET /api/jobs/{job_id}/stream (app/api/jobs.py). Closing that stream doesn't
stop the job: it runs on and saves the reply.
"""

from fastapi import APIRouter, HTTPException, status

from app.attachments import AttachmentsUnavailable
from app.auth import CurrentUserId
from app.config import get_settings
from app.event_log import record_event
from app.jobs import ConversationBusy, start_job
from app.schemas import ChatRequest, ChatStarted
from app.turns import JOB_TYPE, MessageTooLong, NothingToRegenerate, run_turn, start_turn

router = APIRouter(tags=["chat"])


@router.post(
    "/chat",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "An attachment id isn't yours, doesn't exist, or was already sent"},
        404: {"description": "conversation_id not found, or not yours"},
        409: {
            "description": "This conversation already has a reply running, or (regenerate) its last message already has a reply"
        },
        413: {"description": "The message can't fit the context window even with the conversation summarized"},
    },
)
async def chat(body: ChatRequest, user_id: CurrentUserId) -> ChatStarted:
    ids = {"user_id": user_id, "conversation_id": body.conversation_id}
    try:
        turn = await start_turn(body, user_id)
    except ConversationBusy:
        record_event("chat.rejected", "warning", **ids, status=409, reason="busy")
        raise HTTPException(status.HTTP_409_CONFLICT, "A reply is already running in this conversation") from None
    except NothingToRegenerate:
        record_event("chat.rejected", "warning", **ids, status=409, reason="nothing to regenerate")
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to regenerate: the last message already has a reply") from None
    except AttachmentsUnavailable:
        record_event("chat.rejected", "warning", **ids, status=400, reason="attachments unavailable")
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "An attached image isn't available: it may have been sent already. Attach it again."
        ) from None
    except MessageTooLong as exc:
        record_event("chat.rejected", "warning", **ids, status=413, reason="too long", tokens=exc.tokens, limit=round(exc.limit))
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, "This message is too long for the model's context window."
        ) from None
    except HTTPException as exc:
        # get_owned_conversation's 404: not found, or not yours.
        record_event("chat.rejected", "warning", **ids, status=exc.status_code, reason=str(exc.detail))
        raise
    start_job(
        turn.job_id,
        type=JOB_TYPE,
        user_id=user_id,
        conversation_id=turn.conversation_id,
        body=run_turn(turn),
        deadline_s=get_settings().job_deadline_s,
    )
    return ChatStarted(conversation_id=turn.conversation_id, job_id=turn.job_id)
