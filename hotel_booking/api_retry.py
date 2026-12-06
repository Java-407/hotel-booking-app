"""Retrying an operation without turning one lost reply into a storm of requests.

Three rules keep a retry loop well behaved:

1. Backoff: wait 100 ms, then double the ceiling each time, up to 3200 ms, so a sick
   service is not hammered.
2. Jitter: pick a wait uniformly between 0 and the ceiling, so many clients that failed
   together do not all retry at the same instant (a thundering herd).
3. Deadline: measure from before the first attempt (the attempts themselves take time)
   and, before sleeping, give up if this pause would pass the deadline. The last failure
   is re-raised, so the caller sees why it stopped.

Callers must raise only for failures worth retrying - a timeout, a connection error or
a 503 - and never for a 400 or 422, which will not become true just by asking again.
"""
from __future__ import annotations

import random
import time
from typing import Callable, TypeVar

BASE_MS = 100
CEILING_MS = 3200

T = TypeVar("T")


def with_backoff(
    operation: Callable[[], T],
    deadline_ms: float,
    wait: Callable[[int], int] | None = None,
    sleep: Callable[[float], None] | None = None,
    now: Callable[[], float] | None = None,
) -> T:
    """Run operation() and retry it with backoff, jitter and a deadline.

    wait(ceiling) returns the pause in milliseconds; it defaults to full jitter.
    sleep takes seconds (like time.sleep); now returns milliseconds (like time.monotonic()).
    """
    if wait is None:
        wait = lambda ceiling: random.randint(0, ceiling)
    if sleep is None:
        sleep = time.sleep
    if now is None:
        now = lambda: time.monotonic() * 1000

    start = now()
    ceiling = BASE_MS
    while True:
        try:
            return operation()
        except Exception as error:
            last = error
        pause = wait(ceiling)
        if now() - start + pause > deadline_ms:
            raise last
        sleep(pause / 1000)
        ceiling = min(ceiling * 2, CEILING_MS)
