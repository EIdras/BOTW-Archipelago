"""Checks seen in the game that the room does not have, sent again at connection."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from botw_client.locations import RETIRED_LOCATIONS
from botw_client.runtime import GOAL_LOCATION, BotwClientRuntime, package_mismatch

ROOT = Path(__file__).resolve().parents[1]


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


class RetiredCheckTests(unittest.TestCase):
    """The chests a version removed (nobody can reach them), in a seed of an earlier version."""
    RETIRED = next(iter(RETIRED_LOCATIONS))

    def runtime(self, seed, checked=(), pending=()):
        retired = self.RETIRED

        class Ap:
            location_id_by_name = {"Chest A": 1, retired: RETIRED_LOCATIONS[retired]}
            checked_locations = set(checked)
            seed_locations = set(seed)

        class Store:
            saves = 0

            def save(self):
                self.saves += 1

        runtime = BotwClientRuntime.__new__(BotwClientRuntime)
        runtime.ap, runtime.state_store = Ap(), Store()
        runtime.state = {"pending_checks": list(pending)}
        runtime.lines = []
        runtime.log = runtime.lines.append
        return runtime

    def test_an_earlier_seed_gets_them_as_found(self):
        runtime = self.runtime(seed={1, RETIRED_LOCATIONS[self.RETIRED]})
        runtime._send_retired_checks()
        self.assertEqual(runtime.state["pending_checks"], [self.RETIRED])
        self.assertEqual(runtime.state_store.saves, 1)

    def test_nothing_when_the_seed_has_none_or_has_them_already(self):
        retired = RETIRED_LOCATIONS[self.RETIRED]
        for runtime in (self.runtime(seed={1}), self.runtime(seed={1, retired}, checked={retired}),
                        self.runtime(seed={1, retired}, pending=[self.RETIRED])):
            runtime._send_retired_checks()
            self.assertEqual(runtime.state_store.saves, 0)
            self.assertEqual(runtime.lines, [])

    def test_a_data_package_with_or_without_them_fits(self):
        expected = {"Chest A", "Korok C"}
        self.assertIsNone(package_mismatch(expected, set(expected)))
        self.assertIsNone(package_mismatch(expected, expected | set(RETIRED_LOCATIONS)))
        self.assertIn("missing=['Korok C']", package_mismatch(expected, {"Chest A"}))
        self.assertIn("extra=['Chest B']", package_mismatch(expected, expected | {"Chest B"}))

    def test_they_are_no_location_of_this_version(self):
        # The world's ids: 10000 (CHEST_ID_BASE) plus the chest's number.
        from tools.chest_locations import UNREACHABLE
        data = ROOT / "botw_world" / "data"
        retired = json.loads((data / "retired_locations.json").read_text(encoding="utf-8"))
        chests = json.loads((data / "chests.json").read_text(encoding="utf-8"))
        self.assertEqual({row["flag"] for row in retired}, set(UNREACHABLE))
        self.assertFalse({row["name"] for row in chests} & set(RETIRED_LOCATIONS))
        self.assertFalse({10000 + row["number"] for row in chests} & set(RETIRED_LOCATIONS.values()))


if __name__ == "__main__":
    unittest.main()
