# A clash, reported

| Edit | Based on | Stored then | Answer |
|---|---|---|---|
| Maya's phone: late checkout | {} | {} | 200, version {"A":1} |
| Maya's phone: early check-in | {} | {"A":1} | 409 VersionStale: older |
| The tablet: extra bed | {"B":1} | {"A":1} | 409 EditClash: kept both |

```text
PUT maya-late-checkout.json -> 200
{"id":"R101","specialRequest":"late checkout","version":{"A":1}}

PUT maya-early-check-in.json -> 409
{"title":"VersionStale","status":409,"detail":"Your copy is older than the reservation's: read it again, then make your change."}

PUT front-desk-extra-bed.json -> 409
{"title":"EditClash","status":409,"detail":"This change and the reservation's were made without seeing each other. Both are kept; the front desk will decide."}
```

R101 still says "late checkout"; the clashes table holds both requests for the front desk.

```text
GET /reservations/R101
{"id":"R101","room":"R7","checkIn":"2026-11-12","checkOut":"2026-11-14","status":"Confirmed","specialRequest":"late checkout","version":{"A":1}}

SELECT reservation_id, kept_request, kept_version, other_request, other_version FROM clashes;
 reservation_id | kept_request  | kept_version | other_request | other_version
----------------+---------------+--------------+---------------+---------------
 R101           | late checkout | {"A": 1}     | extra bed     | {"B": 1}
(1 row)
```

With a timestamp instead, the tablet's clock - 200 ms fast - would have won, and the late checkout would have disappeared without an error or a log line.

| Edit | Stamped | Kept |
|---|---|---|
| Maya's late checkout, machine A | 10:00:00.04 (A's clock is right) | late checkout |
| The tablet's extra bed, machine B | 10:00:00.20 (B's clock runs 200 ms fast) | extra bed |

Last write wins keeps the larger stamp: "extra bed" - and "late checkout" is gone, with no error and no log line.

The two versions are compared counter by counter: A missing from one side counts as 0 there. That is why {"B":1} against {"A":1} is neither older nor newer but a clash, and both are kept.
