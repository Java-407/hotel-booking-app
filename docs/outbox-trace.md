# Outbox trace

## Step 1

- **Before and after the kill (`/stats`):** With `HOTEL_EMAIL_SECONDS=10`, booking `R101` answered `201 Created` and `/stats` reported `notificationsAccepted: 1, notificationsCompleted: 0, notificationsQueued: 0` (the worker was mid-send); after `Stop-Process -Force` and restarting, `/stats` showed `0` for every counter while `GET /reservations/R101` returned `200 OK` (`hotel-read-from: replica`, `Confirmed`).
- **What the databases hold:** `hotel.reservations` holds `R101 | Maya | R7 | 2026-11-12 | 2026-11-14 | Confirmed`, and `payments.accounts` holds `maya@example.com | 260.00` (240.00 deposit taken).
- **What still knows that an email is owed:** Nothing—the confirmation lived only in the killed process's memory, so no table, log, or process remembers to send it.

```text
# Before kill (HOTEL_EMAIL_SECONDS=10)
POST /reservations -> 201 Created {"id":"R101","status":"Confirmed","notificationFailed":false}
GET /stats -> {"searches":0,"databaseQueries":2,"cacheHits":0,"cacheMisses":0,"notificationsAccepted":1,"notificationsRejected":0,"notificationsCompleted":0,"notificationsQueued":0}

# After Stop-Process -Force and restart
GET /stats -> {"searches":0,"databaseQueries":0,"cacheHits":0,"cacheMisses":0,"notificationsAccepted":0,"notificationsRejected":0,"notificationsCompleted":0,"notificationsQueued":0}
GET /reservations/R101 -> 200 OK (hotel-read-from: replica) {"id":"R101","room":"R7","checkIn":"2026-11-12","checkOut":"2026-11-14","status":"Confirmed"}
```
