from __future__ import annotations

from decimal import Decimal

from sqlalchemy import Engine, Numeric, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from hotel_booking.rooms.catalog import Room


class InMemoryRoomCatalog:
    """Keeps the hotel's rooms in a list. Only main.py and the tests create it."""

    def __init__(self, rooms: list[Room]) -> None:
        self._rooms = list(rooms)

    def all(self) -> list[Room]:
        return list(self._rooms)


class RoomsTables(DeclarativeBase):
    """The tables the Rooms module owns."""


class RoomRow(RoomsTables):
    """One row of the rooms table in db/init.sql."""
    __tablename__ = "rooms"
    number: Mapped[str] = mapped_column(primary_key=True)
    type: Mapped[str]
    nightly_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))


class PostgresRoomCatalog:
    """Reads the hotel's rooms from PostgreSQL. Only main.py creates it."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def all(self) -> list[Room]:
        with Session(self._engine) as session:
            return [Room(row.number, row.type, row.nightly_price) for row in session.scalars(select(RoomRow))]
