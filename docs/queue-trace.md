# The confirmation email, taken out of the request

## What the email was costing the guest

Run with `HOTEL_EMAIL_SECONDS=1` (`python tools/burst.py`):

```text
Sending 30 bookings, one after another...

Accepted: 30
Rejected: 0
Slowest booking: 1.19 s
Total: 32.0 s

GET /stats
{"searches":0,"databaseQueries":60,"cacheHits":0,"cacheMisses":0}
```

## With a queue in front of the sender

Single booking (`POST /reservations` for Maya, R7, 20–21 December) with `HOTEL_EMAIL_SECONDS=1` and `QueuedNotificationSender`:

```text
{"id":"R131","status":"Confirmed","notificationFailed":false}
HTTP 201 in 0.025666s
```

The request answered in 25.7 ms instead of waiting ~1 s for the email sender.

## Why an unbounded queue is not the answer

Run with `HOTEL_EMAIL_SECONDS=1` and `HOTEL_QUEUE_CAPACITY=10000` (`python tools/burst.py`):

```text
Sending 30 bookings, one after another...

Accepted: 30
Rejected: 0
Slowest booking: 78 ms
Total: 0.5 s

GET /stats
{"searches":0,"databaseQueries":60,"cacheHits":0,"cacheMisses":0,"notificationsAccepted":30,"notificationsRejected":0,"notificationsCompleted":0,"notificationsQueued":29}
```

- `notificationsAccepted`: 30, `notificationsRejected`: 0, `notificationsQueued`: 29.
- With a burst of thirty thousand, the queue would keep growing in memory without refusing anything until the process runs out of memory and the OS kills it, taking bookings down with the emails.

## With a bound, and counted rejections

Run with `HOTEL_EMAIL_SECONDS=1` and the default `HOTEL_QUEUE_CAPACITY=10` (`python tools/burst.py`):

```text
Sending 30 bookings, one after another...

Accepted: 30
Rejected: 0
Slowest booking: 157 ms
Total: 0.6 s

GET /stats
{"searches":0,"databaseQueries":60,"cacheHits":0,"cacheMisses":0,"notificationsAccepted":11,"notificationsRejected":19,"notificationsCompleted":0,"notificationsQueued":10}
```

`GET /stats`, 12 seconds later:

```text
{"searches":0,"databaseQueries":60,"cacheHits":0,"cacheMisses":0,"notificationsAccepted":11,"notificationsRejected":19,"notificationsCompleted":11,"notificationsQueued":0}
```

- `notificationsAccepted` + `notificationsRejected` = 11 + 19 = 30, `notificationsQueued` stayed at 10 (never above the bound), and 12 seconds later `notificationsAccepted == notificationsCompleted` (11 == 11) with `notificationsQueued == 0`.
- `rejected` being above zero in normal running means the queue bound, the worker count, or the mail sender's throughput is wrong for normal traffic—and `queued` tells you whether the worker is falling behind.

## What stopping the app does

Started `main.py` with `HOTEL_EMAIL_SECONDS=1`, ran `python tools/burst.py` (`accepted=11`, `rejected=19`, `completed=0`, `queued=10`), and pressed Ctrl+C (`SIGINT`):

```text
INFO:     Shutting down
INFO:     Waiting for application shutdown.
INFO:     Application shutdown complete.
INFO:     Finished server process [14444]
Draining the notification queue...
Notification worker stopped. NotificationCounts(accepted=11, rejected=19, completed=11, queued=0)
```

On a polite shutdown, `notifications.close(drain=True)` empties the queue before the worker stops, so `accepted == completed` (11 == 11) and `queued == 0`: nobody whose confirmation was accepted is owed an email.

## What this design still loses

- **Hard kill (`kill -9`, a crashed container, or a power cut):** Because the queue lives only in process memory, `finally` never runs and everything currently `queued` (or in flight) vanishes with the process. No counter changes, nothing is logged, and nothing remembers that those guests were owed an email.
- **Refused confirmations under burst:** Confirmations rejected when the bounded queue is full are counted in `notificationsRejected`, but the guest still gets no email unless something else follows up.
- **The honest fix:** Write the notification job into the database in the **same transaction** as the booking—the **transactional outbox** (P17)—so the booking and its confirmation intent are committed or rolled back together and survive process crashes.




