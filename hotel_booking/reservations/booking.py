from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from hotel_booking.notifications import Confirmation, NotificationSender
from hotel_booking.reservations.domain import DateRange, Guest, Reservation, ReservationStatus
from hotel_booking.reservations.versions import (Comparison, MACHINE, SpecialRequestEdit,
                                                 SpecialRequestState, advance, compare)
from hotel_booking.rooms import FrontDesk, Room

# What a booking takes from the guest's account, per night, in euros. The deposit is not given back
# when a guest cancels: that is the hotel's rule (docs/adr-008-sagas-and-one-database.md).
DEPOSIT_PER_NIGHT = Decimal(120)


class ReservationStore(Protocol):
    """What BookingService needs from storage. Today a list in memory; from P07 a database."""

    def next_reservation_id(self) -> str: ...
    def count(self) -> int: ...
    def has_overlap(self, room: Room, stay: DateRange) -> bool: ...
    def save(self, reservation: Reservation) -> None: ...
    def find(self, reservation_id: str) -> Reservation | None: ...
    def count_confirmed(self, room: Room, stay: DateRange) -> int: ...
    def lock_special_request(self, reservation_id: str) -> SpecialRequestState | None: ...
    def write_special_request(self, reservation_id: str, text: str | None, version: dict[str, int]) -> None: ...
    def keep_clash(self, reservation_id: str, kept: SpecialRequestState,
                   other_text: str | None, other_version: dict[str, int]) -> None: ...


class OverlapRejected(Exception):
    """The store found a Pending or Confirmed reservation on one of the nights."""


@dataclass(frozen=True)
class BookingResult:
    outcome: str
    reservation_id: str | None = None
    notification_failed: bool = False

    def __str__(self) -> str:
        return self.outcome if self.reservation_id is None else f"{self.outcome} {self.reservation_id}"


class BookingService:
    """Owns the booking rule. Uses only the public contracts of the other modules."""

    def __init__(self, rooms: list[Room], store: ReservationStore, front_desk: FrontDesk,
                 notifications: NotificationSender, slow_step_seconds: float = 0) -> None:
        self.rooms = rooms
        self.store = store
        self.front_desk = front_desk
        self.notifications = notifications
        self.slow_step_seconds = slow_step_seconds

    def find_free_rooms(self, stay: DateRange) -> list[Room]:
        return [room for room in self.rooms if not self.store.has_overlap(room, stay)]

    def find_reservation(self, reservation_id: str) -> Reservation | None:
        return self.store.find(reservation_id)

    def hold(self, guest: Guest, room: Room, stay: DateRange) -> BookingResult:
        """Saga step 1: write the reservation as Pending, which holds the room. Nothing is paid yet."""
        if not stay.is_valid():
            return BookingResult("InvalidDates")
        if not self.front_desk.in_service(room) or self.store.has_overlap(room, stay):
            return BookingResult("Unavailable")
        time.sleep(self.slow_step_seconds)  # 0 normally; the race tool makes this step slow
        reservation = Reservation(self.store.next_reservation_id(), guest, room, stay)  # born Pending
        try:
            self.store.save(reservation)
        except OverlapRejected:
            # Another request saved an overlapping reservation after our check and before our save.
            return BookingResult("Unavailable")
        return BookingResult("Held", reservation.id)

    def can_confirm(self, reservation_id: str) -> bool:
        """Saga step 3, asked first: is the held room still in service? The front desk has the last word."""
        reservation = self.store.find(reservation_id)
        return reservation is not None and self.front_desk.in_service(reservation.room)

    def confirm(self, reservation_id: str) -> None:
        """Saga step 3: Confirmed, and its confirmation is written in the same transaction - the outbox row.
        A note that cannot be written fails the step."""
        reservation = self.store.find(reservation_id)
        if reservation is None or not reservation.confirm():
            raise LookupError(f"There is no held reservation {reservation_id} to confirm.")
        self.notifications.send_confirmation(
            Confirmation(reservation.id, reservation.guest.email, reservation.room.number,
                         reservation.stay.check_in, reservation.stay.check_out))

    def release(self, reservation_id: str) -> None:
        """The saga decided "not booked": the held room is let go. Already let go is fine."""
        reservation = self.store.find(reservation_id)
        if reservation is not None:
            reservation.release()

    def cancel(self, reservation_id: str) -> bool:
        reservation = self.store.find(reservation_id)
        return reservation is not None and reservation.cancel()

    def edit_special_request(self, reservation_id: str, text: str | None,
                             based_on: dict[str, int]) -> SpecialRequestEdit:
        """P12c Step 5: compare the version the edit was based on with the stored one, counter by counter."""
        current = self.store.lock_special_request(reservation_id)
        if current is None or current.status != ReservationStatus.CONFIRMED:
            return SpecialRequestEdit("NotFound")
        if based_on.get(MACHINE, 0) > current.version.get(MACHINE, 0):
            return SpecialRequestEdit("Ahead")   # only this machine counts its own changes
        comparison = compare(based_on, current.version)
        if comparison in (Comparison.SAME, Comparison.NEWER):
            version = advance(based_on, current.version)
            self.store.write_special_request(reservation_id, text, version)
            return SpecialRequestEdit("Applied", text, version)
        if comparison == Comparison.OLDER:
            if current.text == text:
                # The same edit again, after its reply was lost: it is already stored.
                return SpecialRequestEdit("Applied", current.text, current.version)
            return SpecialRequestEdit("Stale")
        self.store.keep_clash(reservation_id, current, text, based_on)
        return SpecialRequestEdit("Clash")
