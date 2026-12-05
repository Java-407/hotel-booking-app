-- The hotel booking app's tables. PostgreSQL runs this file once, when the database is first created.
-- Rooms owns the rooms table and Reservations owns the reservations table, so there is no foreign key
-- between them: each module keeps its own data (L03).

-- btree_gist lets the reservations table use GiST for text equality and the daterange overlap.
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE rooms (
    number       text PRIMARY KEY,
    type         text NOT NULL,
    nightly_price numeric(10,2) NOT NULL
);

-- Reservation ids (R101, R102 ...) come from this sequence, so two app instances never pick the same id.
CREATE SEQUENCE reservation_ids START 101;

CREATE TABLE reservations (
    id          text PRIMARY KEY,   -- R101, R102 ...: a second R101 is refused
    guest_name  text NOT NULL,
    guest_email text NOT NULL,
    room        text NOT NULL,
    check_in    date NOT NULL,
    check_out   date NOT NULL,
    status      text NOT NULL CHECK (status IN ('Confirmed', 'Cancelled')),
    CHECK (check_out > check_in),
    CONSTRAINT reservations_no_overlap EXCLUDE USING gist (
        room WITH =,
        daterange(check_in, check_out, '[)') WITH &&
    ) WHERE (status = 'Confirmed')
);

INSERT INTO rooms (number, type, nightly_price) VALUES
    ('R7', 'Standard', 100.00), ('R8', 'Deluxe', 150.00);
