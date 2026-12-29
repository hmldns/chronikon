"""FastAPI app + uvicorn entrypoint.

Run inside the Docker container via the `kanban-backend` console script
declared in pyproject.toml, or directly with ``uvicorn kanban_backend.main:app``.
"""
from __future__ import annotations
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .db import get_client, get_db
from .routes.commands import build_command_router
from .routes.queries import build_query_router
from kanban_shared import MongoAsyncBoardStore, SqliteAsyncBoardStore
from kanban_shared.config import load_config


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize the configured storage backend (MongoDB by default, or SQLite
    when explicitly selected via CHRONIKON_STORAGE=sqlite / CHRONIKON_SQLITE_PATH)."""
    cfg = load_config(allow_local_config=False, default_mode="mongo")
    if cfg.mode == "local":
        store = SqliteAsyncBoardStore(cfg.sqlite_path)
        app.state.store = store
        app.state.client = None
        app.state.db = None
        try:
            yield
        finally:
            await store.close()
    else:
        client = get_client(cfg.mongo_url)
        db = get_db(client, cfg.db_name)
        app.state.client = client
        app.state.db = db
        app.state.store = MongoAsyncBoardStore(db, client=client)
        try:
            yield
        finally:
            client.close()


def create_app() -> FastAPI:
    app = FastAPI(
        title="chronikon backend",
        description="Kanban HTTP API: dashboard read endpoints + composable command (write) endpoints backed by kanban_core.",
        version="0.1.0",
        lifespan=lifespan,
    )
    # The dashboard (frontend container) runs at a different origin
    # (different port). Bind is loopback-only so liberal CORS is safe.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    # One composable surface: the write commands (kanban_core.CommandService)
    # + the read/query routes. Standalone mounts them with default deps (Motor
    # on app.state.db, identity collection, optional KANBAN_API_TOKEN bearer on
    # writes); an embedding host mounts the same routers with its own deps (see
    # kanban_backend.router.build_kanban_router).
    app.include_router(build_command_router())
    app.include_router(build_query_router())

    @app.get("/", include_in_schema=False)
    async def _root():
        return {
            "service": "chronikon backend",
            "version": "0.1.0",
            "api": "/api/boards",
            "dashboard": "served by the frontend container — see compose.yaml",
        }

    return app


app = create_app()


def run() -> None:
    """Console-script entrypoint (`kanban-backend` in pyproject scripts)."""
    port = int(os.environ.get("KANBAN_BACKEND_PORT", "8765"))
    host = os.environ.get("KANBAN_BACKEND_HOST", "0.0.0.0")
    uvicorn.run(
        "kanban_backend.main:app",
        host=host,
        port=port,
        log_level=os.environ.get("KANBAN_LOG_LEVEL", "info"),
    )


if __name__ == "__main__":
    run()
