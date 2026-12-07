import unittest
from hotel_booking.api_commit import Outcome, TwoPhaseCommit


class RecordingDatabase:
    def __init__(self, name, events, votes_yes=True):
        self.name, self._events, self._votes_yes = name, events, votes_yes

    def prepare(self, gid):
        self._events.append(f"PREPARE TRANSACTION '{gid}'")
        return self._votes_yes

    def commit_prepared(self, gid):
        self._events.append(f"COMMIT PREPARED '{gid}'")
        return True

    def rollback_prepared(self, gid):
        self._events.append(f"ROLLBACK PREPARED '{gid}'")


class RecordingLog:
    def __init__(self, events):
        self._events = events

    def write(self, transaction, decision):
        self._events.append(f"decisions: {transaction} {decision}")
        return True


class TwoPhaseCommitTests(unittest.TestCase):
    def test_the_decision_is_written_before_anybody_is_told_to_commit(self):
        events = []
        coordinator = TwoPhaseCommit(RecordingLog(events))
        outcome = coordinator.commit("R101", [RecordingDatabase("booking", events), RecordingDatabase("payment", events)])
        self.assertEqual(Outcome.COMMITTED, outcome)
        self.assertEqual([
            "PREPARE TRANSACTION 'booking-R101'",
            "PREPARE TRANSACTION 'payment-R101'",
            "decisions: R101 commit",
            "COMMIT PREPARED 'booking-R101'",
            "COMMIT PREPARED 'payment-R101'",
        ], events)

    def test_a_no_from_payments_undoes_the_promise_of_bookings(self):
        events = []
        coordinator = TwoPhaseCommit(RecordingLog(events))
        outcome = coordinator.commit("R101", [RecordingDatabase("booking", events),
                                              RecordingDatabase("payment", events, votes_yes=False)])
        self.assertEqual(Outcome.ABORTED, outcome)
        # The payments database is told to undo too: its promise may have landed even if its answer
        # did not. Nobody is ever told to commit.
        self.assertEqual([
            "PREPARE TRANSACTION 'booking-R101'",
            "PREPARE TRANSACTION 'payment-R101'",
            "decisions: R101 abort",
            "ROLLBACK PREPARED 'booking-R101'",
            "ROLLBACK PREPARED 'payment-R101'",
        ], events)


if __name__ == "__main__":
    unittest.main()
