# The booking as a saga

## Step 3: hold, charge, confirm

| Booking | What happened | saga_runs | Card company |
|---|---|---|---|
| R101, Maya, R7 12-14 Nov | 201 Created | done, Booked | c-R101 charge 240.00 |
| R102, Ali, R7 25-27 Nov | 402 DepositDeclined: Ali has 100 | compensated, DepositDeclined | c-R102 declined 0.00 |

```text
SELECT id, guest_name, room, status FROM reservations ORDER BY id;
  id  | guest_name | room |  status
------+------------+------+-----------
 R101 | Maya       | R7   | Confirmed
 R102 | Ali        | R7   | Cancelled
(2 rows)

SELECT reservation_id, state, charge_request, outcome FROM saga_runs ORDER BY reservation_id;
 reservation_id |    state    | charge_request |     outcome
----------------+-------------+----------------+-----------------
 R101           | done        | c-R101         | Booked
 R102           | compensated | c-R102         | DepositDeclined
(2 rows)

SELECT request_id, kind, amount FROM charges ORDER BY request_id;
 request_id |   kind   | amount
------------+----------+--------
 c-R101     | charge   | 240.00
 c-R102     | declined |   0.00
(2 rows)

SELECT guest_email, balance FROM accounts
WHERE guest_email IN ('maya@example.com', 'ali@example.com') ORDER BY guest_email;
   guest_email    | balance
------------------+---------
 ali@example.com  |  100.00
 maya@example.com |  260.00
(2 rows)
```

R102 is Cancelled, written in the same transaction as the decision: the room did not wait for anything. The note 9001 was written in R101's confirmation transaction; the relay published it and the email service recorded and sent it.

## Step 4: a later step refused

- Nora booked R8, 20-22 November, with `HOTEL_CRASH_AFTER_CHARGE=1`. The card company took 240 under c-R103 and the app died before writing it down: no answer to Nora, the run still `room_reserved`, R103 `Pending`.

```text
curl exit: 56
HOTEL_CRASH_AFTER_CHARGE: c-R103 is charged and the run still says room_reserved - stopping now.

SELECT reservation_id, state, charge_request, outcome FROM saga_runs WHERE reservation_id = 'R103';
 reservation_id |     state     | charge_request | outcome
----------------+---------------+----------------+---------
 R103           | room_reserved | c-R103         |
(1 row)

SELECT id, room, check_in, check_out, status FROM reservations WHERE id = 'R103';
  id  | room |  check_in  | check_out  | status
------+------+------------+------------+---------
 R103 | R8   | 2026-11-20 | 2026-11-22 | Pending
(1 row)

SELECT request_id, kind, amount FROM charges WHERE reservation_id = 'R103';
 request_id |  kind  | amount
------------+--------+--------
 c-R103     | charge | 240.00
(1 row)
```

- While the app was down, R103 held R8: an overlapping booking typed in psql was refused by `reservations_no_overlap`.

```text
INSERT INTO reservations (id, guest_name, guest_email, room, check_in, check_out, status)
VALUES ('R999', 'Omar', 'omar@example.com', 'R8', '2026-11-21', '2026-11-23', 'Confirmed');
ERROR:  conflicting key value violates exclusion constraint "reservations_no_overlap"
DETAIL:  Key (room, daterange(check_in, check_out, '[)'::text))=(R8, [2026-11-21,2026-11-23)) conflicts with existing key (room, daterange(check_in, check_out, '[)'::text))=(R8, [2026-11-20,2026-11-22)).
```

- R8 out of service, Nora's card closed, app started normally: the first line was `Recovery: R103 was room_reserved, now stuck.` The charge was asked again under c-R103 and answered from the card company's record - still one charge. R103 was Cancelled; the refund r-R103 was refused because the card is closed.

```text
SELECT reservation_id, state, outcome, note FROM saga_runs WHERE reservation_id = 'R103';
 reservation_id | state |    outcome    |                   note
----------------+-------+---------------+-------------------------------------------
 R103           | stuck | RoomWithdrawn | refund r-R103 refused: the card is closed
(1 row)

SELECT id, status FROM reservations WHERE id = 'R103';
  id  |  status
------+-----------
 R103 | Cancelled
(1 row)

SELECT request_id, kind, amount FROM charges WHERE reservation_id = 'R103';
 request_id |  kind  | amount
------------+--------+--------
 c-R103     | charge | 240.00
(1 row)

SELECT guest_email, balance, closed FROM accounts WHERE guest_email = 'nora@example.com';
   guest_email    | balance | closed
------------------+---------+--------
 nora@example.com |  260.00 | t
(1 row)
```

- The in-tray lists R103 with the note `refund r-R103 refused: the card is closed`. Nora is owed 240, and a person has to pay it some other way.

```text
SELECT reservation_id, state, outcome, note FROM saga_runs
WHERE state NOT IN ('done', 'compensated') ORDER BY reservation_id;
 reservation_id | state |    outcome    |                   note
----------------+-------+---------------+-------------------------------------------
 R103           | stuck | RoomWithdrawn | refund r-R103 refused: the card is closed
(1 row)
```

- The same crash with Maya's open card (R104): R8 was put back in service for the booking, taken out again after the crash, and the restarted app printed `Recovery: R104 was room_reserved, now compensated.` The refund went through and her balance is 260.00 (the R101 charge is still there).

```text
SELECT request_id, kind, amount FROM charges WHERE reservation_id = 'R104' ORDER BY request_id;
 request_id |  kind  | amount
------------+--------+--------
 c-R104     | charge | 240.00
 r-R104     | refund | 240.00
(2 rows)

SELECT guest_email, balance FROM accounts WHERE guest_email = 'maya@example.com';
   guest_email    | balance
------------------+---------
 maya@example.com |  260.00
(1 row)
```

Who finishes a run: the saga itself finishes `compensated` runs at once or on the next start; `stuck` is for a person, from the in-tray.
