"""Checks seen in the game that the room does not have, sent again at connection."""
from __future__ import annotations

import unittest

from botw_client.runtime import GOAL_LOCATION, BotwClientRuntime


class CheckResendTests(unittest.TestCase):
    def runtime(self, observed, checked, pending=()):
        class Ap:
            location_id_by_name = {"Chest A": 1, "Chest B": 2, "Korok C": 3, "Shrine D": 4}
            checked_locations = set(checked)

        class Store:
            saves = 0

            def save(self):
                self.saves += 1

        runtime = BotwClientRuntime.__new__(BotwClientRuntime)
        runtime.ap, runtime.state_store = Ap(), Store()
        runtime._session_locations = {"Chest A", "Chest B", "Korok C", GOAL_LOCATION}
        runtime.state = {"observed_checks": list(observed), "pending_checks": list(pending)}
        runtime.lines = []
        runtime.log = runtime.lines.append
        runtime._queue_location_display = lambda name: self.fail(f"window for {name}")
        return runtime

    def test_the_checks_the_room_lacks_are_sent_again(self):
        # A from this room; B and C from another room of the same seed.
        runtime = self.runtime(["Chest A", "Chest B", "Korok C"], checked={1})
        runtime._resend_unknown_checks()
        self.assertEqual(runtime.state["pending_checks"], ["Chest B", "Korok C"])
        self.assertEqual(runtime.state_store.saves, 1)
        self.assertTrue(any("2 checks" in line for line in runtime.lines))

    def test_only_names_the_room_can_take(self):
        # The goal and a check of another schema or not in the seed would stop the client
        # (locations missing from the data package).
        runtime = self.runtime([GOAL_LOCATION, "Old Name", "Shrine D", "Chest B"], checked=(),
                               pending=["Chest B"])
        runtime._resend_unknown_checks()
        self.assertEqual(runtime.state["pending_checks"], ["Chest B"])
        self.assertEqual(runtime.state_store.saves, 0)
        self.assertEqual(runtime.lines, [])


if __name__ == "__main__":
    unittest.main()
