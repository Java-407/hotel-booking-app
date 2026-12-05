# ADR-003: Protect the booking rule in the database

Status: Accepted, 5 December 2026. Extends ADR-001.

## Context

Reservations owns the rule "a room never has two Confirmed reservations covering the same night".
The P09 race (two guests, one room) shows the check-then-act gap: both requests read 0 Confirmed
rows for R7 on 12–14 Nov, both insert, and both commit (docs/interleaving.md). The anomaly is
**write skew**: the transactions write different rows, so no row-level lock and no Repeatable Read
snapshot stops them. The rule must also hold for two app instances and for a direct psql INSERT.

## Decision

Add a PostgreSQL exclusion constraint to the reservations table, using `btree_gist`:

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;

CONSTRAINT reservations_no_overlap EXCLUDE USING gist (
    room WITH =,
    daterange(check_in, check_out, '[)') WITH &&
) WHERE (status = 'Confirmed')
```

Keep the cheap `has_overlap` pre-check in `BookingService.reserve()` so the normal Unavailable
answer does not attempt a write. The PostgreSQL store wraps the INSERT in a savepoint
(`begin_nested`) and maps only the `IntegrityError` for `reservations_no_overlap` to
`OverlapRejected`; `BookingService` turns `OverlapRejected` into `Unavailable`, and the API
already answers 409. Two tests cover the concurrent HTTP case and a direct overlapping `save()`.

## Alternatives considered

- **In-process `threading.Lock` in the list store.** Cheap and fast for one process, but two
  instances each hold their own lock and both commit. Measured: one instance yes, two instances no.
- **`SELECT ... FOR UPDATE` on a guard row** (`room_booking_guard`). Works for any number of
  processes, but serialises every booking for the room: the second transaction waited **0.886 s**
  in the measured experiment, and it needs an extra table and a lock per booking.
- **Optimistic version column** (`UPDATE ... WHERE version = 0`). No lock wait (the loser's update
  took **0.0013 s**), but the loser did its work twice and needs a retry loop, a version column,
  and a second overlap check after the retry.
- **Serializable isolation.** Would abort one transaction instead of allowing the write skew, but
  every conflicting booking becomes a serialization failure the app must catch and retry; it also
  affects every transaction in the request, not just this rule, and costs more than one targeted
  constraint.
- **Repeatable Read alone.** Rejected: it keeps a snapshot and does not stop two inserts that are
  logically in conflict (see docs/interleaving.md).

## Consequences

+ The rule now holds for every code path: two app instances, several workers, and direct psql writes.
+ The normal case stays cheap: the pre-check answers Unavailable without writing, and only the
  rare conflict reaches the constraint.
+ Only the existing reservations table is needed; no guard table remains.
- A violating INSERT arrives as `IntegrityError` and must be mapped to `OverlapRejected` -> 409;
  that mapping is tested.
- The GiST index adds write cost to every reservations INSERT/UPDATE and must be maintained by
  PostgreSQL.
- The change must be applied twice: `db/init.sql` for new databases and an `ALTER` in every running
  database.
- The constraint could not be added until the duplicate rows were cleaned up: existing double
  bookings must be cancelled first, and `btree_gist` must exist.

## When to revisit

- The rule spans two tables (for example a stay and its room assignments), so one row-level
  exclusion is no longer enough.
- The write rate is high enough that the GiST index shows up in a measurement (P08/P13), and the
  pre-check or a different index layout is needed.
- More than one service writes reservations, so the constraint must be owned by the schema owner
  and migrations, not by one module's wiring.
