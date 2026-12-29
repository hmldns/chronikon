"""Cross-backend storage contract tests: MongoDB and SQLite MUST satisfy the
exact same semantics (replay, equal-timestamp ordering, multi-board isolation,
unpadded custom prefixes + reserved counter gaps, dedupe, handle lookup,
QueryService access controls, and concurrent writes/retries on SQLite)."""
from __future__ import annotations
import asyncio
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timezone
import os
from pathlib import Path
import stat

import pytest
from mongomock_motor import AsyncMongoMockClient

from kanban_core import (
    CardNotFoundError,
    CommandService,
    PermissionDeniedError,
    QueryService,
)
from kanban_shared import (
    BoardMeta,
    BoardNotInitialized,
    CardCommented,
    CardCreated,
    CardFieldUpdated,
    CardStatusChanged,
    MongoAsyncBoardStore,
    SqliteAsyncBoardStore,
    SqliteSyncBoardStore,
)


def _issue_meta(name: str = "issues", *, prefix: str = "I", padding: int = 0) -> BoardMeta:
    return BoardMeta(
        name=name,
        json_schema={
            "type": "object",
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "legacy_id": {"type": ["string", "null"], "default": None},
                "priority": {"type": "string", "default": "normal"},
            },
            "required": ["title"],
        },
        statuses=["open", "in_progress", "closed"],
        transitions={
            "open": ["in_progress", "closed"],
            "in_progress": ["open", "closed"],
            "closed": ["open"],
        },
        preview_fields=["title", "priority"],
        number_prefix=prefix,
        number_padding=padding,
    )


@pytest.fixture(params=["mongo", "sqlite"])
async def store(request, tmp_path):
    if request.param == "mongo":
        client = AsyncMongoMockClient()
        s = MongoAsyncBoardStore(client["contract_db"], client=client)
        yield s
        await s.close()
    else:
        s = SqliteAsyncBoardStore(tmp_path / "private" / "chronikon.db")
        yield s
        await s.close()


async def test_board_provisioning_discovery_and_isolation(store):
    assert await store.list_boards() == []
    assert await store.board_exists("alpha") is False

    meta_a = _issue_meta("alpha", prefix="A", padding=3)
    meta_b = _issue_meta("beta", prefix="B", padding=0)
    await store.provision_board(meta_a)
    await store.provision_board(meta_b)

    assert await store.board_exists("alpha") is True
    assert await store.board_exists("beta") is True

    svc_a = await CommandService.for_board(store.board("alpha"), default_actor="agent-a")
    svc_b = await CommandService.for_board(store.board("beta"), default_actor="agent-b")
    c_a = await svc_a.create_card({"title": "Alpha task"})
    c_b = await svc_b.create_card({"title": "Beta task"})

    assert c_a.card_number == "A-001"
    assert c_b.card_number == "B-1"

    q = QueryService(store)
    boards = await q.list_boards()
    assert [b.name for b in boards] == ["alpha", "beta"]
    assert all(b.card_count == 1 and b.event_count == 1 for b in boards)

    # Boards are strictly isolated
    assert [c.card_id for c in await q.list_cards("alpha")] == [c_a.card_id]
    assert [c.card_id for c in await q.list_cards("beta")] == [c_b.card_id]
    with pytest.raises(CardNotFoundError):
        await q.get_card("alpha", c_b.card_id)


async def test_equal_timestamp_deterministic_replay_ordering(store):
    meta = _issue_meta("inbox")
    await store.provision_board(meta)
    repo = store.board("inbox")

    same_ts = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    events = [
        CardCreated(card_id="c1", card_number="I-1", fields={"title": "v0", "priority": "low"}, initial_status="open", ts=same_ts),
        CardFieldUpdated(card_id="c1", fields={"title": "v1"}, ts=same_ts),
        CardFieldUpdated(card_id="c1", fields={"title": "v2", "priority": "high"}, ts=same_ts),
        CardStatusChanged(card_id="c1", from_status="open", to_status="in_progress", ts=same_ts),
        CardCommented(card_id="c1", comment="first", author="a", ts=same_ts),
        CardCommented(card_id="c1", comment="second", author="b", ts=same_ts),
    ]
    await repo.append_events(events)

    loaded = await repo.get_card_events("c1")
    assert [e.event_id for e in loaded] == [e.event_id for e in events]

    state = await repo.get_card_state("c1")
    assert state.fields["title"] == "v2"
    assert state.fields["priority"] == "high"
    assert state.status == "in_progress"
    assert [c.comment for c in state.comments] == ["first", "second"]


async def test_handle_lookup_by_id_and_display_number_across_commands_and_queries(store):
    await store.provision_board(_issue_meta("inbox"))
    svc = await CommandService.for_board(store.board("inbox"), default_actor="cli")
    q = QueryService(store)

    created = await svc.create_card({"title": "Fix ARM lock", "legacy_id": "LEG-42"})
    assert created.card_number == "I-1"

    # Update, move, comment, archive, delete all accept display card_number!
    updated = await svc.update_card("I-1", {"priority": "urgent"})
    assert updated.state.fields["priority"] == "urgent"
    moved = await svc.change_status("I-1", "in_progress", reason="starting")
    assert moved.state.status == "in_progress"
    commented = await svc.add_comment("I-1", "reproduced locally")
    assert len(commented.state.comments) == 1

    state, history = await q.get_card("inbox", "I-1", include_history=True)
    assert state.card_id == created.card_id
    assert history is not None and len(history) == 4

    # Search finds by display number, title, legacy_id, or comment
    assert len(await q.list_cards("inbox", search="LEG-42")) == 1
    assert len(await q.list_cards("inbox", search="reproduced")) == 1
    assert len(await q.find_cards("inbox", {"legacy_id": "LEG-42"})) == 1

    # Raw events lookup also resolves display number
    raw = await q.list_events("inbox", card_id="I-1")
    assert len(raw) == 4


async def test_reserved_gaps_and_repeatable_import(store):
    await store.provision_board(_issue_meta("inbox"), counter_floor=0)
    svc = await CommandService.for_board(store.board("inbox"), default_actor="importer")

    t1 = datetime(2025, 1, 10, 9, 0, tzinfo=timezone.utc)
    t2 = datetime(2025, 2, 11, 10, 30, tzinfo=timezone.utc)
    t3 = datetime(2025, 3, 12, 14, 0, tzinfo=timezone.utc)

    # Import I-1 and I-7 (leaving 2..6 as reserved gaps, plus counter floor 9)
    r1 = await svc.import_card_events(
        [
            CardCreated(card_id="imp-1", card_number="I-1", fields={"title": "Old 1", "legacy_id": "OLD-1"}, initial_status="open", ts=t1, actor="legacy"),
            CardStatusChanged(card_id="imp-1", from_status="open", to_status="closed", ts=t2, actor="legacy"),
        ],
        dedupe_on=["legacy_id"],
    )
    r7 = await svc.import_card_events(
        [
            CardCreated(card_id="imp-7", card_number="I-7", fields={"title": "Old 7", "legacy_id": "OLD-7"}, initial_status="open", ts=t2, actor="legacy"),
            CardCommented(card_id="imp-7", comment="historical note", author="ops", ts=t3, actor="legacy"),
        ],
        dedupe_on=["legacy_id"],
        reserve_counter_floor=9,
    )
    assert r1.already_existed is False and r1.card_number == "I-1"
    assert r7.already_existed is False and r7.card_number == "I-7"
    assert r7.state.created_at == t2
    assert r7.state.comments[0].ts == t3

    # Re-running the exact import is idempotent
    r7_again = await svc.import_card_events(
        [
            CardCreated(card_id="different-uuid", card_number="I-7", fields={"title": "Old 7", "legacy_id": "OLD-7"}, initial_status="open", ts=t2),
        ],
        dedupe_on=["legacy_id"],
        reserve_counter_floor=9,
    )
    assert r7_again.already_existed is True
    assert r7_again.card_id == "imp-7"

    # Next newly created card respects both imported max (7) and reserved floor (9) -> I-10
    r_next = await svc.create_card({"title": "Fresh issue"})
    assert r_next.card_number == "I-10"


async def test_query_service_enforces_board_access_on_discovery_and_reads(store):
    await store.provision_board(_issue_meta("public_board"))
    await store.provision_board(_issue_meta("secret_board"))

    scoped = QueryService(store, allowed_boards=["public_board"])
    assert [b.name for b in await scoped.list_boards()] == ["public_board"]
    assert (await scoped.get_board_schema("public_board")).name == "public_board"

    with pytest.raises(PermissionDeniedError):
        await scoped.get_board_schema("secret_board")
    with pytest.raises(PermissionDeniedError):
        await scoped.list_cards("secret_board")
    with pytest.raises(PermissionDeniedError):
        await scoped.list_events("secret_board")


async def test_uninitialized_board_raises(store):
    with pytest.raises(BoardNotInitialized):
        await store.board("missing").get_meta()


# ─── SQLite-specific guarantees (permissions, migrations, concurrency) ───


def test_sqlite_private_permissions_and_migrations(tmp_path):
    db_path = tmp_path / "private_dir" / "chronikon.db"
    store = SqliteSyncBoardStore(db_path)
    try:
        assert store.schema_version == 1
        assert db_path.exists()
        if os.name == "posix":
            assert stat.S_IMODE(db_path.parent.stat().st_mode) == 0o700
            assert stat.S_IMODE(db_path.stat().st_mode) == 0o600
    finally:
        store.close()

    # Re-opening runs migrations idempotently
    store2 = SqliteSyncBoardStore(db_path)
    try:
        assert store2.schema_version == 1
    finally:
        store2.close()


async def test_sqlite_concurrent_async_writers_and_dedupe(tmp_path):
    store = SqliteAsyncBoardStore(tmp_path / "async_race.db")
    try:
        await store.provision_board(_issue_meta("inbox"))
        svc = await CommandService.for_board(store.board("inbox"), default_actor="worker")

        # 20 concurrent distinct creates -> 20 distinct numbers I-1..I-20
        results = await asyncio.gather(
            *(svc.create_card({"title": f"Task {i}"}) for i in range(20))
        )
        numbers = {r.card_number for r in results}
        assert len(numbers) == 20
        assert numbers == {f"I-{i}" for i in range(1, 21)}

        # 10 concurrent deduped creates -> exactly 1 new card (I-21)
        deduped = await asyncio.gather(
            *(
                svc.create_card(
                    {"title": "Singleton", "legacy_id": "ONLY-ONE"},
                    dedupe_on=["legacy_id"],
                )
                for _ in range(10)
            )
        )
        assert len({r.card_id for r in deduped}) == 1
        assert sum(1 for r in deduped if not r.already_existed) == 1
        assert sum(1 for r in deduped if r.already_existed) == 9
    finally:
        await store.close()


def _proc_worker(args: tuple[str, int, int]) -> list[str]:
    db_path, worker_id, count = args
    store = SqliteSyncBoardStore(db_path)
    try:
        repo = store.board("inbox")
        allocated: list[str] = []
        for i in range(count):
            with repo.write_transaction():
                num = repo.allocate_card_number("I", padding=0)
                repo.append_event(
                    CardCreated(
                        card_id=f"w{worker_id}-{i}",
                        card_number=num,
                        fields={"title": f"Proc {worker_id}-{i}"},
                        initial_status="open",
                        actor=f"worker-{worker_id}",
                    )
                )
                allocated.append(num)
        return allocated
    finally:
        store.close()


def test_sqlite_concurrent_multiprocess_and_thread_writers(tmp_path):
    db_path = tmp_path / "concurrent.db"
    init_store = SqliteSyncBoardStore(db_path)
    init_store.provision_board(_issue_meta("inbox"))
    init_store.close()

    # Multi-thread concurrent writes on separate connections
    def thread_fn(tid: int) -> list[str]:
        return _proc_worker((str(db_path), tid, 10))

    with ThreadPoolExecutor(max_workers=4) as pool:
        thread_nums = [n for batch in pool.map(thread_fn, range(4)) for n in batch]
    assert len(thread_nums) == 40
    assert len(set(thread_nums)) == 40

    # Multi-process concurrent writes against the same SQLite WAL DB
    with ProcessPoolExecutor(max_workers=4) as pool:
        proc_batches = list(
            pool.map(_proc_worker, [(str(db_path), 100 + pid, 10) for pid in range(4)])
        )
    proc_nums = [n for batch in proc_batches for n in batch]
    assert len(proc_nums) == 40
    all_nums = set(thread_nums) | set(proc_nums)
    assert len(all_nums) == 80
    assert all_nums == {f"I-{i}" for i in range(1, 81)}

    verify = SqliteSyncBoardStore(db_path)
    try:
        assert len(verify.board("inbox").list_all_card_states()) == 80
    finally:
        verify.close()
