"""P12c Step 2: the outbox, the relay, and the email service.

The note is written in the booking's own transaction. The relay publishes it to the broker,
then marks it sent. The email service skips a note it has already handled.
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
    payload: str

    def confirmation(self) -> Confirmation:
        data = json.loads(self.payload)
        return Confirmation(
            data["reservationId"],
            data["guestEmail"],
            data["room"],
            date.fromisoformat(data["checkIn"]),
            date.fromisoformat(data["checkOut"]),
        )


@dataclass(frozen=True)
class Delivery:
    """One note as the broker handed it over. entry_id is the broker's id for this copy: a note
    published twice is two entries carrying the same note id."""
    entry_id: str
    note: Note


class Outbox(Protocol):
    def lock_next_unsent(self) -> Note | None: ...
    def mark_sent(self, note_id: int) -> None: ...


class Publisher(Protocol):
    def publish(self, note: Note) -> None: ...


class EmailLog(Protocol):
    def record(self, note_id: int, reservation_id: str) -> bool: ...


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
    return " ".join(str(error).split()) or type(error).__name__


def reconnect_quietly(broker: object) -> None:
    reconnect = getattr(broker, "reconnect", None)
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


def handle(delivery: Delivery, emails: EmailLog, sender: NotificationSender) -> bool:
    """Sends the note's email unless this note was handled before. True if an email went out.

    The note id decides, not the broker's entry id: a note the relay published twice arrives as two
    entries with one note id, and must still be one email.
    """
    note = delivery.note
    if not emails.record(note.id, note.reservation_id):
        print(f"Note {note.id} again: already handled, no second email.", flush=True)
        return False
    sender.send_confirmation(note.confirmation())
    print(f"Email for {note.reservation_id} sent (note {note.id}).", flush=True)
    return True


class PostgresEmailLog:
    """The emails table, on one transaction of the email service's own connection."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def record(self, note_id: int, reservation_id: str) -> bool:
        # The primary key answers: a row comes back only if this note id was not there yet.
        row = self._session.execute(
            text(
                "INSERT INTO emails (note_id, reservation_id) VALUES (:note, :reservation)"
                " ON CONFLICT (note_id) DO NOTHING RETURNING note_id"
            ),
            {"note": note_id, "reservation": reservation_id},
        ).first()
        return row is not None


class EmailService:
    """Reads the broker every 200 ms on its own connections, for as long as the app runs."""

    def __init__(self, engine: Engine, broker: object, sender: NotificationSender) -> None:
        self._engine = engine
        self._broker = broker
        self._sender = sender
        self._stopping = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, name="email-service", daemon=True).start()

    def stop(self) -> None:
        self._stopping.set()

    def pass_once(self) -> int:
        handled = 0
        for delivery in self._broker.read():
            with Session(self._engine) as session, session.begin():
                handle(delivery, PostgresEmailLog(session), self._sender)
            # Acknowledged only after the commit. Killed before this line, the note stays pending
            # with the broker and is handed back after the restart - and the emails table, not the
            # broker, decides whether that means a second email.
            self._broker.acknowledge(delivery)
            handled += 1
        return handled

    def _run(self) -> None:
        failing = False
        ready = False
        while not self._stopping.is_set():
            try:
                if not ready:
                    self._broker.ensure_group()
                    ready = True
                handled = self.pass_once()
            except Exception as error:
                if not failing:
                    print(f"Email service: {describe(error)} - trying again every second.", flush=True)
                failing = True
                ready = False
                reconnect_quietly(self._broker)
                self._stopping.wait(1)
                continue
            if failing:
                print("Email service: reading again.", flush=True)
                failing = False
            if not handled:
                self._stopping.wait(0.2)
