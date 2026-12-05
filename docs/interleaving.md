# The interleaving that double-books R7

## What I ran

One app instance on port 5080 with `HOTEL_SLOW_STEP=1`, against the same PostgreSQL:

```text
python tools/race_http.py http://localhost:5080
Maya: 201 {"id":"R101","status":"Confirmed","notificationFailed":false}
Omar: 201 {"id":"R102","status":"Confirmed","notificationFailed":false}
DOUBLE BOOKED
```

The reservations table afterwards:

```text
  id  | guest_name | room |  check_in  | check_out  |  status
------+------------+------+------------+------------+-----------
 R101 | Maya       | R7   | 2026-11-12 | 2026-11-14 | Confirmed
 R102 | Omar       | R7   | 2026-11-12 | 2026-11-14 | Confirmed
```

Two instances on ports 5080 and 5081, same database and `HOTEL_SLOW_STEP=1`:

```text
python tools/race_http.py http://localhost:5081
Maya: 201 {"id":"R101","status":"Confirmed","notificationFailed":false}
Omar: 201 {"id":"R102","status":"Confirmed","notificationFailed":false}
DOUBLE BOOKED
```

## The statements

| # | Maya's transaction | Omar's transaction |
|---|---|---|
| 1 | BEGIN | |
| 2 | SELECT confirmed R7 rows for 12–14 Nov → 0 | |
| 3 | | BEGIN |
| 4 | | SELECT confirmed R7 rows for 12–14 Nov → 0 |
| 5 | INSERT R101 | |
| 6 | | INSERT R102 |
| 7 | COMMIT | |
| 8 | | COMMIT |

Anomaly: **write skew** — each transaction reads a set that is empty in its own snapshot and writes a row that makes the other transaction's read wrong; they write different rows, so no row-level conflict appears.

Why Repeatable Read does not stop it: each transaction keeps its own snapshot and never updates the rows the other one read, and PostgreSQL's Repeatable Read (snapshot isolation) does not refuse two inserts that are logically in conflict; only Serializable or a database constraint does.

Why `SELECT ... FOR UPDATE` on `reservations` does not help: at check time there is no R7 12–14 Nov row to lock, so both transactions lock nothing and both proceed.

## Four repairs

| Repair | Did it stop it? | What it cost, measured |
|---|---|---|
| In-process `threading.Lock` in the list store | With one instance, yes. With two, no. | One lock inside one process; no database change, so it cannot see another instance. |
| `SELECT ... FOR UPDATE` on a guard row | Yes: B waited 0.886 s, then saw overlap 1 and refused. | One extra `room_booking_guard` table; every booking for the room serializes on that row (measured wait 0.886 s). |
| Optimistic version column | Yes, after a retry: B won (rowcount 1), A's update matched 0 rows, A retried and saw overlap 1. | No lock wait (A's update took 0.0013 s), but the loser did its work twice and needs a retry loop plus a version column. |
| PostgreSQL exclusion constraint | Yes: overlapping HTTP bookings give [201, 409], and a direct psql INSERT is refused. | One table only; a violation to map (`IntegrityError` -> `OverlapRejected` -> 409); clean-up before it would switch on (cancel the duplicate, add `btree_gist`). |

With the list-store lock, `python main.py --race` (one process) prints:

```text
Maya: Accepted R101
Omar: Unavailable
Confirmed reservations for R7 on 12-14 Nov: 1
Only one guest has R7.
```

A rule that several processes must obey has to live in the shared database.

## Experiments

### Step 5: `SELECT ... FOR UPDATE` on a guard row

Terminal A (Maya) — run first; it holds the guard row for one second:

```sql
\timing on
BEGIN;
SELECT version FROM room_booking_guard WHERE room = 'R7' FOR UPDATE;
SELECT count(*) FROM reservations
 WHERE room = 'R7' AND status = 'Confirmed'
   AND check_in < '2026-11-14' AND check_out > '2026-11-12';
SELECT pg_sleep(1);
INSERT INTO reservations (id, guest_name, guest_email, room, check_in, check_out, status)
VALUES ('R101', 'Maya', 'maya@example.com', 'R7', '2026-11-12', '2026-11-14', 'Confirmed');
COMMIT;
```

Terminal B (Omar) — start while A is inside `pg_sleep`:

```sql
\timing on
BEGIN;
SELECT version FROM room_booking_guard WHERE room = 'R7' FOR UPDATE;
SELECT count(*) FROM reservations
 WHERE room = 'R7' AND status = 'Confirmed'
   AND check_in < '2026-11-14' AND check_out > '2026-11-12';
ROLLBACK;
```

B's `FOR UPDATE` blocks until A commits, so B's count is 1 and B refuses. The script measured B's real wait as **0.886 s**.

### Step 6: optimistic version column

Reset first: `DELETE FROM reservations; UPDATE room_booking_guard SET version = 0;`

Terminal A (Maya, the loser):

```sql
\timing on
BEGIN;
SELECT version FROM room_booking_guard WHERE room = 'R7';
SELECT count(*) FROM reservations
 WHERE room = 'R7' AND status = 'Confirmed'
   AND check_in < '2026-11-14' AND check_out > '2026-11-12';
-- now run terminal B's block below, then continue here
UPDATE room_booking_guard SET version = version + 1
 WHERE room = 'R7' AND version = 0;          -- UPDATE 0
ROLLBACK;
BEGIN;
SELECT version FROM room_booking_guard WHERE room = 'R7';   -- 1
SELECT count(*) FROM reservations
 WHERE room = 'R7' AND status = 'Confirmed'
   AND check_in < '2026-11-14' AND check_out > '2026-11-12'; -- 1
ROLLBACK;
```

Terminal B (Omar, the winner):

```sql
\timing on
BEGIN;
SELECT version FROM room_booking_guard WHERE room = 'R7';   -- 0
SELECT count(*) FROM reservations
 WHERE room = 'R7' AND status = 'Confirmed'
   AND check_in < '2026-11-14' AND check_out > '2026-11-12'; -- 0
UPDATE room_booking_guard SET version = version + 1
 WHERE room = 'R7' AND version = 0;          -- UPDATE 1
INSERT INTO reservations (id, guest_name, guest_email, room, check_in, check_out, status)
VALUES ('R101', 'Omar', 'omar@example.com', 'R7', '2026-11-12', '2026-11-14', 'Confirmed');
COMMIT;
```

In the script A's first `UPDATE` returned 0 rows in **0.0013 s** (no lock wait), A rolled back, retried, saw version 1 and overlap 1, and refused. Nobody waited; A did its work twice.

## What it took to turn the constraint on

`btree_gist` was not installed yet, so the very first attempt failed before PostgreSQL looked at the data:

```text
ERROR:  data type text has no default operator class for access method "gist"
HINT:  You must specify an operator class for the index or define a default operator class for the data type.
```

After `CREATE EXTENSION btree_gist`, the same ALTER still failed, this time on the two Confirmed R7 rows the race had left:

```text
ERROR:  could not create exclusion constraint "reservations_no_overlap"
DETAIL:  Key (room, daterange(check_in, check_out, '[)'::text))=(R7, [2026-11-12,2026-11-14)) conflicts with key (room, daterange(check_in, check_out, '[)'::text))=(R7, [2026-11-12,2026-11-14)).
```

I cancelled R102 (`UPDATE reservations SET status='Cancelled' WHERE id='R102';`), ran `CREATE EXTENSION IF NOT EXISTS btree_gist;`, and the ALTER then succeeded. I also dropped the temporary `room_booking_guard` table.

Live proof after the constraint:

- Direct `psql` INSERT of an overlapping R7 reservation:
  `ERROR: conflicting key value violates exclusion constraint "reservations_no_overlap"` with the conflicting keys in DETAIL.
- Two instances (5080 and 5081, `HOTEL_SLOW_STEP=1`) and one instance: `race_http.py` gave one 201 and one 409, `CORRECT`, and one Confirmed R7 row.
- `python main.py --race`: "Only one guest has R7."

## What I kept

The exclusion constraint with the pre-check in front of it:

```sql
CONSTRAINT reservations_no_overlap EXCLUDE USING gist (
    room WITH =,
    daterange(check_in, check_out, '[)') WITH &&
) WHERE (status = 'Confirmed')
```

`BookingService.reserve()` still asks `has_overlap` first, so the normal Unavailable case is cheap and never reaches the database write. The constraint is the backstop that also covers a second instance and a direct psql INSERT. The store maps only the `reservations_no_overlap` violation to `OverlapRejected`, and `BookingService` turns that into `Unavailable` (HTTP 409).
