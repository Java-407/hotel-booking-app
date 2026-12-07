"""The API tests, with the reservations in a list and the card company in a dict.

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
from hotel_booking.api_saga import BookingSaga, HotelWork, InMemorySagaLog
from hotel_booking.notifications import Confirmation
from hotel_booking.notifications.internal import EmailNotificationSender, QueuedNotificationSender
from hotel_booking.payments.internal import InMemoryCardCompany, STARTING_BALANCES
from hotel_booking.reservations import BookingService, DateRange
from hotel_booking.reservations.idempotency import InMemoryIdempotencyStore
from hotel_booking.reservations.internal import InMemoryReservationStore
from hotel_booking.rooms import Room
from hotel_booking.rooms.internal import InMemoryFrontDesk

R7 = Room("R7", "Standard", Decimal("100.00"))
R8 = Room("R8", "Deluxe", Decimal("150.00"))
SEARCH = "/rooms/availability?checkIn=2026-11-12&checkOut=2026-11-14"
MAYA = {"guestName": "Maya", "guestEmail": "maya@example.com", "room": "R7", "checkIn": "2026-11-12", "checkOut": "2026-11-14"}
OMAR = {"guestName": "Omar", "guestEmail": "omar@example.com", "room": "R7", "checkIn": "2026-11-13", "checkOut": "2026-11-15"}
TEST_GUESTS = ("maya@example.com", "omar@example.com", "nora@example.com", "ali@example.com")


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


class ReadOnlyNotifications:
    """Reads never confirm anything."""

    def send_confirmation(self, confirmation: Confirmation) -> None:
        raise AssertionError("reads never send a confirmation")


def large_balances() -> dict[str, Decimal]:
    """Enough for every test that books more than once; the declined test passes its own card."""
    return {email: Decimal(10000) for email in TEST_GUESTS}


def new_app(
    slow_step_seconds: float = 0,
    replica_is_behind: bool = False,
    clock: Callable[[], datetime] | None = None,
    after_charge: Callable[[str], None] | None = None,
    card: InMemoryCardCompany | None = None,
):
    """One app over one list store, so a test can look at the store afterwards.

    P12: replica_is_behind gives the app a replica that never receives a write - a replica
    whose replay is paused, as Step 3 pauses the real one. Otherwise the replica is the
    primary's own store.
    """
    store = InMemoryReservationStore()
    replica = InMemoryReservationStore() if replica_is_behind else store
    keys = InMemoryIdempotencyStore()
    runs = InMemorySagaLog()
    desk = InMemoryFrontDesk()
    stats = Stats()
    rooms = [R7, R8]
    cache = AvailabilityCache(InMemoryKeyValueStore())
    if card is None:
        card = InMemoryCardCompany(large_balances())
    notifications = EmailNotificationSender()

    service = BookingService(rooms, CountingReservationStore(store, stats), desk, notifications,
                             slow_step_seconds=slow_step_seconds)

    def hotel(work):
        return work(HotelWork(service, keys, runs))

    saga = BookingSaga(hotel, card, after_charge or (lambda charge_request: None),
                       rooms_changed=cache.invalidate)

    def reads(wanted, work):
        source = store if wanted == ReadFrom.PRIMARY else replica
        return ReadAnswer(
            work(BookingService(rooms, CountingReservationStore(source, stats), desk, ReadOnlyNotifications())),
            wanted,
        )

    own_writes = ReadYourWrites(clock or (lambda: datetime.now(timezone.utc)), timedelta(seconds=5))
    app = create_app(rooms, hotel, saga, reads, own_writes, stats, cache)
    return app, store


def new_client(card: InMemoryCardCompany | None = None, after_charge: Callable[[str], None] | None = None) -> TestClient:
    return TestClient(new_app(card=card, after_charge=after_charge)[0])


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
        card = InMemoryCardCompany(STARTING_BALANCES)
        response = new_client(card=card).post("/reservations", json=dict(MAYA, guestName="Ali", guestEmail="ali@example.com"))
        self.assertEqual(402, response.status_code)
        self.assertEqual("application/problem+json", response.headers["content-type"])
        self.assertEqual('{"title":"DepositDeclined","status":402,'
                         '"detail":"The card company declined the deposit for this stay. Nothing was taken."}',
                         response.text)

    def test_two_threads_booking_the_same_night_get_201_and_409(self):
        app, store = new_app(slow_step_seconds=0.3)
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
        client = TestClient(new_app()[0])
        first = client.get(SEARCH)
        second = client.get(SEARCH)
        self.assertEqual(first.json(), second.json())
        self.assertEqual({"searches": 2, "databaseQueries": 2, "cacheHits": 1, "cacheMisses": 1},
                         client.get("/stats").json())

    def test_booking_and_cancel_make_the_next_search_fresh(self):
        client = TestClient(new_app()[0])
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
    """P12c: a booking takes 120 EUR a night from the guest's card, or is not made."""

    def test_a_booking_takes_the_deposit(self) -> None:
        card = InMemoryCardCompany(STARTING_BALANCES)
        client = new_client(card=card)

        booked = client.post("/reservations", json=MAYA)  # R7, 12-14 November: two nights

        self.assertEqual(201, booked.status_code)
        self.assertEqual({"c-R101": ("charge", Decimal(240))}, card.charges)
        self.assertEqual(Decimal(260), card.balances["maya@example.com"], "500 - 240")

    def test_a_declined_deposit_books_nothing(self) -> None:
        card = InMemoryCardCompany(STARTING_BALANCES)
        app, store = new_app(card=card)
        client = TestClient(app)

        # Ali has 100 EUR in his account; two nights cost 240.
        refused = client.post("/reservations", json=dict(MAYA, guestName="Ali", guestEmail="ali@example.com"))

        self.assertEqual(402, refused.status_code)
        self.assertEqual("DepositDeclined", refused.json()["title"])
        self.assertEqual("Cancelled", store.find("R101").status.value, "the held room was let go")
        self.assertEqual(Decimal(100), card.balances["ali@example.com"], "and no money was taken")
        self.assertFalse(store.has_overlap(R7, DateRange(date(2026, 11, 12), date(2026, 11, 14))))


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
        notifications = QueuedNotificationSender(EmailNotificationSender(send_seconds=1), capacity=10, workers=1)
        self.addCleanup(notifications.close, False)

        for number in range(30):
            notifications.send_confirmation(self._confirmation(number))

        counts = notifications.counts()
        self.assertEqual(30, counts.accepted + counts.rejected, "every confirmation is accounted for")
        self.assertLessEqual(counts.queued, 10, "the queue never grows past its bound")
        self.assertGreater(counts.rejected, 0, "and the bound really did refuse some")
        in_flight = counts.accepted - counts.completed - counts.queued
        self.assertGreaterEqual(in_flight, 0)
        self.assertLessEqual(in_flight, 1, "at most one job per worker can be in flight")

    def test_a_drained_shutdown_finishes_everything_it_accepted(self):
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
        client = new_client()
        first = self._book(client, "k-7f3a", MAYA)
        retry = self._book(client, "k-7f3a", MAYA)
        self.assertEqual(201, first.status_code)
        self.assertEqual(201, retry.status_code)
        self.assertEqual(first.content, retry.content)

    def test_the_same_key_for_a_different_request_is_refused(self) -> None:
        client = new_client()
        self.assertEqual(201, self._book(client, "k-7f3a", MAYA).status_code)
        other = self._book(client, "k-7f3a", {**MAYA, "room": "R8"})
        self.assertEqual(422, other.status_code)
        self.assertEqual("IdempotencyKeyReused", other.json()["title"])

    def test_two_different_keys_make_two_bookings(self) -> None:
        client = new_client()
        first = self._book(client, "k-one", MAYA)
        nora = {"guestName": "Nora", "guestEmail": "nora@example.com", "room": "R7",
                "checkIn": "2026-11-14", "checkOut": "2026-11-16"}
        second = self._book(client, "k-two", nora)
        self.assertEqual(201, first.status_code)
        self.assertEqual(201, second.status_code)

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
            {"id": "R101", "room": "R7", "checkIn": "2026-11-12", "checkOut": "2026-11-14",
             "status": "Confirmed", "specialRequest": None, "version": {}},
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
        client.post("/reservations", json=MAYA)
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


def edit_request(client: TestClient, text: str | None, based_on: dict[str, int]):
    return client.put("/reservations/R101/special-request", json={"specialRequest": text, "basedOn": based_on})


class SpecialRequestTests(unittest.TestCase):
    def test_an_edit_based_on_the_stored_version_is_accepted_and_counted(self) -> None:
        client = new_client()
        client.post("/reservations", json=MAYA)
        accepted = edit_request(client, "late checkout", {})
        self.assertEqual(200, accepted.status_code)
        self.assertEqual({"id": "R101", "specialRequest": "late checkout", "version": {"A": 1}}, accepted.json())

    def test_an_edit_based_on_an_older_version_is_refused(self) -> None:
        client = new_client()
        client.post("/reservations", json=MAYA)
        edit_request(client, "late checkout", {})
        stale = edit_request(client, "early check-in", {})
        self.assertEqual(409, stale.status_code)
        self.assertEqual("VersionStale", stale.json()["title"])

    def test_two_edits_that_never_saw_each_other_are_both_kept(self) -> None:
        app, store = new_app()
        client = TestClient(app)
        client.post("/reservations", json=MAYA)
        edit_request(client, "late checkout", {})                   # machine A: now {"A": 1}
        clash = edit_request(client, "extra bed", {"B": 1})         # the tablet, machine B, offline
        self.assertEqual(409, clash.status_code)
        self.assertEqual("EditClash", clash.json()["title"])
        self.assertEqual([("R101", "late checkout", {"A": 1}, "extra bed", {"B": 1})], store.clashes)
        self.assertEqual("late checkout", client.get("/reservations/R101").json()["specialRequest"])


class CrashForTest(Exception):
    """Stands in for the app dying after the card company took the money."""


class SagaAnswerTests(unittest.TestCase):
    def test_a_repeat_while_the_booking_is_unfinished_is_told_to_wait(self) -> None:
        def crash(charge_request: str) -> None:
            raise CrashForTest(charge_request)

        client = TestClient(new_app(after_charge=crash)[0])
        with self.assertRaises(CrashForTest):
            client.post("/reservations", json=MAYA, headers={"Idempotency-Key": "k-7f3a"})
        repeat = client.post("/reservations", json=MAYA, headers={"Idempotency-Key": "k-7f3a"})
        self.assertEqual(409, repeat.status_code)
        self.assertEqual("BookingInProgress", repeat.json()["title"])
        self.assertEqual("1", repeat.headers["Retry-After"])


if __name__ == "__main__":
    unittest.main()
