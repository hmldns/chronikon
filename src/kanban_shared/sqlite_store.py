"""SQLite storage adapter implementing ``SyncBoardStore`` / ``AsyncBoardStore``.

Built purely on Python's stdlib ``sqlite3`` (zero native third-party wheel
dependencies — works cleanly on ARM64 Linux and offline environments).

Design invariants:
  - Multiple independent boards share one private database file outside any
    source checkout (parent dir created ``0700``, DB file ``0600`` on POSIX).
  - WAL journal mode + ``synchronous=FULL`` + ``busy_timeout=5000`` +
    ``foreign_keys=ON``.
  - Explicit ``BEGIN IMMEDIATE`` write transactions with bounded jittered retry
    on ``SQLITE_BUSY`` / locked errors, plus per-event-loop ``asyncio.Lock``
    for async callers — safe under concurrent coroutines, threads, and OS
    processes.
  - Versioned schema migrations tracked in ``schema_migrations``.
  - Fixed-width UTC ISO-8601 timestamps + monotonic ``seq`` primary key so
    ``ORDER BY ts ASC, seq ASC`` gives deterministic replay even when multiple
    events share identical timestamps.
"""
from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import sqlite3
import stat
import threading
import time
from typing import Iterable

from .aggregation import fold
from .card_state import CardState
from .events import CardCreated, _EventBase, event_to_doc, parse_event
from .meta import BoardMeta, parse_meta
from .repository import BoardNotInitialized, CardNotFound, _fold_event_docs, _fold_one_card
from .storage import BoardSummaryRecord, format_card_number

_BUSY_RETRIES = 40
_BUSY_BASE_SLEEP = 0.005
_BUSY_MAX_SLEEP = 0.15


def default_sqlite_path() -> Path:
    """Default private SQLite database path outside any repo checkout."""
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return base / "chronikon" / "chronikon.db"


def _iso_utc(dt: datetime) -> str:
    """Normalize any datetime into fixed-width UTC ISO-8601 for lexical ordering."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _is_locked_error(exc: sqlite3.OperationalError) -> bool:
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


def _migrate_v1(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS boards (
            name TEXT PRIMARY KEY,
            version INTEGER NOT NULL,
            meta_json TEXT NOT NULL,
            registered_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS counters (
            board_name TEXT PRIMARY KEY,
            namespace TEXT NOT NULL,
            current INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (board_name) REFERENCES boards(name) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            board_name TEXT NOT NULL,
            card_id TEXT NOT NULL,
            card_number TEXT,
            event_id TEXT NOT NULL UNIQUE,
            type TEXT NOT NULL,
            ts TEXT NOT NULL,
            actor TEXT,
            payload_json TEXT NOT NULL,
            FOREIGN KEY (board_name) REFERENCES boards(name) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_events_board_card_ts_seq
            ON events(board_name, card_id, ts, seq);

        CREATE INDEX IF NOT EXISTS idx_events_board_card_number
            ON events(board_name, card_number)
            WHERE card_number IS NOT NULL;

        CREATE INDEX IF NOT EXISTS idx_events_board_ts_seq
            ON events(board_name, ts, seq);
        """
    )


_MIGRATIONS: list[tuple[int, object]] = [
    (1, _migrate_v1),
]


def _ensure_private_paths(path_str: str) -> None:
    if path_str == ":memory:" or path_str.startswith("file::memory:"):
        return
    p = Path(path_str).expanduser()
    parent = p.parent
    if not parent.exists():
        parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        try:
            os.chmod(parent, 0o700)
        except OSError:
            pass


def _harden_db_file(path_str: str) -> None:
    if path_str == ":memory:" or path_str.startswith("file::memory:"):
        return
    p = Path(path_str).expanduser()
    if p.exists() and os.name == "posix":
        mode = stat.S_IMODE(p.stat().st_mode)
        if mode & 0o077:
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass


class SqliteSyncBoardRepository:
    """Sync per-board repository backed by :class:`SqliteSyncBoardStore`."""

    def __init__(self, store: "SqliteSyncBoardStore", board_name: str) -> None:
        self._store = store
        self._board_name = board_name

    @property
    def board_name(self) -> str:
        return self._board_name

    @contextmanager
    def write_transaction(self):
        with self._store.write_transaction():
            yield

    def get_meta(self) -> BoardMeta:
        with self._store._lock:
            row = self._store._conn.execute(
                "SELECT meta_json FROM boards WHERE name = ?",
                (self._board_name,),
            ).fetchone()
        if row is None:
            raise BoardNotInitialized(
                f"board {self._board_name!r} has no registered schema; "
                f"provision the board or run `chronikon schema register` first"
            )
        return parse_meta(json.loads(row[0]))

    def upsert_meta(self, meta: BoardMeta) -> None:
        if meta.name != self._board_name:
            meta = meta.model_copy(update={"name": self._board_name})
        payload = json.dumps(meta.model_dump(by_alias=True, mode="json"))
        reg_at = _iso_utc(meta.registered_at)
        with self.write_transaction():
            self._store._conn.execute(
                """
                INSERT INTO boards (name, version, meta_json, registered_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    version = excluded.version,
                    meta_json = excluded.meta_json,
                    registered_at = excluded.registered_at
                """,
                (self._board_name, meta.version, payload, reg_at),
            )

    def _insert_event_row(self, event: _EventBase) -> None:
        doc = event_to_doc(event)
        card_number = event.card_number if isinstance(event, CardCreated) else None
        self._store._conn.execute(
            """
            INSERT INTO events (
                board_name, card_id, card_number, event_id, type, ts, actor, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                self._board_name,
                event.card_id,
                card_number,
                event.event_id,
                doc["type"],
                _iso_utc(event.ts),
                event.actor,
                json.dumps(doc),
            ),
        )

    def append_event(self, event: _EventBase) -> None:
        with self.write_transaction():
            self._insert_event_row(event)

    def append_events(self, events: Iterable[_EventBase]) -> None:
        batch = list(events)
        if not batch:
            return
        with self.write_transaction():
            for ev in batch:
                self._insert_event_row(ev)

    def get_card_events(self, card_id: str) -> list[_EventBase]:
        with self._store._lock:
            rows = self._store._conn.execute(
                """
                SELECT payload_json FROM events
                WHERE board_name = ? AND card_id = ?
                ORDER BY ts ASC, seq ASC
                """,
                (self._board_name, card_id),
            ).fetchall()
        return [parse_event(json.loads(r[0])) for r in rows]

    def list_events(
        self,
        *,
        card_id: str | None = None,
        limit: int | None = None,
    ) -> list[_EventBase]:
        sql = "SELECT payload_json FROM events WHERE board_name = ?"
        params: list[object] = [self._board_name]
        if card_id is not None:
            sql += " AND card_id = ?"
            params.append(card_id)
        sql += " ORDER BY ts ASC, seq ASC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._store._lock:
            rows = self._store._conn.execute(sql, params).fetchall()
        return [parse_event(json.loads(r[0])) for r in rows]

    def get_card_state(self, card_id: str) -> CardState:
        with self._store._lock:
            rows = self._store._conn.execute(
                """
                SELECT payload_json FROM events
                WHERE board_name = ? AND card_id = ?
                ORDER BY ts ASC, seq ASC
                """,
                (self._board_name, card_id),
            ).fetchall()
        return _fold_one_card((json.loads(r[0]) for r in rows), card_id)

    def resolve_card_id(self, handle: str) -> str | None:
        with self._store._lock:
            row = self._store._conn.execute(
                """
                SELECT card_id FROM events
                WHERE board_name = ? AND card_id = ?
                LIMIT 1
                """,
                (self._board_name, handle),
            ).fetchone()
            if row is not None:
                return str(row[0])
            row = self._store._conn.execute(
                """
                SELECT card_id FROM events
                WHERE board_name = ? AND type = 'created' AND card_number = ?
                LIMIT 1
                """,
                (self._board_name, handle),
            ).fetchone()
            if row is not None:
                return str(row[0])
        return None

    def list_all_card_states(self) -> list[CardState]:
        with self._store._lock:
            rows = self._store._conn.execute(
                """
                SELECT payload_json FROM events
                WHERE board_name = ?
                ORDER BY ts ASC, seq ASC
                """,
                (self._board_name,),
            ).fetchall()
        return _fold_event_docs(json.loads(r[0]) for r in rows)

    def allocate_card_number(self, namespace: str, padding: int = 3) -> str:
        with self.write_transaction():
            self._store._conn.execute(
                """
                INSERT INTO counters (board_name, namespace, current)
                VALUES (?, ?, 1)
                ON CONFLICT(board_name) DO UPDATE SET
                    current = counters.current + 1,
                    namespace = excluded.namespace
                """,
                (self._board_name, namespace),
            )
            row = self._store._conn.execute(
                "SELECT current FROM counters WHERE board_name = ?",
                (self._board_name,),
            ).fetchone()
            assert row is not None
            seq = int(row[0])
        return format_card_number(namespace, seq, padding)

    def ensure_counter_at_least(self, namespace: str, minimum: int) -> int:
        floor = max(0, int(minimum))
        with self.write_transaction():
            self._store._conn.execute(
                """
                INSERT INTO counters (board_name, namespace, current)
                VALUES (?, ?, ?)
                ON CONFLICT(board_name) DO UPDATE SET
                    current = CASE
                        WHEN counters.current < excluded.current THEN excluded.current
                        ELSE counters.current
                    END,
                    namespace = excluded.namespace
                """,
                (self._board_name, namespace, floor),
            )
            row = self._store._conn.execute(
                "SELECT current FROM counters WHERE board_name = ?",
                (self._board_name,),
            ).fetchone()
            assert row is not None
            return int(row[0])


class SqliteSyncBoardStore:
    """Sync multi-board SQLite store implementing ``SyncBoardStore``."""

    def __init__(self, path: str | Path | None = None) -> None:
        raw = str(path) if path is not None else str(default_sqlite_path())
        self.path: str = raw
        _ensure_private_paths(raw)
        db_target = (
            raw
            if (raw == ":memory:" or raw.startswith("file::memory:"))
            else str(Path(raw).expanduser())
        )
        self._lock = threading.RLock()
        self._tx_depth = 0
        self._conn = sqlite3.connect(
            db_target,
            timeout=5.0,
            isolation_level=None,  # explicit BEGIN IMMEDIATE / COMMIT / ROLLBACK
            check_same_thread=False,
        )
        self._configure_and_migrate()
        _harden_db_file(raw)

    def _configure_and_migrate(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            if self.path != ":memory:" and not self.path.startswith("file::memory:"):
                self._conn.execute("PRAGMA journal_mode = WAL")
                self._conn.execute("PRAGMA synchronous = FULL")

        # Run migrations inside a write transaction (busy-retry safe for
        # concurrent processes opening the DB for the first time).
        with self.write_transaction():
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
            applied = {
                int(r[0])
                for r in self._conn.execute(
                    "SELECT version FROM schema_migrations"
                ).fetchall()
            }
            for version, fn in _MIGRATIONS:
                if version in applied:
                    continue
                # executescript issues an implicit COMMIT in sqlite3; run statements
                # explicitly inside the current transaction instead.
                if version == 1:
                    for stmt in (
                        """CREATE TABLE IF NOT EXISTS boards (
                            name TEXT PRIMARY KEY,
                            version INTEGER NOT NULL,
                            meta_json TEXT NOT NULL,
                            registered_at TEXT NOT NULL
                        )""",
                        """CREATE TABLE IF NOT EXISTS counters (
                            board_name TEXT PRIMARY KEY,
                            namespace TEXT NOT NULL,
                            current INTEGER NOT NULL DEFAULT 0,
                            FOREIGN KEY (board_name) REFERENCES boards(name) ON DELETE CASCADE
                        )""",
                        """CREATE TABLE IF NOT EXISTS events (
                            seq INTEGER PRIMARY KEY AUTOINCREMENT,
                            board_name TEXT NOT NULL,
                            card_id TEXT NOT NULL,
                            card_number TEXT,
                            event_id TEXT NOT NULL UNIQUE,
                            type TEXT NOT NULL,
                            ts TEXT NOT NULL,
                            actor TEXT,
                            payload_json TEXT NOT NULL,
                            FOREIGN KEY (board_name) REFERENCES boards(name) ON DELETE CASCADE
                        )""",
                        """CREATE INDEX IF NOT EXISTS idx_events_board_card_ts_seq
                            ON events(board_name, card_id, ts, seq)""",
                        """CREATE INDEX IF NOT EXISTS idx_events_board_card_number
                            ON events(board_name, card_number)
                            WHERE card_number IS NOT NULL""",
                        """CREATE INDEX IF NOT EXISTS idx_events_board_ts_seq
                            ON events(board_name, ts, seq)""",
                    ):
                        self._conn.execute(stmt)
                else:
                    fn(self._conn)  # type: ignore[operator]
                self._conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (version, _iso_utc(datetime.now(timezone.utc))),
                )

    @property
    def schema_version(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
            ).fetchone()
            return int(row[0]) if row else 0

    def _begin_immediate_with_retry(self) -> None:
        delay = _BUSY_BASE_SLEEP
        for attempt in range(_BUSY_RETRIES):
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                return
            except sqlite3.OperationalError as exc:
                if not _is_locked_error(exc) or attempt == _BUSY_RETRIES - 1:
                    raise
                time.sleep(delay + random.uniform(0, delay))
                delay = min(delay * 1.5, _BUSY_MAX_SLEEP)

    @contextmanager
    def write_transaction(self):
        with self._lock:
            if self._tx_depth > 0:
                self._tx_depth += 1
                try:
                    yield
                finally:
                    self._tx_depth -= 1
                return

            self._begin_immediate_with_retry()
            self._tx_depth = 1
            try:
                yield
            except BaseException:
                self._tx_depth = 0
                try:
                    self._conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            else:
                self._tx_depth = 0
                self._conn.execute("COMMIT")

    def board(self, name: str) -> SqliteSyncBoardRepository:
        return SqliteSyncBoardRepository(self, name)

    def board_exists(self, board: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM boards WHERE name = ? LIMIT 1", (board,)
            ).fetchone()
            return row is not None

    def list_boards(self) -> list[BoardSummaryRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    b.meta_json,
                    COUNT(e.seq) AS event_count,
                    COUNT(DISTINCT e.card_id) AS card_count
                FROM boards b
                LEFT JOIN events e ON e.board_name = b.name
                GROUP BY b.name
                ORDER BY b.name ASC
                """
            ).fetchall()
        out: list[BoardSummaryRecord] = []
        for meta_json, event_count, card_count in rows:
            meta = parse_meta(json.loads(meta_json))
            out.append(
                BoardSummaryRecord(
                    name=meta.name,
                    version=meta.version,
                    card_count=int(card_count or 0),
                    event_count=int(event_count or 0),
                    statuses=meta.statuses,
                    preview_fields=meta.preview_fields,
                    registered_at=meta.registered_at,
                )
            )
        return out

    def provision_board(
        self, meta: BoardMeta, *, counter_floor: int = 0
    ) -> BoardMeta:
        with self.write_transaction():
            repo = self.board(meta.name)
            repo.upsert_meta(meta)
            repo.ensure_counter_at_least(meta.card_number_prefix, counter_floor)
        return meta

    def close(self) -> None:
        with self._lock:
            self._conn.close()


# ─── Async SQLite wrapper (zero extra dependencies) ──────────────────────


class SqliteAsyncBoardRepository:
    """Async wrapper over :class:`SqliteSyncBoardRepository` implementing
    ``AsyncBoardRepository``."""

    def __init__(
        self, store: "SqliteAsyncBoardStore", sync_repo: SqliteSyncBoardRepository
    ) -> None:
        self._store = store
        self._sync = sync_repo

    @property
    def board_name(self) -> str:
        return self._sync.board_name

    @asynccontextmanager
    async def write_transaction(self):
        async with self._store.write_transaction():
            yield

    async def get_meta(self) -> BoardMeta:
        return self._sync.get_meta()

    async def upsert_meta(self, meta: BoardMeta) -> None:
        async with self.write_transaction():
            self._sync.upsert_meta(meta)

    async def append_event(self, event: _EventBase) -> None:
        async with self.write_transaction():
            self._sync.append_event(event)

    async def append_events(self, events: Iterable[_EventBase]) -> None:
        async with self.write_transaction():
            self._sync.append_events(events)

    async def get_card_events(self, card_id: str) -> list[_EventBase]:
        return self._sync.get_card_events(card_id)

    async def list_events(
        self,
        *,
        card_id: str | None = None,
        limit: int | None = None,
    ) -> list[_EventBase]:
        return self._sync.list_events(card_id=card_id, limit=limit)

    async def get_card_state(self, card_id: str) -> CardState:
        return self._sync.get_card_state(card_id)

    async def resolve_card_id(self, handle: str) -> str | None:
        return self._sync.resolve_card_id(handle)

    async def list_all_card_states(self) -> list[CardState]:
        return self._sync.list_all_card_states()

    async def allocate_card_number(self, namespace: str, padding: int = 3) -> str:
        async with self.write_transaction():
            return self._sync.allocate_card_number(namespace, padding=padding)

    async def ensure_counter_at_least(self, namespace: str, minimum: int) -> int:
        async with self.write_transaction():
            return self._sync.ensure_counter_at_least(namespace, minimum)


class SqliteAsyncBoardStore:
    """Async multi-board SQLite store implementing ``AsyncBoardStore``.

    Serializes async write transactions per running event loop via an
    ``asyncio.Lock`` (preventing coroutine interleaving inside a single
    ``BEGIN IMMEDIATE`` transaction) while the underlying
    :class:`SqliteSyncBoardStore` handles cross-thread and cross-process
    locking and busy retries.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self._sync = SqliteSyncBoardStore(path)
        self._loop_locks: dict[int, asyncio.Lock] = {}
        self._async_tx_depth: dict[int, int] = {}

    @property
    def path(self) -> str:
        return self._sync.path

    @property
    def schema_version(self) -> int:
        return self._sync.schema_version

    def _get_loop_lock(self) -> tuple[int, asyncio.Lock]:
        loop = asyncio.get_running_loop()
        lid = id(loop)
        lock = self._loop_locks.get(lid)
        if lock is None:
            lock = asyncio.Lock()
            self._loop_locks[lid] = lock
        return lid, lock

    @asynccontextmanager
    async def write_transaction(self):
        lid, lock = self._get_loop_lock()
        task_id = id(asyncio.current_task())
        depth = self._async_tx_depth.get(task_id, 0)
        if depth > 0:
            self._async_tx_depth[task_id] = depth + 1
            try:
                yield
            finally:
                self._async_tx_depth[task_id] = depth
            return

        async with lock:
            self._async_tx_depth[task_id] = 1
            try:
                with self._sync.write_transaction():
                    yield
            finally:
                self._async_tx_depth.pop(task_id, None)

    def board(self, name: str) -> SqliteAsyncBoardRepository:
        return SqliteAsyncBoardRepository(self, self._sync.board(name))

    async def board_exists(self, board: str) -> bool:
        return self._sync.board_exists(board)

    async def list_boards(self) -> list[BoardSummaryRecord]:
        return self._sync.list_boards()

    async def provision_board(
        self, meta: BoardMeta, *, counter_floor: int = 0
    ) -> BoardMeta:
        async with self.write_transaction():
            return self._sync.provision_board(meta, counter_floor=counter_floor)

    async def close(self) -> None:
        self._sync.close()
