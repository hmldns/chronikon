"""Compat re-export — canonical filter logic lives in ``kanban_shared.filters``."""
from kanban_shared.filters import _matches, _split_key, card_matches, filter_cards

__all__ = ["_matches", "_split_key", "card_matches", "filter_cards"]
