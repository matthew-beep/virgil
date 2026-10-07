"""GET /api/model — what llama-server is serving, for display in the UI.

Lets the frontend show the model name and context size without talking to
llama-server itself.
"""

import asyncio

from fastapi import APIRouter

from app import llm

router = APIRouter(tags=["model"])


@router.get("/model")
async def model() -> dict[str, str | int | None]:
    # Either can be None if llama-server is down or still loading — /api/health says why.
    name, ctx_max = await asyncio.gather(llm.get_model_name(), llm.get_context_size())
    return {"name": name, "ctx_max": ctx_max}
