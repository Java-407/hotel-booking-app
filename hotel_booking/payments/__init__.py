"""Payments: deposits and whether they were paid. Public contract: PaymentStatus and PaymentService."""
from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Protocol


class PaymentStatus(Enum):
    PAID = "Paid"
    DECLINED = "Declined"
    UNAVAILABLE = "Unavailable"  # the payments database did not answer; nothing is known about the money


class PaymentService(Protocol):
    """What Booking needs from Payments before it saves a reservation."""

    def take_deposit(self, reservation_id: str, guest_email: str, amount: Decimal) -> PaymentStatus:
        """Declined when the guest has no account or not enough money; nothing is taken then."""
        ...
