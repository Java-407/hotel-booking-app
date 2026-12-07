from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class Room:
    number: str
    type: str
    nightly_price: Decimal


class RoomCatalog(Protocol):
    """Rooms' public contract: which rooms the hotel sells. From P07 they come from a database."""

    def all(self) -> list[Room]: ...


class FrontDesk(Protocol):
    """P12c: the front desk's last word on whether a room may be sold at all."""

    def in_service(self, room: Room) -> bool: ...
