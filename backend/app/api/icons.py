"""/api/icons/{host}: a cited site's icon, for the Sources list under a reply.

An <img src> asks for it, so it can't send headers: it relies on the same
cookie session every other route will use after Phase 6 (docs/specs/Users.md).
Only hosts this user has cited are served; anything else is 404, the same as a
site with no icon. See app/site_icons.py.
"""

from fastapi import APIRouter, HTTPException, Response, status

from app import site_icons
from app.auth import CurrentUserId

router = APIRouter(prefix="/icons", tags=["icons"])

# The browser keeps an icon a day and a miss an hour, so a reopened conversation
# mostly doesn't ask again. private: it's behind the user's session.
CACHE_ICON = "private, max-age=86400"
CACHE_MISS = "private, max-age=3600"


@router.get(
    "/{host}",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}, "image/x-icon": {}}, "description": "The site's icon"},
        404: {"description": "No icon, or not a host this user has cited"},
    },
)
async def site_icon(host: str, user_id: CurrentUserId) -> Response:
    name = site_icons.normalize(host)
    if name is None or not await site_icons.cited(user_id, name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No icon")
    icon = await site_icons.icon_for(name)
    if icon is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No icon", headers={"Cache-Control": CACHE_MISS})
    return Response(
        icon.image,
        media_type=icon.content_type,
        headers={"Cache-Control": CACHE_ICON, "X-Content-Type-Options": "nosniff"},
    )
