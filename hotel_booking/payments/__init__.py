"""Payments: deposits and whether they were paid. Public contract: PaymentStatus and PaymentService."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Protocol

DEPOSIT_RATE = Decimal("0.30")


def deposit_amount(stay_price: Decimal) -> Decimal:
    """30% of the stay's price, in cents (ROUND_HALF_UP)."""
    return (stay_price * DEPOSIT_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class PaymentStatus(Enum):
    PAID = "Paid"
    DECLINED = "Declined"


class PaymentService(Protocol):
    """What Booking needs from Payments before it saves a reservation."""

    def take_deposit(self, reservation_id: str, amount: Decimal) -> PaymentStatus: ...
