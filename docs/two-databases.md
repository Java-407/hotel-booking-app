# P12b: two databases

Measured on this laptop, PostgreSQL 18 in Docker. The hotel database is on port 5432, the payments database on port 5434.

TODO(run this): Start clean and record the real outputs for the commands below.

```text
docker compose down -v
docker compose up -d --wait
docker compose exec db psql -U hotel -d hotel -c "SHOW max_prepared_transactions;"
docker compose exec replica psql -U hotel -d hotel -c "SHOW max_prepared_transactions;"
docker compose exec payments psql -U hotel -d payments -c "SHOW max_prepared_transactions;"
docker compose exec payments psql -U hotel -d payments -c "SELECT guest_email, balance FROM accounts ORDER BY guest_email;"
docker compose exec db psql -U hotel -d hotel -c "SELECT count(*) FROM decisions;"
docker compose exec db psql -U hotel -d hotel -c "SELECT state, sync_state FROM pg_stat_replication;"
```

## One after the other (Step 2)

The same job by hand: reserve R901 in the hotel database, then take 120 EUR from Omar in the payments database. The hotel side commits, the payments side does not.

TODO(run this): Run the commands below in order and paste the real output into the table rows.

```text
docker compose exec -T db psql -U hotel -d hotel <<'SQL'
BEGIN;
INSERT INTO reservations (id, guest_name, guest_email, room, check_in, check_out, status)
VALUES ('R901', 'Omar', 'omar@example.com', 'R8', '2026-12-24', '2026-12-25', 'Confirmed');
COMMIT;
SQL

docker compose exec -T payments psql -U hotel -d payments <<'SQL'
BEGIN;
UPDATE accounts SET balance = balance - 120 WHERE guest_email = 'omar@example.com';
INSERT INTO payments (reservation_id, guest_email, amount) VALUES ('R901', 'omar@example.com', 120);
-- session ends without COMMIT (closing the session rolls this back)
\q
SQL

docker compose exec db psql -U hotel -d hotel -c "SELECT id, guest_name, status FROM reservations WHERE id = 'R901';"
docker compose exec payments psql -U hotel -d payments -c "SELECT * FROM payments WHERE reservation_id = 'R901';"
docker compose exec payments psql -U hotel -d payments -c "SELECT balance FROM accounts WHERE guest_email = 'omar@example.com';"
docker compose exec db psql -U hotel -d hotel -c "DELETE FROM reservations WHERE id = 'R901';"
```

| Moment | Hotel database | Payments database |
| --- | --- | --- |
| after hotel COMMIT, payments session ended without COMMIT | TODO(real output): R901 Confirmed | TODO(real output): no payment row, Omar balance 500.00 |

Nothing anywhere records that the two changes belonged together. The hotel shows a confirmed booking; payments shows no money taken. The only fix is manual (`DELETE FROM reservations WHERE id='R901'`).

## Promises first (Step 2)

The same job as R902, but each database only promises (`PREPARE TRANSACTION`) instead of committing. Both sessions end; the promises stay.

TODO(run this): Run the commands below and paste the real output.

```text
docker compose exec -T db psql -U hotel -d hotel <<'SQL'
BEGIN;
INSERT INTO reservations (id, guest_name, guest_email, room, check_in, check_out, status)
VALUES ('R902', 'Omar', 'omar@example.com', 'R8', '2026-12-24', '2026-12-25', 'Confirmed');
PREPARE TRANSACTION 'booking-R902';
\q
SQL

docker compose exec -T payments psql -U hotel -d payments <<'SQL'
BEGIN;
UPDATE accounts SET balance = balance - 120 WHERE guest_email = 'omar@example.com';
INSERT INTO payments (reservation_id, guest_email, amount) VALUES ('R902', 'omar@example.com', 120);
PREPARE TRANSACTION 'payment-R902';
\q
SQL

docker compose exec db psql -U hotel -d hotel -c "SELECT gid FROM pg_prepared_xacts ORDER BY gid;"
docker compose exec payments psql -U hotel -d payments -c "SELECT gid FROM pg_prepared_xacts ORDER BY gid;"
docker compose exec db psql -U hotel -d hotel -c "SELECT id FROM reservations WHERE id = 'R902';"
docker compose exec payments psql -U hotel -d payments -c "SELECT balance FROM accounts WHERE guest_email = 'omar@example.com';"

docker compose exec db psql -U hotel -d hotel -c "INSERT INTO decisions (reservation_id, decision) VALUES ('R902', 'commit');"
docker compose exec db psql -U hotel -d hotel -c "COMMIT PREPARED 'booking-R902';"
docker compose exec payments psql -U hotel -d payments -c "COMMIT PREPARED 'payment-R902';"

docker compose exec payments psql -U hotel -d payments -c "SELECT balance FROM accounts WHERE guest_email = 'omar@example.com';"
docker compose exec db psql -U hotel -d hotel -c "SELECT gid FROM pg_prepared_xacts;"
docker compose exec payments psql -U hotel -d payments -c "SELECT gid FROM pg_prepared_xacts;"
```

| Moment | Hotel database | Payments database |
| --- | --- | --- |
| after both PREPARE, sessions ended | TODO(real output): `booking-R902` prepared; R902 invisible | TODO(real output): `payment-R902` prepared; Omar 500.00 |
| after decision row + COMMIT PREPARED both | TODO(real output): R902 visible/committed; no prepared xacts | TODO(real output): Omar 380.00; no prepared xacts |

R901/R902 are typed by hand. The app's reservation ids come from the sequence and start at R101.

## Killed between the phases (Step 5)

The app dies after writing the decision and before telling either database to finish (`HOTEL_CRASH_BETWEEN_PHASES=1`).

TODO(run this): Run this sequence and paste the real output.

```text
# terminal 1
$env:HOTEL_CRASH_BETWEEN_PHASES="1"; python main.py

# terminal 2
curl.exe -s -i -X POST http://localhost:5080/reservations -H "Content-Type: application/json" --data-binary "@docs/requests/maya-r7.json"
# expect connection reset; terminal 1 prints the prepared gids and "stopping before either database is told"

docker compose exec db psql -U hotel -d hotel -c "SELECT gid FROM pg_prepared_xacts ORDER BY gid;"
docker compose exec payments psql -U hotel -d payments -c "SELECT gid FROM pg_prepared_xacts ORDER BY gid;"
docker compose exec payments psql -U hotel -d payments -c "SELECT balance FROM accounts WHERE guest_email = 'maya@example.com';"
docker compose exec db psql -U hotel -d hotel -c "SELECT reservation_id, decision FROM decisions ORDER BY decided_at DESC LIMIT 5;"

# restart app normally
python main.py

# in another terminal: book Omar for a night that overlaps Maya's held room
curl.exe -s -i -X POST http://localhost:5080/reservations -H "Content-Type: application/json" --data-binary "@docs/requests/omar-r7.json"
# it waits (lock held by the prepared booking)

# while it waits
docker compose exec db psql -U hotel -d hotel -c "SELECT pid, wait_event_type, wait_event, state, left(query, 80) FROM pg_stat_activity WHERE wait_event_type = 'Lock';"
docker compose exec db psql -U hotel -d hotel -c "SELECT pid, pg_blocking_pids(pid) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0;"
docker compose exec db psql -U hotel -d hotel -c "SELECT locktype, relation::regclass, mode, granted, pid FROM pg_locks WHERE pid IS NULL;"

# read the decision, then finish by hand (use the real <id> from the decisions row / gids)
docker compose exec db psql -U hotel -d hotel -c "COMMIT PREPARED 'booking-R<id>';"
docker compose exec payments psql -U hotel -d payments -c "COMMIT PREPARED 'payment-R<id>';"

# Omar's waiting request should now answer 409; verify
docker compose exec db psql -U hotel -d hotel -c "SELECT id, guest_name, status FROM reservations ORDER BY id;"
docker compose exec payments psql -U hotel -d payments -c "SELECT reservation_id, guest_email, amount FROM payments ORDER BY reservation_id;"
docker compose exec db psql -U hotel -d hotel -c "SELECT gid FROM pg_prepared_xacts;"
docker compose exec payments psql -U hotel -d payments -c "SELECT gid FROM pg_prepared_xacts;"
```

| Moment | Hotel database | Payments database |
| --- | --- | --- |
| after crash (decision written, nobody told) | TODO(real output): booking-R<n> prepared, reservation invisible | TODO(real output): payment-R<n> prepared, Maya balance unchanged |
| while Omar waits | TODO(real output): waiting lock / blocking pid visible; locks with pid NULL exist | TODO(real output): prepared xact still held |
| after manual COMMIT PREPARED both | TODO(real output): Maya reservation committed, Omar got 409, no prepared xacts | TODO(real output): Maya deposit taken, no prepared xacts |

Rule:

| decisions row | What to do |
| --- | --- |
| `commit` | `COMMIT PREPARED 'booking-R<n>'` and `COMMIT PREPARED 'payment-R<n>'` |
| no row | `ROLLBACK PREPARED` on both (nobody was ever told to commit) |
| `abort` | `ROLLBACK PREPARED` on both |
