"""Tests for the booking service: the 8 P04 tests, unchanged after the P06 move into modules.

Run them from the hotel-booking folder:  python -m unittest -v
"""
import unittest
from datetime import date
from decimal import Decimal

from hotel_booking.notifications import Confirmation
from hotel_booking.notifications.internal import SmsNotificationSender
from hotel_booking.payments import PaymentStatus, deposit_amount
from hotel_booking.reservations import BookingService, DateRange, Guest, OverlapRejected, Reservation
from hotel_booking.reservations.internal import InMemoryReservationStore
from hotel_booking.rooms import Room

R7 = Room("R7", "Standard", Decimal("100.00"))
R8 = Room("R8", "Deluxe", Decimal("150.00"))
MAYA = Guest("Maya", "maya@example.com")
OMAR = Guest("Omar", "omar@example.com")
NORA = Guest("Nora", "nora@example.com")

def nov(check_in: int, check_out: int) -> DateRange:
    return DateRange(date(2026, 11, check_in), date(2026, 11, check_out))


class FakeNotificationSender:
    """A stand-in sender for tests: remembers what it would send, or fails on purpose."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[str] = []

    def send_confirmation(self, confirmation: Confirmation) -> None:
        if self.fail:
            raise RuntimeError("The mail server is down.")
        self.sent.append(confirmation.reservation_id)


class FakePaymentService:
    """A stand-in for Payments: remembers the deposits, or declines them on purpose."""

    def __init__(self, decline: bool = False) -> None:
        self.decline = decline
        self.calls: list[tuple[str, Decimal]] = []

    def take_deposit(self, reservation_id: str, amount: Decimal) -> PaymentStatus:
        self.calls.append((reservation_id, amount))
        return PaymentStatus.DECLINED if self.decline else PaymentStatus.PAID


def new_service(failing_sender: bool = False, declining_payment: bool = False):
    """The only place that builds the service: it takes any sender and any payment service."""
    store = InMemoryReservationStore()
    sender = FakeNotificationSender(failing_sender)
    payments = FakePaymentService(declining_payment)
    return BookingService([R7, R8], store, sender, payments), store, sender, payments


class BookingServiceTests(unittest.TestCase):
    def test_maya_gets_r7_when_it_is_free(self):
        service, _, _, _ = new_service()
        self.assertEqual("Accepted R101", str(service.reserve(MAYA, R7, nov(12, 14))))

    def test_omar_is_refused_when_a_night_is_shared(self):
        service, store, _, _ = new_service()
        service.reserve(MAYA, R7, nov(12, 14))
        self.assertEqual("Unavailable", str(service.reserve(OMAR, R7, nov(13, 15))))
        self.assertEqual(1, store.count())

    def test_nora_can_arrive_on_the_day_maya_leaves(self):
        service, _, _, _ = new_service()
        service.reserve(MAYA, R7, nov(12, 14))
        self.assertEqual("Accepted R102", str(service.reserve(NORA, R7, nov(14, 16))))

    def test_check_out_must_be_after_check_in(self):
        service, store, _, _ = new_service()
        self.assertEqual("InvalidDates", str(service.reserve(OMAR, R8, nov(15, 15))))
        self.assertEqual(0, store.count())

    def test_cancelling_frees_the_room_again(self):
        service, _, _, _ = new_service()
        service.reserve(MAYA, R7, nov(12, 14))
        self.assertTrue(service.cancel("R101"))
        self.assertIn(R7, service.find_free_rooms(nov(12, 14)))

    def test_one_confirmation_per_accepted_booking(self):
        service, _, sender, _ = new_service()
        service.reserve(MAYA, R7, nov(12, 14))
        service.reserve(OMAR, R7, nov(13, 15))
        service.reserve(NORA, R7, nov(14, 16))
        self.assertEqual(["R101", "R102"], sender.sent)

    def test_a_failed_confirmation_keeps_the_booking(self):
        service, store, _, _ = new_service(failing_sender=True)
        result = service.reserve(MAYA, R7, nov(12, 14))
        self.assertEqual("Accepted R101", str(result))
        self.assertTrue(result.notification_failed)
        self.assertEqual(1, store.count())

    def test_sms_confirmations_need_no_change_to_booking_service(self):
        sms = SmsNotificationSender()
        service = BookingService([R7, R8], InMemoryReservationStore(), sms, FakePaymentService())
        service.reserve(MAYA, R7, nov(12, 14))
        self.assertEqual(1, sms.sent)

    def test_r7_12_14_takes_a_60_deposit(self):
        service, _, _, payments = new_service()
        service.reserve(MAYA, R7, nov(12, 14))
        self.assertEqual([("R101", Decimal("60.00"))], payments.calls)

    def test_store_refuses_a_second_overlapping_reservation(self):
        store = InMemoryReservationStore()
        store.save(Reservation("R101", MAYA, R7, nov(12, 14)))
        with self.assertRaises(OverlapRejected):
            store.save(Reservation("R102", OMAR, R7, nov(13, 15)))
        self.assertEqual(1, store.count_confirmed(R7, nov(12, 14)))

    def test_a_declined_deposit_saves_nothing_and_keeps_the_room_free(self):
        service, store, sender, payments = new_service(declining_payment=True)
        self.assertEqual("PaymentDeclined", str(service.reserve(MAYA, R7, nov(12, 14))))
        self.assertEqual([("R101", Decimal("60.00"))], payments.calls)
        self.assertEqual(0, store.count())
        self.assertEqual([], sender.sent)
        self.assertIn(R7, service.find_free_rooms(nov(12, 14)))


class DepositAmountTests(unittest.TestCase):
    def test_30_percent_is_rounded_half_up_to_cents(self):
        self.assertEqual(Decimal("60.00"), deposit_amount(Decimal("200.00")))
        self.assertEqual(Decimal("3.02"), deposit_amount(Decimal("10.05")))
        self.assertEqual(Decimal("0.00"), deposit_amount(Decimal("0.01")))


if __name__ == "__main__":
    unittest.main()
