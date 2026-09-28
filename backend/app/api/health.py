"""GET /health — is the backend up, and can it reach what it depends on?

Only llama-server for now; Postgres joins this check when it's added.
"""

from fastapi import APIRouter, Response

from app import llm

router = APIRouter()


@router.get("/health")
async def health(response: Response) -> dict[str, str]:
    llm_status = await llm.check_health()
    # 503 lets scripts and uptime checks tell "backend up, model down" apart
    # without parsing the body.
    if llm_status != "ok":
        response.status_code = 503
    return {"llm": llm_status}
