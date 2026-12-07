# Hotel booking · ASDA course project (23-309 SW)

**English** · [O'zbekcha](README.md)

The hotel booking app built across the Advanced Software Design & Architecture practices.
Current state: **P12c**, a modular monolith with four modules (Rooms, Reservations, Payments, Notifications)
behind an HTTP API on http://localhost:5080, with its rooms and reservations in PostgreSQL and the
booking rule protected by a PostgreSQL exclusion constraint. On top of P09 it also has the P08 Redis
cache for the free-room search, **GET /stats** and the measurement tool **tools/measure.py**.
From P10 confirmations leave the request on a bounded background queue, and from P12c the confirmation
is a row in the booking's own transaction, carried by an outbox, a relay and a Redis Streams broker to
an email service. From P11 a booking may carry an optional **Idempotency-Key** header: a retry with the
same key returns the same reservation instead of a 409, the same key with a different request answers
**422**, and clients retry with the backoff in **hotel_booking/api_retry.py**. From P12 reads go to a
replica (with a read-your-writes window). From P12c a booking is a saga against a card company: hold the
room as Pending, charge 120 EUR/night under `c-R<n>`, confirm; a refused later step is compensated by
`r-R<n>`, and an unfinished run is recovered when the app starts. The special request carries a version
vector, so an offline edit is kept as a clash instead of being decided by a clock.

## Run

Python 3.10 or newer and Docker Desktop.

```text
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt

docker compose up -d             # hotel DB + replica + payments DB + cache + broker (init scripts run on first start only)
python main.py                   # the API on http://localhost:5080 (contract: /openapi.yaml)
python main.py --demo            # the nine-line demo, with the data in lists
python main.py --race            # two guests book R7 at the same moment; only one gets it
python tools/measure.py          # 1,000 searches and the GET /stats difference

$env:HOTEL_PORT = "5081"         # a second instance (default 5080)
$env:HOTEL_SLOW_STEP = "1"       # widen the race window (default 0)
$env:HOTEL_REDIS_PORT = "6379"   # the cache Redis port (default 6379)
$env:HOTEL_PAYMENTS_PORT = "5434"# the payments DB port (default 5434)
$env:HOTEL_BROKER_PORT = "6380"  # the broker port (default 6380)
$env:HOTEL_EMAIL_SECONDS = "10"  # experiment only: a slow mail sender
$env:HOTEL_CRASH_BEFORE_MARK = "1"   # experiment only: relay dies before marking a note sent
$env:HOTEL_CRASH_AFTER_CHARGE = "1"  # experiment only: app dies after the card charge
python main.py
python tools/race_http.py http://localhost:5081   # prints DOUBLE BOOKED or CORRECT
```

Checks: 50 tests (behaviour, API, queue, idempotency, replica reads, outbox, saga, versions) and the three module borders from `pyproject.toml`.

```text
python -m unittest -v
lint-imports                     # expected: Contracts: 3 kept, 0 broken.
```

Stop the database and the cache with `docker compose down` (add `-v` only to delete the database's data). After changing `db/init.sql` or `db/payments.sql` run `docker compose down -v && docker compose up -d --wait` (init scripts run only on first start; this deletes local volumes).

## Layout

```text
hotel_booking/
├── rooms/           Room, RoomCatalog, FrontDesk    | internal: InMemory/Postgres catalog and front desk
├── reservations/    BookingService, version vectors | internal: InMemory/Postgres stores
├── payments/        CardCompany, charge and refund  | internal: InMemory/Postgres card company
├── notifications/   Confirmation, NotificationSender | internal: Email/Sms senders
│   ├── outbox.py, broker.py, email_service.py        | the outbox, relay, broker and email service
├── api.py           the HTTP endpoints, outside the four modules
├── api_saga.py      the booking saga and its storage, outside the four modules
├── api_cache.py     the search cache in Redis, outside the four modules
└── api_retry.py     retry with backoff, jitter and a deadline, outside the four modules
main.py              the wiring: the only app file that names internal code
db/init.sql          hotel tables (rooms, reservations, idempotency_keys, outbox, emails, saga_runs, clashes)
db/payments.sql      card company tables (accounts, charges)
tools/race_http.py   two HTTP bookings against a running app (Python standard library only)
tools/measure.py     1,000 searches against a running app (Python standard library only)
tools/burst.py       30 bookings in a row, then GET /stats (Python standard library only)
tools/commit_cost.py 2PC cost measurement (stdlib + psycopg)
```

## Docs

| File | Practice |
|---|---|
| `docs/requirements.md` | P03: R1–R6 with checks and proof lines |
| `docs/design-notes.md` | P03-P12c design notes |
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
| `docs/adr-007-two-phase-commit.md` | P12b: two-phase commit across two databases (superseded by ADR-008) |
| `docs/two-databases.md` | P12b: manual 2PC trace (one-after-the-other, PREPARE, crash) |
| `docs/two-phase-cost.md` | P12b: 2PC cost (median/p95) |
| `docs/outbox-trace.md` | P12c: the lost email, the outbox and the relay |
| `docs/saga-trace.md` | P12c: hold/charge/confirm, the crash after the charge and recovery |
| `docs/clash-report.md` | P12c: accepted, stale and clashing special-request edits |
| `docs/adr-008-sagas-and-one-database.md` | P12c: sagas, outbox and version vectors |
| `docs/himoya-izohlari.md` | Explanations in Uzbek for the individual defense |



