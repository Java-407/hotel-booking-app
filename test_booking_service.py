"""Tests for the booking service, booked through the saga.

Run them from the hotel-booking folder:  python -m unittest -v
"""
import unittest
from datetime import date
from decimal import Decimal

from hotel_booking.api_saga import BookingSaga, HotelWork, InMemorySagaLog
from hotel_booking.notifications import Confirmation
from hotel_booking.notifications.internal import SmsNotificationSender
from hotel_booking.payments import ChargeStatus, RefundStatus
from hotel_booking.payments.internal import InMemoryCardCompany, STARTING_BALANCES
from hotel_booking.reservations import BookingService, DateRange, Guest, OverlapRejected, Reservation
from hotel_booking.reservations.idempotency import InMemoryIdempotencyStore
from hotel_booking.reservations.internal import InMemoryReservationStore
from hotel_booking.rooms import Room
from hotel_booking.rooms.internal import InMemoryFrontDesk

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


class UnavailableCardCompany:
    """Pretends the card company did not answer; a refund of a charge it never made voids it."""

    def charge(self, request_id, reservation_id, guest_email, amount) -> ChargeStatus:
        return ChargeStatus.UNAVAILABLE

    def refund(self, request_id, charge_request, reservation_id, guest_email, amount) -> RefundStatus:
        return RefundStatus.REFUNDED


class BookingServiceTests(unittest.TestCase):
    def new_saga(self, card=None, sender=None):
        store = InMemoryReservationStore()
        keys = InMemoryIdempotencyStore()
        runs = InMemorySagaLog()
        desk = InMemoryFrontDesk()
        sender = sender if sender is not None else FakeNotificationSender()
        card = card if card is not None else InMemoryCardCompany(STARTING_BALANCES)
        service = BookingService([R7, R8], store, desk, sender)
        saga = BookingSaga(lambda work: work(HotelWork(service, keys, runs)), card)
        return saga, service, store, sender, card

    def test_maya_gets_r7_when_it_is_free(self):
        saga, _, _, _, _ = self.new_saga()
        answer = saga.book(MAYA, R7, nov(12, 14))
        self.assertEqual("Booked", answer.outcome.value)
        self.assertEqual("R101", answer.reservation_id)

    def test_omar_is_refused_when_a_night_is_shared(self):
        saga, _, store, _, _ = self.new_saga()
        saga.book(MAYA, R7, nov(12, 14))
        answer = saga.book(OMAR, R7, nov(13, 15))
        self.assertEqual("Unavailable", answer.refused)
        self.assertEqual(1, store.count())

    def test_nora_can_arrive_on_the_day_maya_leaves(self):
        saga, _, _, _, _ = self.new_saga()
        saga.book(MAYA, R7, nov(12, 14))
        self.assertEqual("R102", saga.book(NORA, R7, nov(14, 16)).reservation_id)

    def test_check_out_must_be_after_check_in(self):
        saga, _, store, sender, card = self.new_saga()
        answer = saga.book(OMAR, R8, nov(15, 15))
        self.assertEqual("InvalidDates", answer.refused)
        self.assertEqual(0, store.count())
        self.assertEqual([], sender.sent)
        self.assertEqual({}, card.charges)

    def test_cancelling_frees_the_room_again(self):
        saga, service, _, _, _ = self.new_saga()
        saga.book(MAYA, R7, nov(12, 14))
        self.assertTrue(service.cancel("R101"))
        self.assertIn(R7, service.find_free_rooms(nov(12, 14)))

    def test_one_confirmation_per_accepted_booking(self):
        saga, _, _, sender, _ = self.new_saga()
        saga.book(MAYA, R7, nov(12, 14))
        saga.book(OMAR, R7, nov(13, 15))
        saga.book(NORA, R7, nov(14, 16))
        self.assertEqual(["R101", "R102"], sender.sent)

    def test_a_failed_confirmation_fails_the_booking(self):
        saga, _, _, _, _ = self.new_saga(sender=FakeNotificationSender(fail=True))
        with self.assertRaises(RuntimeError):
            saga.book(MAYA, R7, nov(12, 14))

    def test_sms_confirmations_need_no_change_to_booking_service(self):
        sms = SmsNotificationSender()
        saga, _, _, _, _ = self.new_saga(sender=sms)
        saga.book(MAYA, R7, nov(12, 14))
        self.assertEqual(1, sms.sent)

    def test_r7_12_14_takes_a_240_deposit(self):
        saga, _, _, _, card = self.new_saga()
        saga.book(MAYA, R7, nov(12, 14))
        self.assertEqual({"c-R101": ("charge", Decimal(240))}, card.charges)

    def test_store_refuses_a_second_overlapping_reservation(self):
        store = InMemoryReservationStore()
        store.save(Reservation("R101", MAYA, R7, nov(12, 14)))
        with self.assertRaises(OverlapRejected):
            store.save(Reservation("R102", OMAR, R7, nov(13, 15)))
        self.assertEqual(1, store.count_confirmed(R7, nov(12, 14)))

    def test_a_declined_deposit_saves_nothing_and_keeps_the_room_free(self):
        card = InMemoryCardCompany({"maya@example.com": Decimal(100)})
        saga, service, store, sender, _ = self.new_saga(card=card)
        answer = saga.book(MAYA, R7, nov(12, 14))
        self.assertEqual("DepositDeclined", answer.outcome.value)
        self.assertEqual("Cancelled", store.find("R101").status.value)
        self.assertEqual([], sender.sent)
        self.assertIn(R7, service.find_free_rooms(nov(12, 14)))

    def test_an_unavailable_card_company_books_nothing(self):
        saga, service, store, sender, _ = self.new_saga(card=UnavailableCardCompany())
        answer = saga.book(MAYA, R7, nov(12, 14))
        self.assertEqual("DepositUnconfirmed", answer.outcome.value)
        self.assertEqual("Cancelled", store.find("R101").status.value)
        self.assertEqual([], sender.sent)
        self.assertIn(R7, service.find_free_rooms(nov(12, 14)))


class DateRangeTests(unittest.TestCase):
    def test_nights_counts_the_nights_of_the_stay(self):
        self.assertEqual(2, nov(12, 14).nights())
        self.assertEqual(1, nov(12, 13).nights())


if __name__ == "__main__":
    unittest.main()
