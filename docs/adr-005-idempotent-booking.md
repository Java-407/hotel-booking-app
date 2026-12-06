# ADR-005: a booking can be retried safely

- Status: Accepted (P11)
- Date: 2026-12-06
- Extends ADR-003 (the booking rule in the database) and ADR-004 (confirmation emails from a bounded queue)

## Context

A client cannot tell a lost request from a crash before `COMMIT` from a committed booking whose reply was lost. The guest sees a timeout, presses "Book" again, and the same intention arrives twice. Before P11 a blind retry was refused by P09's exclusion constraint: the first request had already booked the room, so the retry collided with `reservations_no_overlap` and was answered `409 Unavailable` - for the guest's own room. That is safe but wrong: the guest is told her room is taken when in fact *she* has it, and she may book somewhere else or give up.

## Decision

Accept an optional `Idempotency-Key` header on `POST /reservations`.

- The client makes the key **once per booking intention** and sends the same key on every retry.
- The key is claimed and the booking is written in **one transaction**. The key is the **primary key**, so the database, not the app, decides which of two simultaneous requests is first.
- Same key and same request hash -> answer `201` with the **stored reservation id** and `"Confirmed"`. The repeat does **not** replay the first response byte for byte; it rebuilds the same body from the stored id.
- Same key and a different request hash -> `422 IdempotencyKeyReused`.
- Two simultaneous requests with one key can never both book: the second `INSERT` waits on the key's primary key, then collides (`23505`) and reads the stored id. The losing request answers with that id and does no booking.
- Commit only on a `2xx` answer. A refused booking (409, declined deposit, invalid dates) releases the key, so the same key can be retried later and a refused booking leaves no key behind.
- Clients retry with backoff: `100 ms` doubling up to `3200 ms`, full jitter, stopping at a deadline (`hotel_booking/api_retry.py`).

## Consequences

- A new `idempotency_keys` table, one row per attempt that is still in flight or finished.
- A 24-hour key lifetime. The exact cleanup statement is
  `DELETE FROM idempotency_keys WHERE created_at < now() - interval '24 hours';`
  There is **no cleanup job yet** (this is honest, not a promise); until one exists the table grows.
- A key deleted too early turns a retry back into a **new booking**, which is exactly what the key existed to prevent.
- It covers **one database only**. A future payment-provider call is outside any transaction, so a retry after a successful charge but a lost reply would still need the provider's own idempotency key.
- It does **not replace** P09's exclusion constraint: ADR-003 still stops two different keys from double-booking the same nights.
- P10 interaction (read from the code): `BookingService.reserve` hands the confirmation to `QueuedNotificationSender` **before** the unit of work commits, because the queue is fire-and-forget and the booking must not wait for the email. A retry therefore sends **no second email** - on a repeat the claim says "already claimed", the stored id is returned, and `reserve` (and so the queue) is never called. But a failure between queueing the confirmation and `COMMIT` could still send an email for a booking that rolled back; only P17's transactional outbox fixes that.

## Rejected

- **"Check whether a matching booking already exists."** It travels over the network that just failed (so it can fail the same way), and "a booking like this" is ambiguous when the same guest may genuinely want two rooms for the same nights.
- **"Make the client ask the server before retrying."** There is nobody to ask: the client is retrying precisely because it could not reach the server.
