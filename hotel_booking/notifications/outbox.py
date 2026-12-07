"""P12c Step 2: the outbox and the relay.

The note is written in the booking's own transaction. The relay publishes it to the broker,
then marks it sent. The email service (email_service.py) skips a note it has already handled.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import date
from typing import Callable, Protocol

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from hotel_booking.notifications import Confirmation, NotificationSender

CONFIRMED_EVENT = "BookingConfirmed"


@dataclass(frozen=True)
class Note:
    id: int
    event: str
    reservation_id: str
    payload: str      # payload = JSON text

    def confirmation(self) -> Confirmation:
        data = json.loads(self.payload)
        return Confirmation(
            data["reservationId"],
            data["guestEmail"],
            data["room"],
            date.fromisoformat(data["checkIn"]),
            date.fromisoformat(data["checkOut"]),
        )


class Outbox(Protocol):
    def lock_next_unsent(self) -> Note | None: ...
    def mark_sent(self, note_id: int) -> None: ...


class Publisher(Protocol):
    def publish(self, note: Note) -> None: ...


class OutboxNotificationSender:
    """Keeps the NotificationSender promise by writing a row, not by sending anything.

    It writes on the session it is given - the booking's own - so the note and the booking commit
    together or not at all. There is no try/except here on purpose: a note that cannot be written
    must fail the booking, or the booking would commit with nothing remembering that an email is owed.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def send_confirmation(self, confirmation: Confirmation) -> None:
        payload = {
            "reservationId": confirmation.reservation_id,
            "guestEmail": confirmation.guest_email,
            "room": confirmation.room_number,
            "checkIn": confirmation.check_in.isoformat(),
            "checkOut": confirmation.check_out.isoformat(),
        }
        self._session.execute(
            text(
                "INSERT INTO outbox (event, reservation_id, payload) "
                "VALUES (:event, :id, CAST(:payload AS jsonb))"
            ),
            {"event": CONFIRMED_EVENT, "id": confirmation.reservation_id, "payload": json.dumps(payload)},
        )


def relay_one(outbox: Outbox, broker: Publisher, before_mark: Callable[[int], None]) -> bool:
    """Publishes the oldest unsent note, then marks it sent. False when there was none.

    The order is the whole point. Marking first and crashing would lose the note for ever;
    publishing first and crashing only sends it twice - and the email service skips a note it has
    already handled. before_mark is where Step 2's crash switch stops the app.
    """
    note = outbox.lock_next_unsent()
    if note is None:
        return False
    broker.publish(note)          # 1. tell the broker
    before_mark(note.id)
    outbox.mark_sent(note.id)     # 2. only then write down that it was told
    return True


class PostgresOutbox:
    """The relay's view of the outbox table for one pass: one transaction, one note."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def lock_next_unsent(self) -> Note | None:
        # FOR UPDATE SKIP LOCKED: the row stays locked until this pass commits, and a second relay
        # (a second app instance) skips it instead of publishing it at the same moment.
        row = self._session.execute(text(
            "SELECT id, event, reservation_id, payload::text AS payload FROM outbox WHERE NOT sent"
            " ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"
        )).first()
        return None if row is None else Note(row.id, row.event, row.reservation_id, row.payload)

    def mark_sent(self, note_id: int) -> None:
        self._session.execute(text("UPDATE outbox SET sent = true WHERE id = :id"), {"id": note_id})


def describe(error: Exception) -> str:
    """One line for the log: what kind of outage this was, without a psycopg stack trace."""
    from redis.exceptions import ConnectionError as RedisConnectionError
    from redis.exceptions import TimeoutError as RedisTimeoutError
    from sqlalchemy.exc import OperationalError

    if isinstance(error, (RedisConnectionError, RedisTimeoutError)):
        return "the broker did not answer"
    if isinstance(error, OperationalError):
        return "the hotel database did not answer"
    return " ".join(str(error).split()) or type(error).__name__


def reconnect_quietly(obj: object) -> None:
    reconnect = getattr(obj, "reconnect", None)
    if reconnect is None:
        return
    try:
        reconnect()
    except Exception:
        pass


class OutboxRelay:
    """Runs relay_one every 200 ms on its own connection, for as long as the app runs.

    A relay that stopped at its first error would be the lost email again, so an error is printed
    and the next pass simply tries again.
    """

    def __init__(self, engine: Engine, broker: Publisher, before_mark: Callable[[int], None]) -> None:
        self._engine = engine
        self._broker = broker
        self._before_mark = before_mark
        self._stopping = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, name="outbox-relay", daemon=True).start()

    def stop(self) -> None:
        self._stopping.set()

    def pass_once(self) -> bool:
        with Session(self._engine) as session, session.begin():
            return relay_one(PostgresOutbox(session), self._broker, self._before_mark)

    def _run(self) -> None:
        failing = False
        while not self._stopping.is_set():
            try:
                published = self.pass_once()
            except Exception as error:
                # Said once, not every second: the relay keeps trying quietly until it works again.
                if not failing:
                    print(f"Relay: {describe(error)} - trying again every second.", flush=True)
                failing = True
                reconnect_quietly(self._broker)
                self._stopping.wait(1)
                continue
            if failing:
                print("Relay: publishing again.", flush=True)
                failing = False
            if not published:
                self._stopping.wait(0.2)  # nothing to send; after a note, look again at once
