from __future__ import annotations

import threading
from datetime import date

from sqlalchemy import exists, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from hotel_booking.reservations.booking import OverlapRejected
from hotel_booking.reservations.domain import DateRange, Guest, Reservation
from hotel_booking.reservations.idempotency import KeyClaim
from hotel_booking.rooms import Room

NO_OVERLAP_CONSTRAINT = "reservations_no_overlap"
UNIQUE_VIOLATION = "23505"
DEADLOCK_DETECTED = "40P01"


class InMemoryReservationStore:
    """Keeps reservations in a list. PostgresReservationStore below has the same methods."""

    def __init__(self) -> None:
        self._rows: list[Reservation] = []
        self._lock = threading.Lock()
        self._next_id = 101

    def next_reservation_id(self) -> str:
        with self._lock:
            reservation_id = f"R{self._next_id}"
            self._next_id += 1
            return reservation_id

    def count(self) -> int:
        return len(self._rows)

    def has_overlap(self, room: Room, stay: DateRange) -> bool:
        return any(row.blocks(room, stay) for row in self._rows)

    def save(self, reservation: Reservation) -> None:
        with self._lock:
            if self.has_overlap(reservation.room, reservation.stay):
                raise OverlapRejected()
            self._rows.append(reservation)

    def find(self, reservation_id: str) -> Reservation | None:
        return next((row for row in self._rows if row.id == reservation_id), None)

    def count_confirmed(self, room: Room, stay: DateRange) -> int:
        return sum(1 for row in self._rows if row.blocks(room, stay))


class ReservationsTables(DeclarativeBase):
    """The tables the Reservations module owns."""


class ReservationRow(ReservationsTables):
    """One row of the reservations table in db/init.sql."""
    __tablename__ = "reservations"
    id: Mapped[str] = mapped_column(primary_key=True)
    guest_name: Mapped[str]
    guest_email: Mapped[str]
    room: Mapped[str]
    check_in: Mapped[date]
    check_out: Mapped[date]
    status: Mapped[str]


class IdempotencyKeyRow(ReservationsTables):
    """One row of the idempotency_keys table in db/init.sql."""
    __tablename__ = "idempotency_keys"
    key: Mapped[str] = mapped_column(primary_key=True)
    request_hash: Mapped[str]
    reservation_id: Mapped[str | None]


class InMemoryIdempotencyStore:
    """Keeps keys in a dict under a lock; PostgresIdempotencyStore below has the same methods."""

    def __init__(self) -> None:
        self._rows: dict[str, tuple[str, str | None]] = {}
        self._lock = threading.Lock()

    def claim(self, key: str, request_hash: str) -> KeyClaim:
        with self._lock:
            if key in self._rows:
                stored_hash, reservation_id = self._rows[key]
                return KeyClaim(False, stored_hash, reservation_id)
            self._rows[key] = (request_hash, None)
            return KeyClaim(True)

    def complete(self, key: str, reservation_id: str) -> None:
        with self._lock:
            if key in self._rows:
                self._rows[key] = (self._rows[key][0], reservation_id)

    def release(self, key: str) -> None:
        with self._lock:
            self._rows.pop(key, None)


class PostgresReservationStore:
    """Keeps reservations in PostgreSQL. main.py creates one per request (a unit of work): it
    remembers the reservations it hands out, and save_changes writes their changes. The unit
    of work, not this store, commits: the idempotency key and the booking share one transaction."""

    def __init__(self, session: Session, rooms: list[Room]) -> None:
        self._session = session
        self._rooms = {room.number: room for room in rooms}
        self._loaded: list[tuple[ReservationRow, Reservation]] = []

    def next_reservation_id(self) -> str:
        number = self._session.scalar(text("SELECT nextval('reservation_ids')"))
        return f"R{number}"

    def count(self) -> int:
        return self._session.scalar(select(func.count()).select_from(ReservationRow))

    def has_overlap(self, room: Room, stay: DateRange) -> bool:
        return self._session.scalar(select(exists(self._confirmed(room, stay))))

    def save(self, reservation: Reservation) -> None:
        # The INSERT is inside a savepoint so a refusal rolls back only this row. A deadlock
        # victim (40P01) is retried once; any other error behaves as before.
        for attempt in range(2):
            row = ReservationRow(id=reservation.id, guest_name=reservation.guest.name,
                                 guest_email=reservation.guest.email, room=reservation.room.number,
                                 check_in=reservation.stay.check_in, check_out=reservation.stay.check_out,
                                 status=reservation.status.value)
            try:
                with self._session.begin_nested():
                    self._session.add(row)
                    self._session.flush()
                return
            except IntegrityError as error:
                if NO_OVERLAP_CONSTRAINT in str(error.orig):
                    raise OverlapRejected() from error
                raise
            except DBAPIError as error:
                if getattr(error.orig, "sqlstate", None) == DEADLOCK_DETECTED and attempt == 0:
                    continue
                raise

    def find(self, reservation_id: str) -> Reservation | None:
        row = self._session.get(ReservationRow, reservation_id)
        if row is None:
            return None
        reservation = Reservation(row.id, Guest(row.guest_name, row.guest_email), self._rooms[row.room],
                                  DateRange(row.check_in, row.check_out))
        if row.status == "Cancelled":
            reservation.cancel()
        self._loaded.append((row, reservation))
        return reservation

    def count_confirmed(self, room: Room, stay: DateRange) -> int:
        return self._session.scalar(select(func.count()).select_from(self._confirmed(room, stay).subquery()))

    def save_changes(self) -> None:
        """Copy each loaded reservation's status to its row and flush. The unit of work commits."""
        for row, reservation in self._loaded:
            row.status = reservation.status.value
        self._session.flush()

    @staticmethod
    def _confirmed(room: Room, stay: DateRange):
        # Confirmed reservations of this room that share at least one night with the stay.
        return select(ReservationRow.id).where(
            ReservationRow.room == room.number, ReservationRow.status == "Confirmed",
            ReservationRow.check_in < stay.check_out, stay.check_in < ReservationRow.check_out)


class PostgresIdempotencyStore:
    """Keeps idempotency keys in the same session as the reservations they name.

    claim() wins the key with an INSERT: the primary key makes the second of two
    simultaneous requests wait for the first to commit, then collide with SQLSTATE 23505.
    The failed INSERT runs inside a savepoint, so the collision does not poison the
    surrounding transaction, and the losing request can read the stored hash and id.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def claim(self, key: str, request_hash: str) -> KeyClaim:
        try:
            with self._session.begin_nested():
                self._session.add(IdempotencyKeyRow(key=key, request_hash=request_hash))
                self._session.flush()
            return KeyClaim(True)
        except IntegrityError as error:
            if getattr(error.orig, "sqlstate", None) != UNIQUE_VIOLATION:
                raise
            row = self._session.get(IdempotencyKeyRow, key)
            return KeyClaim(False, row.request_hash, row.reservation_id)

    def complete(self, key: str, reservation_id: str) -> None:
        row = self._session.get(IdempotencyKeyRow, key)
        if row is not None:
            row.reservation_id = reservation_id
            self._session.flush()

    def release(self, key: str) -> None:
        row = self._session.get(IdempotencyKeyRow, key)
        if row is not None:
            self._session.delete(row)
            self._session.flush()
