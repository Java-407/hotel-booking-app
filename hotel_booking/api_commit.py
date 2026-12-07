"""P12b: two-phase commit coordinator. Lives outside the four modules, like api.py."""
from __future__ import annotations

from enum import Enum
from typing import Callable, Protocol

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

# Class 08 = connection exception (never got an answer / lost it mid-call).
# Class 57 = operator intervention (the server is stopping or was stopped).
UNREACHABLE_CLASSES = ("08", "57")
UNDEFINED_OBJECT = "42704"


def one_line(error: BaseException) -> str:
    orig = getattr(error, "orig", error)
    return " ".join(str(orig).split())


class Outcome(Enum):
    COMMITTED = "Committed"
    ABORTED = "Aborted"


class DecisionNotWritten(Exception):
    """The coordinator could not record its decision. Both promises must stay prepared."""


class Participant(Protocol):
    name: str

    def prepare(self, gid: str) -> bool: ...
    def commit_prepared(self, gid: str) -> bool: ...
    def rollback_prepared(self, gid: str) -> None: ...


class DecisionLog(Protocol):
    def write(self, transaction: str, decision: str) -> bool: ...


class TwoPhaseCommit:
    def __init__(self, log: DecisionLog, between_phases: Callable[[str], None] | None = None) -> None:
        self._log = log
        self._between_phases = between_phases or (lambda transaction: None)

    def commit(self, transaction: str, participants: list[Participant]) -> Outcome:
        # Phase one: everybody promises, or nobody commits.
        asked: list[Participant] = []
        for participant in participants:
            asked.append(participant)
            if not participant.prepare(f"{participant.name}-{transaction}"):
                self._abort(transaction, asked)
                return Outcome.ABORTED
        # The decision, on the coordinator's own table, BEFORE anybody is told. If it cannot be written,
        # it is unknown whether it was: both stay prepared (do NOT roll back).
        if not self._log.write(transaction, "commit"):
            gids = ", ".join(f"{p.name}-{transaction}" for p in asked)
            print(
                f"Not finished: the decision for {transaction} was not written. "
                f"Both promises may still be prepared ({gids}); finish them by hand from docs/two-databases.md."
            )
            raise DecisionNotWritten(transaction)
        self._between_phases(transaction)
        # Phase two: a participant that promised may not refuse and the decision may not be taken back.
        # A COMMIT PREPARED that fails is finished later — NEVER rolled back.
        for participant in participants:
            gid = f"{participant.name}-{transaction}"
            if not participant.commit_prepared(gid):
                print(
                    f"Not finished: COMMIT PREPARED '{gid}' did not go through. "
                    "The decision is commit, so finish it by hand."
                )
        return Outcome.COMMITTED

    def _abort(self, transaction: str, asked: list[Participant]) -> None:
        self._log.write(transaction, "abort")  # for people reading the log
        for participant in asked:              # including the one that said no: its promise may have landed
            participant.rollback_prepared(f"{participant.name}-{transaction}")


class PostgresParticipant:
    """One PostgreSQL database in a two-phase commit, holding one request's open transaction."""

    def __init__(self, name: str, session: Session, commits: Engine) -> None:
        self.name = name
        self._session = session
        self._commits = commits
        self._answered_no = False   # True when PostgreSQL itself answered PREPARE with an error

    def prepare(self, gid: str) -> bool:
        try:
            # gid is built from a reservation id the sequence handed out (R101), never from a request.
            self._session.execute(text(f"PREPARE TRANSACTION '{gid}'"))
            return True
        except DBAPIError as error:
            state = getattr(error.orig, "sqlstate", None)
            self._answered_no = state is not None and state[:2] not in UNREACHABLE_CLASSES
            print(f"{gid} did not promise ({one_line(error)}).")
            return False

    def commit_prepared(self, gid: str) -> bool:
        try:
            self._finish(f"COMMIT PREPARED '{gid}'")
            return True
        except DBAPIError as error:
            print(f"COMMIT PREPARED '{gid}' failed ({one_line(error)}).")
            return False

    def rollback_prepared(self, gid: str) -> None:
        if self._answered_no:
            return    # it said no out loud: no promise of ours under this name (maybe even another job's: 42710)
        try:
            self._finish(f"ROLLBACK PREPARED '{gid}'")
        except DBAPIError as error:
            if getattr(error.orig, "sqlstate", None) == UNDEFINED_OBJECT:
                return   # it never promised
            print(f"Not finished: ROLLBACK PREPARED '{gid}' failed ({one_line(error)}); undo it by hand.")

    def _finish(self, statement: str) -> None:
        # COMMIT/ROLLBACK PREPARED may not run inside a transaction block and must never wait for a
        # connection a request is holding: use the coordinator's OWN engine, AUTOCOMMIT.
        with self._commits.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text(statement))


class PostgresDecisionLog:
    """The coordinator's log: the decisions table in the hotel database. Each decision is its own short
    transaction on the coordinator's own pool, so it is committed (readable by anybody) before either
    database is told to finish."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def write(self, transaction: str, decision: str) -> bool:
        try:
            with Session(self._engine) as session, session.begin():
                session.execute(
                    text("INSERT INTO decisions (reservation_id, decision) VALUES (:id, :decision)"),
                    {"id": transaction, "decision": decision},
                )
            return True
        except DBAPIError as error:
            print(f"The decision {decision} for {transaction} was not written ({one_line(error)}).")
            return False
