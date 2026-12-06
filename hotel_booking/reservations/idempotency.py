"""Idempotency keys: telling a retry apart from a genuinely new booking.

This lives in Reservations because the key row and the reservation it names must be
written in the SAME transaction: either both survive a COMMIT or neither does, so a
retry can never find a key whose booking is missing.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class KeyClaim:
    """The answer to "may I use this key?".

    claimed=True means the key was free and now belongs to this request.
    claimed=False means it already existed; stored_hash says what request it was sent
    for, and stored_reservation_id says which booking to replay (None until that booking
    has been completed).
    """

    claimed: bool
    stored_hash: str | None = None
    stored_reservation_id: str | None = None


class IdempotencyStore(Protocol):
    """What the API needs to make a retried booking safe.

    claim() reserves the key for this request; it is the database that decides which of
    two simultaneous requests wins (the key is a primary key, so the second one collides).
    complete() records the reservation id once the booking exists.
    release() gives the key back when the request did not end in a booking, so a refused
    booking leaves no key behind.
    """

    def claim(self, key: str, request_hash: str) -> KeyClaim: ...
    def complete(self, key: str, reservation_id: str) -> None: ...
    def release(self, key: str) -> None: ...
