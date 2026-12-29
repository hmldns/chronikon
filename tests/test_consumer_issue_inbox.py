"""External consumer validation: local issue inbox contract.

Exercises Chronikon strictly as an external consumer would (schema, policy,
import/backup/dry-run/cutover logic live in consumer code, not Chronikon core):

  - I-7 unpadded display numbering (prefix="I", padding=0)
  - Reserved numeric gaps (I-1, I-3, I-7 with floor 9 -> next create is I-10)
  - Legacy ID lookup via schema field + search
  - Preserved historical timestamps, actors, notes, and open/in_progress/closed states
  - Repeatable idempotent dry-run / backup / import / verify workflow
  - Stable JSON CLI consumption
"""
from __future__ import annotations
from datetime import datetime, timezone
import json
import shutil
from typing import Annotated

from click.testing import CliRunner
from pydantic import BaseModel, Field

import chronikon
from chronikon import CardCommented, CardCreated, CardStatusChanged
from kanban_cli.main import main


# Consumer-owned schema & policy (lives in the consuming app, NOT core)
class ConsumerIssueSchema(BaseModel):
    title: Annotated[str, Field(min_length=1)]
    legacy_id: str | None = None
    area: str = "general"


LEGACY_SNAPSHOT = [
    {
        "number": "I-1",
        "legacy_id": "INBOX-1001",
        "title": "Bootstrap ARM runner",
        "area": "infra",
        "status": "closed",
        "created_at": datetime(2025, 11, 2, 8, 15, tzinfo=timezone.utc),
        "closed_at": datetime(2025, 11, 5, 17, 45, tzinfo=timezone.utc),
        "notes": [
            ("ops", "Verified on aarch64", datetime(2025, 11, 3, 12, 0, tzinfo=timezone.utc)),
        ],
    },
    # Gap: I-2 intentionally absent / reserved
    {
        "number": "I-3",
        "legacy_id": "INBOX-1003",
        "title": "Investigate WAL checkpoint stall",
        "area": "storage",
        "status": "in_progress",
        "created_at": datetime(2025, 12, 1, 9, 0, tzinfo=timezone.utc),
        "started_at": datetime(2025, 12, 2, 10, 0, tzinfo=timezone.utc),
        "notes": [],
    },
    # Gaps: I-4, I-5, I-6 intentionally absent / reserved
    {
        "number": "I-7",
        "legacy_id": "INBOX-1007",
        "title": "Preserve legacy references in search",
        "area": "cli",
        "status": "open",
        "created_at": datetime(2026, 1, 14, 16, 20, tzinfo=timezone.utc),
        "notes": [
            ("triage", "Keep legacy_id searchable", datetime(2026, 1, 15, 9, 30, tzinfo=timezone.utc)),
        ],
    },
]
RESERVED_FLOOR = 9  # I-8, I-9 reserved; next live card must allocate I-10


def _build_import_stream(record: dict) -> list:
    cid = f"legacy-{record['number'].lower()}"
    events = [
        CardCreated(
            card_id=cid,
            card_number=record["number"],
            fields={
                "title": record["title"],
                "legacy_id": record["legacy_id"],
                "area": record["area"],
            },
            initial_status="open",
            actor="legacy-import",
            ts=record["created_at"],
        )
    ]
    for author, text, ts in record["notes"]:
        events.append(
            CardCommented(
                card_id=cid, comment=text, author=author, actor="legacy-import", ts=ts
            )
        )
    if record["status"] == "in_progress":
        events.append(
            CardStatusChanged(
                card_id=cid,
                from_status="open",
                to_status="in_progress",
                actor="legacy-import",
                ts=record["started_at"],
            )
        )
    elif record["status"] == "closed":
        events.append(
            CardStatusChanged(
                card_id=cid,
                from_status="open",
                to_status="closed",
                actor="legacy-import",
                ts=record["closed_at"],
            )
        )
    return events


def _run_consumer_import(db_path, *, dry_run: bool) -> dict:
    plan = {"would_import": [r["number"] for r in LEGACY_SNAPSHOT], "counter_floor": RESERVED_FLOOR}
    if dry_run:
        return plan

    # Pre-import backup when DB already exists
    if db_path.exists():
        shutil.copy2(db_path, db_path.with_suffix(".db.bak"))

    imported = 0
    skipped = 0
    with chronikon.open_local(db_path, actor="legacy-import") as client:
        client.provision_board(
            ConsumerIssueSchema,
            name="inbox",
            statuses=["open", "in_progress", "closed"],
            transitions={
                "open": ["in_progress", "closed"],
                "in_progress": ["open", "closed"],
                "closed": ["open"],
            },
            preview_fields=["title", "area", "legacy_id"],
            number_prefix="I",
            number_padding=0,
            counter_floor=RESERVED_FLOOR,
        )
        for rec in LEGACY_SNAPSHOT:
            res = client.import_card_events(
                "inbox",
                _build_import_stream(rec),
                dedupe_on=["legacy_id"],
                reserve_counter_floor=RESERVED_FLOOR,
            )
            if res.already_existed:
                skipped += 1
            else:
                imported += 1
    return {"imported": imported, "skipped": skipped}


def test_local_issue_inbox_dry_run_repeatable_import_and_cli_verification(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    db_path = tmp_path / "private_inbox" / "issues.db"

    # 1. Dry run leaves filesystem untouched
    plan = _run_consumer_import(db_path, dry_run=True)
    assert plan["would_import"] == ["I-1", "I-3", "I-7"]
    assert not db_path.exists()

    # 2. First real import creates all 3 cards preserving gaps & timestamps
    first = _run_consumer_import(db_path, dry_run=False)
    assert first == {"imported": 3, "skipped": 0}

    # 3. Second import creates backup and is 100% idempotent
    second = _run_consumer_import(db_path, dry_run=False)
    assert second == {"imported": 0, "skipped": 3}
    assert db_path.with_suffix(".db.bak").exists()

    # 4. Verify numbers, gaps, timestamps, notes, states, legacy_id lookup via SDK
    with chronikon.open_local(db_path, actor="user") as client:
        all_cards = client.list_cards("inbox")
        assert {c.card_number for c in all_cards} == {"I-1", "I-3", "I-7"}

        i1, i1_hist = client.get_card("inbox", "I-1", include_history=True)
        assert i1.status == "closed"
        assert i1.created_at == datetime(2025, 11, 2, 8, 15, tzinfo=timezone.utc)
        assert i1.updated_at == datetime(2025, 11, 5, 17, 45, tzinfo=timezone.utc)
        assert i1.comments[0].comment == "Verified on aarch64"
        assert i1_hist is not None and len(i1_hist) == 3

        legacy_hit = client.find_cards("inbox", {"legacy_id": "INBOX-1007"})
        assert len(legacy_hit) == 1 and legacy_hit[0].card_number == "I-7"

        # New card after reserved floor 9 allocates I-10 (never fills I-2/I-4..I-6/I-8..I-9)
        fresh = client.create_card("inbox", {"title": "Post-cutover issue"})
        assert fresh.card_number == "I-10"

    # 5. Verify stable JSON CLI search & inspection
    runner = CliRunner()
    r = runner.invoke(
        main,
        ["--sqlite", str(db_path), "card", "search", "-b", "inbox", "INBOX-1007", "--json"],
    )
    assert r.exit_code == 0, r.output
    hits = json.loads(r.output)
    assert len(hits) == 1 and hits[0]["card_number"] == "I-7"

    r_open = runner.invoke(
        main,
        ["--sqlite", str(db_path), "card", "list", "-b", "inbox", "--status", "open", "--json"],
    )
    assert r_open.exit_code == 0, r_open.output
    assert {c["card_number"] for c in json.loads(r_open.output)} == {"I-7", "I-10"}
