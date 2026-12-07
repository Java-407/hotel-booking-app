from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from hotel_booking.notifications import Confirmation, NotificationSender
from hotel_booking.payments import PaymentService, PaymentStatus
from hotel_booking.reservations.domain import DateRange, Guest, Reservation
from hotel_booking.rooms import Room

# What a booking takes from the guest's account, per night, in euros. The deposit is not given back
# when a guest cancels: that is the hotel's rule (docs/adr-007-two-phase-commit.md).
DEPOSIT_PER_NIGHT = Decimal(120)


class ReservationStore(Protocol):
    """What BookingService needs from storage. Today a list in memory; from P07 a database."""

    def next_reservation_id(self) -> str: ...
    def count(self) -> int: ...
    def has_overlap(self, room: Room, stay: DateRange) -> bool: ...
    def save(self, reservation: Reservation) -> None: ...
    def find(self, reservation_id: str) -> Reservation | None: ...
    def count_confirmed(self, room: Room, stay: DateRange) -> int: ...


class OverlapRejected(Exception):
    """The store found a Confirmed reservation on one of the nights."""


@dataclass(frozen=True)
class BookingResult:
    outcome: str
    reservation_id: str | None = None
    notification_failed: bool = False

    def __str__(self) -> str:
        return self.outcome if self.reservation_id is None else f"{self.outcome} {self.reservation_id}"


class BookingService:
    """Owns the booking rule. Uses only the public contracts of the other modules."""

    def __init__(self, rooms: list[Room], store: ReservationStore, notifications: NotificationSender,
                 payments: PaymentService, slow_step_seconds: float = 0) -> None:
        self.rooms = rooms
        self.store = store
        self.notifications = notifications
        self.payments = payments
        self.slow_step_seconds = slow_step_seconds

    def find_free_rooms(self, stay: DateRange) -> list[Room]:
        return [room for room in self.rooms if not self.store.has_overlap(room, stay)]

    def reserve(self, guest: Guest, room: Room, stay: DateRange) -> BookingResult:
        if not stay.is_valid():
            return BookingResult("InvalidDates")
        if self.store.has_overlap(room, stay):
            return BookingResult("Unavailable")

        time.sleep(self.slow_step_seconds)  # 0 normally; the race demo makes this step slow

        reservation = Reservation(self.store.next_reservation_id(), guest, room, stay)
        paid = self.payments.take_deposit(reservation.id, guest.email, DEPOSIT_PER_NIGHT * stay.nights())
        if paid == PaymentStatus.DECLINED:
            return BookingResult("DepositDeclined")
        if paid == PaymentStatus.UNAVAILABLE:
            return BookingResult("PaymentsUnavailable")
        try:
            self.store.save(reservation)
        except OverlapRejected:
            return BookingResult("Unavailable")
        try:
            # Notifications gets its own message: the five fields it needs, not the Reservation.
            self.notifications.send_confirmation(
                Confirmation(reservation.id, guest.email, room.number, stay.check_in, stay.check_out))
        except Exception:
            # R6: the booking is already saved, so a failed message must not undo or hide it.
            return BookingResult("Accepted", reservation.id, notification_failed=True)
        return BookingResult("Accepted", reservation.id)

    def find_reservation(self, reservation_id: str) -> Reservation | None:
        return self.store.find(reservation_id)

    def cancel(self, reservation_id: str) -> bool:
        reservation = self.store.find(reservation_id)
        return reservation is not None and reservation.cancel()
