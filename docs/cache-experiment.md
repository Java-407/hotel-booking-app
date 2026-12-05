# Cache experiment: the free-room search

PostgreSQL is the source of truth. Redis keeps copies of search answers for 30 seconds.

## Measurements

1,000 searches for 12-14 Nov, one after another, with the measurement tool. Times from one laptop; yours will differ.

| Run | Searches | Database queries | Cache hits | Average | p95 |
|---|---|---|---|---|---|
| No cache | 1000 | 2000 | 0 | 7.5 ms | 9.6 ms |
| Cache-aside, TTL 30 s | 1000 | 2 | 999 | 4.3 ms | 5.5 ms |

Both runs meet S1: p95 is 9.6 ms without the cache and 5.5 ms with it, and both are far below 1 second.
The cache removed 1,998 database queries (2,000 → 2). With the course's 40 rooms, 1,000 searches would
ask PostgreSQL 40,000 times without the cache and only 40 times with it (one miss × 40 rooms), so
39,960 queries would be removed.

## Stale result (Step 5, before invalidation)

1. `GET /rooms/availability?checkIn=2026-11-12&checkOut=2026-11-14` → `200 {"checkIn":"2026-11-12","checkOut":"2026-11-14","rooms":[{"number":"R7","type":"Standard"},{"number":"R8","type":"Deluxe"}],"next":null}`. This is a miss, so it fills the cache with R7 and R8.
2. `POST /reservations` with `docs/requests/maya-r7.json` → `201 {"id":"R107","status":"Confirmed","notificationFailed":false}`. The booking is saved in PostgreSQL.
3. `GET` the same search again → `200` with the same body that still lists R7 and R8. This is the stale answer: the cached copy is not invalidated, so it keeps showing R7 as free until the 30-second TTL ends.
4. `POST /reservations` with `docs/requests/omar-r7.json` → `409 {"title":"Unavailable","status":409,"detail":"The room is booked for at least one night of this stay."}`. Booking never reads the cache, so it sees Maya's row in PostgreSQL and the rule still holds.

## After invalidation

1. `GET /rooms/availability?checkIn=2026-11-12&checkOut=2026-11-14` → `200 {"checkIn":"2026-11-12","checkOut":"2026-11-14","rooms":[{"number":"R7","type":"Standard"},{"number":"R8","type":"Deluxe"}],"next":null}`. Cache miss, both rooms free.
2. `POST /reservations` with `docs/requests/maya-r7.json` → `201 {"id":"R101","status":"Confirmed","notificationFailed":false}`. The booking is saved and the version is raised, so the old cached answer is no longer used.
3. `GET` the same search again → `200 {"checkIn":"2026-11-12","checkOut":"2026-11-14","rooms":[{"number":"R8","type":"Deluxe"}],"next":null}`. Only R8 is listed now: the search is fresh instead of stale.
4. `POST /reservations` with `docs/requests/omar-r7.json` → `409 {"title":"Unavailable","status":409,"detail":"The room is booked for at least one night of this stay."}`. The rule still holds.

## Hot key and the next bottleneck (Step 7)

For New Year (31 Dec – 2 Jan) the measurement gave 999 cache hits, 1 miss and only 2 database queries
(average 3.7 ms, p95 4.7 ms). So one key, `availability:v1:2026-12-31:2027-01-02`, answered almost every
New Year search. That is the hot key: everyone asks for the same dates and gets the same copy.

Then I booked one New Year stay and searched once. The booking raised the version, so the old copy
(`v1`) was thrown away, and the next search wrote a new copy (`availability:v2:2026-12-31:2027-01-02`)
beside it. Every booking and every cancel does this, which is why a busy sale empties the cache and the
next searches are misses again.

With the cache, a search now costs Redis, not PostgreSQL. What is still left for PostgreSQL is the
booking itself, `POST /reservations`, and its exactness: P09 already keeps that safe with the exclusion
constraint, so the cache can be wrong for a few seconds without ever allowing a double booking.
