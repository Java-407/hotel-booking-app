# Hotel booking · ASDA course project (23-309 SW)

**English** · [O'zbekcha](README.md)

The hotel booking app built across the Advanced Software Design & Architecture practices.
Current state: **P12b**, a modular monolith with four modules (Rooms, Reservations, Payments, Notifications)
behind an HTTP API on http://localhost:5080, with its rooms and reservations in PostgreSQL and the
booking rule protected by a PostgreSQL exclusion constraint. On top of P09 it also has the P08 Redis
cache for the free-room search, **GET /stats** and the measurement tool **tools/measure.py**.
From P10 confirmations leave the request on a bounded background queue. From P11 a booking may carry an
optional **Idempotency-Key** header: a retry with the same key returns the same reservation instead of
a 409, the same key with a different request answers **422**, and clients retry with the backoff in
**hotel_booking/api_retry.py**. From P12 reads go to a replica (with a read-your-writes window). From P12b
a booking takes a 120 EUR/night deposit from a second PostgreSQL database (`payments`), and the booking
and deposit are committed together with two-phase commit (PREPARE/COMMIT PREPARED) or both rolled back.

## Run

Python 3.10 or newer and Docker Desktop.

```text
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt

docker compose up -d             # hotel DB + replica + payments DB + Redis (init scripts run on first start only)
python main.py                   # the API on http://localhost:5080 (contract: /openapi.yaml)
python main.py --demo            # the nine-line demo, with the data in lists
python main.py --race            # two guests book R7 at the same moment; only one gets it
python tools/measure.py          # 1,000 searches and the GET /stats difference

$env:HOTEL_PORT = "5081"         # a second instance (default 5080)
$env:HOTEL_SLOW_STEP = "1"       # widen the race window (default 0)
$env:HOTEL_REDIS_PORT = "6379"   # the Redis port (default 6379)
$env:HOTEL_PAYMENTS_PORT = "5434"# the payments DB port (default 5434)
$env:HOTEL_CRASH_BETWEEN_PHASES = "1" # experiment only: stop after the 2PC decision is written
python main.py
python tools/race_http.py http://localhost:5081   # prints DOUBLE BOOKED or CORRECT
```

Checks: 36 tests (behaviour, API, queue, idempotency, replica reads, deposit and 2PC) and the three module borders from `pyproject.toml`.

```text
python -m unittest -v
lint-imports                     # expected: Contracts: 3 kept, 0 broken.
```

Stop the database and the cache with `docker compose down` (add `-v` only to delete the database's data). After changing `db/init.sql` or `db/payments.sql` run `docker compose down -v && docker compose up -d --wait` (init scripts run only on first start; this deletes local volumes).

## Layout

```text
hotel_booking/
├── rooms/           Room, RoomCatalog              | internal: InMemory/PostgresRoomCatalog
├── reservations/    BookingService, the booking rule | internal: InMemory/PostgresReservationStore
├── payments/        PaymentStatus, PaymentService  | internal: InMemory/PostgresPaymentService
├── notifications/   Confirmation, NotificationSender | internal: Email/Sms senders
├── api.py           the HTTP endpoints, outside the four modules
├── api_commit.py    two-phase commit coordinator (2PC), outside the four modules
├── api_cache.py     the search cache in Redis, outside the four modules
└── api_retry.py     retry with backoff, jitter and a deadline, outside the four modules
main.py              the wiring: the only app file that names internal code
db/init.sql          hotel tables (rooms, reservations, idempotency_keys, decisions)
db/payments.sql      payments tables (accounts, payments)
tools/race_http.py   two HTTP bookings against a running app (Python standard library only)
tools/measure.py     1,000 searches against a running app (Python standard library only)
tools/commit_cost.py 2PC cost measurement (stdlib + psycopg)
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
| `docs/adr-006-read-replica.md` | P12: read replica / read-your-writes decision |
| `docs/replica-lag.md` | P12: replica lag measurement |
| `docs/adr-007-two-phase-commit.md` | P12b: two-phase commit across two databases |
| `docs/two-databases.md` | P12b: manual 2PC trace (one-after-the-other, PREPARE, crash) |
| `docs/two-phase-cost.md` | P12b: 2PC cost (median/p95) |
| `docs/himoya-izohlari.md` | Explanations in Uzbek for the individual defense |



