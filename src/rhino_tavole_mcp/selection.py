"""Selezioni confermate dall'utente. I tool di tavola accettano solo selection_id confermati."""

import uuid
from datetime import datetime, timezone

from pydantic import BaseModel


class ConfirmedSelection(BaseModel):
    selection_id: str
    label: str
    criteria: str
    object_ids: list[str]
    confirmed_at: str


class SelectionNotConfirmed(Exception):
    pass


class SelectionStore:
    def __init__(self) -> None:
        self._items: dict[str, ConfirmedSelection] = {}

    def confirm(self, object_ids: list[str], label: str, criteria: str) -> ConfirmedSelection:
        sel = ConfirmedSelection(
            selection_id="sel-" + uuid.uuid4().hex[:8],
            label=label,
            criteria=criteria,
            object_ids=list(dict.fromkeys(object_ids)),
            confirmed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        self._items[sel.selection_id] = sel
        return sel

    def require(self, selection_id: str) -> ConfirmedSelection:
        try:
            return self._items[selection_id]
        except KeyError:
            raise SelectionNotConfirmed(
                f"Selezione {selection_id!r} non confermata: usa preview_selection e confirm_selection prima."
            ) from None

    def all(self) -> list[ConfirmedSelection]:
        return list(self._items.values())


store = SelectionStore()
