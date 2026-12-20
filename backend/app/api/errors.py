"""RequestErrors as HTTP: 404 for something missing, 422 for the rest."""

from fastapi import HTTPException, status

from app.errors import NotFound, RequestError


def http_error(exc: RequestError) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if isinstance(exc, NotFound) else status.HTTP_422_UNPROCESSABLE_CONTENT
    return HTTPException(code, str(exc))
