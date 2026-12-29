"""kanban_mcp — per-board MCP server (HTTP client of the kanban API).

Spawned by an MCP client via stdio. Translates tool calls into HTTP requests
against the kanban backend (standalone container, or a host that mounts the
kanban router). Never touches Mongo directly — see ``client.py`` for the wire
surface and ``tools.py`` for the FastMCP tools.
"""
from .client import BoardOperations, KanbanApiClient, KanbanApiError, LocalBoardClient
from .tools import register_tools

__all__ = [
    "BoardOperations",
    "KanbanApiClient",
    "KanbanApiError",
    "LocalBoardClient",
    "register_tools",
]
