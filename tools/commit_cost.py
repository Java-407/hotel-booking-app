"""P12b Step 4: the same small job done 200 times each way, taking turns.

Run from the project folder:  python tools/commit_cost.py
"""
from __future__ import annotations

import os
import statistics
import time

import psycopg

HOTEL_PORT = os.getenv("HOTEL_DB_PORT", "5432")
PAYMENTS_PORT = os.getenv("HOTEL_PAYMENTS_PORT", "5434")
JOBS = 200
WARMUP = 20


def forget_old_runs(hotel: psycopg.Connection, payments: psycopg.Connection) -> None:
    for connection in (hotel, payments):
        for (gid,) in connection.execute("SELECT gid FROM pg_prepared_xacts WHERE gid LIKE 'cost-%'").fetchall():
            connection.execute(f"ROLLBACK PREPARED '{gid}'")


def setup(hotel: psycopg.Connection, payments: psycopg.Connection) -> None:
    forget_old_runs(hotel, payments)
    hotel.execute("DROP TABLE IF EXISTS cost_bookings")
    hotel.execute("DROP TABLE IF EXISTS cost_decisions")
    hotel.execute("CREATE TABLE cost_bookings (id int PRIMARY KEY)")
    hotel.execute("CREATE TABLE cost_decisions (id int PRIMARY KEY, decision text NOT NULL)")
    payments.execute("DROP TABLE IF EXISTS cost_payments")
    payments.execute("CREATE TABLE cost_payments (id int PRIMARY KEY)")


def cleanup(hotel: psycopg.Connection, payments: psycopg.Connection) -> None:
    hotel.execute("DROP TABLE IF EXISTS cost_bookings")
    hotel.execute("DROP TABLE IF EXISTS cost_decisions")
    payments.execute("DROP TABLE IF EXISTS cost_payments")


def one_after_other(hotel: psycopg.Connection, payments: psycopg.Connection, job: int) -> None:
    hotel.execute("BEGIN")
    hotel.execute("INSERT INTO cost_bookings (id) VALUES (%s)", (job,))
    hotel.execute("COMMIT")
    payments.execute("BEGIN")
    payments.execute("INSERT INTO cost_payments (id) VALUES (%s)", (job,))
    payments.execute("COMMIT")


def two_phase(hotel: psycopg.Connection, payments: psycopg.Connection, job: int) -> None:
    hotel.execute("INSERT INTO cost_bookings (id) VALUES (%s)", (job,))
    payments.execute("INSERT INTO cost_payments (id) VALUES (%s)", (job,))
    hotel.execute(f"PREPARE TRANSACTION 'cost-booking-{job}'")
    payments.execute(f"PREPARE TRANSACTION 'cost-payment-{job}'")
    hotel.execute("INSERT INTO cost_decisions (id, decision) VALUES (%s, 'commit')", (job,))
    hotel.execute(f"COMMIT PREPARED 'cost-booking-{job}'")
    payments.execute(f"COMMIT PREPARED 'cost-payment-{job}'")


def measure(hotel: psycopg.Connection, payments: psycopg.Connection, name: str, fn) -> list[float]:
    times: list[float] = []
    for job in range(JOBS + WARMUP):
        started = time.perf_counter()
        fn(hotel, payments, job)
        ms = (time.perf_counter() - started) * 1000
        if job >= WARMUP:
            times.append(ms)
    return times


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[int(len(ordered) * 0.95) - 1]


def report(name: str, values: list[float]) -> tuple[float, float]:
    median = statistics.median(values)
    tail = p95(values)
    print(f"{name}: median {median:.1f} ms, p95 {tail:.1f} ms")
    return median, tail


def main() -> None:
    hotel = psycopg.connect(host="localhost", port=HOTEL_PORT, dbname="hotel", user="hotel", password="hotel", autocommit=True)
    payments = psycopg.connect(host="localhost", port=PAYMENTS_PORT, dbname="payments", user="hotel", password="hotel", autocommit=True)
    try:
        setup(hotel, payments)
        one = measure(hotel, payments, "one after the other", one_after_other)
        two = measure(hotel, payments, "two-phase commit", two_phase)
        one_median, _ = report("one after the other", one)
        two_median, _ = report("two-phase commit", two)
        print(f"Two-phase commit adds {two_median - one_median:.1f} ms to the median booking.")
        cleanup(hotel, payments)
    finally:
        hotel.close()
        payments.close()


if __name__ == "__main__":
    main()
