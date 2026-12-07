"""Concurrent HTTP booking check: Maya and Omar both book R7 for 2026-11-12..14."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

MAYA = {
    "guestName": "Maya",
    "guestEmail": "maya@example.com",
    "room": "R7",
    "checkIn": "2026-11-12",
    "checkOut": "2026-11-14",
}
OMAR = {
    "guestName": "Omar",
    "guestEmail": "omar@example.com",
    "room": "R7",
    "checkIn": "2026-11-12",
    "checkOut": "2026-11-14",
}


def post_reservation(url: str, payload: dict[str, str]) -> tuple[int, str]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{url}/reservations",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8")


def main() -> None:
    default_port = os.getenv("HOTEL_PORT", "5080")
    port1 = sys.argv[1] if len(sys.argv) > 1 else default_port
    port2 = sys.argv[2] if len(sys.argv) > 2 else port1
    url1 = f"http://localhost:{port1}"
    url2 = f"http://localhost:{port2}"

    answers: dict[str, tuple[int, str]] = {}

    def send(name: str, url: str, payload: dict[str, str]) -> None:
        answers[name] = post_reservation(url, payload)

    t1 = threading.Thread(target=send, args=("Maya", url1, MAYA))
    t2 = threading.Thread(target=send, args=("Omar", url2, OMAR))
    t1.start()
    time.sleep(0.5)
    t2.start()
    t1.join()
    t2.join()

    for name in ("Maya", "Omar"):
        status, body = answers[name]
        print(f"{name}: {status} {body}")

    statuses = [answers["Maya"][0], answers["Omar"][0]]
    if statuses == [201, 201]:
        print("DOUBLE BOOKED")
    elif sorted(statuses) == [201, 409]:
        print("CORRECT")
    else:
        print(f"UNEXPECTED ({statuses})")


if __name__ == "__main__":
    main()
