from collections import Counter

from BaseClasses import ItemClassification, LocationProgressType
from Fill import distribute_items_restrictive
from Options import OptionError
from worlds.AutoWorld import call_all

from . import BotwTestBase
from .. import BotwWorld
from .test_tracker import generate
from ..catalog import (ALL_SHRINES, BOSS_ID_BASE, BOSSES, CHEST_ID_BASE, CHESTS, EXTRA_FILLER, FILLER, GOAL_LOCATION, ITEMS,
                       KOROK_ID_BASE, KOROKS, LOCATIONS, MAPS, MASTER_CHESTS, QUEST_ID_BASE, QUESTS, RUNES, TRAPS, WEAPONS,
                       map_keys, requirements)

# The filler of the default options: 159 locations, 123 declared items, 14 maps.
FILLER_SLOTS = 22


class TestWithoutShops(BotwTestBase):
    def test_no_shop_or_stall_location_by_default(self) -> None:
        names = {location.name for location in self.multiworld.get_locations(self.player)}
        self.assertFalse(names & self.world.location_name_groups["Beedle Shops"])
        self.assertFalse(names & self.world.location_name_groups["Stalls"])


class TestWithShops(BotwTestBase):
    options = {"beedle_shop_items": 2, "stall_items": 28}

    def test_every_shop_and_stall_location_exists_and_has_a_price(self) -> None:
        names = {location.name for location in self.multiworld.get_locations(self.player)}
        shops = self.world.location_name_groups["Beedle Shops"] | self.world.location_name_groups["Stalls"]
        self.assertEqual(len(shops), 60)
        self.assertLessEqual(shops, names)
        self.assertEqual(len(self.world.shop_prices), 60)
        self.assertTrue(all(20 <= price <= 200 and price % 5 == 0 for price in self.world.shop_prices.values()))


class TestOneItemPerShop(BotwTestBase):
    options = {"beedle_shop_items": 1}

    def test_half_of_beedles_shop_locations(self) -> None:
        self.assertEqual(len(self.world.shop_prices), 16)


class TestSomeStallItems(BotwTestBase):
    options = {"stall_items": 9}

    def test_the_stall_items_are_spread_two_at_most_on_a_stall(self) -> None:
        stalls = self.world.location_name_groups["Stalls"]
        names = {location.name for location in self.multiworld.get_locations(self.player)} & stalls
        self.assertEqual(len(names), 9)
        self.assertEqual(len(self.world.shop_prices), 9)
        per_stall = {}
        for name in names:
            stall = name.rsplit(" Item ", 1)[0]
            per_stall[stall] = per_stall.get(stall, 0) + 1
        self.assertLessEqual(max(per_stall.values()), 2)


class TestDeathLink(BotwTestBase):
    options = {"death_link": True}

    def test_slot_data_carries_death_link(self) -> None:
        self.assertIs(self.world.fill_slot_data()["death_link"], True)


class TestDeathLinkOffByDefault(BotwTestBase):
    def test_slot_data_carries_death_link(self) -> None:
        self.assertIs(self.world.fill_slot_data()["death_link"], False)


class TestNoTrapsByDefault(BotwTestBase):
    def test_the_pool_has_no_trap(self) -> None:
        self.assertEqual([item.name for item in self.multiworld.itempool if item.trap], [])


class TestEveryFillerATrap(BotwTestBase):
    options = {"trap_percentage": 100}

    def test_the_filler_becomes_traps_of_the_default_weights(self) -> None:
        pool = [item.name for item in self.multiworld.itempool]
        self.assertFalse(set(pool) & {name for _, items in FILLER.values() for name in items})
        traps = [item for item in self.multiworld.itempool if item.trap]
        self.assertEqual(len(traps), FILLER_SLOTS)
        # Drawn at random, of equal weights: every kind may not come up in 22
        # draws, but nearly always four of them.
        names = {item.name for item in traps}
        self.assertLessEqual(names, {"Weapon Shatter", "Blood Moon", "Rupoor", "Hearts Down", "Strip Down",
                                     "Cucco Swarm", "Downpour", "Yiga Ambush", "Paranoia"})
        self.assertGreaterEqual(len(names), 4)
        self.assertEqual(len(pool), 159)
        # The elemental traps are at 0 by default: no seed of before them changes.
        self.assertNotEqual(self.world.fill_slot_data()["client_schema"], 21)


class TestElementalTraps(BotwTestBase):
    options = {"trap_percentage": 100,
               "trap_weights": {"Freeze": 1, "Lightning Strike": 1, "Fire": 1}}

    def test_only_the_weighted_traps_come_up_and_the_client_must_play_them(self) -> None:
        traps = {item.name for item in self.multiworld.itempool if item.trap}
        self.assertEqual(traps, {"Freeze", "Lightning Strike", "Fire"})
        self.assertEqual(self.world.fill_slot_data()["client_schema"], 21)


class TestFiller(BotwTestBase):
    def test_the_filler_is_drawn_from_every_family(self) -> None:
        fillers = {name: family for family, (_, items) in FILLER.items() for name in items}
        drawn = [item for item in self.multiworld.itempool if item.name in fillers]
        self.assertEqual(len(drawn), FILLER_SLOTS)
        # Filler, but for the amiibo's weapons: useful.
        treasures = set(WEAPONS["treasure"][2])
        self.assertTrue(all(item.classification == (ItemClassification.useful if item.name in treasures
                                                    else ItemClassification.filler) for item in drawn))
        # 2000 draws: every family and every weapon group, near their weights.
        names = [self.world.get_filler_item_name() for _ in range(2000)]
        for family, (weight, _items) in FILLER.items():
            share = sum(fillers[name] == family for name in names) / len(names)
            self.assertAlmostEqual(share, weight / 100, delta=0.04, msg=family)
        groups = sum(weight for weight, _level, _weapons in WEAPONS.values())
        for group, (weight, _level, weapons) in WEAPONS.items():
            share = sum(name in weapons for name in names) / len(names)
            self.assertAlmostEqual(share, FILLER["weapons"][0] / 100 * weight / groups, delta=0.02, msg=group)


class TestOneTrapOnly(BotwTestBase):
    options = {"trap_percentage": 50, "trap_weights": {"Rupoor": 3, "Blood Moon": 0}}

    def test_only_the_weighted_trap_comes_up(self) -> None:
        names = [item.name for item in self.multiworld.itempool if item.trap]
        self.assertEqual(set(names), {"Rupoor"})
        self.assertEqual(len(names), round(FILLER_SLOTS * 50 / 100))
        fillers = {name for _, items in FILLER.values() for name in items}
        self.assertEqual(len([item for item in self.multiworld.itempool if item.name in fillers]),
                         FILLER_SLOTS - len(names))


class TestDivineBeastGoal(BotwTestBase):
    options = {"goal": "divine_beasts"}


class TestShrineGoal(BotwTestBase):
    options = {"goal": "shrines", "goal_shrines": 120}


class TestBikeAnywhereOffByDefault(BotwTestBase):
    def test_the_slot_data_tells_the_pack_builder(self) -> None:
        self.assertEqual(self.world.fill_slot_data()["bike_anywhere"], 0)


class TestBikeAnywhere(BotwTestBase):
    options = {"bike_anywhere": True}

    def test_the_slot_data_tells_the_pack_builder(self) -> None:
        self.assertEqual(self.world.fill_slot_data()["bike_anywhere"], 1)


class TestCutsceneSkipOffByDefault(BotwTestBase):
    def test_the_slot_data_tells_the_pack_builder(self) -> None:
        self.assertEqual(self.world.fill_slot_data()["cutscene_skip"], 0)


class TestCutsceneSkip(BotwTestBase):
    options = {"cutscene_skip": True}

    def test_it_stays_off_until_finished(self) -> None:
        self.assertEqual(self.world.fill_slot_data()["cutscene_skip"], 0)


class TestChestSanityOffByDefault(BotwTestBase):
    def test_no_chest_location(self) -> None:
        locations = {loc.name for loc in self.multiworld.get_locations(self.player)}
        self.assertFalse(locations & {row["name"] for row in CHESTS})
        self.assertEqual(self.world.fill_slot_data()["chest_sanity"], 0)
        self.assertEqual(self.world.fill_slot_data()["client_schema"], 12)


class TestChestSanityCheckOnly(BotwTestBase):
    options = {"chest_sanity": "check_only"}

    def test_the_chests_are_locations_the_pack_leaves_alone(self) -> None:
        locations = {loc.name for loc in self.multiworld.get_locations(self.player)}
        self.assertLessEqual({row["name"] for row in CHESTS}, locations)
        slot_data = self.world.fill_slot_data()
        self.assertEqual((slot_data["chest_sanity"], slot_data["client_schema"]), (1, 13))


class TestChestSanity(BotwTestBase):
    options = {"chest_sanity": "ap_items", "trap_percentage": 100}

    def test_every_chest_is_an_excluded_location(self) -> None:
        chests = [loc for loc in self.multiworld.get_locations(self.player) if loc.name in self.world.
                  location_name_groups["Chests"]]
        self.assertEqual(len(chests), len(CHESTS))
        self.assertEqual({loc.progress_type for loc in chests}, {LocationProgressType.EXCLUDED})
        self.assertEqual({loc.address - CHEST_ID_BASE for loc in chests}, {row["number"] for row in CHESTS})
        self.assertEqual(self.world.fill_slot_data()["chest_sanity"], 2)

    def test_a_chest_after_every_shrine_waits_for_them(self) -> None:
        row = next(r for r in CHESTS if ALL_SHRINES in r["requires"])
        names = {name for names, _count in requirements(row) for name in names}
        self.assertLessEqual({f"Cleared - {name}" for name in self.world.location_name_groups["Shrines"]}, names)
        self.assertNotIn(ALL_SHRINES, names)

    def test_a_shrine_chest_asks_its_shrine_and_every_rune(self) -> None:
        row = next(r for r in CHESTS if r.get("dungeon") == "Jee Noh Shrine")
        shrine = next(r for r in LOCATIONS if r["name"] == row["dungeon"])
        self.assertLessEqual(set(requirements(shrine)), set(requirements(row)))
        self.assertLessEqual({((rune,), 1) for rune in RUNES}, set(requirements(row)))
        self.assertIn(row["name"], self.world.location_name_groups["Shrine Chests"])

    def test_a_divine_beast_chest_asks_its_beast(self) -> None:
        row = next(r for r in CHESTS if r.get("dungeon") == "Divine Beast Vah Ruta")
        self.assertIn((("Zora Set",), 1), requirements(row))
        self.assertIn(row["name"], self.world.location_name_groups["Divine Beast Chests"])
        self.assertNotIn(row["name"], self.world.location_name_groups["Shrine Chests"])

    def test_the_chests_bring_filler_not_traps(self) -> None:
        traps = [item for item in self.multiworld.itempool if item.trap]
        self.assertEqual(len(traps), FILLER_SLOTS)
        self.assertEqual(len(self.multiworld.itempool), 159 + len(CHESTS))

    def test_a_chest_asks_what_its_place_does(self) -> None:
        state = self.multiworld.state
        buried = next(row for row in CHESTS if row["kind"] == "Buried" and not row["heat"]
                      and row["region"] != "Great Plateau")
        location = self.multiworld.get_location(buried["name"], self.player)
        self.collect_by_name(["Paraglider", MAPS[buried["region"]]])
        self.assertFalse(location.can_reach(state))
        self.collect_by_name(["Magnesis"])
        self.assertTrue(location.can_reach(state))


class TestChestProgression(BotwTestBase):
    options = {"chest_sanity": "ap_items", "chest_progression": True}

    def test_the_chests_the_map_describes_may_hold_progression(self) -> None:
        excluded = {loc.name for loc in self.multiworld.get_locations(self.player)
                    if loc.progress_type == LocationProgressType.EXCLUDED}
        self.assertEqual(excluded & self.world.location_name_groups["Chests"],
                         {row["name"] for row in CHESTS if row["no_progression"]})
        self.assertEqual(len(CHESTS) - len(excluded), 1332)

    def test_a_chest_asks_for_one_of_its_ways(self) -> None:
        chest = next(row for row in CHESTS if row["name"] == "Forest of Spirits - Stone Chest 1")
        self.assertIn((("Cryonis", "Magnesis"), 1), requirements(chest))

    def test_a_shrine_chest_asks_for_every_rune_but_what_players_found(self) -> None:
        def runes(name: str) -> list:
            return [names for names, _ in requirements(next(row for row in CHESTS if row["name"] == name))
                    if set(names) & set(RUNES)]
        self.assertEqual(runes("Ka'o Makagh Shrine - Iron Chest"), [(rune,) for rune in RUNES])
        # Players found what these take (tools/chest_locations.py, SHRINE_CHESTS).
        ja_baij = next(row for row in CHESTS if row["name"] == "Ja Baij Shrine - Stone Chest 1")
        self.assertEqual(requirements(ja_baij), ((("Progressive Remote Bomb",), 1),))
        self.assertEqual(runes("Bosh Kala Shrine - Stone Chest 1"), [])
        self.assertEqual(runes("Ishto Soh Shrine - Stone Chest 2"), [])

    def test_a_gerudo_town_chest_asks_for_the_gerudo_set(self) -> None:
        guarded = [row for row in CHESTS if "Gerudo Set" in row["requires"]]
        town = [row for row in guarded if row["name"].startswith("Gerudo Town - ")]
        self.assertEqual(len(town), 4)
        # And the Yiga Clan Hideout's, whose doors open once Riju, in the town, sends Link there.
        self.assertEqual({row["name"].split(" - ")[0] for row in guarded}, {"Gerudo Town", "Yiga Clan Hideout"})
        self.assertEqual(len(guarded), 4 + 13)
        self.assertIn((("Gerudo Set",), 1), requirements(town[0]))

    def test_no_buried_chest_holds_progression_in_the_first_half(self) -> None:
        moved = 0
        for seed in range(1, 6):        # a seed may have no buried chest in the first half
            self.world_setup(seed)
            distribute_items_restrictive(self.multiworld)
            call_all(self.multiworld, "post_fill")
            spheres = BotwWorld.spheres(self.multiworld)
            buried = [location for sphere in spheres[:len(spheres) // 2] for location in sphere
                      if location.player == self.player and location.name in self.world.location_name_groups
                      ["Buried Chests"]]
            moved += sum(location.item.advancement for location in buried)
            call_all(self.multiworld, "finalize_multiworld")
            with self.subTest(seed=seed):
                self.assertEqual([location.name for location in buried if location.item.advancement], [])
                self.assertTrue(self.multiworld.can_beat_game())
                self.assertTrue(all(location.item.location is location
                                    for location in self.multiworld.get_filled_locations()))
        self.assertGreater(moved, 0)


class TestChestProgressionRegionLock(BotwTestBase):
    options = {"chest_sanity": "check_only", "chest_progression": True, "region_lock": True}

    def test_a_chest_waits_for_its_regions_map(self) -> None:
        row = next(r for r in CHESTS if r["region"] == "Hateno" and not r["requires"] and not r.get("dungeon"))
        location = self.multiworld.get_location(row["name"], self.player)
        self.collect_by_name(["Paraglider", *(name for name in MAPS.values() if name != MAPS["Hateno"])])
        self.assertFalse(location.can_reach(self.multiworld.state))
        self.collect_by_name([MAPS["Hateno"]])
        self.assertTrue(location.can_reach(self.multiworld.state))

    def test_chest_progression_needs_chest_sanity(self) -> None:
        with self.assertRaises(OptionError):
            generate({"chest_progression": True})


class TestShrineChestItems(BotwTestBase):
    options = {"chest_sanity": "ap_items", "shrine_chest_items": True}

    def test_the_slot_data_tells_the_pack_builder(self) -> None:
        self.assertEqual(self.world.fill_slot_data()["shrine_chest_items"], 1)

    def test_shrine_chest_items_needs_ap_items(self) -> None:
        for options in ({"shrine_chest_items": True}, {"chest_sanity": "check_only", "shrine_chest_items": True}):
            with self.subTest(options=options), self.assertRaises(OptionError):
                generate(options)


class TestMasterModeOffByDefault(BotwTestBase):
    options = {"chest_sanity": "ap_items"}

    def test_no_master_mode_chest(self) -> None:
        locations = {loc.name for loc in self.multiworld.get_locations(self.player)}
        self.assertFalse(locations & self.world.location_name_groups["Master Mode Chests"])
        slot_data = self.world.fill_slot_data()
        self.assertEqual((slot_data["master_mode"], slot_data["client_schema"]), (0, 13))


class TestMasterMode(BotwTestBase):
    options = {"chest_sanity": "ap_items", "master_mode": True, "trap_percentage": 100}

    def test_the_118_chests_are_excluded_locations_after_the_others(self) -> None:
        master = [loc for loc in self.multiworld.get_locations(self.player)
                  if loc.name in self.world.location_name_groups["Master Mode Chests"]]
        self.assertEqual(len(master), 118)
        self.assertEqual({loc.progress_type for loc in master}, {LocationProgressType.EXCLUDED})
        self.assertGreater(min(loc.address for loc in master), max(row["id"] for row in CHESTS))
        slot_data = self.world.fill_slot_data()
        self.assertEqual((slot_data["master_mode"], slot_data["client_schema"], slot_data["world_schema"]),
                         (1, 22, 11))

    def test_they_bring_no_more_traps(self) -> None:
        without = generate({"chest_sanity": "ap_items", "trap_percentage": 100})
        self.assertEqual(sum(item.name in TRAPS for item in self.multiworld.itempool),
                         sum(item.name in TRAPS for item in without.itempool))
        self.assertEqual(len(self.multiworld.itempool), len(without.itempool) + 118)

    def test_check_only_too(self) -> None:
        world = generate({"chest_sanity": "check_only", "master_mode": True}).worlds[1]
        self.assertEqual(world.fill_slot_data()["client_schema"], 22)

    def test_master_mode_needs_chest_sanity(self) -> None:
        with self.assertRaises(OptionError):
            generate({"master_mode": True})


class TestKorokSanityOffByDefault(BotwTestBase):
    def test_no_korok_location(self) -> None:
        locations = {loc.name for loc in self.multiworld.get_locations(self.player)}
        self.assertFalse(locations & self.world.location_name_groups["Koroks"])
        self.assertNotIn("korok_locations", self.world.fill_slot_data())


class TestKorokSanity(BotwTestBase):
    options = {"korok_sanity": True, "korok_count": 40, "korok_local_filler": 0, "chest_sanity": "check_only",
               "trap_percentage": 100}

    def test_korok_count_koroks_drawn_are_excluded_locations(self) -> None:
        koroks = [loc for loc in self.multiworld.get_locations(self.player)
                  if loc.name in self.world.location_name_groups["Koroks"]]
        self.assertEqual(len(koroks), 40)
        self.assertEqual({loc.progress_type for loc in koroks}, {LocationProgressType.EXCLUDED})
        slot_data = self.world.fill_slot_data()
        self.assertEqual((slot_data["korok_count"], slot_data["client_schema"], slot_data["world_schema"]),
                         (40, 14, 11))
        self.assertEqual(slot_data["korok_locations"], sorted(loc.address for loc in koroks))
        self.assertTrue(all(KOROK_ID_BASE < loc.address <= KOROK_ID_BASE + len(KOROKS) for loc in koroks))

    def test_they_bring_no_more_traps(self) -> None:
        with_koroks = generate(self.options)
        without = generate({"chest_sanity": "check_only", "trap_percentage": 100})
        self.assertEqual(sum(item.name in TRAPS for item in with_koroks.itempool),
                         sum(item.name in TRAPS for item in without.itempool))
        self.assertEqual(len(with_koroks.itempool), len(without.itempool) + 40)

    def test_a_koroks_puzzle_is_in_its_rule(self) -> None:
        for item in ("Magnesis", "Progressive Remote Bomb", "Gerudo Set"):
            row = next(row for row in KOROKS if row["requires"] == [item])
            self.assertIn(((item,), 1), requirements(row))
        hylia = next(row for row in KOROKS if row["name"] == "Mount Hylia - Korok 4")
        self.assertIn((("Paraglider",), 1), requirements(hylia))

    def test_universal_tracker_finds_the_seeds_koroks(self) -> None:
        passed = BotwWorld.interpret_slot_data(self.world.fill_slot_data())
        again = generate({}, passthrough=passed, seed=7)
        names = {loc.name for loc in again.get_locations(1) if loc.name in self.world.location_name_groups["Koroks"]}
        self.assertEqual(names, {row["name"] for row in self.world.koroks})


class TestSanityRegions(BotwTestBase):
    options = {"chest_sanity": "check_only", "korok_sanity": True, "korok_count": 900, "korok_local_filler": 0,
               "sanity_regions": ["Great Plateau", "Hateno"]}

    def test_only_the_chests_and_koroks_of_those_regions_are_locations(self) -> None:
        names = {loc.name for loc in self.multiworld.get_locations(self.player)}
        regions = {"Great Plateau", "Hateno"}
        self.assertEqual(names & self.world.location_name_groups["Chests"],
                         {row["name"] for row in CHESTS if row["region"] in regions})
        # korok_count asks more than these regions have: every one of them.
        self.assertEqual(names & self.world.location_name_groups["Koroks"],
                         {row["name"] for row in KOROKS if row["region"] in regions})
        self.assertEqual(self.world.fill_slot_data()["sanity_regions"], ["Great Plateau", "Hateno"])

    def test_universal_tracker_finds_the_same_chests(self) -> None:
        passed = BotwWorld.interpret_slot_data(self.world.fill_slot_data())
        again = generate({}, passthrough=passed, seed=7)
        names = {loc.name for loc in again.get_locations(1) if loc.name in self.world.location_name_groups["Chests"]}
        self.assertEqual(names, {row["name"] for row in self.world.chests})

    def test_every_region_by_default(self) -> None:
        self.assertEqual(len(generate({"chest_sanity": "check_only"}).worlds[1].chests), len(CHESTS))

    def test_at_least_one_region(self) -> None:
        with self.assertRaises(OptionError):
            generate({"korok_sanity": True, "sanity_regions": []})


class TestTriforceGoal(BotwTestBase):
    options = {"goal": "triforce"}

    def collect_pieces(self, count: int) -> None:
        """(collect_by_name collects every piece of the pool at once.)"""
        for _ in range(count):
            self.collect(self.world.create_item("Triforce Piece"))

    def test_the_default_asks_15_of_22_pieces(self) -> None:
        pieces = [item for item in self.multiworld.itempool if item.name == "Triforce Piece"]
        self.assertEqual(len(pieces), 22)
        self.assertTrue(all(item.classification == ItemClassification.progression_skip_balancing for item in pieces))
        slot = self.world.fill_slot_data()
        self.assertEqual((slot["goal_triforce_pieces"], slot["client_schema"]), (15, 23))

    def test_the_goal_is_the_pieces(self) -> None:
        state = self.multiworld.state
        self.collect_pieces(14)
        self.assertFalse(self.multiworld.completion_condition[self.player](state))
        self.collect_pieces(1)
        self.assertTrue(self.multiworld.completion_condition[self.player](state))


class TestTriforceSanctum(BotwTestBase):
    options = {"chest_sanity": "ap_items", "chest_progression": True, "sanctum_triforce_pieces": 100,
               "sanctum_divine_beasts": 4, "triforce_pieces_extra": 20}

    def test_the_sanctum_asks_them_too(self) -> None:
        self.assertEqual(sum(item.name == "Triforce Piece" for item in self.multiworld.itempool), 120)
        ganon = self.multiworld.get_location(GOAL_LOCATION, self.player)
        self.collect_all_but(["Triforce Piece"])
        TestTriforceGoal.collect_pieces(self, 99)
        self.assertFalse(ganon.can_reach(self.multiworld.state))
        TestTriforceGoal.collect_pieces(self, 1)
        self.assertTrue(ganon.can_reach(self.multiworld.state))

    def test_no_piece_unless_asked(self) -> None:
        world = generate({}).worlds[1]
        self.assertEqual(world.triforce_pieces(), 0)
        self.assertEqual(world.fill_slot_data()["client_schema"], 12)

    def test_too_many_for_the_locations(self) -> None:
        with self.assertRaises(OptionError):
            generate({"sanctum_triforce_pieces": 100})


class TestSanctumOnlyWithGanon(BotwTestBase):
    """Another goal than ganon ignores the sanctum's options: the sanctum is open."""
    options = {"goal": "triforce", "goal_triforce_pieces": 20, "sanctum_triforce_pieces": 40,
               "sanctum_divine_beasts": 4, "sanctum_shrines": 10, "triforce_pieces_extra": 0}

    def test_the_goal_alone_counts_the_pieces(self) -> None:
        self.assertEqual(sum(item.name == "Triforce Piece" for item in self.multiworld.itempool), 20)
        slot = self.world.fill_slot_data()
        self.assertEqual([slot[name] for name in ("sanctum_divine_beasts", "sanctum_shrines", "sanctum_master_sword",
                                                  "sanctum_runes", "sanctum_triforce_pieces")], [0] * 5)

    def test_ganon_is_open(self) -> None:
        self.collect_all_but(["Triforce Piece", "Master Sword"])
        self.assertTrue(self.multiworld.get_location(GOAL_LOCATION, self.player).can_reach(self.multiworld.state))
        self.assertNotEqual(self.world.create_item("Master Sword").classification, ItemClassification.progression)

    def test_a_warning_for_the_pieces(self) -> None:
        with self.assertLogs(level="WARNING") as logs:
            generate({"goal": "divine_beasts", "sanctum_triforce_pieces": 5})
        self.assertIn("sanctum_triforce_pieces ignored", "\n".join(logs.output))
        self.assertEqual(generate({"goal": "divine_beasts", "sanctum_triforce_pieces": 5}).worlds[1].triforce_pieces(), 0)

    def test_tracker_keeps_an_older_seed(self) -> None:
        world = generate({"goal": "triforce"}, passthrough={"goal": 3, "sanctum_triforce_pieces": 5}).worlds[1]
        self.assertEqual(world.options.sanctum_triforce_pieces.value, 5)


class TestChestAreas(BotwTestBase):
    options = {"chest_sanity": "ap_items", "chest_areas": ["Towns", "Hyrule Castle"]}

    def test_only_the_chests_of_those_places_are_locations(self) -> None:
        names = {loc.name for loc in self.multiworld.get_locations(self.player)}
        self.assertEqual(names & self.world.location_name_groups["Chests"],
                         {row["name"] for row in CHESTS if row["area"] in {"Towns", "Hyrule Castle"}})
        self.assertEqual(len(self.world.chests), 32 + 69)
        self.assertIn("Gerudo Town - Buried Chest 5", {row["name"] for row in self.world.chests})
        self.assertIn("Hyrule Castle Moat - Stone Chest 6", {row["name"] for row in self.world.chests})
        self.assertEqual(self.world.fill_slot_data()["chest_areas"], ["Hyrule Castle", "Towns"])

    def test_the_kinds_of_places(self) -> None:
        self.assertEqual(Counter(row["area"] for row in CHESTS),
                         {"Overworld": 1075, "Towns": 32, "Hyrule Castle": 69, "Shrines": 174, "Divine Beasts": 35})
        self.assertEqual({row["area"] for row in MASTER_CHESTS}, {"Overworld"})

    def test_with_the_regions(self) -> None:
        world = generate({"chest_sanity": "check_only", "chest_areas": ["Shrines"],
                          "sanity_regions": ["Great Plateau"]}).worlds[1]
        self.assertEqual(len(world.chests), sum(1 for row in CHESTS
                                                if row["area"] == "Shrines" and row["region"] == "Great Plateau"))

    def test_some_chest(self) -> None:
        with self.assertRaises(OptionError):
            generate({"chest_sanity": "check_only", "chest_areas": []})
        # No town on the Great Plateau.
        with self.assertRaises(OptionError):
            generate({"chest_sanity": "check_only", "chest_areas": ["Towns"], "sanity_regions": ["Great Plateau"]})

    def test_shrine_chest_items_needs_the_shrines(self) -> None:
        with self.assertRaises(OptionError):
            generate({"chest_sanity": "ap_items", "shrine_chest_items": True, "chest_areas": ["Overworld"]})


class TestKorokLocalFiller(BotwTestBase):
    options = {"korok_sanity": True, "korok_count": 40, "korok_local_filler": 50, "chest_sanity": "check_only",
               "trap_percentage": 100}

    def test_that_share_of_the_koroks_hold_filler_of_this_world(self) -> None:
        koroks = [loc for loc in self.multiworld.get_locations(self.player)
                  if loc.name in self.world.location_name_groups["Koroks"]]
        local = [loc for loc in koroks if loc.locked]
        self.assertEqual(len(local), 20)
        self.assertTrue(all(loc.item.player == self.player and not loc.item.advancement
                            and loc.item.name not in TRAPS for loc in local))

    def test_only_the_others_add_to_the_pool(self) -> None:
        without = generate({"chest_sanity": "check_only", "trap_percentage": 100})
        self.assertEqual(len(generate(self.options).itempool), len(without.itempool) + 20)

    def test_the_default_keeps_most_of_them_local(self) -> None:
        world = generate({"korok_sanity": True, "korok_count": 100}).worlds[1]
        self.assertEqual(sum(world.get_location(row["name"]).locked for row in world.koroks), 95)


class TestKorokProgression(BotwTestBase):
    options = {"korok_sanity": True, "korok_count": 900, "korok_local_filler": 0, "korok_progression": True}

    def test_the_koroks_whose_puzzle_the_items_solve_may_hold_progression(self) -> None:
        excluded = {loc.name for loc in self.multiworld.get_locations(self.player)
                    if loc.progress_type == LocationProgressType.EXCLUDED}
        self.assertEqual(excluded & self.world.location_name_groups["Koroks"],
                         {row["name"] for row in KOROKS if row["no_progression"]})
        distribute_items_restrictive(self.multiworld)
        koroks = [self.multiworld.get_location(row["name"], self.player) for row in KOROKS]
        self.assertTrue(any(loc.item.advancement for loc in koroks))
        self.assertFalse(any(loc.item.advancement for loc in koroks if loc.name in excluded))
        self.assertTrue(self.multiworld.can_beat_game())

    def test_the_flagpole_korok_counts_one_stamina_vessel_or_revalis_gale(self) -> None:
        # Proxim Bridge - Korok 3 asks for one or the other: the first copy of each is progression.
        def kinds(multiworld, name: str) -> Counter:
            return Counter(item.classification for item in multiworld.itempool if item.name == name)
        progression, useful = ItemClassification.progression, ItemClassification.useful
        self.assertEqual(kinds(self.multiworld, "Stamina Vessel"), {progression: 1, useful: 9})
        self.assertEqual(kinds(self.multiworld, "Progressive Revali's Gale"), {progression: 1, useful: 1})
        # Without the Korok, neither; with spirit_orbs on vanilla_statues, no Stamina Vessel: the Gale.
        without = generate({})
        self.assertNotIn(progression, kinds(without, "Stamina Vessel") + kinds(without, "Progressive Revali's Gale"))
        statues = generate({**self.options, "spirit_orbs": "vanilla_statues"})
        self.assertEqual(kinds(statues, "Stamina Vessel"), Counter())
        self.assertEqual(kinds(statues, "Progressive Revali's Gale"), {progression: 1, useful: 1})

    def test_korok_progression_needs_korok_sanity(self) -> None:
        with self.assertRaises(OptionError):
            generate({"korok_progression": True})


class TestQuestSanityOffByDefault(BotwTestBase):
    def test_no_quest_location_by_default(self) -> None:
        locations = {loc.name for loc in self.multiworld.get_locations(self.player)}
        self.assertFalse(locations & self.world.location_name_groups["Quests"])
        self.assertNotEqual(self.world.fill_slot_data()["client_schema"], 15)


class TestSideQuestSanity(BotwTestBase):
    options = {"side_quest_sanity": True, "trap_percentage": 100}

    def test_the_side_quests_are_excluded_locations(self) -> None:
        quests = [loc for loc in self.multiworld.get_locations(self.player)
                  if loc.name in self.world.location_name_groups["Quests"]]
        self.assertEqual({loc.name for loc in quests}, self.world.location_name_groups["Side Quests"])
        self.assertEqual(len(quests), 73)
        self.assertEqual({loc.progress_type for loc in quests}, {LocationProgressType.EXCLUDED})
        self.assertTrue(all(QUEST_ID_BASE < loc.address <= QUEST_ID_BASE + 155 for loc in quests))
        slot_data = self.world.fill_slot_data()
        self.assertEqual((slot_data["side_quest_sanity"], slot_data["shrine_quest_sanity"],
                          slot_data["client_schema"], slot_data["world_schema"]), (1, 0, 15, 11))

    def test_they_bring_no_more_traps(self) -> None:
        with_quests = generate(self.options)
        without = generate({"trap_percentage": 100})
        self.assertEqual(sum(item.name in TRAPS for item in with_quests.itempool),
                         sum(item.name in TRAPS for item in without.itempool))
        self.assertEqual(len(with_quests.itempool), len(without.itempool) + 73)

    def test_a_side_quests_place_is_in_its_rule(self) -> None:
        town = next(row for row in QUESTS if row["name"] == "Gerudo Town - The Thunder Helm")
        self.assertIn((("Gerudo Set",), 1), requirements(town))
        mine = next(row for row in QUESTS if row["name"] == "Southern Mine - Fireproof Lizard Roundup")
        self.assertTrue(mine["heat"])
        self.assertNotEqual(requirements(mine), requirements({**mine, "heat": False}))

    def test_universal_tracker_finds_the_seeds_quests(self) -> None:
        passed = BotwWorld.interpret_slot_data(self.world.fill_slot_data())
        again = generate({}, passthrough=passed, seed=7)
        names = {loc.name for loc in again.get_locations(1) if loc.name in self.world.location_name_groups["Quests"]}
        self.assertEqual(names, self.world.location_name_groups["Side Quests"])

    def test_a_side_quest_asks_for_events_and_other_regions_maps(self) -> None:
        delivery = next(row for row in QUESTS if row["name"] == "Bank of Wishes - Special Delivery")
        self.assertIn((("Freed - Divine Beast Vah Ruta",), 1), requirements(delivery))
        bones = next(row for row in QUESTS if row["name"] == "Serenne Stable - Leviathan Bones")
        self.assertEqual(set(map_keys(bones)), {MAPS[region] for region in (
            "Woodland", "Hateno", "Dueling Peaks", "Hebra", "Wasteland", "Eldin")})

    def test_my_hero_makes_the_master_sword_progression(self) -> None:
        hero = next(row for row in QUESTS if row["name"] == "Outskirt Stable - My Hero")
        self.assertIn((("Master Sword",), 1), requirements(hero))
        for options, progression in (({"side_quest_sanity": True, "sanctum_master_sword": False}, True),
                                     ({"sanctum_master_sword": False}, False)):
            world = generate(options).worlds[1]
            self.assertEqual(world.create_item("Master Sword").advancement, progression)


class TestQuestProgression(BotwTestBase):
    options = {"side_quest_sanity": True, "shrine_quest_sanity": True, "quest_progression": True}

    def test_the_quests_but_eight_may_hold_progression(self) -> None:
        quests = [self.multiworld.get_location(row["name"], self.player) for row in QUESTS]
        excluded = {loc.name for loc in quests if loc.progress_type == LocationProgressType.EXCLUDED}
        self.assertEqual(excluded, {row["name"] for row in QUESTS if row["no_progression"]})
        self.assertEqual(len(excluded), 8)
        distribute_items_restrictive(self.multiworld)
        self.assertTrue(any(loc.item.advancement for loc in quests))
        self.assertFalse(any(loc.item.advancement for loc in quests if loc.name in excluded))
        self.assertTrue(self.multiworld.can_beat_game())

    def test_quest_progression_needs_a_quest_sanity(self) -> None:
        with self.assertRaises(OptionError):
            generate({"quest_progression": True})
        generate({"shrine_quest_sanity": True, "quest_progression": True})


class TestSideQuestSanityRegionLock(BotwTestBase):
    options = {"side_quest_sanity": True, "region_lock": True, "sanctum_master_sword": False}

    def test_a_side_quest_waits_for_the_regions_it_goes_through(self) -> None:
        location = self.multiworld.get_location("Serenne Stable - Leviathan Bones", self.player)
        self.collect_by_name(["Paraglider", *(name for name in MAPS.values() if name != MAPS["Hebra"])])
        self.assertFalse(location.can_reach(self.multiworld.state))
        self.collect_by_name([MAPS["Hebra"]])
        self.assertTrue(location.can_reach(self.multiworld.state))


class TestShrineQuestSanity(BotwTestBase):
    options = {"shrine_quest_sanity": True}

    def test_the_shrine_quests_are_excluded_locations_with_their_shrines_logic(self) -> None:
        quests = [loc for loc in self.multiworld.get_locations(self.player)
                  if loc.name in self.world.location_name_groups["Quests"]]
        self.assertEqual({loc.name for loc in quests}, self.world.location_name_groups["Shrine Quests"])
        self.assertEqual(len(quests), 42)
        self.assertEqual({loc.progress_type for loc in quests}, {LocationProgressType.EXCLUDED})
        shrines = {row["name"]: row for row in LOCATIONS}
        for row in QUESTS:
            if row["kind"] == "Shrine":
                self.assertEqual(requirements(row), requirements(shrines[row["shrine"]]))
                self.assertEqual(map_keys(row), map_keys(shrines[row["shrine"]]))
        self.assertEqual(self.world.fill_slot_data()["client_schema"], 15)


class TestCutsceneRemoved(BotwTestBase):
    options = {"cutscene_skip": "removed"}

    def test_it_stays_off_until_finished(self) -> None:
        self.assertEqual(self.world.fill_slot_data()["cutscene_skip"], 0)


class TestBossSanityOffByDefault(BotwTestBase):
    def test_no_boss_location(self) -> None:
        locations = {loc.name for loc in self.multiworld.get_locations(self.player)}
        self.assertFalse(locations & self.world.location_name_groups["Bosses"])
        self.assertEqual(self.world.fill_slot_data()["boss_sanity"], 0)


class TestBossSanity(BotwTestBase):
    options = {"boss_sanity": True, "trap_percentage": 100}

    def test_the_86_bosses_are_excluded_locations(self) -> None:
        bosses = [loc for loc in self.multiworld.get_locations(self.player)
                  if loc.name in self.world.location_name_groups["Bosses"]]
        self.assertEqual(len(bosses), 86)
        self.assertEqual({loc.progress_type for loc in bosses}, {LocationProgressType.EXCLUDED})
        self.assertTrue(all(BOSS_ID_BASE < loc.address <= BOSS_ID_BASE + len(BOSSES) for loc in bosses))
        slot_data = self.world.fill_slot_data()
        self.assertEqual((slot_data["boss_sanity"], slot_data["client_schema"], slot_data["world_schema"]),
                         (1, 17, 11))

    def test_they_bring_no_more_traps(self) -> None:
        without = generate({"trap_percentage": 100})
        self.assertEqual(sum(item.name in TRAPS for item in self.multiworld.itempool),
                         sum(item.name in TRAPS for item in without.itempool))
        self.assertEqual(len(self.multiworld.itempool), len(without.itempool) + 86)

    def test_a_boss_asks_for_its_region_and_the_heat_or_its_ballad_trial(self) -> None:
        plateau = next(row for row in BOSSES if row["region"] == "Great Plateau")
        self.assertEqual(requirements(plateau), ())
        burning = next(row for row in BOSSES if row["heat"] and "ballad" not in row)
        self.assertIn((("Paraglider",), 1), requirements(burning))
        self.assertGreater(len(requirements(burning)), 1)
        # The Igneo Talus Titan and the Molduking come with Daruk's and Urbosa's trials.
        song = {row["name"]: row["ballad"] for row in BOSSES if "ballad" in row}
        self.assertEqual(sorted(song.values()), ["Daruk's Song", "Urbosa's Song"])
        for name, ballad in song.items():
            row = next(row for row in BOSSES if row["name"] == name)
            trial = next(loc for loc in LOCATIONS if loc["name"] == ballad)
            self.assertEqual((requirements(row), map_keys(row)), (requirements(trial), map_keys(trial)))

    def test_universal_tracker_finds_the_seeds_bosses(self) -> None:
        passed = BotwWorld.interpret_slot_data(self.world.fill_slot_data())
        again = generate({}, passthrough=passed, seed=7)
        names = {loc.name for loc in again.get_locations(1) if loc.name in self.world.location_name_groups["Bosses"]}
        self.assertEqual(names, {row["name"] for row in BOSSES})


class TestBossProgression(BotwTestBase):
    options = {"boss_sanity": True, "boss_progression": True}

    def test_the_bosses_may_hold_progression(self) -> None:
        bosses = [self.multiworld.get_location(row["name"], self.player) for row in BOSSES]
        self.assertFalse(any(loc.progress_type == LocationProgressType.EXCLUDED for loc in bosses))
        distribute_items_restrictive(self.multiworld)
        self.assertTrue(any(loc.item.advancement for loc in bosses))
        self.assertTrue(self.multiworld.can_beat_game())

    def test_boss_progression_needs_boss_sanity(self) -> None:
        with self.assertRaises(OptionError):
            generate({"boss_progression": True})


class TestProgressiveHorseOffByDefault(BotwTestBase):
    def test_epona_and_the_master_cycle_zero_alone(self) -> None:
        names = [item.name for item in self.multiworld.itempool]
        self.assertEqual([names.count(name) for name in ("Epona", "Master Cycle Zero", "Progressive Horse")],
                         [1, 1, 0])
        self.assertEqual(self.world.fill_slot_data()["progressive_horse"], 0)


class TestProgressiveHorse(BotwTestBase):
    options = {"progressive_horse": True}

    def test_four_horses_for_epona_and_the_master_cycle_zero(self) -> None:
        names = [item.name for item in self.multiworld.itempool]
        self.assertEqual([names.count(name) for name in ("Epona", "Master Cycle Zero", "Progressive Horse")],
                         [0, 0, 4])
        without = generate({})
        self.assertEqual(len(self.multiworld.itempool), len(without.itempool))
        # Besides the filler and the traps, drawn by each seed: the horses for Epona and the bike.
        drawn = {name for _, family in FILLER.values() for name in family} | set(TRAPS)
        kept = [Counter(item.name for item in multiworld.itempool if item.name not in drawn)
                for multiworld in (self.multiworld, without)]
        self.assertEqual(kept[0], kept[1] - Counter(["Epona", "Master Cycle Zero"])
                         + Counter({"Progressive Horse": 4}))
        slot_data = self.world.fill_slot_data()
        self.assertEqual((slot_data["progressive_horse"], slot_data["client_schema"], slot_data["world_schema"]),
                         (1, 18, 11))


class TestProgressiveHorseEverySanity(BotwTestBase):
    options = {"progressive_horse": True, "chest_sanity": "ap_items", "korok_sanity": True,
               "side_quest_sanity": True, "shrine_quest_sanity": True, "boss_sanity": True}

    def test_the_horses_find_room_outside_the_excluded_locations(self) -> None:
        distribute_items_restrictive(self.multiworld)
        horses = [loc for loc in self.multiworld.get_locations(self.player)
                  if loc.item is not None and loc.item.name == "Progressive Horse"]
        self.assertEqual(len(horses), 4)
        self.assertFalse(any(loc.progress_type == LocationProgressType.EXCLUDED for loc in horses))
        self.assertTrue(self.multiworld.can_beat_game())


BONUS = {row["name"] for row in ITEMS if row.get("bonus")}


def room(world) -> int:
    """The places left that may hold a useful item, once the pool is made."""
    free = [loc for loc in world.multiworld.get_unfilled_locations(world.player)
            if loc.progress_type != LocationProgressType.EXCLUDED]
    return len(free) - sum(1 for item in world.multiworld.itempool
                           if item.player == world.player and (item.advancement or item.useful)
                           and item.name not in BONUS)


class TestBonusItemsOffByDefault(BotwTestBase):
    def test_no_bonus_item(self) -> None:
        self.assertEqual(len(BONUS), 38)
        self.assertFalse(BONUS & {item.name for item in self.multiworld.itempool})
        self.assertLess(self.world.fill_slot_data()["client_schema"], 19)


class TestBonusItems(BotwTestBase):
    options = {"bonus_items": 50}

    def test_that_share_of_the_filler_becomes_bonus_items(self) -> None:
        bonus = [item for item in self.multiworld.itempool if item.name in BONUS]
        filler = {name for _, family in FILLER.values() for name in family}
        left = sum(item.name in filler for item in self.multiworld.itempool)
        self.assertEqual(len(bonus), min(38, (len(bonus) + left) // 2, room(self.world)))
        self.assertGreater(len(bonus), 0)
        self.assertEqual(len({item.name for item in bonus}), len(bonus))
        # The armor is useful; the saddles and bridles, for looks only, are filler.
        self.assertEqual({item.name for item in bonus if item.classification != ItemClassification.useful},
                         {item.name for item in bonus if item.name.endswith((" Saddle", " Bridle"))})
        self.assertTrue(all(item.classification in (ItemClassification.useful, ItemClassification.filler)
                            for item in bonus))
        without = generate({})
        self.assertEqual(len(self.multiworld.itempool), len(without.itempool))
        drawn = {name for _, family in FILLER.values() for name in family} | set(TRAPS) | BONUS
        kept = [Counter(item.name for item in multiworld.itempool if item.name not in drawn)
                for multiworld in (self.multiworld, without)]
        self.assertEqual(kept[0], kept[1])
        self.assertEqual(self.world.fill_slot_data()["client_schema"], 19)


class TestBonusItemsWithTraps(BotwTestBase):
    options = {"bonus_items": 100, "trap_percentage": 50}

    def test_the_traps_keep_their_count(self) -> None:
        # The traps drawn first; the bonus items take what is left of the filler's places.
        without = generate({"trap_percentage": 50})
        self.assertEqual(sum(item.name in TRAPS for item in self.multiworld.itempool),
                         sum(item.name in TRAPS for item in without.itempool))
        self.assertGreater(sum(item.name in BONUS for item in self.multiworld.itempool), 0)
        self.assertEqual(len(self.multiworld.itempool), len(without.itempool))


class TestBonusItemsExcludedLocations(BotwTestBase):
    # The player's exclude_locations, which Archipelago marks after create_items, keep their filler.
    options = {"bonus_items": 100, "exclude_locations": {
        *sorted(row["name"] for row in LOCATIONS if row["category"] == "Shrine")[:50]}}

    def test_every_excluded_location_has_an_item_that_is_not_useful(self) -> None:
        excluded = {loc.name for loc in self.multiworld.get_unfilled_locations(self.player)
                    if loc.progress_type == LocationProgressType.EXCLUDED}
        excluded |= self.options["exclude_locations"] & {loc.name for loc in
                                                          self.multiworld.get_unfilled_locations(self.player)}
        plain = sum(1 for item in self.multiworld.itempool if not (item.advancement or item.useful))
        self.assertEqual(len(excluded), 50)
        self.assertGreaterEqual(plain, len(excluded))
        self.assertTrue(any(item.name in BONUS for item in self.multiworld.itempool))


class TestBonusItemsEverySanity(BotwTestBase):
    # The excluded chests, Koroks, quests and bosses take no bonus item: as many as the others hold.
    options = {"bonus_items": 100, "chest_sanity": "ap_items", "korok_sanity": True,
               "side_quest_sanity": True, "shrine_quest_sanity": True, "boss_sanity": True}

    def test_the_bonus_items_find_room_outside_the_excluded_locations(self) -> None:
        count = min(38, room(self.world))
        distribute_items_restrictive(self.multiworld)
        placed = [loc for loc in self.multiworld.get_locations(self.player)
                  if loc.item is not None and loc.item.name in BONUS]
        self.assertEqual(len(placed), count)
        self.assertFalse(any(loc.progress_type == LocationProgressType.EXCLUDED for loc in placed
                             if loc.item.useful))
        self.assertTrue(self.multiworld.can_beat_game())


class TestExtraFillerOffByDefault(BotwTestBase):
    def test_the_filler_stays_as_it_was(self) -> None:
        before = {name for _, family in FILLER.values() for name in family}
        extra = {name for _, family in EXTRA_FILLER.values() for name in family} - before
        self.assertEqual(len(extra), 28)
        self.assertFalse(extra & {self.world.get_filler_item_name() for _ in range(2000)})
        self.assertLess(self.world.fill_slot_data()["client_schema"], 20)


class TestExtraFiller(BotwTestBase):
    options = {"extra_filler": True}

    def test_the_filler_is_drawn_by_the_extra_weights(self) -> None:
        self.assertEqual(sum(weight for weight, _ in EXTRA_FILLER.values()), 100)
        families = {name: family for family, (_, items) in EXTRA_FILLER.items() for name in items}
        rows = {row["name"]: row for row in ITEMS}
        extra = set(families) - {name for _, family in FILLER.values() for name in family}
        self.assertEqual({(rows[name].get("filler"), rows[name].get("count")) for name in extra}, {(True, 0)})
        names = [self.world.get_filler_item_name() for _ in range(3000)]
        for family, (weight, _items) in EXTRA_FILLER.items():
            share = sum(families[name] == family for name in names) / len(names)
            self.assertAlmostEqual(share, weight / 100, delta=0.04, msg=family)
        self.assertIn("20 Bomb Arrows", names)
        # The rest of the pool as without it.
        without = generate({})
        self.assertEqual(len(self.multiworld.itempool), len(without.itempool))
        drawn = set(families) | set(TRAPS)
        kept = [Counter(item.name for item in multiworld.itempool if item.name not in drawn)
                for multiworld in (self.multiworld, without)]
        self.assertEqual(kept[0], kept[1])
        self.assertEqual(self.world.fill_slot_data()["client_schema"], 20)
