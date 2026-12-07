from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum

from hotel_booking.rooms import Room


# The stay: check-in day included, check-out day excluded (half-open).
@dataclass(frozen=True)
class DateRange:
    check_in: date
    check_out: date

    def is_valid(self) -> bool:
        return self.check_out > self.check_in

    # Two stays overlap when they share at least one night.
    def overlaps(self, other: DateRange) -> bool:
        return self.check_in < other.check_out and other.check_in < self.check_out

    def nights(self) -> int:
        return (self.check_out - self.check_in).days


@dataclass(frozen=True)
class Guest:
    name: str
    email: str


class ReservationStatus(Enum):
    PENDING = "Pending"
    CONFIRMED = "Confirmed"
    CANCELLED = "Cancelled"


# P12c: a Pending reservation still holds the room. It exists while the saga takes the deposit;
# another guest must not take the same nights in the meantime.
HOLDS_THE_ROOM = (ReservationStatus.PENDING, ReservationStatus.CONFIRMED)


class Reservation:
    def __init__(self, reservation_id: str, guest: Guest, room: Room, stay: DateRange,
                 status: ReservationStatus = ReservationStatus.PENDING) -> None:
        self.id = reservation_id
        self.guest = guest
        self.room = room
        self.stay = stay
        self.status = status
        self.special_request: str | None = None
        self.version: dict[str, int] = {}

    # A reservation blocks a request when it still holds the room for the same nights.
    def blocks(self, room: Room, stay: DateRange) -> bool:
        return self.status in HOLDS_THE_ROOM and self.room == room and self.stay.overlaps(stay)

    def confirm(self) -> bool:
        if self.status != ReservationStatus.PENDING:
            return False
        self.status = ReservationStatus.CONFIRMED
        return True

    def release(self) -> bool:
        if self.status != ReservationStatus.PENDING:
            return False
        self.status = ReservationStatus.CANCELLED
        return True

    def cancel(self) -> bool:
        if self.status != ReservationStatus.CONFIRMED:
            return False
        self.status = ReservationStatus.CANCELLED
        return True
