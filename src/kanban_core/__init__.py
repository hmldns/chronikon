"""kanban_core — the single source of application command & query logic.

``CommandService`` (async-only) owns every write: schema validation,
``dedupe_on`` idempotency, FSM enforcement, atomic card-number allocation,
actor stamping, and repeatable historical imports. ``QueryService`` owns
shared reads, board discovery, filtering/search, handle resolution, and
board-level access enforcement.

Both sit ABOVE ``kanban_shared`` (pure models + storage protocols) and BELOW
every consumer surface: the composable FastAPI routers, the Python SDK, the
CLI, and the MCP server.
"""
from .commands import (
    CardNotFoundError,
    CommandError,
    CommandService,
    FieldValidationError,
    InvalidStatusError,
    PermissionDeniedError,
    TransitionNotAllowedError,
    UnknownFieldError,
)
from .queries import BoardAccessFn, QueryService
from .schemas import CardResult, build_model_from_schema, status_literal

__all__ = [
    # services
    "CommandService",
    "QueryService",
    "BoardAccessFn",
    # result DTO
    "CardResult",
    # errors
    "CommandError",
    "FieldValidationError",
    "UnknownFieldError",
    "InvalidStatusError",
    "TransitionNotAllowedError",
    "CardNotFoundError",
    "PermissionDeniedError",
    # schema utilities
    "build_model_from_schema",
    "status_literal",
]
