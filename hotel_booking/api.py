"""The HTTP API: endpoints that turn HTTP requests into BookingService and saga calls and back.

It lives outside the four modules and uses only their public contracts. main.py decides
which store the endpoints use, through the hotel callable.
"""
from __future__ import annotations

import hashlib
import re
import threading
from datetime import date
from pathlib import Path
from typing import Any, Callable

from fastapi import Body, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from hotel_booking.api_cache import AvailabilityCache
from hotel_booking.api_reads import ReadAnswer, ReadFrom, ReadYourWrites, answered
from hotel_booking.api_saga import BookingSaga, Hotel, HotelWork, Outcome, SagaAnswer
from hotel_booking.notifications import NotificationCounts
from hotel_booking.reservations import (BookingService, DateRange, Guest, IdempotencyStore,
                                        Reservation, ReservationStore, SpecialRequestEdit,
                                        SpecialRequestState)
from hotel_booking.rooms import Room

# A read: the wiring hands over a BookingService and the endpoint returns the HTTP answer it wants sent.
Reader = Callable[[ReadFrom, Callable[[BookingService], Response]], ReadAnswer]

FIELDS = ("guestName", "guestEmail", "room", "checkIn", "checkOut")
BODY_DETAIL = "The body must be JSON with guestName, guestEmail, room, checkIn and checkOut."
DATE_DETAIL = "checkIn and checkOut must be dates such as 2026-11-12."
SPECIAL_REQUEST_LIMIT = 200
MAX_COUNTER = 1_000_000
EDIT_DETAIL = ("The body must be JSON with specialRequest (text of 1 to 200 characters, or null) "
               "and basedOn (an object of whole-number counters).")


class Stats:
    """Thread-safe counters for GET /stats: searches and what the search cost."""

    def __init__(self) -> None:
        self._counts = {"searches": 0, "databaseQueries": 0, "cacheHits": 0, "cacheMisses": 0}
        self._lock = threading.Lock()

    def add(self, name: str) -> None:
        with self._lock:
            self._counts[name] = self._counts.get(name, 0) + 1

    def as_dict(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)


class CountingReservationStore:
    """Wraps a ReservationStore and counts the calls that reach the database."""

    def __init__(self, store: ReservationStore, stats: Stats) -> None:
        self._store = store
        self._stats = stats

    def next_reservation_id(self) -> str:
        return self._store.next_reservation_id()

    def count(self) -> int:
        self._stats.add("databaseQueries")
        return self._store.count()

    def has_overlap(self, room: Room, stay: DateRange) -> bool:
        self._stats.add("databaseQueries")
        return self._store.has_overlap(room, stay)

    def save(self, reservation: Reservation) -> None:
        self._stats.add("databaseQueries")
        self._store.save(reservation)

    def find(self, reservation_id: str) -> Reservation | None:
        self._stats.add("databaseQueries")
        return self._store.find(reservation_id)

    def count_confirmed(self, room: Room, stay: DateRange) -> int:
        self._stats.add("databaseQueries")
        return self._store.count_confirmed(room, stay)

    def lock_special_request(self, reservation_id: str) -> SpecialRequestState | None:
        self._stats.add("databaseQueries")
        return self._store.lock_special_request(reservation_id)

    def write_special_request(self, reservation_id: str, text: str | None, version: dict[str, int]) -> None:
        self._stats.add("databaseQueries")
        self._store.write_special_request(reservation_id, text, version)

    def keep_clash(self, reservation_id: str, kept: SpecialRequestState,
                   other_text: str | None, other_version: dict[str, int]) -> None:
        self._stats.add("databaseQueries")
        self._store.keep_clash(reservation_id, kept, other_text, other_version)


def problem(status: int, title: str, detail: str) -> JSONResponse:
    """Problem details (RFC 9457): every error has the same three keys."""
    return JSONResponse({"title": title, "status": status, "detail": detail}, status,
                        media_type="application/problem+json")


def parse_date(text: Any) -> date | None:
    """A date written exactly like 2026-11-12, otherwise None."""
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def to_http(answer: SagaAnswer) -> JSONResponse:
    """Turns the saga's answer into an HTTP status code and a JSON body."""
    if answer.outcome == Outcome.BOOKED:
        return JSONResponse({"id": answer.reservation_id, "status": "Confirmed", "notificationFailed": False}, 201)
    if answer.outcome == Outcome.DEPOSIT_DECLINED:
        return problem(402, "DepositDeclined", "The card company declined the deposit for this stay. Nothing was taken.")
    if answer.outcome == Outcome.ROOM_WITHDRAWN:
        return problem(409, "RoomWithdrawn", "The room went out of service before the booking could be confirmed. Any deposit taken is being refunded.")
    if answer.outcome == Outcome.DEPOSIT_UNCONFIRMED:
        return problem(503, "DepositUnconfirmed", "The card company did not answer, so nothing was booked. Any deposit it took will be refunded.")
    if answer.in_progress:
        response = problem(409, "BookingInProgress", "This booking is still being made. Send the same request again in a moment.")
        response.headers["Retry-After"] = "1"
        return response
    if answer.key_reused:
        return problem(422, "IdempotencyKeyReused", "This key was used for a different request.")
    if answer.refused == "Unavailable":
        return problem(409, "Unavailable", "The room is booked, or out of service, for at least one night of this stay.")
    return problem(400, "InvalidDates", "checkOut must be after checkIn.")


def edit_to_http(edit: SpecialRequestEdit, reservation_id: str) -> Response:
    if edit.outcome == "Applied":
        return JSONResponse({"id": reservation_id, "specialRequest": edit.text, "version": edit.version})
    if edit.outcome == "Stale":
        return problem(409, "VersionStale", "Your copy is older than the reservation's: read it again, then make your change.")
    if edit.outcome == "Clash":
        return problem(409, "EditClash", "This change and the reservation's were made without seeing each other. Both are kept; the front desk will decide.")
    if edit.outcome == "Ahead":
        return problem(400, "InvalidRequest", "basedOn counts changes on machine A that machine A never made.")
    return problem(404, "NotFound", f"There is no confirmed reservation {reservation_id}.")


def parse_edit(body: Any) -> tuple[str | None, dict[str, int]] | None:
    """The special request and the version it was based on, or None if the body is not that."""
    if not isinstance(body, dict) or "specialRequest" not in body or "basedOn" not in body:
        return None
    request_text, based_on = body["specialRequest"], body["basedOn"]
    # null is the only way to say "nothing": an empty text is refused, not stored as a second "nothing".
    if request_text is not None and (not isinstance(request_text, str) or not 1 <= len(request_text) <= SPECIAL_REQUEST_LIMIT):
        return None
    if not isinstance(based_on, dict) or not all(
            isinstance(name, str) and type(count) is int and 0 <= count <= MAX_COUNTER for name, count in based_on.items()):
        return None
    return request_text, based_on


def hash_request(body: dict[str, str]) -> str:
    """The request's fingerprint: a different request under the same key is refused, not replayed."""
    return hashlib.md5("|".join(body[field] for field in FIELDS).encode("utf-8")).hexdigest()


def availability_response(check_in: str, check_out: str, free: list[Room], after: str, limit: str) -> JSONResponse:
    """The search body, with cursor pagination: the rooms after the last one the client has seen."""
    rest = sorted((room for room in free if room.number > after), key=lambda room: room.number)
    page = rest[:int(limit)]
    return JSONResponse({
        "checkIn": check_in, "checkOut": check_out,
        "rooms": [{"number": room.number, "type": room.type} for room in page],
        "next": page[-1].number if len(rest) > len(page) else None,
    })


def create_app(
    rooms: list[Room],
    hotel: Hotel,
    saga: BookingSaga,
    reads: Reader,
    own_writes: ReadYourWrites,
    stats: Stats,
    cache: AvailabilityCache,
    notification_counts: Callable[[], NotificationCounts] | None = None,
) -> FastAPI:
    # docs/openapi.yaml is the contract, so FastAPI must not publish one of its own.
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @app.exception_handler(RequestValidationError)
    def not_json(request, error) -> JSONResponse:
        return problem(400, "InvalidRequest", BODY_DETAIL)

    @app.get("/openapi.yaml")
    def contract() -> Response:
        return Response(Path("docs/openapi.yaml").read_text(encoding="utf-8"), media_type="application/yaml")

    @app.get("/stats")
    def get_stats() -> dict[str, int]:
        result = stats.as_dict()
        if notification_counts is not None:
            counts = notification_counts()
            result.update({
                "notificationsAccepted": counts.accepted,
                "notificationsRejected": counts.rejected,
                "notificationsCompleted": counts.completed,
                "notificationsQueued": counts.queued,
            })
        return result

    @app.get("/rooms/availability")
    def find_free_rooms(
        request: Request,
        checkIn: str = "",
        checkOut: str = "",
        limit: str = "20",
        after: str = "",
    ) -> Response:
        check_in, check_out = parse_date(checkIn), parse_date(checkOut)
        if check_in is None or check_out is None:
            return problem(400, "InvalidDates", DATE_DETAIL)
        stay = DateRange(check_in, check_out)
        if not stay.is_valid():
            return problem(400, "InvalidDates", "checkOut must be after checkIn.")
        if not re.fullmatch(r"[0-9]{1,3}", limit) or not 1 <= int(limit) <= 100:
            return problem(400, "InvalidRequest", "limit must be a whole number from 1 to 100.")

        stats.add("searches")
        key = cache.key(checkIn, checkOut)
        cached = cache.get(key)
        if cached is not None:
            stats.add("cacheHits")
            cached_numbers = set(cached.split(",")) if cached else set()
            free = [room for room in rooms if room.number in cached_numbers]
            return availability_response(checkIn, checkOut, free, after, limit)
        stats.add("cacheMisses")

        def search(service: BookingService) -> Response:
            free = service.find_free_rooms(stay)
            cache.set(key, ",".join(sorted(room.number for room in free)))
            return availability_response(checkIn, checkOut, free, after, limit)

        return answered(reads(own_writes.choose(request), search))

    @app.post("/reservations")
    def reserve(body: Any = Body(None), idempotency_key: str | None = Header(None, alias="Idempotency-Key")) -> Response:
        if not isinstance(body, dict) or not all(isinstance(body.get(field), str) and body[field] for field in FIELDS):
            return problem(400, "InvalidRequest", BODY_DETAIL)
        check_in, check_out = parse_date(body["checkIn"]), parse_date(body["checkOut"])
        if check_in is None or check_out is None:
            return problem(400, "InvalidDates", DATE_DETAIL)
        room = next((room for room in rooms if room.number == body["room"]), None)
        if room is None:
            return problem(400, "UnknownRoom", f"There is no room {body['room']}.")

        guest = Guest(body["guestName"], body["guestEmail"])
        stay = DateRange(check_in, check_out)
        request_hash = hash_request(body)
        key = idempotency_key.strip() if idempotency_key else ""

        answer = saga.book(guest, room, stay, key or None, request_hash)
        response = to_http(answer)
        if response.status_code == 201:
            own_writes.remember(response)  # P12: her next reads go to the primary for a while
        return response

    # P12: one reservation - the guest's booking page. It reads the replica, except for a guest who
    # has just written: she reads the primary, which certainly has her booking.
    @app.get("/reservations/{reservation_id}")
    def read_reservation(request: Request, reservation_id: str) -> Response:
        def find(service: BookingService) -> JSONResponse:
            found = service.find_reservation(reservation_id)
            if found is None:
                return problem(404, "NotFound", f"There is no reservation {reservation_id}.")
            return JSONResponse({
                "id": found.id,
                "room": found.room.number,
                "checkIn": found.stay.check_in.isoformat(),
                "checkOut": found.stay.check_out.isoformat(),
                "status": found.status.value,
                "specialRequest": found.special_request,
                "version": found.version,
            })

        return answered(reads(own_writes.choose(request), find))

    @app.put("/reservations/{reservation_id}/special-request")
    def update_special_request(reservation_id: str, body: Any = Body(None)) -> Response:
        edit = parse_edit(body)
        if edit is None:
            return problem(400, "InvalidRequest", EDIT_DETAIL)
        request_text, based_on = edit
        answer = hotel(lambda work: edit_to_http(
            work.service.edit_special_request(reservation_id, request_text, based_on), reservation_id))
        if answer.status_code == 200:
            own_writes.remember(answer)  # her next read must show her new version, not the replica's old one
        return answer

    @app.delete("/reservations/{reservation_id}")
    def cancel(reservation_id: str) -> Response:
        def work(work: HotelWork) -> Response:
            if not work.service.cancel(reservation_id):
                return problem(404, "NotFound", f"There is no confirmed reservation {reservation_id}.")
            return Response(status_code=204)

        answer = hotel(work)
        if answer.status_code == 204:
            cache.invalidate()
            own_writes.remember(answer)
        return answer

    return app
