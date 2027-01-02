"""/api/pages — pages (docs/specs/Page Format.md).

Only the check for now: the /pages/try sandbox sends a page and its tables and
gets back every problem. Nothing is read or saved. The rules are app/pages.py,
which saving will use too.
"""

from fastapi import APIRouter

from app import pages as page_logic
from app.auth import CurrentUserId
from app.schemas import PageCheck, PageCheckResult

router = APIRouter(prefix="/pages", tags=["pages"])


@router.post("/check")
async def check_page(body: PageCheck, user_id: CurrentUserId) -> PageCheckResult:
    """Every problem with a page and its tables, without saving anything."""
    errors = page_logic.check_page(body.page, body.tables)
    return PageCheckResult(ok=not errors, errors=errors)
