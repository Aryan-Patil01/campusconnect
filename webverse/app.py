"""
webverse/app.py
---------------
CampusConnect FastAPI application (§14, §17.4a).

Start order matters (§11.2C): this process (P1) is started last by the
supervisor, after the indexer, search and ranking processes are ready.

Run for development (do NOT use for production):
    uvicorn webverse.app:app --reload --port 8000
"""

import pathlib
import time

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

import config
from webverse.routers import auth, search, resources, listings, projects, admin

# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------

app = FastAPI(
    title="CampusConnect",
    description="One Search. Every Campus. Endless Connections.",
    version="0.1.0",
)

# Session middleware — signed cookies, 8-hour lifetime (§config.py)
app.add_middleware(
    SessionMiddleware,
    secret_key=config.SECRET_KEY,
    max_age=config.SESSION_MAX_AGE,
    same_site="lax",
    https_only=False,   # set True behind TLS in production
)

# Static files
_STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"
_STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

app.include_router(search.router)       # GET /, /search, /api/search, /api/web
app.include_router(auth.router)         # POST /api/auth/*
app.include_router(resources.router)    # POST /api/resources, GET /api/resources/*
app.include_router(listings.router)     # POST /api/listings, PATCH /api/listings/*
app.include_router(projects.router)     # POST /api/projects, PATCH /api/requests/*
app.include_router(admin.router)        # /api/admin/*

# ---------------------------------------------------------------------------
# Health endpoint (§17.4a)
# ---------------------------------------------------------------------------

_START_TIME = time.time()

# Process-status constants mirror processcore/heartbeat.py SLOT_* names.
# When ProcessCore is wired this will call heartbeat.health_status() instead.
_PROCESS_NAMES = ["supervisor", "web_api", "worker_1", "worker_2",
                  "indexer", "search", "ranking", "external"]


@app.get("/health", tags=["meta"])
async def health():
    """
    Return the live process-status table (§17.4a).

    Shape:
      {
        "uptime_s": 42.3,
        "processes": [
          {"name": "search",  "status": "unknown"},
          ...
        ]
      }

    When ProcessCore heartbeats are wired, "status" will be
    "ok" | "stale" | "dead" | "unknown".
    """
    return {
        "uptime_s": round(time.time() - _START_TIME, 1),
        "processes": [
            {"name": name, "status": "unknown"}
            for name in _PROCESS_NAMES
        ],
    }
