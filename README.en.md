# Hotel booking · ASDA course project (23-309 SW)

**English** · [O'zbekcha](README.md)

The hotel booking app built across the Advanced Software Design & Architecture practices.
Current state: **P11**, a modular monolith with four modules (Rooms, Reservations, Payments, Notifications)
behind an HTTP API on http://localhost:5080, with its rooms and reservations in PostgreSQL and the
booking rule protected by a PostgreSQL exclusion constraint. On top of P09 it also has the P08 Redis
cache for the free-room search, **GET /stats** and the measurement tool **tools/measure.py**.
From P10 confirmations leave the request on a bounded background queue. From P11 a booking may carry an
optional **Idempotency-Key** header: a retry with the same key returns the same reservation instead of
a 409, the same key with a different request answers **422**, and clients retry with the backoff in
**hotel_booking/api_retry.py**.

## Run

Python 3.10 or newer and Docker Desktop.

```text
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt

docker compose up -d             # PostgreSQL with rooms R7 and R8 (db/init.sql) and the Redis cache
python main.py                   # the API on http://localhost:5080 (contract: /openapi.yaml)
python main.py --demo            # the nine-line demo, with the data in lists
python main.py --race            # two guests book R7 at the same moment; only one gets it
python tools/measure.py          # 1,000 searches and the GET /stats difference

$env:HOTEL_PORT = "5081"         # a second instance (default 5080)
$env:HOTEL_SLOW_STEP = "1"       # widen the race window (default 0)
$env:HOTEL_REDIS_PORT = "6379"   # the Redis port (default 6379)
python main.py
python tools/race_http.py http://localhost:5081   # prints DOUBLE BOOKED or CORRECT
```

Checks: 27 tests (12 behaviour + 15 API and queue) and the three module borders from `pyproject.toml`.

```text
python -m unittest -v
lint-imports                     # expected: Contracts: 3 kept, 0 broken.
```

Stop the database and the cache with `docker compose down` (add `-v` only to delete the database's data).

## Layout

```text
hotel_booking/
├── rooms/           Room, RoomCatalog              | internal: InMemory/PostgresRoomCatalog
├── reservations/    BookingService, the booking rule | internal: InMemory/PostgresReservationStore
├── payments/        PaymentStatus, PaymentService  | internal: SimulatedPaymentService
├── notifications/   Confirmation, NotificationSender | internal: Email/Sms senders
├── api.py           the four HTTP endpoints, outside the four modules
├── api_cache.py     the search cache in Redis, outside the four modules
└── api_retry.py     retry with backoff, jitter and a deadline, outside the four modules
main.py              the wiring: the only app file that names internal code
db/init.sql          the rooms and reservations tables (one per module, no foreign key)
tools/race_http.py   two HTTP bookings against a running app (Python standard library only)
tools/measure.py     1,000 searches against a running app (Python standard library only)
```

## Docs

| File | Practice |
|---|---|
| `docs/requirements.md` | P03: R1–R6 with checks and proof lines |
| `docs/design-notes.md` | P03, P04, P06, P07, P08, P09, P10 and P11 notes |
| `docs/diagrams.drawio` | Use cases, Classes, Sequence - book/cancel, Activity - book (P03); Classes - after (P04); Context map (P05); Modules (P06) |
| `docs/quality-scenarios.md` | P05: stakeholders and S1–S6 |
| `docs/contexts.md` | P05: words, four contexts, rule owners, what crosses each border |
| `docs/adr-001-modular-monolith.md` | P06: the architecture decision |
| `docs/capacity.md` | P07: the capacity estimate |
| `docs/openapi.yaml` | P07: the API contract (three operations, five error titles) |
| `docs/api-check.md` | P07: seven requests against PostgreSQL and the restart check |
| `docs/interleaving.md` | P09: the double-booking interleaving, four measured repairs and psql experiments |
| `docs/adr-003-booking-concurrency.md` | P09: the exclusion-constraint decision |
| `docs/adr-005-idempotent-booking.md` | P11: the safe-retry decision |
| `docs/himoya-izohlari.md` | Explanations in Uzbek for the individual defense |



