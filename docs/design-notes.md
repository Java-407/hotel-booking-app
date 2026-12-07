# P03 design notes

## Why design before code
Low-level design decides which classes the app has, what each one keeps (its data) and does
(its methods), and who calls whom. For example: the overlap rule lives only in DateRange,
Reservation knows its own status, and BookingService runs check → save → email → answer in
that order. Deciding this in a diagram is cheap; changing it later in the code is expensive,
and a rule typed in two places (website and reception desk) drifts apart.

## Where the methods live
- cancel() lives in Reservation, because cancelling changes only the reservation's own status;
  nothing is deleted, so R101 stays in the store as Cancelled and the history is kept.
- has_overlap() lives in ReservationStore, because only the store can see all the reservations
  of a room at once; one Reservation only knows about itself.

## Activity traces
- Omar, R7, 13–15 Nov (Maya has 12–14): Check-out after check-in? Yes. A Confirmed booking
  shares a night? Yes, the 13th. Ends at "Unavailable · save nothing".
- Nora, R7, 14–16 Nov (Maya has 12–14): Check-out after check-in? Yes. A Confirmed booking
  shares a night? No: Maya leaves on the 14th, so 12 < 16 but 14 < 14 is false. Save the
  reservation as Confirmed → send the email → ends at "Accepted R102".
- Omar, R8, 15–15 Nov: Check-out after check-in? No (15 is not after 15). Ends at
  "InvalidDates · save nothing"; the second question is never asked.

## The race
Prediction: R7 will have 2 Confirmed reservations for 12–14 November.
What happened: both Maya and Omar got Accepted, so R7 is double-booked.
The problem appears between `store.has_overlap(...)` (check) and `store.save(...)` (act):
both requests checked an empty store before either one saved.
Why a Python lock is not the real fix: threading.Lock only protects one process. In production
the app runs in several workers or servers, so the rule "one guest per room per night" must be
protected by the database (P09: a PostgreSQL exclusion constraint or SELECT ... FOR UPDATE).

# P04 design notes

## Refactoring
Refactoring means I reorganise the code — rename classes, move them into separate files,
and make BookingService ask for interfaces instead of concrete classes — while the guest
gets exactly the same answers as before. If any answer changes, it was not a refactoring
but a bug fix or a new feature, and those are done as separate steps.

Must stay the same:
- The tests from Step 2: all 6 still pass after every move.
- The demo output: the same nine lines as in P03.
- The race demo: still "Double booking!" (refactoring does not fix bugs).

## What our code breaks
- BookingService asks for exactly ReservationStore (D: dependency inversion).
  In P07 we would have to edit BookingService just to use a database.
- BookingService asks for exactly EmailSender (D and O: open/closed).
  Adding SMS confirmations means opening and editing BookingService,
  and tests cannot make the email fail, so we cannot prove a failed email keeps the booking.
- All nine classes live in one file, hotel_booking.py (S: single responsibility).
  Every change touches the same file and code is hard to find.
- Noted, not fixed: the demo pause (slow_step_seconds) sits inside reserve().
  It stays on purpose so the race can still be shown; P09 removes the race in the database.

## Target design
- BookingService depends on two protocols: ReservationStore and NotificationSender.
- InMemoryReservationStore implements ReservationStore (the P03 list store, renamed).
- EmailNotificationSender and SmsNotificationSender implement NotificationSender.
- FakeNotificationSender (tests only) implements NotificationSender.
- main.py is the only place that chooses the real store and sender.
See diagrams.drawio, page "Classes - after".

## Proof
Run on 24 October 2026, Python 3, from the hotel-booking folder.
- Tests: `python3 -m unittest -v` → Ran 8 tests ... OK
  (the 6 Step 2 tests stayed green after every move; R6 and SMS added 2 more).
- Demo: `python3 main.py` → the same nine lines as P03, ending with "Confirmation emails sent: 2".
- Race: `python3 main.py --race` → "Confirmed reservations for R7 on 12-14 Nov: 2",
  "Double booking!" — unchanged, as expected for a pure refactoring.

## Benefit (Step 7)
- A fake sender lets the tests check the exact ids (R101, R102) and force a failure.
- R6 was added by changing only reserve(); the test was written first and failed (red), then passed.
- SMS was added as one new class; BookingService was not edited (O in SOLID).

## Limitations (noted for later practices)
- The race is still there: check and save are two separate steps (fixed in P09).
- Reservation ids come from `101 + count()`: unsafe under concurrency.
- R6 catches every Exception; a real system would catch only delivery errors, log them and retry the message.

# P06 design notes

## Before
Run on 2 November 2026, Python 3, from the hotel-booking folder, before moving any code.
- Tests: `python -m unittest -v` → Ran 8 tests ... OK
- Demo: `python main.py` → the nine P03/P04 lines, ending with "Confirmation emails sent: 2".
- Race: `python main.py --race` → "Confirmed reservations for R7 on 12-14 Nov: 2", "Double booking!".

## Modules

| Module | Public contract (others may use) | Internal code (only the module, the wiring and the tests) |
|---|---|---|
| Rooms | Room, the room catalog promise (RoomCatalog) | InMemoryRoomCatalog |
| Reservations | BookingService, BookingResult, Reservation, DateRange, Guest, ReservationStatus, the store promise (ReservationStore) | InMemoryReservationStore |
| Payments | PaymentStatus, the payment service promise (PaymentService) | SimulatedPaymentService |
| Notifications | Confirmation, the notification sender promise (NotificationSender) | EmailNotificationSender, SmsNotificationSender |

Order of the moves: Rooms and Notifications first (they need no other module), then
Reservations (it needs both), then the new Payments contract. The tests stayed green after
every move. The only change inside BookingService: reserve() now sends Notifications' own
Confirmation (the five fields from contexts.md "Between contexts") instead of the whole
Reservation, so Notifications no longer depends on Reservations and there is no circle.

## Architecture rules
1. Reservations uses only the public contracts of other modules: BookingService may use the
   Notifications contract, never the email sender.
2. Rooms does not depend on any other module: it knows nothing about reservations, money or messages.
3. Payments and Notifications do not depend on Reservations: the arrows point one way, from
   Reservations outwards, so there is never a dependency circle.
They live in pyproject.toml and run with `lint-imports` (import-linter).

## Broken on purpose
I added `from hotel_booking.notifications.internal import EmailNotificationSender` to
hotel_booking/reservations/booking.py. The 8 tests still passed; lint-imports failed rule 1,
"Reservations uses only the public contracts of other modules", naming
`hotel_booking.reservations.booking -> hotel_booking.notifications.internal (l.8)`.
"Contracts: 2 kept, 1 broken." I removed the line and all checks were green again.

## After
- Tests: `python -m unittest -v` → Ran 8 tests ... OK; `lint-imports` → Contracts: 3 kept, 0 broken.
- Demo: `python main.py` → the same nine lines as in "Before" (compared with diff: identical).
- Race: `python main.py --race` → still "Double booking!": moving code into modules does not
  fix the race; P09 fixes it in the database.

# P07 design notes

## API decisions
- Order of the free rooms: text order of the room number, so R10 comes before R7. The "after"
  cursor compares text the same way, so every client knows where the next page starts.
- What a client compares: the problem's title (Unavailable, InvalidDates, UnknownRoom,
  InvalidRequest, NotFound). detail is a sentence for people and may change.
- Room type: catalog data from the rooms table (Standard, Deluxe), not a fixed list in the
  contract; a new type needs no API change.

## API tests
- GET /rooms/availability?checkIn=2026-11-12&checkOut=2026-11-14 → 200 with R7 and R8, next null.
- POST /reservations Maya R7 12–14 Nov → 201 {"id":"R101",...}; then Omar R7 13–15 Nov → 409 Unavailable.
- POST /reservations with checkIn = checkOut (15–15 Nov) → 400 InvalidDates as application/problem+json.
- POST Maya, then DELETE /reservations/R101 → 204; DELETE again → 404 NotFound.
Broken on purpose: changing the expected 409 to 201 made the second test fail ("201 != 409");
changed back, all green.

## After
- Checks: `python -m unittest -v` → Ran 12 tests ... OK (8 behaviour + 4 API);
  `lint-imports` → Contracts: 3 kept, 0 broken. `--demo` prints the same nine lines; `--race`
  still double-books (P09).
- Seven requests against PostgreSQL: all seven ✓ (docs/api-check.md).
- Restart check: after stopping and starting the app, R7 is still booked for 12–14 Nov;
  the reservations table keeps R101 (Cancelled) and R102 (Confirmed).
- requirements.txt: the reference pins sqlalchemy==2.1.6, which needs Python 3.11+, while the
  course allows Python 3.10. An environment marker installs SQLAlchemy 2.0.55 on Python 3.10;
  the 12 tests and all seven PostgreSQL requests were checked with both versions.

# Deposits design notes

## Where the rule lives
- Rooms owns nightly_price (100.00 for R7 Standard, 150.00 for R8 Deluxe).
- P12b: BookingService takes a fixed deposit of 120 EUR per night (`DEPOSIT_PER_NIGHT * stay.nights()`).
  Payments owns the account balance and the `take_deposit(reservation_id, guest_email, amount)` contract;
  the "how much" rule stays in Reservations, the "can this account pay" rule stays in Payments.

## Order in reserve()
Dates -> overlap -> build Reservation -> take deposit -> save -> confirmation. A Declined answer
returns BookingResult("DepositDeclined") before store.save(): nothing is saved, no message is
sent, and the room remains bookable. The API maps it to 402 with the same title. An unavailable
payments database returns `PaymentsUnavailable` (503).

## Proof
- `python -m unittest -v` -> 36 tests OK (R7 12-14 Nov takes 240.00; a declined deposit saves and
  sends nothing; 402/503 and the 2PC coordinator are covered).
- `lint-imports` -> Contracts: 3 kept, 0 broken; `--demo` and `--race` still run.

## Limitation
The race on room overlap is fixed by P09's DB constraint, but the deposit is not refunded on cancel
(the hotel's rule, ADR-007). Cross-system refunds/compensation belong to a saga, not to this step.

# P08 design notes

## Cache rule
Booking never reads the cache: `POST /reservations` and `DELETE /reservations/{id}` always ask PostgreSQL and then raise `availability:version`.

## After
- Checks: `python -m unittest` → 20 tests OK; `lint-imports` → Contracts: 3 kept, 0 broken.
- Measurements: 1,000 searches went from 2,000 database queries, average 7.5 ms and p95 9.6 ms to 2 database queries, average 4.3 ms and p95 5.5 ms (cache-aside, TTL 30 s); the New Year run gave 999 hits and 1 miss.
- The stale result: after a booking the cached search still listed R7; raising the version on every successful booking and cancel made the next search list only R8.

# P09 design notes

- Reservation ids come from the PostgreSQL sequence `reservation_ids`, so two app instances never choose the same id; the list store keeps its own counter under a lock.
- The race is reproducible: `tools/race_http.py` sends Maya's and Omar's HTTP requests to a running app and prints `DOUBLE BOOKED` or `CORRECT`.
- `main.py` reads `HOTEL_SLOW_STEP` (widen the race window) and `HOTEL_PORT` (two instances on 5080 and 5081).
- The list store refuses a second overlapping row under its lock (`OverlapRejected`); this protects one process only.
- Measured repairs: `SELECT ... FOR UPDATE` on a guard row, an optimistic version column, and finally a PostgreSQL exclusion constraint (`btree_gist`, `reservations_no_overlap`). The constraint holds for every process and for direct psql writes.
- `BookingService` keeps its cheap pre-check and turns the store's `OverlapRejected` into `Unavailable` (HTTP 409); new tests cover two concurrent HTTP bookings and a direct overlapping `save()`.
- Checks: 18 tests OK, `Contracts: 3 kept, 0 broken`; `--race` prints "Only one guest has R7."

# P10 design notes

- Measured slow sender (`HOTEL_EMAIL_SECONDS=1`): 30 bookings took 32.0 s (slowest 1.19 s) synchronously; moving delivery to `QueuedNotificationSender` dropped a single booking to 25.7 ms and a 30-booking burst to 0.5–0.6 s (`docs/queue-trace.md`).
- Bounded the in-memory queue (`capacity=10`, `workers=1`), exposed `notificationsAccepted`, `notificationsRejected`, `notificationsCompleted`, and `notificationsQueued` via `NotificationCounts` on `GET /stats` (OpenAPI 1.2.0), and added a polite shutdown drain in `main.py`.
- Chose a bounded queue and worker over Actor, Reactive pipeline, Fork–join, Structured concurrency, and STM, and accepted the in-memory crash loss until P17's transactional outbox (`docs/adr-004-notification-concurrency.md`).
- Checks: 23 tests OK, `Contracts: 3 kept, 0 broken`.

## Concurrency models (Step 7)

- Actor (one mailbox per room): rejected, it would also serialise bookings per room and move the booking rule out of PostgreSQL, which ADR-003 decided against.
- Reactive pipeline: rejected, there is only one stage, so built-in backpressure between stages buys nothing.
- Fork-join: rejected, nobody waits for the email, so there is nothing to split and join.
- Structured concurrency: rejected, the email must outlive the request, and structured concurrency guarantees the opposite.
- Software transactional memory: rejected, there is no shared state to compose; the queue is the only shared thing and it is already thread-safe.
- Kept: a bounded in-memory queue with one worker, because it is the simplest shape that has a limit for one fire-and-forget stage.
- Still cannot: survive the process dying; a killed process loses the queue with nothing recording it (P17, the transactional outbox).

# P11 design notes

- `test_the_same_key_twice_makes_one_booking_and_returns_the_same_id` asserts that retrying Maya's booking with `Idempotency-Key: k-7f3a` returns `201` with the same body and leaves 1 reservation; today the second request gets `409` (`Unavailable`) for Maya's own room.
- (Step 2) Added the `idempotency_keys` table (`key text PRIMARY KEY`, `request_hash`, `reservation_id`, `created_at`) and recreated the database; `reservations_no_overlap` survives and the `\d` checks match.
- (Step 3) Added `KeyClaim` and `IdempotencyStore` in `hotel_booking/reservations/idempotency.py` with in-memory and PostgreSQL stores; `main.py`'s unit of work now builds the reservation and key stores on one session and commits or rolls back that one transaction, and `save_changes` only flushes.
- (Step 4) `PostgresIdempotencyStore.claim` inserts inside a savepoint and catches exactly `23505`; a repeat returns the stored id with `201` and sends no second confirmation; `PostgresReservationStore.save` retries a `40P01` deadlock once.
- (Step 5) The same key with a different request hash answers `422 IdempotencyKeyReused`; two different keys still make two bookings; OpenAPI 1.3.0 documents the optional header and the 422.
- (Step 6) Added `hotel_booking/api_retry.py` `with_backoff` (100 ms doubling to 3200 ms, full jitter, deadline measured from before the first attempt).
- Limit: keys live in one database and no cleanup job runs yet (the 24-hour `DELETE` in ADR-005 is only a statement), so the table grows; and the confirmation is still queued before `COMMIT`, so only P17's transactional outbox can close the queue-then-rollback gap.

# P12 design notes

- (Step 1) Added the `replica` service (`postgres:18`, port `5433`, `pg_basebackup` on first start) in `docker-compose.yml`, `db/pg_hba.conf` allowing `replication` for `hotel`, and `pg_create_physical_replication_slot('replica')` in `db/init.sql` (`max_slot_wal_keep_size=1GB`).
- (Step 2) Measured replica lag in `docs/replica-lag.md`: quiet `bytes_behind = 0`, straight after 200,000 rows `bytes_behind = 7,838,528` (while `replay_lag` still showed `561 ms`), and 1 s later `632 ms`, `609 ms`, and `342 ms` across three bursts.
- (Step 3) Added `BookingService.find_reservation`, `GET /reservations/{id}`, `hotel_booking/api_reads.py`, and `reads()`/`read_on()` in `main.py` with `OperationalError` fallback to primary; pausing replica WAL replay reproduced `404 NotFound` (`Hotel-Read-From: replica`) for a committed booking.
- (Step 4) Implemented `ReadYourWrites` (`hotel-wrote-at` cookie for `HOTEL_READ_YOUR_WRITES_SECONDS=5`) on `201`/`204`, routed `GET /reservations/{id}` and cache-miss searches through `own_writes.choose(request)`, updated `docs/openapi.yaml` to `1.4.0`, and brought checks to 31 tests OK + 3 contracts kept.
- (Step 5) Verified stopping the async replica falls back reads to primary and leaves writes fast (`21.5 ms`), whereas `synchronous_commit = 'remote_apply'` blocks `COMMIT` on `SyncRep` (`10.007 s` client timeout, booking saved silently once replica restarts); recorded in `docs/replica-lag.md`.
- (Step 6) Documented read routing, the 5 s window, the 30 s Redis cache interaction, lost-primary risk, and rejected alternatives in `docs/adr-006-read-replica.md`.
# P12b design notes

- (Step 1) Added `payments` PostgreSQL (port 5434, `max_prepared_transactions=10`) in `docker-compose.yml`, set `max_prepared_transactions=10` on `db` and `replica` (replica must allow at least as many as primary or replay stops), added `db/payments.sql` (accounts + payments; burst guest accounts included) and `decisions` table in `db/init.sql`. Docker was not available in this session, so the required recreate/verification commands are left as `TODO(run this)` in `docs/two-databases.md`.
- (Step 2) Deposit is 120 EUR per night (`DateRange.nights()`), taken before the reservation is saved. `DepositDeclined` (402) when balance is missing/low, `PaymentsUnavailable` (503) when payments DB is unreachable (SQLSTATE class 08/57 or no SQLSTATE); no booking and no money taken in either case.
- (Step 3) `PostgresPaymentService.take_deposit` updates the account and inserts a payment row on the request's payments session; it records `taken_for` so the unit of work knows two databases changed. Reads use a stub that fails if called.
- (Step 4) `hotel_booking/api_commit.py` implements `TwoPhaseCommit`: PREPARE both, write `decisions` row in its own transaction, then COMMIT PREPARED both. A PREPARE "no" aborts (ROLLBACK PREPARED all asked, including the one that said no). Decision-not-written leaves both prepared (never rolled back). Failed COMMIT PREPARED is reported and left for manual finish (never rolled back).
- (Step 5) `main.py` unit_of_work opens hotel+payments sessions; on 2xx with a deposit it runs 2PC and returns 503 `NotBooked` on abort. `HOTEL_CRASH_BETWEEN_PHASES=1` exits after the decision is written and before phase two. After PREPARE the sessions are invalidated so SQLAlchemy does not issue a plain ROLLBACK. Live crash/stuck-promise run is `TODO(run this)` in `docs/two-databases.md` (Docker unavailable).
- (Step 6) OpenAPI 1.5.0 documents 402 `DepositDeclined` and 503 `NotBooked`; Problem title enum lists new titles and notes unknown titles should be treated as generic for their status code.

# P12c design notes

- (Step 1) The lost-email run is in `docs/outbox-trace.md`: with `HOTEL_EMAIL_SECONDS=10`, `POST /reservations` answered 201, `/stats` showed one accepted and none completed, and killing the app lost the email; after a restart nothing recorded that it was owed.
- (Step 2) Added the `outbox` and `emails` tables, `OutboxNotificationSender`, `relay_one`/`OutboxRelay`, `RedisStreamBroker` on the second Redis (port 6380, `appendfsync always`) and `EmailService`; the relay publishes before marking, the email service records a note id before sending, and `HOTEL_CRASH_BEFORE_MARK` shows a duplicate delivery still making one email (`docs/outbox-trace.md`).
- (Step 3) Added Pending (which holds the room), `FrontDesk`, `hold`/`confirm`/`release`, the card company (`c-R<n>` charge, `r-R<n>` refund), `saga_runs` and `BookingSaga`; the two-phase commit coordinator and `test_commit.py` are deleted. Live bookings and their runs are in `docs/saga-trace.md`.
- (Step 4) Added recovery at start and `HOTEL_CRASH_AFTER_CHARGE`; R103 landed `stuck` with the refund refused, R104 compensated, and the in-tray lists only R103 (`docs/saga-trace.md`).
- (Step 5) Added `special_request`, `version` and `clashes`; `compare`/`advance` decide SAME/OLDER/NEWER/CLASH counter by counter, and the tablet's offline edit is kept instead of overwritten (`docs/clash-report.md`).
- (Step 6) Chose the saga/outbox/vector split in ADR-008; if the hotel could keep its own money, the booking and its deposit would move back inside one database, since the exclusion constraint and an ordinary transaction then give the same guarantees for less machinery.

