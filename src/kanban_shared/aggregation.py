"""Event-list → CardState fold. Pure: no I/O, deterministic, single pass.

Called by both the MCP server and the backend HTTP API. Same module imported
from both via the ``kanban_shared`` package install.
"""
from __future__ import annotations
from typing import Iterable

from .card_state import CardComment, CardLink, CardState
from .events import (
    CardArchived,
    CardCommented,
    CardCreated,
    CardDeleted,
    CardFieldUpdated,
    CardLinked,
    CardStatusChanged,
    _EventBase,
)


def fold(events: Iterable[_EventBase]) -> CardState:
    """Fold an event stream into the current CardState.

    Assumes events are in chronological order. The first event MUST be
    ``CardCreated`` — that's how we know the initial fields, status, and
    created_at timestamp. Subsequent events update fields, status,
    comments, links, or archive the card. Unknown event types are
    ignored (forward-compatibility with future event variants the writer
    may have used after a schema bump).
    """
    iterator = iter(events)
    try:
        first = next(iterator)
    except StopIteration:
        raise ValueError("fold() requires at least one event (CardCreated)")
    if not isinstance(first, CardCreated):
        raise ValueError(
            f"first event must be CardCreated, got {type(first).__name__}"
        )

    state = CardState(
        card_id=first.card_id,
        card_number=first.card_number,
        status=first.initial_status,
        fields=dict(first.fields),
        comments=[],
        links=[],
        created_at=first.ts,
        updated_at=first.ts,
        archived=False,
    )

    for ev in iterator:
        if ev.card_id != state.card_id:
            # Caller bug — fold expects events for ONE card.
            raise ValueError(
                f"event.card_id {ev.card_id!r} doesn't match state.card_id "
                f"{state.card_id!r}"
            )
        state.updated_at = ev.ts

        if isinstance(ev, CardFieldUpdated):
            # Sparse merge: only listed keys overwrite. Pre-existing keys
            # not in ev.fields stay untouched.
            for k, v in ev.fields.items():
                state.fields[k] = v
        elif isinstance(ev, CardStatusChanged):
            state.status = ev.to_status
        elif isinstance(ev, CardCommented):
            state.comments.append(
                CardComment(comment=ev.comment, author=ev.author, ts=ev.ts)
            )
        elif isinstance(ev, CardLinked):
            state.links.append(
                CardLink(
                    related_card_id=ev.related_card_id,
                    relation=ev.relation,
                    ts=ev.ts,
                )
            )
        elif isinstance(ev, CardArchived):
            state.archived = True
            state.archived_reason = ev.reason
        elif isinstance(ev, CardDeleted):
            state.deleted = True
            state.deleted_reason = ev.reason
            state.deleted_at = ev.ts
        elif isinstance(ev, CardCreated):
            # Duplicate CardCreated for the same card_id — caller bug.
            raise ValueError(
                "fold() saw a second CardCreated event for the same card_id"
            )
        # else: unknown variant; tolerate silently for forward compat.

    return state
