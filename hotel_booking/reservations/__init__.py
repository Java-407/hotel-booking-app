"""Reservations: the public contract for booking a room. Exports BookingService, DateRange, Guest,
BookingResult, OverlapRejected, IdempotencyStore and the special-request result types. The confirmation
email is sent by Notifications, but BookingService only knows a NotificationSender; the wiring chooses
which one.
"""
from hotel_booking.reservations.booking import (DEPOSIT_PER_NIGHT, BookingResult, BookingService,
                                                OverlapRejected, ReservationStore)
from hotel_booking.reservations.domain import DateRange, Guest, Reservation, ReservationStatus
from hotel_booking.reservations.idempotency import Claim, IdempotencyStore, InMemoryIdempotencyStore, KeyClaim
from hotel_booking.reservations.versions import SpecialRequestEdit, SpecialRequestState

__all__ = ["BookingService", "DateRange", "Guest", "Reservation", "ReservationStatus", "BookingResult",
           "OverlapRejected", "ReservationStore", "IdempotencyStore", "Claim", "KeyClaim",
           "InMemoryIdempotencyStore", "DEPOSIT_PER_NIGHT", "SpecialRequestEdit", "SpecialRequestState"]
