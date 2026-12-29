"""MongoDB connection helpers — sync (pymongo) and async (Motor).

Single source of truth for "how to reach the kanban database". Every app
(MCP, backend, CLI) imports from here.

Resolution order for the connection URL (first hit wins):
  1. ``KANBAN_MONGO_URL`` env var — explicit override, always trusted.
  2. Docker autodiscovery — query running containers for the compose-labeled
     ``mongo`` service that publishes 27017. Project-agnostic (works
     whether the container runs under ``chronikon`` standalone or under
     a parent compose project that ``include:``s it).
  3. Default ``mongodb://127.0.0.1:27017`` — for a host-installed mongod.

DB name comes from ``CHRONIKON_DB_NAME`` / ``KANBAN_DB_NAME`` (default ``chronikon``).
"""
from __future__ import annotations
import os
import shutil
import subprocess
from typing import Any


def _discovered_mongo_url() -> str | None:
    """Find a running compose-managed Mongo container and return its
    loopback host URL.

    Project-agnostic: queries ``docker ps`` for any container labeled as
    the ``mongo`` compose service that publishes port 27017. Works
    whether Mongo runs under ``chronikon`` (standalone) or under any
    parent compose project that ``include:``s it. Returns None if docker
    isn't installed, no matching container is running, or 27017 isn't
    published to a loopback address.
    """
    if shutil.which("docker") is None:
        return None
    try:
        proc = subprocess.run(
            [
                "docker", "ps",
                "--filter", "label=com.docker.compose.service=mongo",
                "--format", "{{.Ports}}",
            ],
            capture_output=True, text=True, timeout=5,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None
    if proc.returncode != 0:
        return None
    import re
    for line in proc.stdout.splitlines():
        # Lines look like: "127.0.0.1:32770->27017/tcp, :::32770->27017/tcp"
        m = re.search(r"(?:127\.0\.0\.1|0\.0\.0\.0):(\d+)->27017", line)
        if m:
            return f"mongodb://127.0.0.1:{m.group(1)}"
    return None


def get_mongo_url() -> str:
    # Read env vars (CHRONIKON_* preferred, KANBAN_* supported for compatibility).
    return (
        os.environ.get("CHRONIKON_MONGO_URL")
        or os.environ.get("KANBAN_MONGO_URL")
        or _discovered_mongo_url()
        or "mongodb://127.0.0.1:27017"
    )


def get_db_name() -> str:
    return (
        os.environ.get("CHRONIKON_DB_NAME")
        or os.environ.get("KANBAN_DB_NAME")
        or "chronikon"
    )


# ─── Sync (pymongo) ──────────────────────────────────────────────────────


def sync_client(url: str | None = None) -> Any:
    """Return a ``pymongo.MongoClient`` connected to the configured URL."""
    from pymongo import MongoClient
    return MongoClient(
        url or get_mongo_url(),
        uuidRepresentation="standard",
        tz_aware=True,
    )


def sync_db(client: Any | None = None, db_name: str | None = None) -> Any:
    """Return a pymongo Database object."""
    return (client or sync_client())[db_name or get_db_name()]


def sync_collection(db: Any, collection: str) -> Any:
    """Return a pymongo Collection from a Database object."""
    return db[collection]


# ─── Async (Motor) ───────────────────────────────────────────────────────


def async_client(url: str | None = None) -> Any:
    """Return a ``motor.AsyncIOMotorClient``. Connection is lazy — first
    I/O triggers the actual TCP connect.

    The client binds to the asyncio loop that's current when its first
    awaitable is awaited. Callers that need to spawn Motor inside a
    specific loop should defer this call to that loop (the MCP server does
    this via a factory closure in repository.AsyncRepository)."""
    from motor.motor_asyncio import AsyncIOMotorClient
    return AsyncIOMotorClient(
        url or get_mongo_url(),
        tz_aware=True,
        uuidRepresentation="standard",
    )


def async_db(client: Any | None = None, db_name: str | None = None) -> Any:
    """Return a Motor Database object."""
    return (client or async_client())[db_name or get_db_name()]


def async_collection(db: Any, collection: str) -> Any:
    """Return a Motor Collection from a Database object."""
    return db[collection]
