"""Layered TOML/env/CLI configuration resolver shared by CLI, MCP, and SDK.

Resolution precedence (highest wins):
  1. Explicit CLI flags / SDK keyword arguments
  2. Environment variables (``CHRONIKON_*``, with ``KANBAN_*`` fallbacks)
  3. Local project config in CWD (``.chronikon.toml`` or ``chronikon.toml``,
     walking up to the nearest ``.git`` boundary; disabled via
     ``allow_local_config=False`` or ``CHRONIKON_NO_LOCAL_CONFIG=1``)
  4. Global user default config (``$XDG_CONFIG_HOME/chronikon/config.toml`` or
     ``~/.config/chronikon/config.toml``)
  5. Safe defaults (never silently switches an existing Mongo deployment to an
     empty SQLite file; raises ``ConfigError`` on ambiguous dual configuration)

Uses only Python stdlib ``tomllib`` — zero extra dependencies.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import os
from pathlib import Path
import tomllib
from typing import Any, Literal

from .sqlite_store import default_sqlite_path

StorageMode = Literal["local", "http", "mongo"]

_LOCAL_FILENAMES = (".chronikon.toml", "chronikon.toml")
_TRUTHY = {"1", "true", "yes", "on"}


class ConfigError(ValueError):
    """Raised on invalid, insecure, or ambiguous storage configuration."""


def global_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".config")
    return base / "chronikon" / "config.toml"


def discover_local_config(cwd: Path | str | None = None) -> Path | None:
    """Search ``cwd`` and parents up to the nearest ``.git`` directory for
    ``.chronikon.toml`` or ``chronikon.toml``."""
    current = Path(cwd).resolve() if cwd is not None else Path.cwd().resolve()
    while True:
        for name in _LOCAL_FILENAMES:
            candidate = current / name
            if candidate.is_file():
                return candidate
        if (current / ".git").exists():
            return None
        parent = current.parent
        if parent == current:
            return None
        current = parent


def _normalize_mode(raw: str | None) -> StorageMode | None:
    if raw is None:
        return None
    val = raw.strip().lower()
    if not val:
        return None
    if val in ("local", "sqlite"):
        return "local"
    if val in ("http", "remote"):
        return "http"
    if val == "mongo":
        return "mongo"
    raise ConfigError(
        f"unsupported mode {raw!r}; expected one of: local, sqlite, http, mongo"
    )


def _read_toml(path: Path, *, is_local_cwd: bool) -> dict[str, Any]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise ConfigError(f"failed to parse config file {path}: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"config file {path} must contain a TOML table")

    http_tbl = data.get("http")
    if is_local_cwd and isinstance(http_tbl, dict) and http_tbl.get("token"):
        raise ConfigError(
            f"refusing inline http.token in local project config {path}; "
            "use http.token_env, http.token_file, or CHRONIKON_API_TOKEN instead"
        )
    if is_local_cwd and data.get("api_token"):
        raise ConfigError(
            f"refusing inline api_token in local project config {path}; "
            "use http.token_env, http.token_file, or CHRONIKON_API_TOKEN instead"
        )
    return data


def _extract_file_fields(data: dict[str, Any], source_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "mode" in data or "storage" in data:
        out["mode"] = _normalize_mode(data.get("mode") or data.get("storage"))
    if "actor" in data and data["actor"] is not None:
        out["actor"] = str(data["actor"])
    if "default_board" in data and data["default_board"] is not None:
        out["default_board"] = str(data["default_board"])
    if "board" in data and data["board"] is not None and "default_board" not in out:
        out["default_board"] = str(data["board"])
    if "public_url" in data and data["public_url"] is not None:
        out["public_url"] = str(data["public_url"])
    if "allowed_boards" in data and data["allowed_boards"] is not None:
        raw_allowed = data["allowed_boards"]
        if not isinstance(raw_allowed, list):
            raise ConfigError("allowed_boards must be a list of board names")
        out["allowed_boards"] = [str(b) for b in raw_allowed]

    local_tbl = data.get("local")
    if isinstance(local_tbl, dict):
        sp = local_tbl.get("sqlite_path") or local_tbl.get("path")
        if sp:
            p = Path(str(sp)).expanduser()
            if not p.is_absolute() and str(sp) != ":memory:":
                p = (source_dir / p).resolve()
            out["sqlite_path"] = str(sp) if str(sp) == ":memory:" else str(p)

    http_tbl = data.get("http")
    if isinstance(http_tbl, dict):
        if http_tbl.get("base_url"):
            out["api_base_url"] = str(http_tbl["base_url"])
        if http_tbl.get("token"):
            out["api_token"] = str(http_tbl["token"])
        elif http_tbl.get("token_env"):
            val = os.environ.get(str(http_tbl["token_env"]))
            if val:
                out["api_token"] = val
        elif http_tbl.get("token_file"):
            tf = Path(str(http_tbl["token_file"])).expanduser()
            if not tf.is_file():
                raise ConfigError(f"configured token_file not found: {tf}")
            out["api_token"] = tf.read_text(encoding="utf-8").strip()

    mongo_tbl = data.get("mongo")
    if isinstance(mongo_tbl, dict):
        if mongo_tbl.get("url"):
            out["mongo_url"] = str(mongo_tbl["url"])
        if mongo_tbl.get("db_name") or mongo_tbl.get("db"):
            out["db_name"] = str(mongo_tbl.get("db_name") or mongo_tbl.get("db"))

    return out


def _env_fields() -> dict[str, Any]:
    out: dict[str, Any] = {}
    raw_mode = os.environ.get("CHRONIKON_MODE") or os.environ.get("CHRONIKON_STORAGE")
    if raw_mode:
        out["mode"] = _normalize_mode(raw_mode)

    sqlite_path = os.environ.get("CHRONIKON_SQLITE_PATH")
    if sqlite_path:
        out["sqlite_path"] = (
            sqlite_path
            if sqlite_path == ":memory:"
            else str(Path(sqlite_path).expanduser())
        )

    api_url = (
        os.environ.get("CHRONIKON_API_BASE_URL")
        or os.environ.get("KANBAN_API_BASE_URL")
    )
    if api_url:
        out["api_base_url"] = api_url

    token = os.environ.get("CHRONIKON_API_TOKEN") or os.environ.get("KANBAN_API_TOKEN")
    token_file = os.environ.get("CHRONIKON_API_TOKEN_FILE")
    if token:
        out["api_token"] = token
    elif token_file:
        tf = Path(token_file).expanduser()
        if not tf.is_file():
            raise ConfigError(f"CHRONIKON_API_TOKEN_FILE not found: {tf}")
        out["api_token"] = tf.read_text(encoding="utf-8").strip()

    mongo_url = os.environ.get("CHRONIKON_MONGO_URL") or os.environ.get("KANBAN_MONGO_URL")
    if mongo_url:
        out["mongo_url"] = mongo_url

    db_name = os.environ.get("CHRONIKON_DB_NAME") or os.environ.get("KANBAN_DB_NAME")
    if db_name:
        out["db_name"] = db_name

    board = os.environ.get("CHRONIKON_BOARD") or os.environ.get("CHRONIKON_DEFAULT_BOARD")
    if board:
        out["default_board"] = board

    actor = os.environ.get("CHRONIKON_ACTOR")
    if actor:
        out["actor"] = actor

    pub = os.environ.get("CHRONIKON_PUBLIC_URL") or os.environ.get("KANBAN_PUBLIC_URL")
    if pub:
        out["public_url"] = pub

    raw_allowed = (
        os.environ.get("CHRONIKON_ALLOWED_BOARDS")
        or os.environ.get("KANBAN_ALLOWED_BOARDS")
    )
    if raw_allowed:
        out["allowed_boards"] = [
            b.strip() for b in raw_allowed.split(",") if b.strip()
        ]

    return out


@dataclass(frozen=True)
class ResolvedConfig:
    """Effective runtime configuration after merging all layers."""

    mode: StorageMode
    sqlite_path: str | None = None
    api_base_url: str | None = None
    api_token: str | None = None
    mongo_url: str | None = None
    db_name: str = "chronikon"
    default_board: str | None = None
    actor: str | None = None
    allowed_boards: tuple[str, ...] | None = None
    public_url: str = "http://localhost:4321"
    sources: tuple[str, ...] = field(default_factory=tuple)


def load_config(
    *,
    cwd: Path | str | None = None,
    config_path: Path | str | None = None,
    allow_local_config: bool = True,
    default_mode: StorageMode | None = None,
    mode: str | None = None,
    sqlite_path: Path | str | None = None,
    api_base_url: str | None = None,
    api_token: str | None = None,
    mongo_url: str | None = None,
    db_name: str | None = None,
    default_board: str | None = None,
    actor: str | None = None,
    allowed_boards: list[str] | tuple[str, ...] | None = None,
    public_url: str | None = None,
) -> ResolvedConfig:
    """Resolve layered configuration: explicit args > env > CWD > global > defaults."""
    merged: dict[str, Any] = {}
    sources: list[str] = []

    no_local_env = os.environ.get("CHRONIKON_NO_LOCAL_CONFIG", "").strip().lower() in _TRUTHY
    effective_allow_local = allow_local_config and not no_local_env

    explicit_cfg = config_path or os.environ.get("CHRONIKON_CONFIG")
    if explicit_cfg:
        p = Path(explicit_cfg).expanduser().resolve()
        if not p.is_file():
            raise ConfigError(f"config file not found: {p}")
        merged.update(_extract_file_fields(_read_toml(p, is_local_cwd=False), p.parent))
        sources.append(f"file:{p}")
    else:
        gpath = global_config_path()
        if gpath.is_file():
            merged.update(
                _extract_file_fields(_read_toml(gpath, is_local_cwd=False), gpath.parent)
            )
            sources.append(f"global:{gpath}")
        if effective_allow_local:
            lpath = discover_local_config(cwd)
            if lpath is not None and lpath.resolve() != gpath.resolve():
                merged.update(
                    _extract_file_fields(_read_toml(lpath, is_local_cwd=True), lpath.parent)
                )
                sources.append(f"local:{lpath}")

    env_vals = _env_fields()
    if env_vals:
        merged.update(env_vals)
        sources.append("env")

    # Detect explicit dual-target ambiguity in env/overrides when mode wasn't given.
    explicit_overrides: dict[str, Any] = {}
    if mode is not None:
        explicit_overrides["mode"] = _normalize_mode(mode)
    if sqlite_path is not None:
        sp = str(sqlite_path)
        explicit_overrides["sqlite_path"] = (
            sp if sp == ":memory:" else str(Path(sp).expanduser())
        )
    if api_base_url is not None:
        explicit_overrides["api_base_url"] = api_base_url
    if api_token is not None:
        explicit_overrides["api_token"] = api_token
    if mongo_url is not None:
        explicit_overrides["mongo_url"] = mongo_url
    if db_name is not None:
        explicit_overrides["db_name"] = db_name
    if default_board is not None:
        explicit_overrides["default_board"] = default_board
    if actor is not None:
        explicit_overrides["actor"] = actor
    if allowed_boards is not None:
        explicit_overrides["allowed_boards"] = list(allowed_boards)
    if public_url is not None:
        explicit_overrides["public_url"] = public_url

    if explicit_overrides:
        merged.update(explicit_overrides)
        sources.append("override")

    # Resolve final mode safely.
    chosen_mode: StorageMode | None = merged.get("mode")
    if chosen_mode is None:
        # Check highest-priority explicit target hints first (overrides -> env -> merged)
        for layer in (explicit_overrides, env_vals, merged):
            targets = [
                t
                for t, key in (
                    ("local", "sqlite_path"),
                    ("http", "api_base_url"),
                    ("mongo", "mongo_url"),
                )
                if layer.get(key)
            ]
            if len(targets) > 1:
                raise ConfigError(
                    f"ambiguous storage configuration: multiple targets set ({', '.join(targets)}) "
                    "without an explicit mode (set mode / CHRONIKON_MODE / --mode)"
                )
            if len(targets) == 1:
                chosen_mode = targets[0]  # type: ignore[assignment]
                break

    if chosen_mode is None:
        if default_mode is not None:
            chosen_mode = default_mode
        else:
            raise ConfigError(
                "no storage mode configured; set mode in ~/.config/chronikon/config.toml "
                "or .chronikon.toml, pass --mode / --sqlite / --api-base-url, or set "
                "CHRONIKON_MODE / CHRONIKON_API_BASE_URL / CHRONIKON_SQLITE_PATH"
            )

    resolved_sqlite = merged.get("sqlite_path")
    if chosen_mode == "local" and not resolved_sqlite:
        resolved_sqlite = str(default_sqlite_path())

    resolved_api = merged.get("api_base_url")
    if chosen_mode == "http" and not resolved_api:
        raise ConfigError(
            "mode is 'http' but no api_base_url is configured "
            "(set http.base_url, CHRONIKON_API_BASE_URL, or --api-base-url)"
        )

    raw_allowed = merged.get("allowed_boards")
    allowed_tuple = tuple(raw_allowed) if raw_allowed is not None else None

    return ResolvedConfig(
        mode=chosen_mode,
        sqlite_path=resolved_sqlite,
        api_base_url=resolved_api,
        api_token=merged.get("api_token"),
        mongo_url=merged.get("mongo_url"),
        db_name=merged.get("db_name") or "chronikon",
        default_board=merged.get("default_board"),
        actor=merged.get("actor"),
        allowed_boards=allowed_tuple,
        public_url=merged.get("public_url") or "http://localhost:4321",
        sources=tuple(sources),
    )


__all__ = [
    "ConfigError",
    "ResolvedConfig",
    "StorageMode",
    "discover_local_config",
    "global_config_path",
    "load_config",
]
