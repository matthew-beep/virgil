"""Virgil backend entry point.

Run from backend/:  fastapi dev app/main.py   → http://localhost:8000 (docs at /docs)
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import chat, health, model

# Surfaces our own `virgil.*` loggers (e.g. per-request timing) alongside uvicorn's.
logging.basicConfig(level=logging.INFO, format="%(levelname)-8s %(name)s  %(message)s")

app = FastAPI(title="Virgil")

# The Next.js dev server runs on a different origin (port 3000), so the browser
# needs CORS permission to call this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router)
app.include_router(health.router)
app.include_router(model.router)
