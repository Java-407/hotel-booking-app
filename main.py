"""P12c - Hotel booking: an outbox, a saga against a card company, and version vectors.

python main.py          -> the API on http://localhost:5080 (first: docker compose up -d)
python main.py --demo   -> the P06 demo, with the data in lists
python main.py --race   -> two guests book the same room at the same moment
"""
from __future__ import annotations

import os
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, TypeVar

import redis
import uvicorn
from fastapi.responses import Response
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from hotel_booking.api import CountingReservationStore, Stats, create_app
from hotel_booking.api_cache import AvailabilityCache, RedisKeyValueStore
from hotel_booking.api_reads import ReadAnswer, ReadFrom, ReadYourWrites
from hotel_booking.api_saga import (BookingSaga, HotelWork, InMemorySagaLog, PostgresSagaLog, SagaAnswer)
from hotel_booking.notifications import Confirmation, NotificationCounts
from hotel_booking.notifications.broker import RedisStreamBroker
from hotel_booking.notifications.email_service import EmailService
from hotel_booking.notifications.internal import EmailNotificationSender
from hotel_booking.notifications.outbox import OutboxNotificationSender, OutboxRelay
from hotel_booking.payments.internal import InMemoryCardCompany, PostgresCardCompany, STARTING_BALANCES
from hotel_booking.reservations import BookingService, DateRange, Guest
from hotel_booking.reservations.idempotency import InMemoryIdempotencyStore
from hotel_booking.reservations.internal import (InMemoryReservationStore, PostgresIdempotencyStore,
                                                 PostgresReservationStore)
from hotel_booking.rooms import Room
from hotel_booking.rooms.internal import (InMemoryFrontDesk, InMemoryRoomCatalog, PostgresFrontDesk,
                                          PostgresRoomCatalog)

R7 = Room("R7", "Standard", Decimal("100.00"))
R8 = Room("R8", "Deluxe", Decimal("150.00"))
MAYA = Guest("Maya", "maya@example.com")
OMAR = Guest("Omar", "omar@example.com")
NORA = Guest("Nora", "nora@example.com")

# The wiring: the only app code that imports the internal modules.
CATALOG = InMemoryRoomCatalog([R7, R8])


class ReadOnlyNotifications:
    """Reads never send anything."""

    def send_confirmation(self, confirmation: Confirmation) -> None:
        raise AssertionError("reads never send a confirmation")


def nov(check_in: int, check_out: int) -> DateRange:
    return DateRange(date(2026, 11, check_in), date(2026, 11, check_out))


def names(rooms: list[Room]) -> str:
    return ", ".join(room.number for room in rooms)


def label(answer: SagaAnswer) -> str:
    """What --demo and --race print for one booking attempt."""
    if answer.outcome is not None:
        text = answer.outcome.value
    elif answer.refused is not None:
        text = answer.refused
    elif answer.key_reused:
        text = "IdempotencyKeyReused"
    else:
        text = "BookingInProgress"
    return f"{text} {answer.reservation_id}" if answer.reservation_id else text


def run_demo() -> None:
    store = InMemoryReservationStore()
    desk = InMemoryFrontDesk()
    keys = InMemoryIdempotencyStore()
    runs = InMemorySagaLog()
    email = EmailNotificationSender()
    card = InMemoryCardCompany(STARTING_BALANCES)
    service = BookingService(CATALOG.all(), store, desk, email)
    saga = BookingSaga(lambda work: work(HotelWork(service, keys, runs)), card)

    print(f"Free rooms 12-14 Nov: {names(service.find_free_rooms(nov(12, 14)))}")
    print(f"Maya books R7 12-14 Nov: {label(saga.book(MAYA, R7, nov(12, 14)))}")
    print(f"Omar books R7 13-15 Nov: {label(saga.book(OMAR, R7, nov(13, 15)))}")
    print(f"Nora books R7 14-16 Nov: {label(saga.book(NORA, R7, nov(14, 16)))}")
    print(f"Omar books R8 15-15 Nov: {label(saga.book(OMAR, R8, nov(15, 15)))}")
    print(f"Free rooms 12-14 Nov: {names(service.find_free_rooms(nov(12, 14)))}")
    print(f"Maya cancels R101: {service.cancel('R101')}")
    print(f"Free rooms 12-14 Nov: {names(service.find_free_rooms(nov(12, 14)))}")
    print(f"Confirmation emails sent: {email.sent}")


def run_race() -> None:
    store = InMemoryReservationStore()
    keys = InMemoryIdempotencyStore()
    runs = InMemorySagaLog()
    card = InMemoryCardCompany(STARTING_BALANCES)
    # Each request now spends half a second between checking and saving.
    service = BookingService(CATALOG.all(), store, InMemoryFrontDesk(), EmailNotificationSender(),
                             slow_step_seconds=float(os.getenv("HOTEL_SLOW_STEP", "0.5")))
    saga = BookingSaga(lambda work: work(HotelWork(service, keys, runs)), card)
    stay = nov(12, 14)
    results: dict[str, SagaAnswer] = {}

    print("Maya and Omar both book R7 for 12-14 Nov at the same moment...")
    maya_request = threading.Thread(target=lambda: results.update(Maya=saga.book(MAYA, R7, stay)))
    omar_request = threading.Thread(target=lambda: results.update(Omar=saga.book(OMAR, R7, stay)))
    maya_request.start()
    time.sleep(0.1)  # Omar clicks a moment after Maya
    omar_request.start()
    maya_request.join()
    omar_request.join()

    print(f"Maya: {label(results['Maya'])}")
    print(f"Omar: {label(results['Omar'])}")
    confirmed = store.count_confirmed(R7, stay)
    print(f"Confirmed reservations for R7 on 12-14 Nov: {confirmed}")
    print("Double booking! Both requests checked before either one saved."
          if confirmed > 1 else "Only one guest has R7.")


def run_api() -> None:
    # The wiring for the web app: PostgreSQL from docker-compose.yml (HOTEL_DB_PORT only if 5432 is taken).
    engine = create_engine(f"postgresql+psycopg://hotel:hotel@localhost:{os.getenv('HOTEL_DB_PORT', '5432')}/hotel")
    # P12: the same tables on the replica, through a second engine: one engine is one database.
    replica = create_engine(f"postgresql+psycopg://hotel:hotel@localhost:{os.getenv('HOTEL_REPLICA_PORT', '5433')}/hotel")
    # P12c Step 3: the card company's database. A stopped one must answer at once, so a booking is
    # refused in two seconds rather than hanging; pool_pre_ping connects afresh after a restart.
    card = PostgresCardCompany(create_engine(
        f"postgresql+psycopg://hotel:hotel@localhost:{os.getenv('HOTEL_PAYMENTS_PORT', '5434')}/payments",
        pool_pre_ping=True, connect_args={"connect_timeout": 2}))
    # P12: how long a guest's own reads stay on the primary after she writes. It must be far longer
    # than the lag measured in Step 2; HOTEL_READ_YOUR_WRITES_SECONDS changes it.
    own_writes = ReadYourWrites(
        lambda: datetime.now(timezone.utc),
        timedelta(seconds=int(os.getenv("HOTEL_READ_YOUR_WRITES_SECONDS", "5"))),
    )
    rooms = PostgresRoomCatalog(engine).all()
    email = EmailNotificationSender(send_seconds=float(os.getenv("HOTEL_EMAIL_SECONDS", "0")))
    slow_step = float(os.getenv("HOTEL_SLOW_STEP", "0"))
    port = int(os.getenv("HOTEL_PORT", "5080"))
    stats = Stats()
    client = redis.Redis(host="localhost", port=int(os.getenv("HOTEL_REDIS_PORT", "6379")), decode_responses=True)
    client.ping()
    cache = AvailabilityCache(RedisKeyValueStore(client))

    def rooms_changed() -> None:
        # P12c: the search cache must not decide a booking. A cache that cannot be reached is said once
        # per step and skipped: the answer it could not clear expires by itself within 30 seconds.
        try:
            cache.invalidate()
        except RedisError:
            print("Search cache: not cleared - a search can be up to 30 seconds old.", flush=True)

    Work = TypeVar("Work")

    def hotel(work: Callable[[HotelWork], Work]) -> Work:
        # P12c: one step of the saga is one hotel transaction - the reservations, the keys and saga_runs
        # on one session. It commits when work returns; an exception rolls everything back.
        with Session(engine) as session, session.begin():
            store = PostgresReservationStore(session, rooms)
            service = BookingService(rooms, CountingReservationStore(store, stats), PostgresFrontDesk(session),
                                     OutboxNotificationSender(session), slow_step_seconds=slow_step)
            done = work(HotelWork(service, PostgresIdempotencyStore(session), PostgresSagaLog(session)))
            store.save_changes()
            return done

    def after_charge(charge_request: str) -> None:
        # Step 4: the card company has taken the money, and the saga has not written it down yet.
        if os.getenv("HOTEL_CRASH_AFTER_CHARGE") == "1":
            print(f"HOTEL_CRASH_AFTER_CHARGE: {charge_request} is charged and the run still says room_reserved"
                  " - stopping now.", flush=True)
            os._exit(1)

    saga = BookingSaga(hotel, card, after_charge, rooms_changed=rooms_changed)

    # P12c Step 4: before the app takes a single request, every booking a crash left halfway is carried
    # on from what saga_runs says - the same code a request runs, so a resumed charge is the same charge.
    for reservation_id, found, ended in saga.resume_unfinished():
        print(f"Recovery: {reservation_id} was {found}, now {ended}.", flush=True)

    def new_broker() -> RedisStreamBroker:
        # No retries inside the Redis client, and two-second timeouts: a broker that is down shows up
        # in the relay's and the email service's own loops, which say so once and try every second.
        broker_port = int(os.getenv("HOTEL_BROKER_PORT", "6380"))
        return RedisStreamBroker(lambda: Redis(host="localhost", port=broker_port, decode_responses=True,
                                               retry=Retry(NoBackoff(), 0), socket_connect_timeout=2,
                                               socket_timeout=2))

    def before_mark(note_id: int) -> None:
        # Step 2: the relay dies after the broker has the note and before the outbox says so.
        if os.getenv("HOTEL_CRASH_BEFORE_MARK") == "1":
            print(f"HOTEL_CRASH_BEFORE_MARK: note {note_id} is published and not marked sent - stopping now.",
                  flush=True)
            os._exit(1)

    # P12c Step 2: the relay and the email service, each on its own connections - one to the hotel
    # database, one to the broker - so neither ever waits for a connection a request is holding.
    relay = OutboxRelay(create_engine(engine.url, pool_size=1, max_overflow=0, pool_pre_ping=True),
                        new_broker(), before_mark)
    emails = EmailService(create_engine(engine.url, pool_size=1, max_overflow=0, pool_pre_ping=True),
                          new_broker(), email)
    relay.start()
    emails.start()

    def read_on(database: Engine, work: Callable[[BookingService], Response]) -> Response:
        # Closing the session ends the read's implicit transaction without saving anything.
        with Session(database) as session:
            store = PostgresReservationStore(session, rooms)
            return work(BookingService(rooms, CountingReservationStore(store, stats), PostgresFrontDesk(session),
                                       ReadOnlyNotifications()))

    # P12: one read, on the database the API asked for. No transaction is committed and nothing is
    # saved: a read changes nothing. If the replica fails to answer - stopped, restarting,
    # refusing connections - the read is asked again on the primary, which always has the answer, and
    # Hotel-Read-From says so.
    def reads(wanted: ReadFrom, work: Callable[[BookingService], Response]) -> ReadAnswer:
        if wanted == ReadFrom.REPLICA:
            try:
                return ReadAnswer(read_on(replica, work), ReadFrom.REPLICA)
            except OperationalError as error:
                # SQLAlchemy's OperationalError is what psycopg raises for a database that cannot be
                # reached or stops mid-query. Anything else is a bug and is not caught. psycopg's
                # message spans several lines, so it is folded into one.
                print(f"The replica did not answer ({' '.join(str(error.orig).split())}); reading from the primary.")
                return ReadAnswer(read_on(engine, work), ReadFrom.PRIMARY)
        return ReadAnswer(read_on(engine, work), ReadFrom.PRIMARY)

    try:
        uvicorn.run(
            create_app(rooms, hotel, saga, reads, own_writes, stats, cache,
                       notification_counts=lambda: NotificationCounts(0, 0, 0, 0)),
            host="localhost",
            port=port,
        )
    finally:
        relay.stop()
        emails.stop()


if __name__ == "__main__":
    if "--race" in sys.argv:
        run_race()
    elif "--demo" in sys.argv:
        run_demo()
    else:
        run_api()
