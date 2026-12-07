-- The hotel booking app's tables. PostgreSQL runs this file once, when the database is first created.
-- Rooms owns the rooms table and Reservations owns the reservations table, so there is no foreign key
-- between them: each module keeps its own data (L03).

-- btree_gist lets the reservations table use GiST for text equality and the daterange overlap.
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE rooms (
    number       text PRIMARY KEY,
    type         text NOT NULL,
    nightly_price numeric(10,2) NOT NULL,
    in_service   boolean NOT NULL DEFAULT true
);

-- Reservation ids (R101, R102 ...) come from this sequence, so two app instances never pick the same id.
CREATE SEQUENCE reservation_ids START 101;

CREATE TABLE reservations (
    id          text PRIMARY KEY,   -- R101, R102 ...: a second R101 is refused
    guest_name  text NOT NULL,
    guest_email text NOT NULL,
    room        text NOT NULL,
    check_in       date NOT NULL,
    check_out      date NOT NULL,
    status         text NOT NULL CHECK (status IN ('Pending', 'Confirmed', 'Cancelled')),
    -- P12c Step 5: the guest's special request, and the version vector counting who has seen which edit.
    special_request text CHECK (char_length(special_request) BETWEEN 1 AND 200),
    version         jsonb NOT NULL DEFAULT '{}',
    CHECK (check_out > check_in),
    CONSTRAINT reservations_no_overlap EXCLUDE USING gist (
        room WITH =,
        daterange(check_in, check_out, '[)') WITH &&
    ) WHERE (status IN ('Pending', 'Confirmed'))
);

INSERT INTO rooms (number, type, nightly_price) VALUES
    ('R7', 'Standard', 100.00), ('R8', 'Deluxe', 150.00);

-- P11: the Reservations module's idempotency keys, one row per booking key a client sent.
-- `key` is the primary key, so a second request with the same key collides right there: the
-- database, not the app, decides which of two simultaneous requests is the first.
-- `reservation_id` stays empty until the booking is made, then names the row to replay.
-- The key and its reservation are written in the same transaction, so they belong together here.
CREATE TABLE idempotency_keys (
    key            text PRIMARY KEY,
    request_hash   text NOT NULL,
    reservation_id text,
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- P12 Step 1: the replica's place in the primary's memory. The primary keeps every change the
-- replica has not received yet, so a replica that was stopped for a while can catch up again.
SELECT pg_create_physical_replication_slot('replica');

-- P12b Step 1: the coordinator's log. One row per booking that changed both databases, written in its
-- own transaction before either database is told to finish. "commit" means: finish both.
-- No row means nobody was ever told to commit, so undoing both is safe.
CREATE TABLE decisions (
    reservation_id text        PRIMARY KEY,
    decision       text        NOT NULL CHECK (decision IN ('commit', 'abort')),
    decided_at     timestamptz NOT NULL DEFAULT now()
);

-- P12c Step 2: the outbox holds each note owed, in the booking's commit; emails holds every note
-- the email service has acted on.
CREATE TABLE outbox (
    id             bigint      GENERATED ALWAYS AS IDENTITY (START WITH 9001) PRIMARY KEY,
    event          text        NOT NULL,
    reservation_id text        NOT NULL,
    payload        jsonb       NOT NULL,
    sent           boolean     NOT NULL DEFAULT false,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (reservation_id, event)
);

CREATE TABLE emails (
    note_id        bigint      PRIMARY KEY,
    reservation_id text        NOT NULL,
    sent_at        timestamptz NOT NULL DEFAULT now()
);

-- P12c Step 3: the saga's own record.
CREATE TABLE saga_runs (
    reservation_id text          PRIMARY KEY,
    state          text          NOT NULL CHECK (state IN ('room_reserved', 'charged', 'done',
                                                           'compensating', 'compensated', 'stuck')),
    guest_email    text          NOT NULL,
    amount         numeric(10,2) NOT NULL,
    charge_request text          NOT NULL,
    refund_request text,
    outcome        text          CHECK (outcome IN ('Booked', 'DepositDeclined', 'RoomWithdrawn', 'DepositUnconfirmed')),
    note           text,
    updated_at     timestamptz   NOT NULL DEFAULT now()
);

-- P12c Step 5: an edit that was based on a version that had not seen the stored one.
-- The stored request stays as it is; this table keeps both versions for the front desk to decide.
CREATE TABLE clashes (
    id             bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reservation_id text        NOT NULL,
    kept_request   text,
    kept_version   jsonb       NOT NULL,
    other_request  text,
    other_version  jsonb       NOT NULL,
    noticed_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE NULLS NOT DISTINCT (reservation_id, other_version, other_request)
);
