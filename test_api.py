"""The API tests, with the reservations in a list.

Run them with the other tests from the hotel-booking folder:  python -m unittest -v
"""
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable

from fastapi.testclient import TestClient

from hotel_booking.api import CountingReservationStore, Stats, create_app
from hotel_booking.api_cache import AvailabilityCache
from hotel_booking.api_reads import READ_FROM_HEADER, ReadAnswer, ReadFrom, ReadYourWrites
from hotel_booking.api_retry import with_backoff
from hotel_booking.notifications import Confirmation
from hotel_booking.notifications.internal import EmailNotificationSender, QueuedNotificationSender
from hotel_booking.payments import PaymentStatus
from hotel_booking.payments.internal import InMemoryPaymentService, STARTING_BALANCES
from hotel_booking.reservations import BookingService, DateRange
from hotel_booking.reservations.internal import InMemoryIdempotencyStore, InMemoryReservationStore
from hotel_booking.rooms import Room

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


def new_app(
    slow_step_seconds: float = 0,
    replica_is_behind: bool = False,
    clock: Callable[[], datetime] | None = None,
    decline: bool = False,
    payments: Any = None,
):
    """One app over one list store, so a test can look at the store afterwards.

    P12: replica_is_behind gives the app a replica that never receives a write - a replica
    whose replay is paused, as Step 3 pauses the real one. Otherwise the replica is the
    primary's own store: a replica that is never behind, which is what every test before
    P12 assumes.
    """
    store = InMemoryReservationStore()
    replica = InMemoryReservationStore() if replica_is_behind else store
    keys = InMemoryIdempotencyStore()
    stats = Stats()
    rooms = [R7, R8]
    if payments is None:
        payments = DecliningPayments() if decline else InMemoryPaymentService(STARTING_BALANCES)
    notifications = EmailNotificationSender()

    def unit_of_work(work):
        return work(
            BookingService(rooms, CountingReservationStore(store, stats), notifications, payments,
                           slow_step_seconds=slow_step_seconds),
            keys,
        )

    def reads(wanted, work):
        source = store if wanted == ReadFrom.PRIMARY else replica
        return ReadAnswer(
            work(BookingService(rooms, CountingReservationStore(source, stats), notifications, FailingPayments())),
            wanted,
        )

    own_writes = ReadYourWrites(clock or (lambda: datetime.now(timezone.utc)), timedelta(seconds=5))
    app = create_app(rooms, unit_of_work, reads, own_writes, stats, AvailabilityCache(InMemoryKeyValueStore()))
    return app, store, stats


def make_app(decline: bool = False) -> tuple[TestClient, Stats, InMemoryReservationStore]:
    """The web app with the in-memory store; FastAPI's TestClient sends the requests without a network."""
    app, store, stats = new_app(decline=decline)
    return TestClient(app), stats, store


def new_client(decline: bool = False) -> TestClient:
    return make_app(decline)[0]


class DecliningPayments:
    def take_deposit(self, reservation_id: str, guest_email: str, amount: Decimal) -> PaymentStatus:
        return PaymentStatus.DECLINED


class FailingPayments:
    def take_deposit(self, reservation_id: str, guest_email: str, amount: Decimal) -> PaymentStatus:
        raise AssertionError("reads never touch the payments database")


class TestClock:
    """A clock the test moves by hand, for the read-your-writes window."""

    def __init__(self) -> None:
        self.now = datetime(2026, 11, 12, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


def read(client: TestClient, path: str, after: Any = None):
    """A GET that sends back the cookie an earlier answer set, the way a browser would.

    TestClient keeps cookies too, and would send Maya's on every later GET.
    The jar is emptied first, so the only cookie this GET carries is the one taken from `after`.
    """
    client.cookies.clear()
    cookie = after.headers.get("set-cookie") if after is not None else None
    return client.get(path, headers={"Cookie": cookie.split(";")[0]} if cookie else {})


def answered_by(response: Any) -> str:
    return response.headers[READ_FROM_HEADER]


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
        self.assertEqual('{"title":"DepositDeclined","status":402,'
                         '"detail":"The deposit for this stay could not be taken."}', response.text)

    def test_two_threads_booking_the_same_night_get_201_and_409(self):
        app, store, _ = new_app(slow_step_seconds=0.3)
        client = TestClient(app)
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


class DepositTests(unittest.TestCase):
    """P12b: a booking takes 120 EUR a night from the guest's account, or is not made."""

    def test_a_booking_takes_the_deposit(self) -> None:
        payments = InMemoryPaymentService(STARTING_BALANCES)
        client = TestClient(new_app(payments=payments)[0])

        booked = client.post("/reservations", json=MAYA)  # R7, 12-14 November: two nights

        self.assertEqual(201, booked.status_code)
        self.assertEqual({"R101": Decimal(240)}, payments.taken)
        self.assertEqual(Decimal(260), payments.balances["maya@example.com"], "500 - 240")

    def test_a_declined_deposit_books_nothing(self) -> None:
        payments = InMemoryPaymentService(STARTING_BALANCES)
        app, store, _ = new_app(payments=payments)
        client = TestClient(app)

        # Ali has 100 EUR in his account; two nights cost 240.
        refused = client.post("/reservations", json=dict(MAYA, guestName="Ali", guestEmail="ali@example.com"))

        self.assertEqual(402, refused.status_code)
        self.assertEqual("DepositDeclined", refused.json()["title"])
        self.assertEqual(0, store.count(), "no booking was saved")
        self.assertEqual(Decimal(100), payments.balances["ali@example.com"], "and no money was taken")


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


class ReadReplicaTests(unittest.TestCase):
    """P12: reading from the replica, and why a guest needs her own writes from the primary."""

    def test_a_booking_can_be_read_back(self) -> None:
        client = TestClient(new_app()[0])
        booked = client.post("/reservations", json=MAYA)
        self.assertEqual(201, booked.status_code)

        found = read(client, "/reservations/R101")
        self.assertEqual(200, found.status_code)
        self.assertEqual(
            {"id": "R101", "room": "R7", "checkIn": "2026-11-12", "checkOut": "2026-11-14", "status": "Confirmed"},
            found.json(),
        )

        missing = read(client, "/reservations/R999")
        self.assertEqual(404, missing.status_code)
        self.assertEqual("NotFound", missing.json()["title"])

    def test_a_guest_sees_her_own_booking_while_the_replica_is_behind(self) -> None:
        client = TestClient(new_app(replica_is_behind=True)[0])
        booked = client.post("/reservations", json=MAYA)
        page = read(client, "/reservations/R101", after=booked)
        self.assertEqual(200, page.status_code, "in Step 3 this is 404: the replica does not have it yet")
        self.assertEqual("primary", answered_by(page))

    def test_someone_who_has_not_written_reads_the_replica(self) -> None:
        client = TestClient(new_app(replica_is_behind=True)[0])
        client.post("/reservations", json=MAYA)  # No cookie: Omar, or Maya on her laptop. The replica answers, and it is truthfully behind.
        page = read(client, "/reservations/R101")
        self.assertEqual(404, page.status_code)
        self.assertEqual("replica", answered_by(page))

    def test_her_reads_go_back_to_the_replica_when_the_window_ends(self) -> None:
        clock = TestClock()
        client = TestClient(new_app(replica_is_behind=True, clock=clock)[0])
        booked = client.post("/reservations", json=MAYA)
        clock.now += timedelta(seconds=4.9)
        self.assertEqual("primary", answered_by(read(client, "/reservations/R101", after=booked)))
        clock.now += timedelta(seconds=0.2)  # 5.1 s after the booking: the window has ended
        self.assertEqual("replica", answered_by(read(client, "/reservations/R101", after=booked)))


if __name__ == "__main__":
    unittest.main()
