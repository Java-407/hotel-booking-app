"""P07 - Hotel booking: the P06 app behind an HTTP API, with its reservations in PostgreSQL.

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
import uvicorn
from fastapi.responses import Response
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from hotel_booking.api import CountingReservationStore, Stats, create_app
from hotel_booking.api_cache import AvailabilityCache, RedisKeyValueStore
from hotel_booking.api_reads import ReadAnswer, ReadFrom, ReadYourWrites
from hotel_booking.notifications.internal import EmailNotificationSender, QueuedNotificationSender
from hotel_booking.payments.internal import SimulatedPaymentService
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
    service = BookingService(CATALOG.all(), store, email, SimulatedPaymentService())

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
    service = BookingService(CATALOG.all(), store, EmailNotificationSender(), SimulatedPaymentService(),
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


def run_api() -> None:
    # The wiring for the web app: PostgreSQL from docker-compose.yml (HOTEL_DB_PORT only if 5432 is taken).
    engine = create_engine(f"postgresql+psycopg://hotel:hotel@localhost:{os.getenv('HOTEL_DB_PORT', '5432')}/hotel")
    # P12: the same tables on the replica, through a second engine: one engine is one database.
    replica = create_engine(f"postgresql+psycopg://hotel:hotel@localhost:{os.getenv('HOTEL_REPLICA_PORT', '5433')}/hotel")
    # P12: how long a guest's own reads stay on the primary after she writes. It must be far longer
    # than the lag measured in Step 2; HOTEL_READ_YOUR_WRITES_SECONDS changes it.
    own_writes = ReadYourWrites(
        lambda: datetime.now(timezone.utc),
        timedelta(seconds=int(os.getenv("HOTEL_READ_YOUR_WRITES_SECONDS", "5"))),
    )
    rooms = PostgresRoomCatalog(engine).all()
    email = EmailNotificationSender(send_seconds=float(os.getenv("HOTEL_EMAIL_SECONDS", "0")))
    notifications = QueuedNotificationSender(
        email,
        capacity=int(os.getenv("HOTEL_QUEUE_CAPACITY", "10")),
        workers=int(os.getenv("HOTEL_WORKERS", "1")),
    )
    payments = SimulatedPaymentService()
    slow_step = float(os.getenv("HOTEL_SLOW_STEP", "0"))
    port = int(os.getenv("HOTEL_PORT", "5080"))
    stats = Stats()
    client = redis.Redis(host="localhost", port=int(os.getenv("HOTEL_REDIS_PORT", "6379")), decode_responses=True)
    client.ping()
    cache = AvailabilityCache(RedisKeyValueStore(client))

    def unit_of_work(work):
        # One request: the reservations and the idempotency keys share one session and one
        # transaction. The key store is not wrapped by the counting store, so GET /stats is
        # unchanged. Commit only for a 2xx answer, so a refused booking leaves no key behind.
        with Session(engine) as session:
            transaction = session.begin()
            store = PostgresReservationStore(session, rooms)
            keys = PostgresIdempotencyStore(session)
            service = BookingService(rooms, CountingReservationStore(store, stats), notifications, payments,
                                     slow_step_seconds=slow_step)
            answer = work(service, keys)
            store.save_changes()
            if 200 <= answer.status_code < 300:
                transaction.commit()
            else:
                transaction.rollback()
            return answer

    def read_on(database: Engine, work: Callable[[BookingService], Response]) -> Response:
        # Closing the session ends the read's implicit transaction without saving anything.
        with Session(database) as session:
            store = PostgresReservationStore(session, rooms)
            return work(BookingService(rooms, CountingReservationStore(store, stats), notifications, payments))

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
            create_app(rooms, unit_of_work, reads, own_writes, stats, cache, notifications.counts),
            host="localhost",
            port=port,
        )
    finally:
        # P10 Step 6: drain the queue before the worker stops, so a polite shutdown owes nobody
        # an email. Nothing here helps with kill -9: see docs/queue-trace.md.
        print("Draining the notification queue...")
        notifications.close(drain=True)
        print(f"Notification worker stopped. {notifications.counts()}")


if __name__ == "__main__":
    if "--race" in sys.argv:
        run_race()
    elif "--demo" in sys.argv:
        run_demo()
    else:
        run_api()


