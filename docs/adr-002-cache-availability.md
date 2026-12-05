# ADR-002: Cache the free-room search in Redis

Status: Accepted, 5 December 2026. Extends ADR-001.

## Context

The free-room search asks PostgreSQL once per room: `BookingService.find_free_rooms` calls
`has_overlap` for each room. With the app's two rooms that is 2 database queries per search; the
capacity estimate (docs/capacity.md) assumes 40 rooms, which is 40 queries per search. In P08 the
measured no-cache run did 2,000 database queries for 1,000 searches and its p95 was 9.6 ms.
S1 asks for p95 ≤ 1 second; S6 asks for at least 20% less energy per 1,000 completed searches.

The search result is only a copy of what PostgreSQL knows. The booking rule, however, must never
depend on a copy: two guests booking the same night must still produce exactly one Confirmed
reservation (S2), and P09 protects that with the `reservations_no_overlap` exclusion constraint.

## Decision

Use cache-aside for the search only.

- Key: `availability:v{version}:{checkIn}:{checkOut}`, where `version` is read from
  `availability:version` (default `"0"`).
- Value: the free room numbers, comma-separated (for example `R7,R8`).
- TTL: 30 seconds.
- Every successful booking and every successful cancel raises the version (`INCR availability:version`),
  so old copies are no longer read.
- `POST /reservations` and `DELETE /reservations/{id}` never read the cache; they always ask PostgreSQL.

The code is in `hotel_booking/api_cache.py` (`KeyValueStore`, `RedisKeyValueStore`,
`AvailabilityCache`) and `hotel_booking/api.py` (the search endpoint).

## Alternatives considered

- **No cache.** Wrong: the search keeps spending one query per room on every request, and a busy sale
  sends the same query again and again. Measured p95 9.6 ms today, but the cost grows with the room
  count and the load.
- **TTL only, without invalidation.** Simple, but the stale result in docs/cache-experiment.md stayed
  for up to 30 seconds after a booking: the search still listed R7 after Maya booked it. The booking
  rule stayed correct, but the search was visibly wrong, so this was rejected.
- **Invalidation only, without a TTL.** A missed invalidation would leave a wrong copy forever. The
  TTL is a cheap backstop, so both are kept.

## Consequences

+ Measured with the cache: 1,000 searches made only 2 database queries (999 hits, 1 miss), average
  4.3 ms and p95 5.5 ms, against 2,000 queries, average 7.5 ms and p95 9.6 ms without it. Both runs
  meet S1, and the average dropped about 43%, which supports the S6 goal (real watt-hours were not
  measured).
+ The hot New Year key answered 999 of 1,000 searches with the same copy.
- A busy sale empties the cache: every successful booking or cancel raises the version, so the next
  searches are misses again.
- Redis is one more program to run. While it is down, searches get no answer, and a booking or cancel
  can be saved in PostgreSQL but answers with an error because the version cannot be raised. There is
  no fallback yet.
- Two misses for the same dates at the same moment both ask PostgreSQL (no lock around the fill); the
  TTL and the version keep the answers consistent, not the fill.

## When to revisit

- Bookings, not searches, limit the app: then the version churn costs more than the cache saves.
- The hit rate under real load is much lower than in this experiment, for example because searches
  rarely repeat the same dates.
