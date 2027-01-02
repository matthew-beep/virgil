"""Virgil backend entry point.

Run from backend/:  fastapi dev app/main.py   → http://localhost:8000 (docs at /docs)
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from starlette.routing import Route

from app import attachments, db, event_log, jobs, llm, mcp, monitor
from app.tools.github import client as github_client
from app.tools.sources import monid
from app.api import agents, chat, conversations, health, icons, model, playground
from app.api import monitor as monitor_api
# Aliased: app.attachments (storage) and app.api.attachments (routes) share a name.
from app.api import attachments as attachments_api
from app.api import diagrams as diagrams_api
# Aliased: app.events (the SSE event types) and app.jobs (the job machinery)
# share these names.
from app.api import events as events_api
from app.api import jobs as jobs_api
from app.api import pages as pages_api
from app.api import projects as projects_api
from app.api import tasks as tasks_api
from app.api import tokens as tokens_api
from app.config import get_settings
from app.mcp.auth import McpAuth
from app.models import User
from app.request_context import RequestContextMiddleware, setup_logging

# Surfaces our own `virgil.*` loggers alongside uvicorn's, each line tagged with
# its request (and job) id.
setup_logging()
logger = logging.getLogger("virgil.main")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # First, so startup's own lines reach the Monitor's buffer. Also wraps
    # Ctrl+C / SIGTERM so open monitor streams end and shutdown can run.
    monitor.start()
    # No real auth until Phase 6: every request is treated as DEV_USERNAME. Look
    # the user up once here so a missing row (or an unreachable database) stops
    # the backend at startup instead of failing the first request.
    username = get_settings().dev_username
    async with db.get_sessionmaker()() as session:
        user_id = await session.scalar(select(User.id).where(User.username == username))
    if user_id is None:
        raise RuntimeError(
            f"No user '{username}' in the database (DEV_USERNAME). "
            f"Create it from backend/: python -m app.scripts.create_user {username}"
        )
    app.state.dev_user_id = user_id
    logger.info("dev user: %s (%s)", username, user_id)
    # Before anything records: fail_orphaned_jobs can be the first event.
    event_log.start()
    await jobs.fail_orphaned_jobs()
    # Images attached in the composer but never sent (Image Chat §5).
    await attachments.delete_unclaimed()

    # MCP calls are served inside this block (MCP Server.md §3). Stopped before
    # the jobs, so no call is still running when they shut down.
    async with mcp.session_manager.run():
        yield
    # Before closing the pool: cancelled jobs still write how they ended.
    await jobs.shutdown()
    # Close shared HTTP/OpenAI clients after jobs stop using them.
    await llm.close()
    await github_client.close()
    await monid.close()
    # After the jobs, so their last events are queued; before the pool closes,
    # so the writer can still write them.
    await event_log.shutdown()
    # Close pooled connections cleanly so Postgres isn't left holding them.
    await db.get_engine().dispose()
    # Last: puts back uvicorn's signal handlers. Streams already ended on the
    # signal, or uvicorn wouldn't have got this far.
    monitor.shutdown()


app = FastAPI(title="Virgil", lifespan=lifespan)

# Added before CORS, so CORS wraps it and adds its headers to the middleware's own
# 500 too. Preflights, which CORS answers itself, get no id or access line.
app.add_middleware(RequestContextMiddleware)
# The Next.js dev server runs on a different origin (port 3000, or 3001 when another
# project has 3000), so the browser needs CORS permission to call this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3001"],
    allow_methods=["*"],
    allow_headers=["*"],
    # Lets the frontend read the id, e.g. to show it next to an error.
    expose_headers=["X-Request-ID"],
)

# Every route lives under /api. Once deployed, one reverse proxy serves both apps
# from the same origin (/ → Next, /api → FastAPI), so anything outside /api would
# be unreachable. Prefixing here rather than stripping in the proxy keeps dev and
# deployed paths identical. New routers attach to `api`, never directly to `app`.
api = APIRouter(prefix="/api")
api.include_router(agents.router)
api.include_router(attachments_api.router)
api.include_router(chat.router)
api.include_router(conversations.router)
api.include_router(diagrams_api.router)
api.include_router(events_api.router)
api.include_router(health.router)
api.include_router(icons.router)
api.include_router(jobs_api.router)
api.include_router(model.router)
api.include_router(monitor_api.router)
api.include_router(pages_api.router)
api.include_router(playground.router)
api.include_router(projects_api.router)
api.include_router(tasks_api.router)
api.include_router(tokens_api.router)
app.include_router(api)
# The MCP server (MCP Server.md §3). A raw ASGI route rather than a mount, so the
# URL is exactly /api/mcp (a mount only matches /api/mcp/...). FastAPI's
# dependencies don't run for it, so McpAuth does auth's job: it decides who is
# calling from the request's API token (§6).
app.router.routes.append(Route("/api/mcp", endpoint=McpAuth(mcp.asgi_app), methods=["GET", "POST", "DELETE"]))
