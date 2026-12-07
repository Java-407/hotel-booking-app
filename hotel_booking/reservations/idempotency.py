"""Idempotency keys: telling a retry apart from a genuinely new booking.

This lives in Reservations because the key row and the reservation it names must be
written in the SAME transaction: either both survive a COMMIT or neither does, so a
retry can never find a key whose booking is missing.
"""
from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Protocol


@dataclass(frozen=True)
class Claim:
    """The answer to "may I use this key?".

    claimed=True means the key was free and now belongs to this request.
    claimed=False means it already existed; stored_hash says what request it was sent
    for, and stored_reservation_id says which booking to replay (None until that booking
    has been completed).
    """

    claimed: bool
    stored_hash: str | None = None
    stored_reservation_id: str | None = None


# Backwards-compatible name used in P11 code.
KeyClaim = Claim


class IdempotencyStore(Protocol):
    """What the API needs to make a retried booking safe."""

    def claim(self, key: str, request_hash: str) -> Claim: ...
    def complete(self, key: str, reservation_id: str) -> None: ...
    def release(self, key: str) -> None: ...
    def release_for(self, reservation_id: str) -> None: ...


class InMemoryIdempotencyStore:
    """Keeps keys in a dict under a lock; PostgresIdempotencyStore in internal.py has the same methods."""

    def __init__(self) -> None:
        self._rows: dict[str, tuple[str, str | None]] = {}
        self._lock = threading.Lock()

    def claim(self, key: str, request_hash: str) -> Claim:
        with self._lock:
            if key in self._rows:
                stored_hash, reservation_id = self._rows[key]
                return Claim(False, stored_hash, reservation_id)
            self._rows[key] = (request_hash, None)
            return Claim(True)

    def complete(self, key: str, reservation_id: str) -> None:
        with self._lock:
            if key in self._rows:
                self._rows[key] = (self._rows[key][0], reservation_id)

    def release(self, key: str) -> None:
        with self._lock:
            self._rows.pop(key, None)

    def release_for(self, reservation_id: str) -> None:
        with self._lock:
            for key, (request_hash, stored_reservation_id) in list(self._rows.items()):
                if stored_reservation_id == reservation_id:
                    del self._rows[key]
