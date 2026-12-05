# ADR-004: Send confirmation emails from a bounded queue

- Status: Accepted
- Date: 2026-12-05
- Supersedes: nothing. Extends ADR-003 (the booking rule in the database).

## Context

Sending the confirmation email inside the booking request made a ~4 ms booking take over a second (1.19 s slowest, 32.0 s total for 30 sequential bookings in `docs/queue-trace.md`). The guest waits for a mail server even though the room is already committed and the HTTP `201` response already confirms the booking. Moving the send off the request requires somewhere to hold pending confirmations, and an unbounded queue only trades a slow request for unbounded memory growth: a 30-booking burst left 29 jobs queued in memory, and a 30,000-booking burst would exhaust process memory and take bookings down with the emails.

## Decision

Send confirmations from a **bounded in-memory queue** drained by a background worker (`QueuedNotificationSender` in `hotel_booking/notifications/internal.py`):

- Default capacity is **10** jobs (`HOTEL_QUEUE_CAPACITY`) with **1** worker (`HOTEL_WORKERS`).
- When the queue is full, a confirmation is **refused and counted** (`put_nowait`), never waited for. The booking still succeeds because a confirmation is not a booking.
- Four counters are published on `GET /stats` via `NotificationCounts`: `notificationsAccepted`, `notificationsRejected`, `notificationsCompleted`, and `notificationsQueued`, satisfying `accepted = completed + queued` once nothing is in flight.
- Stopping the app politely (`finally` in `main.py`) drains the queue before stopping the worker (`close(drain=True)`).

The concurrency model is **one bounded queue with a worker**: a confirmation email is single-stage, fire-and-forget work that outlives the request and needs an explicit capacity limit so a slow mail server cannot stall bookings or exhaust memory.

## Alternatives considered

- **No queue (send inside the request).** Rejected by measurement (`docs/queue-trace.md`): every booking waits on the mail server, and a mail server outage turns into a booking outage.
- **Unbounded queue.** Rejected: when the producer outpaces the consumer, memory grows without bound until the OS kills the process.
- **Actor (one mailbox per room).** Rejected: confirmation emails do not share mutable per-room state to serialise, and serialising room bookings in mailboxes would move the overlap rule out of PostgreSQL, contradicting ADR-003.
- **Reactive pipeline.** Rejected: there is only one stage (hand off a confirmation and send it), not a multi-stage stream requiring backpressure protocols between stages.
- **Fork–join.** Rejected: nobody waits for the confirmation email, and it is not split work that must finish before the booking answers.
- **Structured concurrency.** Rejected: the request causes the email rather than owning its lifetime—the confirmation must outlive the HTTP request.
- **Software transactional memory.** Rejected: there is no shared mutable state to compose atomically; each confirmation is independent and the queue is the only shared structure.

## Consequences

+ Bookings answer in milliseconds (25.7 ms single request; 0.5–0.6 s for a 30-booking burst) and no longer fail or stall when the mail server is slow or down.
+ Clean shutdown drains the queue (`accepted == completed`, `queued == 0`), so a polite stop owes nobody an email.
+ Queue backlog and overflow are visible via `GET /stats` (`notificationsQueued`, `notificationsRejected`).
- **Under a burst, some guests get a room and no email.** Overflow confirmations are refused and counted in `notificationsRejected` rather than queued, so those guests have a confirmed room without an email unless followed up elsewhere.
- **A killed process loses the queue silently.** Because the queue lives in process memory, `kill -9`, a crashed container, or a power cut loses everything still `queued` (or in flight) with no counter updated and nothing logged.

## When to revisit

- When losing a queued confirmation on crash stops being acceptable: persist the notification intent in the same database transaction as the booking using a **transactional outbox** (P17).
- When `notificationsRejected` is regularly above zero during normal traffic (indicating the bound, worker count, or sender throughput is mis-sized).
- When a second kind of background job appears, at which point maintaining multiple hand-rolled in-memory queues becomes more expensive than adopting a proper job runner.
