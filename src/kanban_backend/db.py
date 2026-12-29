"""Compat re-export. Canonical connection helpers live in ``kanban_shared.db``."""
from kanban_shared.db import (
    async_client as get_client,
    async_db as get_db,
    get_db_name,
    get_mongo_url,
)

__all__ = ["get_client", "get_db", "get_db_name", "get_mongo_url"]
