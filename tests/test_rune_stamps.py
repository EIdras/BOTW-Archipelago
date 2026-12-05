"""botw_client/rune_stamps.py: the regional runes' map icons, read and placed in a fake memory."""
from __future__ import annotations

import json
from pathlib import Path
import struct
import unittest

from botw_client import rune_stamps as rs

ROOT = Path(__file__).resolve().parents[1]
OBJECT, ARRAY, HEAP_BOX, HEAP, BLOCK = 0x50000000, 0x50001000, 0x50002000, 0x50003000, 0x50004000


def regional(rune: str, region: str) -> dict:
    return {"delivery": {"kind": "regional_rune", "rune": rune, "region": region}}


ITEM_MAP = {"Magnesis (Hebra)": regional("Magnesis", "Hebra"),
            "Cryonis (Hebra)": regional("Cryonis", "Hebra"),
            "Remote Bomb (Faron)": regional("Progressive Remote Bomb", "Faron"),
            "Hylian Shield": {"delivery": {"kind": "item"}}}


class Memory:
    """A guest memory of words and floats, with the map's pool of icons."""

    def __init__(self, icons, patched: bool = True):
        self.bytes = {}
        self.put(rs.COUNTER, struct.pack(">I", 0x48000000 if patched else rs.COUNTER_VANILLA))
        self.put(rs.MAP, struct.pack(">I", OBJECT))
        self.put(rs.HEAP_HOLDER, struct.pack(">I", HEAP_BOX))
        self.put(HEAP_BOX + 0x10, struct.pack(">I", HEAP))
        self.icons = []
        for k in range(8):
            self.icons.append(ARRAY + 0x100 + 0x40 * k)
        for icon, (kind, position, used) in zip(self.icons, icons + [(27, (0.0, 0.0, 0.0), False)] * 8):
            self.put(icon + rs.KIND, struct.pack(">I", kind))
            self.put(icon + rs.POSITION, struct.pack(">3f", *position))
            self.put(icon + rs.FLAGS, struct.pack(">I", 0x200 | (rs.IN_USE if used else 0)))
        self.put(OBJECT + rs.POOL_COUNT, struct.pack(">I", len(self.icons)))
        self.put(OBJECT + rs.POOL_ARRAY, struct.pack(">I", ARRAY))
        self.put(ARRAY, struct.pack(f">{len(self.icons)}I", *self.icons))
        self.calls = []
        self.save_fails = False

    def put(self, guest, data):
        for k, b in enumerate(data):
            self.bytes[guest + k] = b

    def read(self, guest, size):
        return bytes(self.bytes.get(guest + k, 0) for k in range(size))

    def call(self, address, *args):
        self.calls.append((address, *args))
        if address == rs.NEW_IN_HEAP:
            return BLOCK
        if address == rs.ADD:
            _, kind, vector = args
            free = next(i for i in self.icons if not struct.unpack(">I", self.read(i + rs.FLAGS, 4))[0] & rs.IN_USE)
            self.put(free + rs.KIND, struct.pack(">I", kind))
            self.put(free + rs.POSITION, self.read(vector, 12))
            self.put(free + rs.FLAGS, struct.pack(">I", 0x200 | rs.IN_USE))
            return args[0]
        if address == rs.SAVE:
            return None if self.save_fails else args[0]
        return None

    def height(self, icon):
        return struct.unpack(">f", self.read(icon + rs.POSITION + 4, 4))[0]


class RuneStampsTest(unittest.TestCase):
    def test_spots_sit_in_a_row_below_the_tower_with_the_rune_and_state_as_height(self):
        x, z = rs.TOWERS["Hebra"]
        spots = [rs.spot(rune, "Hebra") for rune in range(4)]
        self.assertEqual([s[1] for s in spots], [0.0, 1.0, 2.0, 3.0])
        self.assertEqual(rs.spot(1, "Hebra", locked=True), (spots[1][0], 5.0, spots[1][2]))
        self.assertTrue(all(s[2] == z + rs.BELOW for s in spots))
        self.assertAlmostEqual(sum(s[0] for s in spots) / 4, x)

    def test_wanted_lists_every_regional_rune_locked_until_received(self):
        received = ["Cryonis (Hebra)", "Hylian Shield", "Remote Bomb (Faron)"]
        self.assertEqual(rs.wanted(received, ITEM_MAP),
                         {(0, "Hebra"): True, (3, "Hebra"): False, (1, "Faron"): False})

    def test_placed_reads_only_our_icons_in_use_at_their_spots(self):
        memory = Memory([(36, rs.spot(0, "Hebra"), True), (36, rs.spot(3, "Hebra"), False),
                         (27, rs.spot(1, "Faron"), True), (36, (5.0, 1.0, 5.0), True),
                         (36, rs.spot(2, "Hebra", locked=True), True)])
        self.assertEqual(rs.placed(memory.read), {(0, "Hebra"): (memory.icons[0], False),
                                                  (2, "Hebra"): (memory.icons[4], True)})

    def test_place_adds_what_is_missing_once_in_its_state(self):
        memory = Memory([(36, rs.spot(0, "Hebra"), True)])
        want = {(0, "Hebra"): False, (3, "Hebra"): True, (1, "Faron"): False}
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, want), "placed 2")
        self.assertEqual({key: locked for key, (_, locked) in rs.placed(memory.read).items()}, want)
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, want), "none")
        self.assertEqual([c[2] for c in memory.calls if c[0] == rs.ADD], [rs.TYPE, rs.TYPE])
        self.assertNotIn(rs.SAVE, [c[0] for c in memory.calls])

    def test_a_rune_received_turns_its_icon_green_and_saves_it(self):
        memory = Memory([(36, rs.spot(3, "Hebra", locked=True), True), (36, rs.spot(0, "Hebra"), True)])
        want = {(3, "Hebra"): False, (0, "Hebra"): False}
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, want), "styled 1")
        self.assertEqual(memory.height(memory.icons[0]), 3.0)
        self.assertEqual(memory.calls, [(rs.SAVE, OBJECT)])
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, want), "none")

    def test_a_failed_save_puts_the_height_back_to_ask_again(self):
        memory = Memory([(36, rs.spot(3, "Hebra", locked=True), True)])
        memory.save_fails = True
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, {(3, "Hebra"): False}), "save")
        self.assertEqual(memory.height(memory.icons[0]), 7.0)
        memory.save_fails = False
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, {(3, "Hebra"): False}), "styled 1")

    def test_place_restyles_and_adds_in_one_turn(self):
        memory = Memory([(36, rs.spot(3, "Hebra", locked=True), True)])
        want = {(3, "Hebra"): False, (1, "Faron"): True}
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, want), "styled 1, placed 1")

    def test_place_keeps_to_its_limit(self):
        memory = Memory([])
        want = {(rune, "Hebra"): True for rune in range(4)}
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, want, limit=3), "placed 3")
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, want, limit=3), "placed 1")

    def test_a_pack_without_the_patch_gets_no_icon(self):
        memory = Memory([], patched=False)
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, {(0, "Hebra"): False}), "pack")
        self.assertEqual(memory.calls, [])

    def test_an_unreadable_map_gets_no_icon(self):
        memory = Memory([])
        memory.put(rs.MAP, struct.pack(">I", 0))
        self.assertIsNone(rs.placed(memory.read))
        self.assertEqual(rs.place(memory.read, memory.put, memory.call, {(0, "Hebra"): False}), "map")

    def test_towers_follow_the_data(self):
        positions = json.loads((ROOT / "data/location_positions.json").read_text(encoding="utf-8"))
        towers = {row["region"]: tuple(positions[row["name"]])
                  for row in json.loads((ROOT / "botw_world/data/locations.json").read_text(encoding="utf-8"))
                  if "Tower" in row["category"].split("|")}
        self.assertEqual(rs.TOWERS, towers)

    def test_every_regional_rune_region_has_a_tower(self):
        items = json.loads((ROOT / "botw_world/data/items.json").read_text(encoding="utf-8"))
        regions = {row["name"][:-1].split(" (")[1] for row in items if "Regional Rune" in row.get("category", "")}
        self.assertEqual(regions, set(rs.TOWERS))



class ClientStampTests(unittest.IsolatedAsyncioTestCase):
    """The client's turn (BotwClientRuntime._stamp_tick): when it asks, and what it logs."""

    def runtime(self, slot_data, outcomes, received=("Magnesis (Hebra)",)):
        import tempfile
        from types import SimpleNamespace
        from botw_client.runtime import BotwClientRuntime
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.lines, self.asked = [], []
        game = SimpleNamespace(item_map=ITEM_MAP)
        runtime = BotwClientRuntime("unused:1", "test", state_path=Path(temporary.name) / "state.json",
                                    game_factory=lambda: game, log=self.lines.append)
        runtime.game = game
        runtime.ap = SimpleNamespace(slot_data=slot_data, items_synchronized=True,
                                     received_items=dict(enumerate(received)), item_name=lambda name: name)
        runtime._rune_field = True

        def placer(want):
            self.asked.append(want)
            return outcomes.pop(0)
        runtime.deliveries = SimpleNamespace(backend=SimpleNamespace(place_rune_stamps=placer))
        return runtime

    async def tick(self, runtime, times=1):
        for _ in range(times):
            runtime._stamp_retry_after = 0.0
            await runtime._stamp_tick()

    async def test_it_asks_for_every_regional_rune_locked_until_received(self):
        runtime = self.runtime({"regional_runes": True}, ["placed 4", "none"])
        await self.tick(runtime, 2)
        self.assertEqual(self.asked[0], rs.wanted(["Magnesis (Hebra)"], ITEM_MAP))
        self.assertEqual(self.lines, ["rune icons on the map: placed 4"])

    async def test_it_waits_between_checks(self):
        runtime = self.runtime({"regional_runes": True}, ["none"])
        await runtime._stamp_tick()
        await runtime._stamp_tick()
        self.assertEqual(len(self.asked), 1)

    async def test_nothing_without_the_option_out_of_the_field_or_before_the_items(self):
        runtime = self.runtime({}, [])
        await self.tick(runtime)
        runtime.ap.slot_data = {"regional_runes": True}
        runtime._rune_field = False
        await self.tick(runtime)
        runtime._rune_field, runtime.ap.items_synchronized = True, False
        await self.tick(runtime)
        self.assertEqual(self.asked, [])

    async def test_a_pack_without_them_is_told_once_and_left(self):
        runtime = self.runtime({"regional_runes": True}, ["pack"])
        await self.tick(runtime, 3)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(len(self.lines), 1)
        self.assertIn("no rune icons", self.lines[0])

    async def test_a_wait_is_not_logged_a_failure_once(self):
        runtime = self.runtime({"regional_runes": True},
                               ["Link not in the world", "add Stasis (Hebra)", "add Stasis (Hebra)", "none"])
        await self.tick(runtime, 4)
        self.assertEqual(self.lines, ["rune icons on the map not placed yet (add Stasis (Hebra))"])


if __name__ == "__main__":
    unittest.main()
