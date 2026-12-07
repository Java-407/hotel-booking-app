"""P12c Step 5: version vectors for the guest's special request.

Two machines may change one request without seeing each other - the website counts its changes as A,
the front desk's tablet as B. A counter per machine says what an edit had seen; comparing the two
counters counter by counter tells a stale edit from a newer one from a real clash.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from hotel_booking.reservations.domain import ReservationStatus

MACHINE = "A"        # this server counts its own changes as machine A; the front-desk tablet counts its own as B


class Comparison(Enum):
    SAME = "same"    # the edit saw exactly what is stored
    OLDER = "older"  # the edit missed a change that is stored: refuse it
    NEWER = "newer"  # the edit saw everything stored, and more
    CLASH = "clash"  # each side has a change the other never saw: keep both


def compare(based_on: dict[str, int], stored: dict[str, int]) -> Comparison:
    """Counter by counter; a machine missing from one side counts as 0 there."""
    machines = set(based_on) | set(stored)
    pairs = [(based_on.get(machine, 0), stored.get(machine, 0)) for machine in machines]
    if all(mine == theirs for mine, theirs in pairs):
        return Comparison.SAME
    if all(mine <= theirs for mine, theirs in pairs):
        return Comparison.OLDER
    if all(mine >= theirs for mine, theirs in pairs):
        return Comparison.NEWER
    return Comparison.CLASH


def advance(based_on: dict[str, int], stored: dict[str, int], machine: str = MACHINE) -> dict[str, int]:
    """The version after this machine accepts an edit: every change either side has seen, plus one."""
    merged = {name: max(based_on.get(name, 0), stored.get(name, 0)) for name in set(based_on) | set(stored)}
    merged[machine] = merged.get(machine, 0) + 1
    return dict(sorted(merged.items()))


@dataclass(frozen=True)
class SpecialRequestState:
    status: ReservationStatus
    text: str | None
    version: dict[str, int]


@dataclass(frozen=True)
class SpecialRequestEdit:
    outcome: str
    text: str | None = None
    version: dict[str, int] | None = None
