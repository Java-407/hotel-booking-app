"""The six API tests: HTTP in, HTTP out, with the reservations in a list.

Run them with the other tests from the hotel-booking folder:  python -m unittest -v
"""
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from hotel_booking.api import CountingReservationStore, Stats, create_app
from hotel_booking.api_cache import AvailabilityCache
from hotel_booking.notifications.internal import EmailNotificationSender
from hotel_booking.reservations import BookingService, DateRange
from hotel_booking.reservations.internal import InMemoryReservationStore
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
    stats = Stats()
    service = BookingService([R7, R8], CountingReservationStore(store, stats), EmailNotificationSender(),
                             FakePaymentService(decline))

    @contextmanager
    def unit_of_work():
        yield service  # a list in memory has nothing to save at the end of a request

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
        stats = Stats()
        service = BookingService([R7, R8], CountingReservationStore(store, stats), EmailNotificationSender(),
                                 FakePaymentService(), slow_step_seconds=0.3)

        @contextmanager
        def unit_of_work():
            yield service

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


if __name__ == "__main__":
    unittest.main()


