"""P12b - Hotel booking: two databases (hotel + payments) committed together with two-phase commit.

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
from typing import Callable

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
import uvicorn
from fastapi.responses import Response
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from hotel_booking.api import CountingReservationStore, Stats, create_app, problem
from hotel_booking.api_cache import AvailabilityCache, RedisKeyValueStore
from hotel_booking.api_commit import DecisionNotWritten, PostgresDecisionLog, PostgresParticipant, TwoPhaseCommit
from hotel_booking.api_reads import ReadAnswer, ReadFrom, ReadYourWrites
from hotel_booking.notifications.internal import EmailNotificationSender
from hotel_booking.notifications.broker import RedisStreamBroker
from hotel_booking.notifications.outbox import EmailService, OutboxNotificationSender, OutboxRelay
from hotel_booking.payments import PaymentStatus
from hotel_booking.payments.internal import InMemoryPaymentService, PostgresPaymentService, STARTING_BALANCES
from hotel_booking.reservations import BookingResult, BookingService, DateRange, Guest
from hotel_booking.reservations.internal import (InMemoryReservationStore, PostgresIdempotencyStore,
                                                 PostgresReservationStore)
from hotel_booking.rooms import Room
from hotel_booking.rooms.internal import InMemoryRoomCatalog, PostgresRoomCatalog

R7 = Room("R7", "Standard", Decimal("100.00"))
R8 = Room("R8", "Deluxe", Decimal("150.00"))
MAYA = Guest("Maya", "maya@example.com")
OMAR = Guest("Omar", "omar@example.com")
NORA = Guest("Nora", "nora@example.com")

# The wiring: the only app code that imports the internal modules.
CATALOG = InMemoryRoomCatalog([R7, R8])


def nov(check_in: int, check_out: int) -> DateRange:
    return DateRange(date(2026, 11, check_in), date(2026, 11, check_out))


def names(rooms: list[Room]) -> str:
    return ", ".join(room.number for room in rooms)


def run_demo() -> None:
    store = InMemoryReservationStore()
    email = EmailNotificationSender()
    service = BookingService(CATALOG.all(), store, email, InMemoryPaymentService(STARTING_BALANCES))

    print(f"Free rooms 12-14 Nov: {names(service.find_free_rooms(nov(12, 14)))}")
    print(f"Maya books R7 12-14 Nov: {service.reserve(MAYA, R7, nov(12, 14))}")
    print(f"Omar books R7 13-15 Nov: {service.reserve(OMAR, R7, nov(13, 15))}")
    print(f"Nora books R7 14-16 Nov: {service.reserve(NORA, R7, nov(14, 16))}")
    print(f"Omar books R8 15-15 Nov: {service.reserve(OMAR, R8, nov(15, 15))}")
    print(f"Free rooms 12-14 Nov: {names(service.find_free_rooms(nov(12, 14)))}")
    print(f"Maya cancels R101: {service.cancel('R101')}")
    print(f"Free rooms 12-14 Nov: {names(service.find_free_rooms(nov(12, 14)))}")
    print(f"Confirmation emails sent: {email.sent}")


def run_race() -> None:
    store = InMemoryReservationStore()
    # Each request now spends half a second between checking and saving.
    service = BookingService(CATALOG.all(), store, EmailNotificationSender(), InMemoryPaymentService(STARTING_BALANCES),
                             slow_step_seconds=float(os.getenv("HOTEL_SLOW_STEP", "0.5")))
    stay = nov(12, 14)
    results: dict[str, BookingResult] = {}

    print("Maya and Omar both book R7 for 12-14 Nov at the same moment...")
    maya_request = threading.Thread(target=lambda: results.update(Maya=service.reserve(MAYA, R7, stay)))
    omar_request = threading.Thread(target=lambda: results.update(Omar=service.reserve(OMAR, R7, stay)))
    maya_request.start()
    time.sleep(0.1)  # Omar clicks a moment after Maya
    omar_request.start()
    maya_request.join()
    omar_request.join()

    print(f"Maya: {results['Maya']}")
    print(f"Omar: {results['Omar']}")
    confirmed = store.count_confirmed(R7, stay)
    print(f"Confirmed reservations for R7 on 12-14 Nov: {confirmed}")
    print("Double booking! Both requests checked before either one saved."
          if confirmed > 1 else "Only one guest has R7.")


class ReadOnlyPayments:
    """Reads never touch the payments database."""

    def take_deposit(self, reservation_id: str, guest_email: str, amount: Decimal) -> PaymentStatus:
        raise AssertionError("reads never touch the payments database")


def run_api() -> None:
    # The wiring for the web app: PostgreSQL from docker-compose.yml (HOTEL_DB_PORT only if 5432 is taken).
    engine = create_engine(f"postgresql+psycopg://hotel:hotel@localhost:{os.getenv('HOTEL_DB_PORT', '5432')}/hotel")
    # P12: the same tables on the replica, through a second engine: one engine is one database.
    replica = create_engine(f"postgresql+psycopg://hotel:hotel@localhost:{os.getenv('HOTEL_REPLICA_PORT', '5433')}/hotel")
    # P12b: the payments database (a stopped DB must answer at once; pool_pre_ping reconnects after restart).
    payments_url = f"postgresql+psycopg://hotel:hotel@localhost:{os.getenv('HOTEL_PAYMENTS_PORT', '5434')}/payments"
    payments = create_engine(payments_url, pool_pre_ping=True, connect_args={"connect_timeout": 2})
    # The coordinator's own small pools, one per database; nothing connects until needed.
    hotel_commits = create_engine(engine.url, pool_size=2, max_overflow=0, pool_pre_ping=True)
    payments_commits = create_engine(payments_url, pool_size=2, max_overflow=0, pool_pre_ping=True,
                                     connect_args={"connect_timeout": 2})

    def between_phases(transaction: str) -> None:
        # The coordinator dies after the decision is written and before anybody is told. os._exit stops the
        # process at once, the way a crash does: nothing unwinds, nothing is sent.
        if os.getenv("HOTEL_CRASH_BETWEEN_PHASES") == "1":
            print(f"HOTEL_CRASH_BETWEEN_PHASES: booking-{transaction} and payment-{transaction} are prepared "
                  "and the decision is written; stopping before either database is told.", flush=True)
            os._exit(1)

    coordinator = TwoPhaseCommit(PostgresDecisionLog(hotel_commits), between_phases)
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

    # P12c Step 2: the relay and the email service, each on its own connections - one to the hotel
    # database, one to the broker - so neither ever waits for a connection a request is holding.
    def new_broker() -> RedisStreamBroker:
        # No retries inside the Redis client, and two-second timeouts: a broker that is down shows up
        # in the relay's and the email service's own loops, which say so once and try every second.
        broker_port = int(os.getenv("HOTEL_BROKER_PORT", "6380"))
        return RedisStreamBroker(lambda: redis.Redis(host="localhost", port=broker_port, decode_responses=True,
                                                     retry=Retry(NoBackoff(), 0), socket_connect_timeout=2,
                                                     socket_timeout=2))

    def before_mark(note_id: int) -> None:
        # Step 2: the relay dies after the broker has the note and before the outbox says so.
        if os.getenv("HOTEL_CRASH_BEFORE_MARK") == "1":
            print(f"HOTEL_CRASH_BEFORE_MARK: note {note_id} is published and not marked sent - stopping now.",
                  flush=True)
            os._exit(1)

    relay = OutboxRelay(create_engine(engine.url, pool_size=1, max_overflow=0, pool_pre_ping=True),
                        new_broker(), before_mark)
    emails = EmailService(create_engine(engine.url, pool_size=1, max_overflow=0, pool_pre_ping=True),
                          new_broker(), email)
    relay.start()
    emails.start()

    def unit_of_work(work):
        # One request: the reservations and the idempotency keys share one session and one
        # transaction. The key store is not wrapped by the counting store, so GET /stats is
        # unchanged. Commit only for a 2xx answer, so a refused booking leaves no key behind.
        session = Session(engine)
        payments_session = Session(payments)
        try:
            transaction = session.begin()
            store = PostgresReservationStore(session, rooms)
            keys = PostgresIdempotencyStore(session)
            deposits = PostgresPaymentService(payments_session)
            service = BookingService(rooms, CountingReservationStore(store, stats),
                                     OutboxNotificationSender(session), deposits,
                                     slow_step_seconds=slow_step)
            answer = work(service, keys)
            store.save_changes()
            if not 200 <= answer.status_code < 300:
                transaction.rollback()     # and the payments transaction, if any, when its session closes
                return answer
            if deposits.taken_for is None:
                # A cancel, or a retry answered from its key: only the hotel database changed.
                transaction.commit()
                return answer
            # Two databases changed. They commit together, or neither does.
            try:
                outcome = coordinator.commit(deposits.taken_for, [
                    PostgresParticipant("booking", session, hotel_commits),
                    PostgresParticipant("payment", payments_session, payments_commits),
                ])
            except DecisionNotWritten:
                # Both promises may still be prepared. Do not roll them back.
                transaction.transaction = None
                try:
                    session.connection().invalidate()
                except Exception:
                    pass
                try:
                    payments_session.connection().invalidate()
                except Exception:
                    pass
                session.expire_all()
                raise
            # PREPARE TRANSACTION ended both server-side transactions; drop SA tracking so close()
            # does not issue a plain ROLLBACK against an already-prepared transaction.
            transaction.transaction = None
            try:
                session.connection().invalidate()
            except Exception:
                pass
            try:
                payments_session.connection().invalidate()
            except Exception:
                pass
            session.expire_all()
            if outcome.value == "Aborted":
                return problem(503, "NotBooked",
                               "The two databases could not both promise to commit, so nothing was booked.")
            return answer
        finally:
            payments_session.close()
            session.close()

    def read_on(database: Engine, work: Callable[[BookingService], Response]) -> Response:
        # Closing the session ends the read's implicit transaction without saving anything.
        with Session(database) as session:
            store = PostgresReservationStore(session, rooms)
            return work(BookingService(rooms, CountingReservationStore(store, stats), EmailNotificationSender(), ReadOnlyPayments()))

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
            create_app(rooms, unit_of_work, reads, own_writes, stats, cache),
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
