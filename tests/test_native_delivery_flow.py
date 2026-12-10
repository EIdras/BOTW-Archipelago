import json
from pathlib import Path
import unittest

import oead

from botw_patch.delivery_flow import (
    BIND_ENTRY, QUIET_EVENT_INFO, QUIET_FLOW, compile_native_entries, host_of, delivery_catalog, skip_entries,
    patch_delivery_event_info, patch_delivery_flow, patch_session_binding,
    retarget_session_binding)
from botw_patch.events import graph_snapshot, read_flow
from botw_patch.resources import unpack
from botw_patch.traps import TRAPS, add_entries


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".build/ledger-validation/4e60affc56def09f/content"


class NativeDeliveryCompilationTests(unittest.TestCase):
    def test_catalog_covers_verified_action_families_only(self):
        entries, unsupported = compile_native_entries()
        # The Progressive Horse's four stages, the bonus items' 60 pieces, the extra filler's 28,
        # the elemental traps' 3, the Triforce Piece.
        self.assertEqual(len([e for e in entries if not e.quiet and not e.drop]), 302)
        self.assertEqual(set(unsupported), set())
        self.assertEqual(len({entry.entry_name for entry in entries}), len(entries))
        self.assertTrue(all(entry.plan.mutations for entry in entries))

    def test_the_client_knows_every_step_that_shows_the_game_window(self):
        # Before it, the client showed an AP window too (seen with arrows and elixirs).
        from botw_client.runtime import VANILLA_WINDOWS
        from botw_patch.delivery_flow import shows_window
        entries, _ = compile_native_entries()
        for entry in entries:
            if shows_window(entry.plan) and not entry.quiet:
                self.assertTrue(any(m.kind.value in VANILLA_WINDOWS for m in entry.plan.mutations),
                                entry.item_name)

    def test_steps_with_a_get_window_have_a_silent_twin(self):
        entries, _ = compile_native_entries()
        by_name = {e.entry_name: e for e in entries}
        quiet = [e for e in entries if e.quiet]
        for twin in quiet:
            step = by_name[twin.entry_name[:-1]]
            self.assertEqual((twin.item_name, twin.step, twin.cursor_delta),
                             (step.item_name, step.step, step.cursor_delta))
            self.assertTrue(all(m.kind.value in ("grant_actor", "champion_actor",
                                                 "increase_rupee", "increase_max", "set_bool",
                                                 "set_s32", "trap_spent", "increase_porch", "cook",
                                                 "pouch_slot", "select_if_none")
                                for m in twin.plan.mutations))
        # Vessels: the Horned Statue's action (Demo035_0); horse gear has no window.
        self.assertEqual({e.item_name for e in quiet if e.item_name in (
            "Heart Container", "Stamina Vessel", "Ancient Bridle")},
            {"Heart Container", "Stamina Vessel"})
        (heart,) = [e for e in quiet if e.item_name == "Heart Container"]
        self.assertEqual([(m.kind.value, m.target, m.value) for m in heart.plan.mutations],
                         [("increase_max", "Demo_IncreasePlayerMaxHeart", 1)])
        # A rune given back: its flag and selection, without the download screen.
        (rune,) = [e for e in quiet if e.item_name == "Magnesis"]
        self.assertEqual([(m.kind.value, m.target, m.value) for m in rune.plan.mutations],
                         [("set_bool", "IsGet_Obj_Magnetglove", True),
                          ("set_s32", "PlayerEquipItemType", 2)])
        catalog = delivery_catalog()
        self.assertEqual([s.get("quiet_entry") for s in
                          catalog["items"]["Zora Set"]["variants"]["default"]],
                         [s["entry"] + "Q" for s in
                          catalog["items"]["Zora Set"]["variants"]["default"]])
        self.assertIsNone(catalog["items"]["Ancient Bridle"]["variants"]["default"][0]
                          .get("quiet_entry"))

    def test_a_rupee_bundle_given_back_uses_the_games_rupee_action(self):
        entries, _ = compile_native_entries()
        (twin,) = [e for e in entries if e.item_name == "Red Rupee" and e.quiet]
        # Its former name, from seeds generated before, delivers the same.
        (former,) = [e for e in entries if e.item_name == "Rupee Bundle" and e.quiet]
        self.assertEqual(former.plan, twin.plan)
        self.assertEqual([(m.kind.value, m.value) for m in twin.plan.mutations],
                         [("increase_rupee", 20)])

    def test_multi_piece_cursor_deltas_resume_without_regrant(self):
        entries, _ = compile_native_entries()
        snowquill = [entry for entry in entries
                     if entry.item_name == "Snowquill Set" and not entry.quiet]
        self.assertEqual([entry.step for entry in snowquill], [0, 1, 2])
        self.assertEqual([entry.step_count for entry in snowquill], [3, 3, 3])
        self.assertEqual([entry.cursor_delta for entry in snowquill], [1, 1, 254])
        self.assertEqual([entry.plan.capacity_actor for entry in snowquill], [
            "Armor_009_Head", "Armor_009_Upper", "Armor_009_Lower"])

    def test_progressive_variants_are_stable_and_saturating(self):
        entries, _ = compile_native_entries()
        climbing = [entry for entry in entries
                    if entry.item_name == "Progressive Climbing Gear" and not entry.quiet]
        self.assertEqual([entry.progressive_tier for entry in climbing], [0, 1, 2])
        self.assertEqual([entry.plan.capacity_actor for entry in climbing], [
            "Armor_014_Upper", "Armor_014_Head", "Armor_014_Lower"])
        catalog = delivery_catalog()
        self.assertEqual(set(catalog["items"]["Progressive Climbing Gear"]
                             ["variants"]), {"0", "1", "2"})

    def test_skip_entries_pass_powers_of_two_items_quietly(self):
        skip = delivery_catalog()["skip"]
        self.assertEqual(sorted(map(int, skip)), [1 << k for k in range(11)])
        self.assertEqual(skip["16"], {"entry": "APD_SKIP_0010", "flow": QUIET_FLOW, "cursor_delta": 16 << 8})

    def test_binding_catalog_is_explicit_and_zero_only(self):
        catalog = delivery_catalog(binding_token=123456)
        self.assertEqual(catalog["binding"], {
            "entry": BIND_ENTRY, "seed_token": 123456,
            "requires_cursor": 0, "requires_token": 0})
        with self.assertRaisesRegex(ValueError, "positive signed s32"):
            delivery_catalog(binding_token=0)

    def test_bool_group_has_one_commit_and_no_capacity_preflight(self):
        # The Sensor's twin: its three flags, without the download.
        entries, _ = compile_native_entries()
        sensor = next(entry for entry in entries
                      if entry.item_name == "Progressive Sheikah Sensor" and entry.quiet)
        self.assertIsNone(sensor.plan.capacity_actor)
        self.assertEqual([(m.kind.value, m.target) for m in sensor.plan.mutations], [
            ("set_bool", "IsGet_Obj_SheikSensor"), ("set_bool", "IsStart_Obj_SheikSensor"),
            ("set_bool", "App_SeakSensor_IsEnabled")])
        self.assertEqual(sensor.cursor_delta, 256)


@unittest.skipUnless((SOURCE / "Pack/TitleBG.pack").is_file(),
                     "requires immutable presentation build")
class NativeDeliveryGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        title = oead.Sarc(unpack((SOURCE / "Pack/TitleBG.pack").read_bytes()))
        cls.member = staticmethod(lambda name: bytes(title.get_file(
            f"EventFlow/{name}.bfevfl").data))
        cls.original = cls.member("Demo007_1")
        cls.specs, cls.unsupported = compile_native_entries()
        cls.with_traps, _ = add_entries(cls.original, "Demo007_1")
        cls.patched, cls.changes = patch_delivery_flow(
            cls.with_traps, cls.member("OperationGuide"),
            cls.member("Demo002_0"), cls.member("GetDemo"),
            cls.member("GetDemo"), cls.member("Demo017_0"))
        with_traps, _ = add_entries(cls.member("OperationGuide"))
        cls.quiet, _ = patch_delivery_flow(
            with_traps, cls.member("OperationGuide"),
            cls.member("Demo002_0"), cls.member("GetDemo"),
            cls.member("GetDemo"), cls.member("Demo017_0"), quiet=True)

    def spec(self, item, step=0, tier=None):
        return next(entry for entry in self.specs
                    if entry.item_name == item and entry.step == step
                    and entry.progressive_tier == tier)

    def test_a_map_sets_its_flag_then_the_map_opens_as_after_a_tower(self):
        spec = self.spec("Hebra Map")
        self.assertEqual(host_of(spec), "Demo007_1")
        events = graph_snapshot(read_flow(self.patched))["events"]
        stem, mut = spec.entry_name, spec.entry_name + "_Mut0"
        chain = [mut, mut + "_Download", mut + "_Settle", mut + "_Open", mut + "_Wait", mut + "_Voice",
                 mut + "_Close", mut + "_Away", mut + "_Idle", mut + "_After", mut + "_Clear", stem + "_Commit"]
        self.assertEqual(events[stem + "_GuardON"]["nxt"], chain[0])
        for name, following in zip(chain, chain[1:]):
            self.assertEqual(events[name]["nxt"], following, name)
        self.assertEqual(events[mut]["params"], {"FlagName": "MapTower_01", "IsWaitFinish": True})
        self.assertEqual(events[mut + "_Download"]["params"], {"FlagName": "IsDownloadDemo", "IsWaitFinish": True})
        opening = events[mut + "_Open"]
        self.assertEqual((opening["actor"], opening["actor_action"], opening["params"]),
                         ("EventSystemActor", "Demo_StartMapOpenDemo", {"IsWaitFinish": True, "IsPlayerClose": False}))
        self.assertEqual((events[mut + "_Wait"]["actor"], events[mut + "_Wait"]["params"]),
                         ("EventSystemActor[01]", {"IsWaitFinish": True, "Frame": 240}))
        self.assertEqual((events[mut + "_Voice"]["actor"], events[mut + "_Voice"]["params"]["MessageId"]),
                         ("NPC_DRCVoice", "DemoMsg/Demo004_0:Demo004_0_Text026"))
        self.assertEqual(events[mut + "_Close"]["actor_action"], "Demo_CloseItemMenu")
        self.assertEqual(events[mut + "_Away"]["params"]["ASName"], "SheikPadSetOff")
        self.assertEqual((events[mut + "_Clear"]["actor_action"], events[mut + "_Clear"]["params"]),
                         ("Demo_FlagOFF", {"FlagName": "IsDownloadDemo", "IsWaitFinish": True}))

    def test_a_skip_entry_only_moves_the_cursor_under_its_guard(self):
        events = graph_snapshot(read_flow(self.quiet))["events"]
        stem = "APD_SKIP_0400"
        self.assertEqual(events[stem + "_GuardON"]["nxt"], stem + "_Commit")
        self.assertEqual(events[stem + "_Commit"]["params"],
                         {"GameDataIntName": "APReceivedCursor", "Value": 1024 << 8, "IsWaitFinish": True})
        self.assertEqual(events[stem + "_Commit"]["nxt"], stem + "_GuardOFF")
        self.assertNotIn(stem + "_GuardON", graph_snapshot(read_flow(self.patched))["events"])

    def test_a_maps_twin_sets_its_flag_only(self):
        twin = next(s for s in self.specs if s.item_name == "Hebra Map" and s.quiet)
        self.assertEqual(host_of(twin), QUIET_FLOW)
        events = graph_snapshot(read_flow(self.quiet))["events"]
        stem = twin.entry_name
        self.assertEqual((events[stem + "_Mut0"]["params"], events[stem + "_Mut0"]["nxt"]),
                         ({"FlagName": "MapTower_01", "IsWaitFinish": True}, stem + "_Commit"))
        self.assertNotIn(stem + "_Mut0_Open", events)

    def test_silent_twins_live_in_a_resident_non_demo_flowchart(self):
        # The twins' host is the resident OperationGuide (see
        # delivery_flow.QUIET_FLOW); its own graph stays as it is.
        demo = graph_snapshot(read_flow(self.patched))
        vanilla = graph_snapshot(read_flow(self.member("OperationGuide")))
        quiet = graph_snapshot(read_flow(self.quiet))
        self.assertFalse(QUIET_FLOW.startswith("Demo"))
        self.assertEqual(quiet["name"], QUIET_FLOW)
        twins = {s.entry_name for s in self.specs if host_of(s) == QUIET_FLOW}
        # With the twins, the steps that open no window of their own.
        self.assertEqual({s.item_name for s in self.specs
                          if host_of(s) == QUIET_FLOW and not s.quiet and not s.drop}, {
            "Ancient Bridle", "Ancient Saddle", "Epona", "Progressive Horse",
            "Traveler's Saddle", "Traveler's Bridle", "Knight's Saddle", "Knight's Bridle", "Royal Saddle",
            "Royal Bridle", "Monster Saddle", "Monster Bridle", "Extravagant Saddle", "Extravagant Bridle",
            *(trap.item for trap in TRAPS if trap.host == QUIET_FLOW), "Cucco Swarm", "Downpour",
            "Yiga Ambush", "Paranoia", "Freeze", "Lightning Strike", "Fire"})
        # The traps' own entries come first, then the delivery entries.
        added = [name for name, _ in quiet["entry_points"][len(vanilla["entry_points"]):]]
        self.assertEqual(quiet["entry_points"][:len(vanilla["entry_points"])],
                         vanilla["entry_points"])
        self.assertEqual(set(added), twins | {trap.entry for trap in TRAPS if trap.host == QUIET_FLOW}
                         | {entry.entry_name for entry in skip_entries()})
        self.assertFalse(twins & {name for name, _ in demo["entry_points"]})
        for name, node in vanilla["events"].items():
            self.assertEqual(quiet["events"][name], node)
        catalog = delivery_catalog()
        step = catalog["items"]["Zora Set"]["variants"]["default"][1]
        self.assertEqual((step["quiet_entry"], step["quiet_flow"]),
                         ("APD_BFA8EB4C_01Q", "OperationGuide"))
        self.assertNotIn("flow", step)
        for tier in ("0", "1"):
            for item in ("Progressive Stasis", "Progressive Sheikah Sensor"):
                step = catalog["items"][item]["variants"][tier][0]
                self.assertNotIn("flow", step)
                self.assertEqual(step["quiet_flow"], "OperationGuide")

    def test_patch_is_deterministic_and_preserves_existing_graph(self):
        repeated, _ = patch_delivery_flow(
            self.with_traps, self.member("OperationGuide"),
            self.member("Demo002_0"), self.member("GetDemo"),
            self.member("GetDemo"), self.member("Demo017_0"))
        self.assertEqual(repeated, self.patched)
        before = graph_snapshot(read_flow(self.original))
        after = graph_snapshot(read_flow(self.patched))
        for name, node in before["events"].items():
            self.assertEqual(after["events"][name], node)
        self.assertEqual(after["entry_points"][:len(before["entry_points"])],
                         before["entry_points"])

    def test_a_dropped_item_is_committed_by_its_own_silent_entry(self):
        # The pouch full, the client drops the item at Link's feet; this entry
        # only commits. Only the kinds measured on the ground have one; never
        # the Master Sword.
        weapons = {row["name"] for row in json.loads((ROOT / "botw_world/data/items.json").read_text(
            encoding="utf-8")) if "Weapon" in row.get("category", ())}
        self.assertEqual(len(weapons), 83)
        drops = [s for s in self.specs if s.drop]
        self.assertEqual({s.item_name for s in drops}, {
            "Hylian Shield", "Star Fragment", "Diamond", "Ruby", "Sapphire", "Topaz", "Opal", "Amber",
            "Luminous Stone",
            "Epona", "Progressive Horse", *weapons})
        (drop,) = [s for s in drops if s.item_name == "Hylian Shield"]
        main = self.spec("Hylian Shield")
        self.assertEqual((drop.entry_name, drop.cursor_delta, host_of(drop)),
                         (main.entry_name + "D", main.cursor_delta, QUIET_FLOW))
        self.assertEqual([(m.kind.value, m.target) for m in drop.plan.mutations],
                         [("dropped", "Weapon_Shield_030")])
        graph = graph_snapshot(read_flow(self.quiet))
        events = graph["events"]
        path = [drop.entry_name + "_GuardON", drop.entry_name + "_Commit",
                drop.entry_name + "_GuardOFF"]
        self.assertEqual(dict(graph["entry_points"])[drop.entry_name], path[0])
        for current, following in zip(path, path[1:]):
            self.assertEqual(events[current]["nxt"], following)
        self.assertIsNone(events[path[-1]]["nxt"])
        self.assertEqual(events[path[1]]["params"]["Value"], main.cursor_delta)
        step = delivery_catalog()["items"]["Hylian Shield"]["variants"]["default"][0]
        self.assertEqual((step["entry"], step["drop_entry"], step["drop_flow"]),
                         (main.entry_name, drop.entry_name, QUIET_FLOW))
        self.assertNotIn("drop_entry", delivery_catalog()["items"]["Master Sword"]
                         ["variants"]["default"][0])

    def test_epona_is_written_by_the_client_then_her_entry_sets_the_registration_flag(self):
        # Written in a stable slot by the client (botw_client/horse_stable.py);
        # Horse_Is_Registration, not program-writable, by the entry. The stables
        # full, the drop twin only commits.
        main = next(s for s in self.specs if s.item_name == "Epona" and not s.drop)
        drop = next(s for s in self.specs if s.item_name == "Epona" and s.drop)
        self.assertEqual((host_of(main), host_of(drop)), (QUIET_FLOW, QUIET_FLOW))
        graph = graph_snapshot(read_flow(self.quiet))
        entries = dict(graph["entry_points"])
        events = graph["events"]
        path = self.path(graph, entries[main.entry_name])
        self.assertEqual([events[name]["actor_action"] for name in path],
                         ["Demo_FlagON", "Demo_FlagON", "Demo_IncreaseGameDataInt", "Demo_FlagOFF"])
        self.assertEqual(events[path[1]]["params"]["FlagName"], "Horse_Is_Registration")
        self.assertEqual([events[name]["actor_action"] for name in self.path(graph, entries[drop.entry_name])],
                         ["Demo_FlagON", "Demo_IncreaseGameDataInt", "Demo_FlagOFF"])

    def path(self, graph, first):
        events, out, name = graph["events"], [], first
        while name is not None:
            out.append(name)
            name = events[name]["nxt"]
        return out

    def test_arrows_come_with_their_count_and_quietly_by_bundle(self):
        # Measured: GetDemo gives a bundle's arrows only with IsInvalidOpenPouch on
        # (as Riju); Demo_IncreasePorchItem 1 gives one bundle, all its arrows.
        main = self.spec("10 Fire Arrows")
        quiet = next(s for s in self.specs if s.entry_name == main.entry_name + "Q")
        graph = graph_snapshot(read_flow(self.patched))
        get = graph["events"][main.entry_name + "_Mut0"]
        self.assertEqual((get["res_flowchart_name"], get["entry_point_name"], get["params"]),
                         ("GetDemo", "GetItemByName", {"CheckTargetActorName": "Obj_FireArrow_A_02",
                                                       "IsInvalidOpenPouch": True}))
        quiet_graph = graph_snapshot(read_flow(self.quiet))
        give = quiet_graph["events"][quiet.entry_name + "_Mut0"]
        self.assertEqual((give["actor_action"], give["params"]), ("Demo_IncreasePorchItem", {
            "PorchItemName": "Obj_FireArrow_A_02", "Value": 1, "IsWaitFinish": True}))
        self.assertEqual(self.path(quiet_graph, dict(quiet_graph["entry_points"])[quiet.entry_name])[-3:],
                         [quiet.entry_name + s for s in ("_Mut0", "_Commit", "_GuardOFF")])

    def test_an_elixir_is_cooked_then_shown_as_the_pot_shows_it(self):
        main = self.spec("Hasty Elixir")
        quiet = next(s for s in self.specs if s.entry_name == main.entry_name + "Q")
        graph = graph_snapshot(read_flow(self.patched))
        stem = main.entry_name
        self.assertEqual(self.path(graph, dict(graph["entry_points"])[stem]), [
            stem + s for s in ("_GuardON", "_Mut0", "_Mut0_Number", "_Mut0_Wait", "_Mut0_Show",
                               "_Commit", "_GuardOFF")])
        events = graph["events"]
        self.assertEqual(events[stem + "_Mut0"]["params"], {
            "IsWaitFinish": True, "SetNum": 1, "PorchItemName01": "Animal_Insect_S",
            "PorchItemName02": "Item_Enemy_00", "PorchItemName03": "Animal_Insect_A",
            "PorchItemName04": "Item_Enemy_01", "PorchItemName05": ""})
        self.assertEqual(events[stem + "_Mut0_Number"]["params"]["GameDataIntName"], "GiveItemNumber")
        self.assertEqual((events[stem + "_Mut0_Show"]["entry_point_name"],
                          events[stem + "_Mut0_Show"]["params"]),
                         ("ShowGetDemoCookResult", {"IsInvalidOpenPouch": True, "EnableMultiGet": True}))
        # Quiet: cooked, no window.
        quiet_graph = graph_snapshot(read_flow(self.quiet))
        self.assertEqual(self.path(quiet_graph, dict(quiet_graph["entry_points"])[quiet.entry_name]), [
            quiet.entry_name + s for s in ("_GuardON", "_Mut0", "_Commit", "_GuardOFF")])

    def test_a_pouch_upgrade_is_hestus_next_one(self):
        main = self.spec("Bow Pouch Upgrade")
        quiet = next(s for s in self.specs if s.entry_name == main.entry_name + "Q")
        graph = graph_snapshot(read_flow(self.patched))
        events, mut = graph["events"], main.entry_name + "_Mut0"
        self.assertEqual(events[main.entry_name + "_GuardON"]["nxt"], mut + "_Check00")
        # His first upgrade not done becomes this one: flag, slot, his screen.
        for number in range(8):
            check = events[mut + f"_Check{number:02d}"]
            self.assertEqual((check["actor_query"], check["params"]),
                             ("CheckFlag", {"FlagName": f"Npc_OldKorok_Bow{number + 1:02d}"}))
            self.assertEqual(check["cases"][0], mut + f"_Mark{number:02d}")
            self.assertEqual(events[mut + f"_Mark{number:02d}"]["nxt"], mut + "_Add")
        # All of them done: nothing, the commit.
        self.assertEqual(events[mut + "_Check07"]["cases"][1], main.entry_name + "_Commit")
        self.assertEqual(events[mut + "_Add"]["params"]["GameDataIntName"], "BowPorchStockNum")
        self.assertEqual(events[mut + "_Add"]["nxt"], mut + "_Held")
        # His screen only when Link holds an item of that pouch (else the slot quietly).
        held = events[mut + "_Held"]
        self.assertEqual((held["actor_query"], held["params"], held["cases"]),
                         ("HasPouchItemByPouchCategory", {"Category": 1, "Count": 1},
                          {0: mut + "_Open", 1: main.entry_name + "_Commit"}))
        # Shields: Hestu's screen 2, the query's category 3 (2 is the arrows).
        shield = graph_snapshot(read_flow(self.patched))["events"]
        stem = self.spec("Shield Pouch Upgrade").entry_name + "_Mut0"
        self.assertEqual((shield[stem + "_Held"]["params"]["Category"],
                          shield[stem + "_Open"]["params"]["Type"]), (3, 2))
        self.assertEqual(self.path(graph, mut + "_Open"), [
            mut + s for s in ("_Open", "_Wait", "_Close", "_After")] + [
            main.entry_name + "_Commit", main.entry_name + "_GuardOFF"])
        self.assertEqual(events[mut + "_Open"]["params"], {"Type": 1, "IsWaitFinish": True})
        # Quiet: the slot without the screen.
        quiet_graph = graph_snapshot(read_flow(self.quiet))
        self.assertEqual(self.path(quiet_graph, quiet.entry_name + "_Mut0_Add"), [
            quiet.entry_name + s for s in ("_Mut0_Add", "_Commit", "_GuardOFF")])

    def test_actor_entry_refuses_before_guard_and_commits_before_release(self):
        spec = self.spec("Warm Doublet")
        graph = graph_snapshot(read_flow(self.patched))
        events = graph["events"]
        self.assertEqual(dict(graph["entry_points"])[spec.entry_name],
                         spec.entry_name + "_Capacity")
        capacity = events[spec.entry_name + "_Capacity"]
        self.assertEqual(capacity["actor_query"], "CheckAddPorchItem")
        self.assertEqual(capacity["params"], {
            "Count": 1, "PorchItemName": "Armor_044_Upper"})
        self.assertEqual(capacity["cases"], {
            1: spec.entry_name + "_GuardON",
            0: spec.entry_name + "_Reject"})
        self.assertEqual(events[spec.entry_name + "_Reject"], {
            "type": "ActionEvent", "nxt": spec.entry_name + "_Full",
            "actor": "EventSystemActor",
            "actor_action": "Demo_IncreaseGameDataInt",
            "params": {"GameDataIntName": "APDeliveryRejectCounter",
                       "Value": 1, "IsWaitFinish": True},
        })
        self.assertIsNone(events[spec.entry_name + "_Full"]["nxt"])
        path = [spec.entry_name + "_GuardON", spec.entry_name + "_Mut0",
                spec.entry_name + "_Commit", spec.entry_name + "_GuardOFF"]
        for current, following in zip(path, path[1:]):
            self.assertEqual(events[current]["nxt"], following)
        self.assertIsNone(events[path[-1]]["nxt"])
        # The piece is handed over by the game's own get window.
        self.assertEqual(events[path[1]]["res_flowchart_name"], "GetDemo")
        self.assertEqual(events[path[1]]["params"]["CheckTargetActorName"],
                         "Armor_044_Upper")
        self.assertEqual(events[path[2]]["params"], {
            "GameDataIntName": "APReceivedCursor", "Value": 256,
            "IsWaitFinish": True})

    def twin(self, item, tier):
        return next(entry for entry in self.specs if entry.item_name == item
                    and entry.progressive_tier == tier and entry.quiet)

    def test_flag_group_mutates_all_flags_inside_one_guard(self):
        spec = self.twin("Progressive Sheikah Sensor", 0)
        events = graph_snapshot(read_flow(self.quiet))["events"]
        self.assertNotIn(spec.entry_name + "_Capacity", events)
        cursor = spec.entry_name + "_GuardON"
        visited = []
        while cursor is not None:
            visited.append(cursor)
            cursor = events[cursor]["nxt"]
        self.assertEqual(visited, [
            spec.entry_name + "_GuardON", spec.entry_name + "_Mut0",
            spec.entry_name + "_Mut1", spec.entry_name + "_Mut2",
            spec.entry_name + "_Commit", spec.entry_name + "_GuardOFF"])
        flags = [events[name]["params"]["FlagName"]
                 for name in visited[1:4]]
        self.assertEqual(flags, [
            "IsGet_Obj_SheikSensor", "IsStart_Obj_SheikSensor",
            "App_SeakSensor_IsEnabled"])

    def test_the_second_sensor_is_sensor_plus(self):
        spec = self.twin("Progressive Sheikah Sensor", 1)
        events = graph_snapshot(read_flow(self.quiet))["events"]
        stem = spec.entry_name
        self.assertEqual(events[stem + "_GuardON"]["nxt"], stem + "_Mut0")
        self.assertEqual(events[stem + "_Mut0"]["params"]["FlagName"], "IsGet_Obj_SheikSensorLv2")
        self.assertEqual(events[stem + "_Mut0"]["nxt"], stem + "_Commit")

    def sensor_chain(self, tier):
        spec = self.spec("Progressive Sheikah Sensor", tier=tier)
        self.assertEqual(host_of(spec), "Demo007_1")
        events = graph_snapshot(read_flow(self.patched))["events"]
        cursor, chain = spec.entry_name + "_Mut0", []
        while cursor != spec.entry_name + "_Commit":
            node = events[cursor]
            chain.append((node["actor_action"], {k: v for k, v in node["params"].items()
                                                 if k in ("FlagName", "Frame", "MessageId")}))
            cursor = node["nxt"]
        return chain

    def test_the_sensor_downloads_as_the_first_tower_gives_it(self):
        # Demo004_0 Event595 → Event591, with Purah's waits and line.
        down, wait = ("Demo_FlagON", {"FlagName": "IsDownloadDemo"}), "Demo_WaitFrame"
        self.assertEqual(self.sensor_chain(0), [
            down, (wait, {"Frame": 10}),
            ("Demo_FlagON", {"FlagName": "IsGet_Obj_SheikSensor"}), (wait, {"Frame": 30}),
            ("Demo_DownloadShiekSensor", {}), (wait, {"Frame": 60}),
            ("Demo_OpenMessageDialog", {"MessageId": "DemoMsg/Demo032_0:Demo032_0_Text022"}),
            (wait, {"Frame": 15}), ("Demo_DownloadSensorMoveIcon", {}),
            ("Demo_FlagON", {"FlagName": "IsStart_Obj_SheikSensor"}),
            ("Demo_FlagON", {"FlagName": "App_SeakSensor_IsEnabled"}), (wait, {"Frame": 15}),
            ("Demo_CloseItemMenu", {}), ("Demo_PlayASAdapt", {}), ("Demo_PlayASAdapt", {}),
            (wait, {"Frame": 20}), ("Demo_FlagOFF", {"FlagName": "IsDownloadDemo"})])

    def test_the_sensors_upgrade_downloads_as_purah_gives_it(self):
        # Demo032_0 Event214 → Event305, Event324, Event319, Event158, Event258:
        # the Lv2 flag before the menu closes.
        down, wait = ("Demo_FlagON", {"FlagName": "IsDownloadDemo"}), "Demo_WaitFrame"
        self.assertEqual(self.sensor_chain(1), [
            down, (wait, {"Frame": 10}),
            ("Demo_ShiekSensorPlusDownload", {}), (wait, {"Frame": 60}),
            ("Demo_OpenMessageDialog", {"MessageId": "DemoMsg/Demo032_0:Demo032_0_Text024"}),
            (wait, {"Frame": 15}), ("Demo_DownloadSensorMoveIcon", {}), (wait, {"Frame": 70}),
            ("Demo_OpenMessageDialog", {"MessageId": "DemoMsg/Demo032_0:Demo032_0_Text018"}),
            ("Demo_FlagON", {"FlagName": "IsGet_Obj_SheikSensorLv2"}),
            ("Demo_CloseItemMenu", {}), ("Demo_PlayASAdapt", {}), ("Demo_PlayASAdapt", {}),
            (wait, {"Frame": 20}), ("Demo_FlagOFF", {"FlagName": "IsDownloadDemo"})])
        events = graph_snapshot(read_flow(self.patched))["events"]
        opened = events[self.spec("Progressive Sheikah Sensor", tier=1).entry_name + "_Mut0_Open"]
        self.assertEqual(opened["params"], {"IsPlayerClose": False, "IsWaitFinish": True})

    def test_the_second_rune_is_its_upgrade_as_purah_shows_it(self):
        lines = {"Progressive Remote Bomb": ("IsGet_Obj_RemoteBombLv2", 0, 0, "Demo032_0_Text020"),
                 "Progressive Stasis": ("IsGet_Obj_StopTimerLv2", 2, 3, "Demo032_0_Text019")}
        events = graph_snapshot(read_flow(self.patched))["events"]
        for item, (flag, screen, equip, line) in lines.items():
            stem = self.spec(item, tier=1).entry_name
            self.assertEqual(events[stem + "_Mut0_Open"]["params"], {
                "ItemType": screen, "IsWaitFinish": True, "IsEquip": True,
                "IsPowerUp": True, "IsPlayerClose": False})
            self.assertEqual(events[stem + "_Mut0_Voice"]["params"]["MessageId"],
                             f"DemoMsg/Demo032_0:{line}")
            self.assertEqual(events[stem + "_Mut0_Flag"]["params"]["FlagName"], flag)
            # Purah's order: the "+" flag (and Stasis' power-up) before the menu
            # closes, which redraws the HUD's rune icon.
            chain = [stem + "_Mut0_Voice", stem + "_Mut0_Flag",
                     *([stem + "_Mut0_PowerUp"] if screen == 2 else []), stem + "_Mut0_Close"]
            self.assertEqual([events[name]["nxt"] for name in chain[:-1]], chain[1:])
            if screen == 2:
                self.assertEqual(events[stem + "_Mut0_PowerUp"]["actor_action"], "Demo_PowerupRune")
                self.assertEqual(events[stem + "_Mut0_PowerUp"]["params"]["RuneType"], 2)
            self.assertEqual(events[stem + "_Mut1"]["params"]["Value"], equip)
            # The first copy is the rune itself, whichever is received first.
            first = self.spec(item, tier=0).entry_name
            self.assertFalse(events[first + "_Mut0_Open"]["params"]["IsPowerUp"])

    def test_rune_unlock_and_equip_commit_together(self):
        spec = self.spec("Progressive Stasis", tier=0)
        graph = graph_snapshot(read_flow(self.patched))
        events = graph["events"]
        stem = spec.entry_name
        # Demo003_0 Item03, one after the other as the vanilla terminal:
        # IsDownloadDemo, the download screen, wait 70, the Slate's words, the
        # menu closed, then the rune's flag and selection.
        # Then Link puts the Slate away (Demo041_0<SheikPadSetOff>), and a
        # settle wait before the screen lets the map rest (pause_menu.py).
        chain = [stem + "_Mut0", stem + "_Mut0_Open", stem + "_Mut0_Wait",
                 stem + "_Mut0_Voice", stem + "_Mut0_Close", stem + "_Mut0_Flag", stem + "_Mut1"]
        full = [chain[0], stem + "_Mut0_Settle", *chain[1:6], stem + "_Mut0_Away",
                stem + "_Mut0_Idle", stem + "_Mut0_After", chain[6]]
        self.assertEqual(events[stem + "_GuardON"]["nxt"], full[0])
        for name, following in zip(full, full[1:]):
            self.assertEqual(events[name]["nxt"], following)
        self.assertEqual(events[chain[0]]["params"], {"FlagName": "IsDownloadDemo",
                                                      "IsWaitFinish": True})
        self.assertEqual((events[full[1]]["actor"], events[full[1]]["params"]),
                         ("EventSystemActor[01]", {"IsWaitFinish": True, "Frame": 10}))
        away, idle = events[stem + "_Mut0_Away"], events[stem + "_Mut0_Idle"]
        self.assertEqual((away["actor"], away["actor_action"], away["params"]["ASName"],
                          away["params"]["IsWaitFinish"]),
                         ("GameROMPlayer", "Demo_PlayASAdapt", "SheikPadSetOff", True))
        self.assertEqual((idle["params"]["ASName"], idle["params"]["IsWaitFinish"]),
                         ("DemoWait", False))
        self.assertEqual(events[stem + "_Mut0_After"]["params"],
                         {"IsWaitFinish": True, "Frame": 20})
        self.assertEqual((events[chain[1]]["actor"], events[chain[1]]["actor_action"],
                          events[chain[1]]["params"]), (
            "EventSystemActor", "Demo_OpenItemDownloadDemo",
            {"ItemType": 2, "IsWaitFinish": True, "IsEquip": True,
             "IsPowerUp": False, "IsPlayerClose": False}))
        self.assertEqual((events[chain[2]]["actor"], events[chain[2]]["params"]),
                         ("EventSystemActor[01]", {"IsWaitFinish": True, "Frame": 70}))
        self.assertEqual((events[chain[3]]["actor"], events[chain[3]]["actor_action"],
                          events[chain[3]]["params"]["MessageId"]),
                         ("NPC_DRCVoice", "Demo_OpenMessageDialog",
                          "DemoMsg/Demo003_0:Demo003_0_Text005"))
        self.assertEqual(events[chain[4]]["actor_action"], "Demo_CloseItemMenu")
        self.assertFalse([e for e in events.values() if e["type"] in ("ForkEvent", "JoinEvent")
                          and any(n.startswith(stem) for n in e.get("forks", []))])
        self.assertEqual(events[stem + "_Mut0_Flag"]["params"],
                         {"FlagName": "IsGet_Obj_StopTimer", "IsWaitFinish": True})
        self.assertEqual(events[stem + "_Mut1"], {
            "type": "ActionEvent", "nxt": stem + "_Commit",
            "actor": "EventSystemActor",
            "actor_action": "Demo_SetGameDataInt",
            "params": {"GameDataIntName": "PlayerEquipItemType",
                       "Value": 3, "IsWaitFinish": True},
        })

    def test_vessel_uses_complete_vanilla_getdemo_subflow(self):
        spec = self.spec("Heart Container")
        events = graph_snapshot(read_flow(self.patched))["events"]
        stem = spec.entry_name
        self.assertEqual(dict(graph_snapshot(read_flow(self.patched))
                              ["entry_points"])[stem], stem + "_GuardON")
        mutation = events[stem + "_Mut0"]
        self.assertEqual(mutation["type"], "SubFlowEvent")
        self.assertEqual(mutation["res_flowchart_name"], "GetDemo")
        self.assertEqual(mutation["entry_point_name"], "GetItemByName")
        self.assertEqual(mutation["params"], {
            "CheckTargetActorName": "Obj_HeartUtuwa_A_01",
            "IsInvalidOpenPouch": False})
        self.assertEqual(mutation["nxt"], stem + "_Commit")

    def test_a_champion_power_shows_the_games_get_window_in_vanilla_order(self):
        spec = self.spec("Progressive Mipha's Grace", tier=0)
        events = graph_snapshot(read_flow(self.patched))["events"]
        stem = spec.entry_name + "_Mut0"
        self.assertEqual(events[stem]["actor_action"], "Demo_SetItemDataToPouch")
        self.assertEqual(events[stem]["nxt"], stem + "_Equip")
        self.assertEqual(events[stem + "_Equip"]["nxt"], stem + "_Show")
        show = events[stem + "_Show"]
        self.assertEqual((show["res_flowchart_name"], show["entry_point_name"]),
                         ("GetDemo", "ShowGetDemoDialogByName"))
        self.assertEqual(show["params"], {"CheckTargetActorName": "Obj_HeroSoul_Zora",
                                          "IsInvalidOpenPouch": False})
        self.assertEqual(show["nxt"], stem + "_GetFlag")

    def test_the_second_champion_power_replaces_the_base_one_without_a_get_window(self):
        spec = self.spec("Progressive Mipha's Grace", tier=1)
        events = graph_snapshot(read_flow(self.patched))["events"]
        stem = spec.entry_name
        order, cursor = [], events[stem + "_GuardON"]["nxt"]
        while cursor != stem + "_Commit":
            node = events[cursor]
            order.append((node["actor_action"], node["params"].get("PorchItemName")
                          or node["params"].get("TargetActorName") or node["params"].get("ActorName")))
            cursor = node["nxt"]
        self.assertEqual(order, [
            ("Demo_DeletePorchItemInEquip", "Obj_HeroSoul_Zora"),
            ("Demo_SetItemDataToPouch", "Obj_DLC_HeroSoul_Zora"),
            ("Demo_CheckAndCreateEquip", "Obj_DLC_HeroSoul_Zora"),
            ("Demo_SetGetFlagByActorName", "Obj_DLC_HeroSoul_Zora"),
            ("Demo_SetGetFlagByActorName", "Obj_HeroSoul_Zora")])
        self.assertEqual(events[stem + "_Mut0"]["params"]["DeleteNum"], -1)
        # No GetDemo of the DLC power anywhere: it crashes outside its Ballad.
        for flow in (self.patched, self.quiet):
            self.assertFalse([name for name, node in graph_snapshot(read_flow(flow))["events"].items()
                              if node.get("res_flowchart_name") == "GetDemo"
                              and "Obj_DLC_HeroSoul" in str(node.get("params"))])

    def test_korok_seed_uses_the_vanilla_pouch_actor(self):
        spec = self.spec("Korok Seed")
        events = graph_snapshot(read_flow(self.patched))["events"]
        stem = spec.entry_name
        self.assertEqual(spec.plan.capacity_actor, "Obj_KorokNuts")
        self.assertEqual(events[stem + "_Capacity"]["params"], {
            "Count": 1, "PorchItemName": "Obj_KorokNuts"})
        self.assertEqual(events[stem + "_Mut0"]["params"], {
            "CheckTargetActorName": "Obj_KorokNuts", "IsInvalidOpenPouch": False})

    def test_rupee_bundle_uses_vanilla_red_rupee_getdemo(self):
        spec = self.spec("Red Rupee")
        events = graph_snapshot(read_flow(self.patched))["events"]
        stem = spec.entry_name
        self.assertIsNone(spec.plan.capacity_actor)
        self.assertEqual(events[stem + "_Mut0"]["res_flowchart_name"], "GetDemo")
        self.assertEqual(events[stem + "_Mut0"]["entry_point_name"], "GetItemByName")
        self.assertEqual(events[stem + "_Mut0"]["params"], {
            "CheckTargetActorName": "PutRupee_Red",
            "IsInvalidOpenPouch": False})
        # Given back: the quest action, not waited for (no frozen player).
        quiet = graph_snapshot(read_flow(self.quiet))["events"][stem + "Q_Mut0"]
        self.assertEqual((quiet["actor_action"], quiet["params"]), (
            "Demo_IncreaseRupee", {"Value": 20, "IsWaitFinish": False}))

    def test_a_vessel_given_back_uses_the_horned_statues_action(self):
        spec = self.spec("Stamina Vessel")
        quiet = graph_snapshot(read_flow(self.quiet))["events"][spec.entry_name + "Q_Mut0"]
        self.assertEqual((quiet["actor_action"], quiet["params"]), (
            "Demo_IncreasePlayerMaxStamina",
            {"IsWaitFinish": True, "Value": 1, "IsMoveCenter": False}))

    def test_event_info_adds_only_generated_entries(self):
        boot = oead.Sarc(unpack((SOURCE / "Pack/Bootup.pack").read_bytes()))
        raw = bytes(boot.get_file("Event/EventInfo.product.sbyml").data)
        patched, _ = patch_delivery_event_info(raw, self.specs)
        before = oead.byml.from_binary(unpack(raw))
        after = oead.byml.from_binary(unpack(patched))
        for key in before:
            self.assertEqual(oead.byml.to_text(after[key]),
                             oead.byml.to_text(before[key]))
        self.assertEqual(len(after), len(before) + len(self.specs))
        donor = oead.byml.to_text(before["Demo007_1<APDisplayStandalone>"])
        for spec in self.specs:
            if host_of(spec) == QUIET_FLOW:
                self.assertNotIn(f"Demo007_1<{spec.entry_name}>", after)
                registered = dict(after[f"{QUIET_FLOW}<{spec.entry_name}>"])
                self.assertEqual(registered, QUIET_EVENT_INFO)
                # The key that keeps the game running and the HUD up.
                self.assertIs(registered["is_pause_non_demo_member"], False)
                self.assertNotIn("demo_event", registered)
                continue
            metadata = after[f"Demo007_1<{spec.entry_name}>"]
            if spec.plan.host:
                # A trap that calls a cutscene: registered as the rest that calls it.
                self.assertEqual(oead.byml.to_text(metadata),
                                 oead.byml.to_text(before["Demo007_1<Demo007_1_Sub>"]))
                continue
            if not spec.quiet and any(m.kind.value in ("get_demo_actor", "champion_actor",
                                                       "get_demo_bundle", "cook")
                                      for m in spec.plan.mutations):
                self.assertEqual([value["file"] for value in metadata["subfile"]],
                                 ["GetDemo.bfevfl"])
                metadata = oead.byml.Hash({
                    key: value for key, value in metadata.items()
                    if key != "subfile"})
            self.assertEqual(oead.byml.to_text(metadata), donor)

    def test_session_binding_requires_zero_ledger_and_guards_native_setter(self):
        token = 1492669680
        patched, changes = patch_session_binding(self.patched, token)
        graph = graph_snapshot(read_flow(patched))
        events = graph["events"]
        self.assertEqual(dict(graph["entry_points"])[BIND_ENTRY],
                         BIND_ENTRY + "_TokenZero")
        self.assertEqual(events[BIND_ENTRY + "_TokenZero"]["params"], {
            "GameDataIntName": "APSeedToken", "Value": 0,
            "Operator": "Equal"})
        self.assertEqual(events[BIND_ENTRY + "_TokenZero"]["cases"], {
            1: BIND_ENTRY + "_CursorZero", 0: BIND_ENTRY + "_Refused"})
        self.assertEqual(events[BIND_ENTRY + "_CursorZero"]["params"], {
            "GameDataIntName": "APReceivedCursor", "Value": 0,
            "Operator": "Equal"})
        path = [BIND_ENTRY + "_GuardON", BIND_ENTRY + "_WriteToken",
                BIND_ENTRY + "_GuardOFF"]
        for current, following in zip(path, path[1:]):
            self.assertEqual(events[current]["nxt"], following)
        self.assertEqual(events[path[0]]["actor_action"], "Demo_FlagON")
        self.assertEqual(events[path[1]]["actor_action"], "Demo_SetGameDataInt")
        self.assertEqual(events[path[1]]["params"], {
            "GameDataIntName": "APSeedToken", "Value": token,
            "IsWaitFinish": True})
        self.assertEqual(events[path[2]]["actor_action"], "Demo_FlagOFF")
        self.assertIsNone(events[path[2]]["nxt"])
        self.assertTrue(any("APBindSession" in change for change in changes))

        boot = oead.Sarc(unpack((SOURCE / "Pack/Bootup.pack").read_bytes()))
        raw = bytes(boot.get_file("Event/EventInfo.product.sbyml").data)
        registered, _ = patch_delivery_event_info(
            raw, self.specs, extra_entries=(BIND_ENTRY,))
        info = oead.byml.from_binary(unpack(registered))
        self.assertIn(f"Demo007_1<{BIND_ENTRY}>", info)

    def test_retarget_changes_only_existing_bind_literal(self):
        old_token, new_token = 1492669680, 1488534801
        source, _ = patch_session_binding(self.patched, old_token)
        before = graph_snapshot(read_flow(source))
        changed, _ = retarget_session_binding(source, old_token, new_token)
        after = graph_snapshot(read_flow(changed))
        write_name = BIND_ENTRY + "_WriteToken"
        self.assertEqual(after["events"][write_name]["params"]["Value"],
                         new_token)
        after["events"][write_name]["params"]["Value"] = old_token
        self.assertEqual(after, before)
        with self.assertRaisesRegex(ValueError, "audited layout"):
            retarget_session_binding(source, old_token + 1, new_token)


if __name__ == "__main__":
    unittest.main()
