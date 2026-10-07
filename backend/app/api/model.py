"""GET /api/model — what llama-server is serving, for display in the UI.

Lets the frontend show the model name and context size without talking to
llama-server itself.
"""

import asyncio

from fastapi import APIRouter

from app import llm
from app.schemas import ModelInfo

router = APIRouter(tags=["model"])


@router.get("/model")
async def model() -> ModelInfo:
    # Either can be None if llama-server is down or still loading — /api/health says why.
    name, ctx_max = await asyncio.gather(llm.get_model_name(), llm.get_context_size())
    return ModelInfo(name=name, ctx_max=ctx_max)
