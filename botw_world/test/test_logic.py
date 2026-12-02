from . import BotwTestBase
from ..catalog import CLIMATES, ITEMS, LOCATIONS, LOGIC, PLATEAU_RUNES, RUNES, required_items

TERMINALS = ("Magnesis Terminal", "Remote Bombs Terminal", "Stasis Terminal", "Cryonis Terminal")
# The logic of the locations themselves; the maps as region keys: test_maps.py.
MAPLESS = {"tower_maps": "vanilla"}


class LogicTestBase(BotwTestBase):
    options = MAPLESS


class TestGreatPlateau(LogicTestBase):
    def test_terminals_need_nothing(self) -> None:
        for terminal in TERMINALS:
            self.assertTrue(self.can_reach_location(terminal), terminal)

    def test_each_plateau_shrine_needs_its_rune(self) -> None:
        for shrine, rune in PLATEAU_RUNES.items():
            self.assertFalse(self.can_reach_location(shrine), shrine)
            self.collect_by_name(rune)
            self.assertTrue(self.can_reach_location(shrine), shrine)

    def test_leaving_the_plateau_needs_the_paraglider(self) -> None:
        self.collect_by_name(list(RUNES))
        self.assertFalse(self.can_reach_region("Hateno"))
        self.collect_by_name("Paraglider")
        self.assertTrue(self.can_reach_region("Hateno"))


class TestShrinesOutsideThePlateau(LogicTestBase):
    def test_a_temperate_shrine_needs_the_paraglider_and_its_runes(self) -> None:
        self.assertEqual(LOGIC["Kam Urog Shrine"]["climate"], "none")
        self.assertAccessDependency(["Kam Urog Shrine"], [["Paraglider", *RUNES]], only_check_listed=True)


class TestEitherWay(LogicTestBase):
    def test_either_rune_opens_a_shrine_with_two_ways(self) -> None:
        self.assertEqual(LOGIC["Maka Rah Shrine"]["runes"], "Cryonis|Magnesis/Progressive Stasis")
        self.assertAccessDependency(["Maka Rah Shrine"], [["Cryonis", "Magnesis"], ["Cryonis", "Progressive Stasis"]],
                                    only_check_listed=True)

    def test_a_rune_that_both_ways_need_is_required(self) -> None:
        self.assertAccessDependency(["Maka Rah Shrine"], [["Cryonis"]], only_check_listed=True)


class TestWhatTheGameBlocks(LogicTestBase):
    def reach_with(self, location: str, *names: str) -> bool:
        self.collect_by_name(["Paraglider", *RUNES, *names])
        return self.can_reach_location(location)

    def test_the_volcanos_heart_needs_the_flamebreaker_armour(self) -> None:
        self.assertEqual(LOGIC["Divine Beast Vah Rudania"]["climate"], "heat")
        self.assertFalse(self.reach_with("Divine Beast Vah Rudania"))
        self.collect_by_name("Flamebreaker Set")
        self.assertTrue(self.can_reach_location("Divine Beast Vah Rudania"))

    def test_the_canyon_around_goron_city_burns_too(self) -> None:
        # The game's climate map: Shora Hah's isle burns, Foothill Stable's slopes do not.
        self.assertFalse(self.reach_with("Shora Hah Shrine"))
        for location in ("Tah Muhl Shrine", "Sah Dahaj Shrine", "Eldin Tower"):
            self.assertTrue(self.can_reach_location(location), location)
        self.collect_by_name("Flamebreaker Set")
        self.assertTrue(self.can_reach_location("Shora Hah Shrine"))

    def test_cold_and_desert_heat_ask_for_no_armour(self) -> None:
        self.assertTrue(self.reach_with("Hebra Tower"))
        self.assertTrue(self.can_reach_location("Jee Noh Shrine"))

    def test_vah_ruta_needs_the_zora_armour_up_the_waterfalls(self) -> None:
        self.assertFalse(self.reach_with("Divine Beast Vah Ruta"))
        self.collect_by_name("Zora Set")
        self.assertTrue(self.can_reach_location("Divine Beast Vah Ruta"))


class TestGerudoTown(LogicTestBase):
    options = {**MAPLESS, "stall_items": 28}

    def test_the_guards_and_vah_naboris_need_the_gerudo_outfit(self) -> None:
        self.collect_by_name(["Paraglider", *RUNES])
        for location in ("Gerudo Town - Fruit Stall Item 1", "Divine Beast Vah Naboris"):
            self.assertFalse(self.can_reach_location(location), location)
        self.collect_by_name("Gerudo Set")
        for location in ("Gerudo Town - Fruit Stall Item 1", "Divine Beast Vah Naboris"):
            self.assertTrue(self.can_reach_location(location), location)
        self.assertTrue(self.can_reach_location("Kara Kara Bazaar - Fruit Stall Item 1"))     # outside the walls

    def test_a_shrine_quest_given_in_the_town_needs_the_gerudo_outfit(self) -> None:
        self.collect_by_name(["Paraglider", *RUNES])
        self.assertFalse(self.can_reach_location("Misae Suma Shrine"))
        self.collect_by_name("Gerudo Set")
        self.assertTrue(self.can_reach_location("Misae Suma Shrine"))


class TestTarreyTown(LogicTestBase):
    options = {**MAPLESS, "stall_items": 28}

    def test_its_arrow_stall_comes_through_the_southern_mine(self) -> None:
        self.collect_by_name(["Paraglider", *RUNES])
        self.assertFalse(self.can_reach_location("Tarrey Town - Arrow Stall Item 1"))
        self.collect_by_name("Flamebreaker Set")
        self.assertTrue(self.can_reach_location("Tarrey Town - Arrow Stall Item 1"))


class TestClassification(LogicTestBase):
    def test_progression_items_are_exactly_those_the_logic_names(self) -> None:
        # Archipelago's rule (docs/world api.md): an item a rule names must be
        # progression; and one no rule names is not, or balancing hurries it early.
        named = set().union(*(required_items(row) for row in LOCATIONS))
        # regional_runes names them in the runes' place.
        named |= self.world.item_name_groups["Regional Runes"]
        progression = {row["name"] for row in ITEMS if row.get("progression")}
        self.assertEqual(progression, {name for name in named if not name.startswith("Freed - ")})

    def test_every_climate_is_armour_of_the_pool(self) -> None:
        names = {row["name"] for row in ITEMS}
        for groups in CLIMATES.values():
            for group in groups:
                self.assertLessEqual(set(group), names)


class TestMasterSword(LogicTestBase):
    def test_the_master_sword_needs_ten_heart_containers(self) -> None:
        self.collect_by_name("Paraglider")
        hearts = self.get_items_by_name("Heart Container")
        self.collect(hearts[:9])
        self.assertFalse(self.can_reach_location("Master Sword Pedestal"))
        self.collect(hearts[9])
        self.assertTrue(self.can_reach_location("Master Sword Pedestal"))


class TestContainerCounts(LogicTestBase):
    def counts(self, options: dict) -> tuple:
        from .test_tracker import generate
        pool = generate(options).itempool
        names = [item.name for item in pool]
        hearts = [item for item in pool if item.name == "Heart Container"]
        return (names.count("Heart Container"), names.count("Stamina Vessel"), names.count("Spirit Orb"),
                sum(item.advancement for item in hearts), sum(item.useful for item in hearts))

    def test_the_orbs_trade_what_is_left_before_the_games_most(self) -> None:
        # 30 hearts and 3 stamina wheels: 27 containers and 10 vessels beyond the start.
        self.assertEqual(self.counts({}), (24, 10, 12, 10, 14))
        self.assertEqual(self.counts({"heart_containers": 17, "stamina_vessels": 5}), (17, 5, 20, 10, 7))
        self.assertEqual(self.counts({"heart_containers": 27, "stamina_vessels": 10}), (27, 10, 0, 10, 17))

    def test_the_statues_trade_four_orbs_for_each_container(self) -> None:
        self.assertEqual(self.counts({"spirit_orbs": "vanilla_statues", "heart_containers": 10,
                                      "stamina_vessels": 0}), (0, 0, 40, 0, 0))

    def test_the_offerings_keep_the_containers(self) -> None:
        self.assertEqual(self.counts({"spirit_orbs": "statue_checks", "heart_containers": 12,
                                      "stamina_vessels": 3}), (12, 3, 20, 10, 2))


class TestVanillaStatues(LogicTestBase):
    # Room for the 90 more items: Koroks that hold no local filler.
    options = {**MAPLESS, "spirit_orbs": "vanilla_statues", "korok_sanity": True, "korok_local_filler": 0}

    def test_the_statues_give_the_hearts_and_the_stamina(self) -> None:
        names = [item.name for item in self.multiworld.itempool if item.player == self.player]
        self.assertEqual(names.count("Spirit Orb"), 136)
        self.assertNotIn("Heart Container", names)
        self.assertNotIn("Stamina Vessel", names)
        # Those the Master Sword asks for are progression; the others, filler, may lie in a Korok.
        self.assertEqual(sum(item.advancement for item in self.get_items_by_name("Spirit Orb")), 40)

    def test_the_master_sword_needs_forty_spirit_orbs(self) -> None:
        self.collect_by_name("Paraglider")
        orbs = self.get_items_by_name("Spirit Orb")
        self.collect(orbs[:39])
        self.assertFalse(self.can_reach_location("Master Sword Pedestal"))
        self.collect(orbs[39])
        self.assertTrue(self.can_reach_location("Master Sword Pedestal"))

    def test_without_room_the_option_says_what_to_turn_on(self) -> None:
        from Options import OptionError
        from .test_tracker import generate
        with self.assertRaisesRegex(OptionError, "chest_sanity"):
            generate({"spirit_orbs": "vanilla_statues"})


class TestStatueChecks(LogicTestBase):
    options = {**MAPLESS, "spirit_orbs": "statue_checks"}

    def offerings(self) -> list:
        return [loc for loc in self.multiworld.get_locations(self.player)
                if loc.name in self.world.location_name_groups["Goddess Statue Offerings"]]

    def test_five_offerings_take_the_twenty_orbs_and_the_hearts_stay_items(self) -> None:
        self.assertEqual([(loc.name, loc.address) for loc in self.offerings()],
                         [(f"Goddess Statue - Offering {k}", 40000 + k) for k in range(1, 6)])
        names = [item.name for item in self.multiworld.itempool if item.player == self.player]
        self.assertEqual((names.count("Spirit Orb"), names.count("Heart Container"), names.count("Stamina Vessel")),
                         (20, 24, 10))
        self.assertTrue(all(item.advancement for item in self.get_items_by_name("Spirit Orb")))
        slot_data = self.world.fill_slot_data()
        self.assertEqual((slot_data["spirit_orbs"], slot_data["statue_offerings"], slot_data["client_schema"],
                          slot_data["world_schema"]), (2, 5, 16, 11))

    def test_offering_k_needs_4k_orbs_and_a_shrine_cleared(self) -> None:
        orbs = self.get_items_by_name("Spirit Orb")
        self.collect(orbs[:4])
        self.assertFalse(self.can_reach_location("Goddess Statue - Offering 1"))     # the Temple's statue
        self.collect_by_name("Magnesis")
        self.assertTrue(self.can_reach_location("Goddess Statue - Offering 1"))
        self.assertFalse(self.can_reach_location("Goddess Statue - Offering 2"))
        self.collect(orbs[4:19])
        self.assertFalse(self.can_reach_location("Goddess Statue - Offering 5"))
        self.collect(orbs[19])
        self.assertTrue(self.can_reach_location("Goddess Statue - Offering 5"))

    def test_the_master_sword_still_needs_ten_heart_containers(self) -> None:
        self.collect_by_name("Paraglider")
        self.collect(self.get_items_by_name("Heart Container")[:10])
        self.assertTrue(self.can_reach_location("Master Sword Pedestal"))


class TestManyStatueChecks(LogicTestBase):
    options = {**MAPLESS, "spirit_orbs": "statue_checks", "statue_offerings": 30,
               "korok_sanity": True, "korok_progression": True, "korok_local_filler": 0}

    def test_thirty_offerings_take_120_orbs(self) -> None:
        names = [item.name for item in self.multiworld.itempool if item.player == self.player]
        self.assertEqual(names.count("Spirit Orb"), 120)

    def test_without_room_the_option_says_what_to_lower(self) -> None:
        from Options import OptionError
        from .test_tracker import generate
        with self.assertRaisesRegex(OptionError, "statue_offerings at 30"):
            generate({"spirit_orbs": "statue_checks", "statue_offerings": 30, "korok_sanity": True})

    def test_universal_tracker_regenerates_it_without_korok_progression(self) -> None:
        from .. import BotwWorld
        from .test_tracker import generate
        again = generate({}, passthrough=BotwWorld.interpret_slot_data(self.world.fill_slot_data()), seed=7)
        self.assertEqual(len(again.worlds[1].offerings), 30)


HARD ={**MAPLESS, "sanctum_divine_beasts": 0, "sanctum_shrines": 0,
        "sanctum_master_sword": False, "sanctum_runes": False}


class TestSanctumByDefault(LogicTestBase):
    def test_the_defaults_are_the_medium_preset(self) -> None:
        from ..options import PRESETS
        for option, value in PRESETS["Medium"].items():
            self.assertEqual(getattr(self.world.options, option).value, int(value), option)
        self.assertTrue(self.get_item_by_name("Master Sword").advancement)


class TestSanctumOpen(LogicTestBase):
    options = HARD

    def test_ganon_is_there_as_soon_as_link_leaves_the_plateau(self) -> None:
        self.assertFalse(self.get_item_by_name("Master Sword").advancement)
        self.collect_by_name("Paraglider")
        self.assertTrue(self.can_reach_location("Defeat Calamity Ganon"))


class TestSanctumMasterSword(LogicTestBase):
    options = {**HARD, "sanctum_master_sword": True}

    def test_the_master_sword_is_asked_and_becomes_a_key_item(self) -> None:
        self.assertTrue(self.get_item_by_name("Master Sword").advancement)
        self.collect_by_name("Paraglider")
        self.assertFalse(self.can_reach_location("Defeat Calamity Ganon"))
        self.collect_by_name("Master Sword")
        self.assertTrue(self.can_reach_location("Defeat Calamity Ganon"))


class TestSanctumRunes(LogicTestBase):
    options = {**HARD, "sanctum_runes": True}

    def test_the_four_runes_are_asked(self) -> None:
        self.collect_by_name(["Paraglider", "Magnesis", "Progressive Stasis", "Cryonis"])
        self.assertFalse(self.can_reach_location("Defeat Calamity Ganon"))
        self.collect_by_name("Progressive Remote Bomb")
        self.assertTrue(self.can_reach_location("Defeat Calamity Ganon"))


class TestSanctumDivineBeast(LogicTestBase):
    options = {**HARD, "sanctum_divine_beasts": 1}

    def test_one_divine_beast_then_ganon(self) -> None:
        # Vah Medoh: the paraglider and the runes free it.
        self.collect_by_name(["Paraglider"])
        self.assertFalse(self.can_reach_location("Defeat Calamity Ganon"))
        self.collect_by_name(list(RUNES))
        self.assertTrue(self.can_reach_location("Defeat Calamity Ganon"))


class TestPresets(LogicTestBase):
    def test_every_preset_sets_options_of_the_world(self) -> None:
        from ..options import PRESETS, BotwOptions
        for name, preset in PRESETS.items():
            for option, value in preset.items():
                with self.subTest(preset=name, option=option):
                    BotwOptions.type_hints[option].from_any(value)
