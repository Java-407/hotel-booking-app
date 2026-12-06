"""The six API tests: HTTP in, HTTP out, with the reservations in a list.

Run them with the other tests from the hotel-booking folder:  python -m unittest -v
"""
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from hotel_booking.api import CountingReservationStore, Stats, create_app
from hotel_booking.api_cache import AvailabilityCache
from hotel_booking.api_retry import with_backoff
from hotel_booking.notifications import Confirmation
from hotel_booking.notifications.internal import EmailNotificationSender, QueuedNotificationSender
from hotel_booking.reservations import BookingService, DateRange
from hotel_booking.reservations.internal import InMemoryIdempotencyStore, InMemoryReservationStore
from hotel_booking.rooms import Room
from test_booking_service import FakePaymentService

R7 = Room("R7", "Standard", Decimal("100.00"))
R8 = Room("R8", "Deluxe", Decimal("150.00"))
SEARCH = "/rooms/availability?checkIn=2026-11-12&checkOut=2026-11-14"
MAYA = {"guestName": "Maya", "guestEmail": "maya@example.com", "room": "R7", "checkIn": "2026-11-12", "checkOut": "2026-11-14"}
OMAR = {"guestName": "Omar", "guestEmail": "omar@example.com", "room": "R7", "checkIn": "2026-11-13", "checkOut": "2026-11-15"}


class InMemoryKeyValueStore:
    """The same three calls as Redis, in a dict: the tests need no Redis."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self._values.get(key)

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._values[key] = value

    def increment(self, key: str) -> int:
        value = int(self._values.get(key, "0")) + 1
        self._values[key] = str(value)
        return value


def make_app(decline: bool = False) -> tuple[TestClient, Stats, InMemoryReservationStore]:
    """The web app with the in-memory store; FastAPI's TestClient sends the requests without a network."""
    store = InMemoryReservationStore()
    keys = InMemoryIdempotencyStore()
    stats = Stats()
    service = BookingService([R7, R8], CountingReservationStore(store, stats), EmailNotificationSender(),
                             FakePaymentService(decline))

    def unit_of_work(work):
        return work(service, keys)  # a list in memory has nothing to commit at the end of a request

    cache = AvailabilityCache(InMemoryKeyValueStore())
    return TestClient(create_app([R7, R8], unit_of_work, stats, cache)), stats, store


def new_client(decline: bool = False) -> TestClient:
    return make_app(decline)[0]


class ApiTests(unittest.TestCase):
    def test_search_answers_200_with_the_free_rooms(self):
        response = new_client().get(SEARCH)
        self.assertEqual(200, response.status_code)
        self.assertEqual('{"checkIn":"2026-11-12","checkOut":"2026-11-14","rooms":[{"number":"R7","type":"Standard"},'
                         '{"number":"R8","type":"Deluxe"}],"next":null}', response.text)

    def test_booking_answers_201_then_409_for_a_shared_night(self):
        client = new_client()
        first = client.post("/reservations", json=MAYA)
        self.assertEqual(201, first.status_code)
        self.assertEqual('{"id":"R101","status":"Confirmed","notificationFailed":false}', first.text)
        second = client.post("/reservations", json=OMAR)
        self.assertEqual(409, second.status_code)
        self.assertEqual("Unavailable", second.json()["title"])

    def test_wrong_dates_answer_400_with_problem_details(self):
        response = new_client().post("/reservations", json={**OMAR, "room": "R8", "checkIn": "2026-11-15", "checkOut": "2026-11-15"})
        self.assertEqual(400, response.status_code)
        self.assertEqual("application/problem+json", response.headers["content-type"])
        self.assertEqual('{"title":"InvalidDates","status":400,"detail":"checkOut must be after checkIn."}', response.text)

    def test_declined_deposit_answers_402(self):
        response = new_client(decline=True).post("/reservations", json=MAYA)
        self.assertEqual(402, response.status_code)
        self.assertEqual("application/problem+json", response.headers["content-type"])
        self.assertEqual('{"title":"PaymentDeclined","status":402,'
                         '"detail":"The deposit was declined; nothing was booked."}', response.text)

    def test_two_threads_booking_the_same_night_get_201_and_409(self):
        store = InMemoryReservationStore()
        keys = InMemoryIdempotencyStore()
        stats = Stats()
        service = BookingService([R7, R8], CountingReservationStore(store, stats), EmailNotificationSender(),
                                 FakePaymentService(), slow_step_seconds=0.3)

        def unit_of_work(work):
            return work(service, keys)

        cache = AvailabilityCache(InMemoryKeyValueStore())
        client = TestClient(create_app([R7, R8], unit_of_work, stats, cache))
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = [future.result() for future in (
                pool.submit(client.post, "/reservations", json=MAYA),
                pool.submit(client.post, "/reservations", json=OMAR),
            )]
        self.assertEqual([201, 409], sorted(response.status_code for response in responses))
        self.assertEqual(1, store.count_confirmed(R7, DateRange(date(2026, 11, 12), date(2026, 11, 14))))

    def test_cancel_answers_204_then_404(self):
        client = new_client()
        client.post("/reservations", json=MAYA)
        self.assertEqual(204, client.delete("/reservations/R101").status_code)
        second = client.delete("/reservations/R101")
        self.assertEqual(404, second.status_code)
        self.assertEqual("NotFound", second.json()["title"])

    def test_second_search_is_answered_by_the_cache(self):
        client, _, _ = make_app()
        first = client.get(SEARCH)
        second = client.get(SEARCH)
        self.assertEqual(first.json(), second.json())
        self.assertEqual({"searches": 2, "databaseQueries": 2, "cacheHits": 1, "cacheMisses": 1},
                         client.get("/stats").json())

    def test_booking_and_cancel_make_the_next_search_fresh(self):
        client, _, _ = make_app()
        both = {"checkIn": "2026-11-12", "checkOut": "2026-11-14",
                "rooms": [{"number": "R7", "type": "Standard"}, {"number": "R8", "type": "Deluxe"}], "next": None}
        only_r8 = {"checkIn": "2026-11-12", "checkOut": "2026-11-14",
                   "rooms": [{"number": "R8", "type": "Deluxe"}], "next": None}

        self.assertEqual(both, client.get(SEARCH).json())
        booking = client.post("/reservations", json=MAYA)
        self.assertEqual(201, booking.status_code)
        reservation_id = booking.json()["id"]
        self.assertEqual(only_r8, client.get(SEARCH).json())
        self.assertEqual(204, client.delete(f"/reservations/{reservation_id}").status_code)
        self.assertEqual(both, client.get(SEARCH).json())


class NotificationQueueTests(unittest.TestCase):
    def _confirmation(self, number: int) -> Confirmation:
        return Confirmation(
            f"R{100 + number}",
            f"guest{number}@example.com",
            "R7",
            date(2026, 12, 1),
            date(2026, 12, 2),
        )

    def test_a_booking_does_not_wait_for_a_slow_confirmation(self):
        """The whole point of the queue: a one-second email must not cost the guest a second."""
        slow = EmailNotificationSender(send_seconds=1)
        notifications = QueuedNotificationSender(slow, capacity=10, workers=1)
        self.addCleanup(notifications.close, False)

        started = time.monotonic()
        notifications.send_confirmation(self._confirmation(1))
        handed_over = time.monotonic() - started

        self.assertLess(handed_over, 0.1, "handing the email to the queue must be immediate")
        self.assertEqual(0, slow.sent, "and the email has not been sent yet")
        self.assertEqual(1, notifications.counts().accepted)

    def test_a_burst_larger_than_the_bound_is_refused_and_counted(self):
        """Thirty confirmations into a queue of ten.

        The exact split depends on whether the worker got a turn during the burst,
        which differs between runtimes and between runs, so what is asserted here
        is what the bound actually promises rather than a number.
        """
        notifications = QueuedNotificationSender(EmailNotificationSender(send_seconds=1), capacity=10, workers=1)
        self.addCleanup(notifications.close, False)

        for number in range(30):
            notifications.send_confirmation(self._confirmation(number))

        counts = notifications.counts()
        self.assertEqual(30, counts.accepted + counts.rejected, "every confirmation is accounted for")
        self.assertLessEqual(counts.queued, 10, "the queue never grows past its bound")
        self.assertGreater(counts.rejected, 0, "and the bound really did refuse some")
        # Not an equality: a worker may be part-way through sending one job, so it is neither
        # queued nor completed yet. At most one per worker can be in flight.
        in_flight = counts.accepted - counts.completed - counts.queued
        self.assertGreaterEqual(in_flight, 0)
        self.assertLessEqual(in_flight, 1, "at most one job per worker can be in flight")

    def test_a_drained_shutdown_finishes_everything_it_accepted(self):
        """accepted == completed and nothing left queued, which is what 'owes nobody an email' means."""
        slow = EmailNotificationSender(send_seconds=0.02)
        notifications = QueuedNotificationSender(slow, capacity=10, workers=1)

        for number in range(10):
            notifications.send_confirmation(self._confirmation(number))
        notifications.close(drain=True)

        counts = notifications.counts()
        self.assertEqual(10, counts.accepted)
        self.assertEqual(10, counts.completed)
        self.assertEqual(0, counts.queued)
        self.assertEqual(10, slow.sent)


class SafeRetryTests(unittest.TestCase):
    """P11: a booking that is sent twice is made once, and a retry loop knows when to stop."""

    @staticmethod
    def _book(client: TestClient, key: str, body: dict):
        """A POST carrying an Idempotency-Key header, as a retry would send it."""
        return client.post("/reservations", json=body, headers={"Idempotency-Key": key})

    def test_the_same_key_twice_makes_one_booking_and_returns_the_same_id(self) -> None:
        client, _, store = make_app()
        first = self._book(client, "k-7f3a", MAYA)
        retry = self._book(client, "k-7f3a", MAYA)
        self.assertEqual(201, first.status_code)
        self.assertEqual(201, retry.status_code)
        self.assertEqual(first.content, retry.content)
        self.assertEqual(1, store.count(), "the retry did not book again")

    def test_the_same_key_for_a_different_request_is_refused(self) -> None:
        client, _, store = make_app()
        self.assertEqual(201, self._book(client, "k-7f3a", MAYA).status_code)
        other = self._book(client, "k-7f3a", {**MAYA, "room": "R8"})
        self.assertEqual(422, other.status_code)
        self.assertEqual("IdempotencyKeyReused", other.json()["title"])
        self.assertEqual(1, store.count())

    def test_two_different_keys_make_two_bookings(self) -> None:
        client, _, store = make_app()
        first = self._book(client, "k-one", MAYA)
        nora = {"guestName": "Nora", "guestEmail": "nora@example.com", "room": "R7",
                "checkIn": "2026-11-14", "checkOut": "2026-11-16"}
        second = self._book(client, "k-two", nora)
        self.assertEqual(201, first.status_code)
        self.assertEqual(201, second.status_code)
        self.assertEqual(2, store.count())

    def test_with_backoff_tries_until_the_deadline_then_reraises(self) -> None:
        attempts: list[int] = []
        slept: list[float] = []
        clock = [0.0]

        def failing() -> None:
            attempts.append(1)
            raise RuntimeError("down")

        def fake_sleep(seconds: float) -> None:
            slept.append(seconds * 1000)
            clock[0] += seconds * 1000

        with self.assertRaises(RuntimeError):
            with_backoff(failing, deadline_ms=1000, wait=lambda ceiling: ceiling,
                         sleep=fake_sleep, now=lambda: clock[0])
        self.assertEqual(4, len(attempts))
        self.assertEqual(700, sum(slept))

        attempts.clear()
        slept.clear()
        clock[0] = 0.0

        def slow_failing() -> None:
            attempts.append(1)
            clock[0] += 300
            raise RuntimeError("down")

        with self.assertRaises(RuntimeError):
            with_backoff(slow_failing, deadline_ms=1000, wait=lambda ceiling: ceiling,
                         sleep=fake_sleep, now=lambda: clock[0])
        self.assertEqual(3, len(attempts))
        self.assertEqual(300, sum(slept))


if __name__ == "__main__":
    unittest.main()


