# ADR-006: reads that may be a moment old go to a replica

- Status: Accepted (P12)
- Date: 2026-12-06
- Extends ADR-002 (cache availability in Redis), ADR-003 (the booking rule in the database), and ADR-005 (idempotent booking)

## Context

The hotel app previously sent every database read and every write to a single PostgreSQL server (`db`). Reads far outnumber writes: every booking is preceded by free-room searches, and guests refresh their booking page (`GET /reservations/{id}`).

A second PostgreSQL server (`replica` on port `5433`) streaming from `db` can take those reads, at the cost of replication lag. Measured on this laptop (PostgreSQL 18 in Docker, primary and replica on the same machine, recorded in `docs/replica-lag.md`):

- **Quiet:** `bytes_behind = 0` (`replay_lag` empty once caught up).
- **200,000-row burst:** straight after the insert, `bytes_behind` was `7,838,528` bytes (while `replay_lag` still showed an older `561 ms`), and one second later three bursts took **632 ms**, **609 ms**, and **342 ms** until the replica had applied the last row.

If a guest books and immediately refreshes her booking page within that replication window, an unconditional replica read answers `404 NotFound` (`Hotel-Read-From: replica`) even though her booking is already committed on the primary.

## Decision

Keep asynchronous streaming replication (the primary confirms a booking without waiting for the replica) and route each operation as follows:

- **Writes and every read inside a write (`POST /reservations`, `DELETE /reservations/{id}`):** always go to the **primary** inside one transaction (`unit_of_work`: overlap pre-check, idempotency key claim, deposit/save, and cancellation).
- **`GET /rooms/availability` (cache hit):** answered by **Redis** directly (30-second TTL, no `Hotel-Read-From` header).
- **`GET /rooms/availability` (cache miss):** goes to the **replica** unless the client carries a fresh `hotel-wrote-at` cookie, in which case it goes to the **primary**. Its result is still written into Redis.
- **`GET /reservations/{id}`:** goes to the **replica** unless the client carries a fresh `hotel-wrote-at` cookie, in which case it goes to the **primary**.
- **Read-your-writes window (`hotel-wrote-at` cookie):** a successful booking (`201`) or cancellation (`204`) sets `hotel-wrote-at` (millisecond UTC timestamp, `HttpOnly`, `SameSite=lax`). For **5 seconds** (`HOTEL_READ_YOUR_WRITES_SECONDS`, ~8× the worst 632 ms burst measured in `docs/replica-lag.md`), `ReadYourWrites.choose()` routes that client's reads to the **primary**; everyone else (no cookie, malformed cookie, or older than 5 s) reads the **replica**.
- **Replica unavailable fallback:** if reading from the replica raises SQLAlchemy `OperationalError` (replica stopped, restarting, or refusing connections), `reads()` logs the error and retries the read on the **primary**.
- **Diagnostic header:** every database-backed read stamps `Hotel-Read-From: primary` or `Hotel-Read-From: replica` (cache hits omit it).

## Consequences

+ **Read offload without breaking self-reads:** the replica handles all `GET /reservations/{id}` and cache-miss searches except for guests who wrote within the last 5 seconds, while a guest always sees her own booking or cancellation immediately on the device where she made it.
+ **Replica outage does not stop reads or writes:** in Experiment 1 (`docs/replica-lag.md`), stopping the replica caused `GET /reservations/R101` to fall back to the primary (`200 OK`, `Hotel-Read-From: primary`), and `POST /reservations` still committed in `21.5 ms`.
- **Other guests see stale state up to the replica lag:** someone without the cookie (or the same guest on another device/browser, since the cookie stays on the device that wrote) reads the replica and can briefly miss a brand-new booking or see a just-cancelled booking as `Confirmed`.
- **30-second stale search cache window:** a search that misses Redis right after a booking can read the replica before it has replayed the booking and cache that stale availability in Redis for up to **30 seconds**. Even the guest who just booked hits Redis first on `GET /rooms/availability` and will see that cached answer; any guest who tries to book the already-taken room is still safely stopped with `409 Unavailable` by the primary's exclusion constraint (`reservations_no_overlap`), just told later. (`GET /reservations/{id}` is never cached in Redis, so her booking page is always fresh.)
- **Five seconds is a guess:** a longer replication delay (a bigger burst, heavy load, or a replica catching up after downtime) exceeds 5 seconds and breaks the read-your-writes guarantee.
- **Hung replica risk (no read timeout yet):** `OperationalError` catches a stopped or unreachable replica, but a replica that accepts TCP connections and stalls (or drops packets silently) holds app worker threads waiting—which in Python/uvicorn can starve bookings sharing the worker pool. Limiting that wait requires a query/connect timeout (not added in P12).
- **Lost primary loses un-replicated bookings:** because replication is asynchronous, if the primary is permanently lost before the replica receives the latest WAL records, bookings already acknowledged as `201` to guests are lost with it. A read replica is not a zero-data-loss backup.

## Rejected

- **Send every read to the primary:** always fresh, but defeats the purpose of adding a replica—read load stays on the primary.
- **Synchronous commit (`synchronous_standby_names = '*'`, `synchronous_commit = 'remote_apply'`):** eliminates stale replica reads completely, at the cost of latency and availability. In Step 5 Experiment 2 (`docs/replica-lag.md`), stopping the replica stalled `POST /reservations` in `COMMIT` (`wait_event = 'SyncRep'`) until `curl --max-time 10` gave up (`000` in `10.007 s`, `count = 0` to other sessions); once the replica restarted, the booking silently finished committing (`count = 1`) after the client had already timed out—recreating P11's lost-reply failure whenever the replica goes down.
- **Track the guest's WAL LSN in the cookie:** storing the primary's commit LSN in the cookie and waiting or checking `pg_last_wal_replay_lsn()` on the replica is exact and avoids guessing a 5-second window, but adds an LSN query/check on reads and extra cookie complexity; revisit if 5 seconds proves too short under real load or sends too many reads to the primary.
