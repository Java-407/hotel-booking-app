"""P09 race check: Maya and Omar book R7 for the same nights on a running API.

Start two instances (or one) and run:
    python tools/race_http.py http://localhost:5081

The tool sends Maya's request, waits 0.5 s, sends Omar's, prints both answers and
"DOUBLE BOOKED" when both were accepted, otherwise "CORRECT".
"""
from __future__ import annotations

import json
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

MAYA = {"guestName": "Maya", "guestEmail": "maya@example.com",
        "room": "R7", "checkIn": "2026-11-12", "checkOut": "2026-11-14"}
OMAR = {"guestName": "Omar", "guestEmail": "omar@example.com",
        "room": "R7", "checkIn": "2026-11-12", "checkOut": "2026-11-14"}


def book(base_url: str, body: dict[str, str]) -> tuple[int, str]:
    request = Request(base_url.rstrip("/") + "/reservations",
                      data=json.dumps(body).encode("utf-8"),
                      headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=30) as response:
            return response.status, response.read().decode("utf-8")
    except HTTPError as error:
        return error.code, error.read().decode("utf-8")


def main() -> None:
    base_url = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5080"
    answers: dict[str, tuple[int, str]] = {}

    maya = threading.Thread(target=lambda: answers.update(Maya=book(base_url, MAYA)))
    omar = threading.Thread(target=lambda: answers.update(Omar=book(base_url, OMAR)))
    maya.start()
    time.sleep(0.5)
    omar.start()
    maya.join()
    omar.join()

    for name in ("Maya", "Omar"):
        status, body = answers[name]
        print(f"{name}: {status} {body}")

    accepted = sum(1 for status, _ in answers.values() if status == 201)
    print("DOUBLE BOOKED" if accepted > 1 else "CORRECT")


if __name__ == "__main__":
    main()
