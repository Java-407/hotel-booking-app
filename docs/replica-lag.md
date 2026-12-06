# How far behind the replica runs

Measured on my laptop, PostgreSQL 18 in Docker, one replica on the same machine.

| Moment | replay_lag | bytes_behind |
| --- | --- | --- |
| Nothing happening | (empty) | 0 |
| Straight after inserting 200 000 rows | 561 ms (old) | 7 838 528 |
| One second later | 632 ms | 0 |

Three bursts took 632, 609 and 342 ms until the replica had the last row.

Right after a large write, I trust `bytes_behind`, because `replay_lag` still reports the last change the replica already confirmed rather than the unapplied WAL, while `bytes_behind` immediately measures the exact distance between `pg_current_wal_lsn()` and `replay_lsn`.

- **Experiment 1 (async replica stopped):** `GET /reservations/R101` caught `OperationalError` and fell back to the primary (`200 OK`, `Hotel-Read-From: primary`), and `POST /reservations` (`nora-r7.json`) still committed immediately (`201` in `21.5 ms`).
- **Experiment 2 (`synchronous_commit = 'remote_apply'` replica stopped):** `POST /reservations` (`ali-r7.json`) hung in `COMMIT` waiting on `SyncRep` until `curl --max-time 10` gave up (`000` in `10.007 s`, `count = 0` to other sessions), and only finished committing (`count = 1`) once the replica started again.
