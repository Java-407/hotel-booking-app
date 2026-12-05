"""P08 measurement: 1,000 free-room searches against a running API, one after another.

Run it while the app is on http://localhost:5080:
    python tools/measure.py
    python tools/measure.py 2026-12-31 2027-01-02

It reads GET /stats before and after, times every search in milliseconds, and prints
the average, the p95 and the total, plus the /stats difference. Standard library only.
"""
from __future__ import annotations

import http.client
import json
import math
import sys
import time

SEARCHES = 1000
KEYS = ("searches", "databaseQueries", "cacheHits", "cacheMisses")


def read_stats(connection: http.client.HTTPConnection) -> dict[str, int]:
    connection.request("GET", "/stats")
    response = connection.getresponse()
    body = response.read()
    if response.status != 200:
        sys.exit(f"GET /stats answered {response.status}: {body.decode('utf-8', 'replace')}")
    return json.loads(body)


def main() -> None:
    check_in = sys.argv[1] if len(sys.argv) > 1 else "2026-11-12"
    check_out = sys.argv[2] if len(sys.argv) > 2 else "2026-11-14"
    path = f"/rooms/availability?checkIn={check_in}&checkOut={check_out}"

    connection = http.client.HTTPConnection("localhost", 5080, timeout=30)
    before = read_stats(connection)

    times: list[float] = []
    for _ in range(SEARCHES):
        started = time.perf_counter()
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read()
        times.append((time.perf_counter() - started) * 1000)
        if response.status != 200:
            sys.exit(f"GET {path} answered {response.status}: {body.decode('utf-8', 'replace')}")

    after = read_stats(connection)
    connection.close()

    difference = {key: after.get(key, 0) - before.get(key, 0) for key in KEYS}
    times.sort()
    average = sum(times) / len(times)
    p95 = times[math.ceil(0.95 * len(times)) - 1]
    total_seconds = sum(times) / 1000

    print(f"{len(times)} searches for {check_in} to {check_out}")
    print(f"Average: {average:.1f} ms")
    print(f"p95: {p95:.1f} ms")
    print(f"Total: {total_seconds:.1f} s")
    print("GET /stats difference: " + json.dumps(difference, separators=(",", ":")))


if __name__ == "__main__":
    main()
