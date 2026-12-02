from Options import OptionError

from . import BotwTestBase
from .test_tracker import generate
from ..catalog import GOAL_LOCATION, LOCATIONS, RUNE_UPGRADES, RUNES, regional_rune, requirements

ROOM = {"chest_sanity": "ap_items", "chest_progression": True}


def first(region: str, rune: str) -> str:
    """A location of `region` whose logic asks for `rune` alone among the runes."""
    return next(row["name"] for row in LOCATIONS if row["region"] == region
                and [names for names, _ in requirements(row) if set(names) & set(RUNES)] == [(rune,)])


class TestRegionalRunesOffByDefault(BotwTestBase):
    def test_the_runes_are_the_four_items(self) -> None:
        names = {item.name for item in self.multiworld.itempool}
        self.assertLessEqual(set(RUNES), names)
        self.assertFalse(names & self.world.item_name_groups["Regional Runes"])
        self.assertNotEqual(self.world.fill_slot_data()["client_schema"], 24)


class TestRegionalRunes(BotwTestBase):
    options = {**ROOM, "regional_runes": True}

    def test_each_rune_is_an_item_per_region_and_the_upgrades_stand_alone(self) -> None:
        names = [item.name for item in self.multiworld.itempool]
        regional = self.world.item_name_groups["Regional Runes"]
        self.assertEqual(len(regional), 60)
        self.assertEqual(sorted(name for name in names if name in regional), sorted(regional))
        self.assertFalse(set(RUNES) & set(names))
        self.assertEqual([names.count(name) for name in RUNE_UPGRADES.values()], [1, 1])
        slot_data = self.world.fill_slot_data()
        self.assertEqual((slot_data["regional_runes"], slot_data["client_schema"]), (1, 24))

    def test_a_location_asks_for_the_rune_of_its_region(self) -> None:
        location = first("Hebra", "Magnesis")
        self.collect_all_but(["Magnesis (Hebra)"])
        self.assertFalse(self.can_reach_location(location))
        self.collect_by_name("Magnesis (Hebra)")
        self.assertTrue(self.can_reach_location(location))

    def test_hyrule_castle_takes_the_runes_of_central(self) -> None:
        row = next(row for row in LOCATIONS if row["name"] == GOAL_LOCATION)
        self.assertEqual({regional_rune(rune, row["region"]) for rune in RUNES},
                         {"Magnesis (Central)", "Remote Bomb (Central)", "Stasis (Central)", "Cryonis (Central)"})


class TestRegionalRunesOpenTheSanctumFromAnyRegion(BotwTestBase):
    options = {**ROOM, "regional_runes": True, "sanctum_runes": True, "sanctum_divine_beasts": 0,
               "sanctum_master_sword": False}

    def test_one_copy_of_each_rune_is_enough_wherever_it_works(self) -> None:
        self.collect_all_but(sorted(self.world.item_name_groups["Regional Runes"]))
        hebra = [f"{name} (Hebra)" for name in ("Magnesis", "Remote Bomb", "Stasis")]
        self.collect_by_name(hebra)
        self.assertFalse(self.can_reach_location(GOAL_LOCATION))
        self.collect_by_name("Cryonis (Akkala)")
        self.assertTrue(self.can_reach_location(GOAL_LOCATION))


class TestRegionalRunesWithRegionLock(BotwTestBase):
    options = {**ROOM, "regional_runes": True, "tower_maps": "region_keys", "region_lock": True}


class TestRegionalRunesNeedRoom(BotwTestBase):
    auto_construct = False

    def test_the_default_options_have_no_room_for_them(self) -> None:
        with self.assertRaisesRegex(OptionError, "regional_runes needs"):
            generate({"regional_runes": True})
