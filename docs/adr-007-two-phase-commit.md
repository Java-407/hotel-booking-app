# ADR-007: commit a booking and its deposit together with two-phase commit

- Status: Superseded by ADR-008
- Date: 2026-12-07

## Context

From P12b a booking takes 120 EUR per night from the guest's account in a second PostgreSQL database (`payments`, port 5434) that commits on its own. The hotel booking is stored in the hotel database (`db`, port 5432).

Doing the two writes one after the other leaves a half-finished result. In the Step 2 hand-run (R901, Omar, R8, 2026-12-24..2026-12-25, 120 EUR): the hotel database committed R901 as Confirmed, the payments session ended without COMMIT, so payments had no row and Omar's balance stayed 500.00. Nothing anywhere recorded that the two changes belonged together; the only fix was manual (`DELETE FROM reservations WHERE id='R901'`). See `docs/two-databases.md`.

## Decision

1. The app is the coordinator. It drives the two databases (participants) and never lets one commit on its own for a booking that also takes a deposit.
2. For a booking that takes a deposit, the app runs `PREPARE TRANSACTION 'booking-R<n>'` on the hotel database and `PREPARE TRANSACTION 'payment-R<n>'` on the payments database (the id comes from the hotel reservation sequence, never from request text).
3. The decision is written to the `decisions` table in the hotel database in its own transaction, before either database is told to finish. `commit` means finish both. No row means nobody was ever told to commit.
4. After the decision row is durable, the app runs `COMMIT PREPARED` on both databases.
5. A "no" from either side (declined deposit, unreachable payments database, failed PREPARE) means abort: everything asked is rolled back, nothing is booked, and the guest gets `402 DepositDeclined` or `503 NotBooked`. The payments database is told to roll back too, even if it was the one that said no, because its promise may have landed even if its answer did not.
6. Once the decision is written nothing is undone. A failed `COMMIT PREPARED` is printed and finished later, never rolled back; the guest still gets `201`.
7. Requests without a deposit (cancel, a retry answered from its Idempotency-Key) commit on the hotel database alone.
8. `max_prepared_transactions=10` is set on the hotel database, the replica (it must allow at least as many as the primary or it stops replaying), and the payments database.
9. The deposit is not refunded when a guest cancels: that is the hotel's rule.

## Consequences

- No booking without payment and no payment without a booking through a crash, as long as the decision row is written before phase two and a written `commit` decision is always finished.
- More disk writes: one after the other commits twice; two-phase commit does PREPARE + PREPARE + decision row + COMMIT PREPARED + COMMIT PREPARED (five waits). The measured median overhead is recorded in `docs/two-phase-cost.md` (TODO: real numbers from `python tools/commit_cost.py` on this machine). With the databases in different cities each write would also wait for a network round trip.
- Locks are held for the whole exchange (the room row and the guest's account row), not just at the end.
- If the app dies between the phases the rows stay locked with no error and no timeout until someone finishes them from the `decisions` table. There is no automatic recovery in this practice; someone must watch `pg_prepared_xacts` on both databases. The Step 5 stuck-promise run is recorded in `docs/two-databases.md` (TODO: real run output).
- The confirmation email is queued before the commit, so a booking aborted at its last step may still have sent one. A later outbox practice fixes this.
- This works only because both databases are ours and both speak PostgreSQL prepared transactions. A card company's system does not speak `PREPARE TRANSACTION`, so a cross-company payment needs a saga instead.

## Rejected

- One after the other (book, then charge): leaves a half-finished booking with no record tying the two sides together (the R901 case).
- One database for both: the cheapest correct answer if the hotel could keep the money in its own database; here `payments` stands in for a separate system.
- A saga (commit each step, undo by compensation): no cross-system locks, but half-finished states are visible and an undo can itself fail.
