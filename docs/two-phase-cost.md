# Two-phase commit cost

Measured on this laptop, PostgreSQL 18 in Docker. The hotel database is on port 5432, the payments database on port 5434. The script is `tools/commit_cost.py` (same small job 200 times each way, taking turns, first 20 of each = warm-up not counted).

TODO(run this): `docker compose up -d --wait` then run `python tools/commit_cost.py` three times and paste the real medians below.

| Run | One after the other (median) | Two-phase commit (median) | Two-phase adds |
| --- | --- | --- | --- |
| 1 | TODO ms | TODO ms | TODO ms |
| 2 | TODO ms | TODO ms | TODO ms |
| 3 | TODO ms | TODO ms | TODO ms |

One after the other writes to disk twice (one commit per database). Two-phase commit writes to disk five times: PREPARE on the hotel database, PREPARE on the payments database, the decision row in the hotel database, COMMIT PREPARED on the hotel database, COMMIT PREPARED on the payments database. Each of these waits for its own disk write, so the median is roughly the measured ratio above (compute from the real runs, not guessed).

What the number does not show: for the whole duration the room row and the guest's money row are locked, not just at the end. With the databases in different cities each of those five writes would also wait for a network round trip.
