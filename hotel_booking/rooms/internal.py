from __future__ import annotations

from decimal import Decimal

from sqlalchemy import Engine, Numeric, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from hotel_booking.rooms.catalog import Room


class InMemoryRoomCatalog:
    """Keeps the hotel's rooms in a list. Only main.py and the tests create it."""

    def __init__(self, rooms: list[Room]) -> None:
        self._rooms = list(rooms)

    def all(self) -> list[Room]:
        return list(self._rooms)


class InMemoryFrontDesk:
    """P12c: rooms taken out of service, in a set. PostgresFrontDesk reads the rooms table instead."""

    def __init__(self, out_of_service: set[str] | None = None) -> None:
        self.out_of_service = set(out_of_service or ())

    def in_service(self, room: Room) -> bool:
        return room.number not in self.out_of_service


class RoomsTables(DeclarativeBase):
    """The tables the Rooms module owns."""


class RoomRow(RoomsTables):
    """One row of the rooms table in db/init.sql."""
    __tablename__ = "rooms"
    number: Mapped[str] = mapped_column(primary_key=True)
    type: Mapped[str]
    nightly_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    in_service: Mapped[bool] = mapped_column(default=True)


class PostgresRoomCatalog:
    """Reads the hotel's rooms from PostgreSQL. Only main.py creates it."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def all(self) -> list[Room]:
        with Session(self._engine) as session:
            return [Room(row.number, row.type, row.nightly_price) for row in session.scalars(select(RoomRow))]


class PostgresFrontDesk:
    """P12c: asks the rooms table every time, on the caller's session, so the answer is part of the
    step's own transaction - a room withdrawn in the middle of a booking is seen at once."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def in_service(self, room: Room) -> bool:
        answer = self._session.execute(text("SELECT in_service FROM rooms WHERE number = :room"),
                                       {"room": room.number}).scalar_one_or_none()
        return bool(answer)
