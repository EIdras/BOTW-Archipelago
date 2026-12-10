"""The PopTracker pack (tools/build_poptracker.py) and the locations' positions."""
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock
import zipfile

import numpy as np

from tools import build_location_positions as positions
from tools import build_poptracker as poptracker
from tools import maptex
from tools import poptracker_regions as regions

ROOT = Path(__file__).resolve().parents[1]
BASE = poptracker.base_content()


class PackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        target, cls.game_map = poptracker.build(None, Path(cls.temp.name))
        cls.pack = zipfile.ZipFile(target)
        cls.cat = poptracker.catalog()

    @classmethod
    def tearDownClass(cls):
        cls.pack.close()
        cls.temp.cleanup()

    def json(self, name):
        return json.loads(self.pack.read(name))

    def test_every_location_has_one_section_on_the_map(self):
        places = self.json("locations/locations.json")
        names = [section["name"] for place in places for section in place["sections"]]
        every = (self.cat.LOCATIONS + self.cat.KOROKS + self.cat.CHESTS + self.cat.MASTER_CHESTS + self.cat.QUESTS
                 + self.cat.OFFERINGS + self.cat.BOSSES)
        self.assertEqual(sorted(names), sorted(row["name"] for row in every))
        # The map is cut to the squares, MARGIN pixels around them.
        header = self.pack.read("images/map.png")[16:24]
        width, height = int.from_bytes(header[:4], "big"), int.from_bytes(header[4:], "big")
        self.assertLess((width, height), (12000 * poptracker.SCALE, 10000 * poptracker.SCALE))
        xs = [place["map_locations"][0]["x"] for place in places]
        ys = [place["map_locations"][0]["y"] for place in places]
        self.assertEqual((min(xs), min(ys)), (poptracker.MARGIN, poptracker.MARGIN))
        self.assertEqual((width - max(xs), height - max(ys)), (poptracker.MARGIN, poptracker.MARGIN))

    def test_each_region_has_its_marker_on_the_map_checked_once_open(self):
        markers = {place["name"].removesuffix(" Region"): place for place in self.json("locations/regions.json")}
        if poptracker.region_lookup() is None:
            self.assertEqual(markers, {})
            return
        self.assertEqual(set(markers), {poptracker.START_REGION, *self.cat.MAPS})
        item = poptracker.code(self.cat.MAPS["Hebra"])
        self.assertEqual(markers["Hebra"]["sections"], [{"name": "Region", "access_rules": [[item, f"[{item}_reached]"]]}])
        self.assertEqual(markers["Hebra"]["visibility_rules"], [["$botw_regions_shown", "show_regions"]])
        # Checked once open, by the name the Lua finds it.
        self.assertIn('Tracker:FindObjectForCode("@" .. region .. " Region/Region")',
                      self.pack.read("scripts/logic.lua").decode())
        self.assertIn('Tracker:AddLocations("locations/regions.json")', self.pack.read("scripts/init.lua").decode())

    def test_the_progressive_horse_shows_its_horses_on_epona_then_lights_the_master_cycle_zero(self):
        data = self.pack.read("scripts/data.lua").decode()
        self.assertIn('ITEM_COPIES = {[177] = {{"epona", 1}, {"epona", 2}, {"epona", 3}, '
                      '{"master_cycle_zero", 1}}, [159] = {{"epona", 3}}, ', data)
        script = self.pack.read("scripts/autotracking/archipelago.lua").decode()
        self.assertIn("code, stage = copy[1], copy[2]", script)
        self.assertIn("item.CurrentStage = stage - 1", script)
        epona = next(entry for entry in self.json("items/items.json") if entry["name"] == "Epona")
        self.assertEqual((epona["type"], [stage["name"] for stage in epona["stages"]]),
                         ("progressive", ["Giant Horse", "White Horse", "Epona"]))
        # Each coat over the outline of the icon found for Epona.
        head = np.zeros((4, 4, 4), np.uint8)
        head[..., 3] = 255
        head[1:3, 1:3, :3] = 255
        black = poptracker.coat(head, (62, 62, 70))
        self.assertEqual((tuple(black[0, 0, :3]), tuple(black[1, 1, :3])), ((0, 0, 0), (62, 62, 70)))
        # Its mane, the light area the outline cuts off behind the head, in its own colour.
        horse = np.zeros((4, 7, 4), np.uint8)
        horse[..., 3] = 255
        horse[1:3, 1:4, :3] = 255
        horse[1:3, 5, :3] = 255
        maned = poptracker.coat(horse, (62, 62, 70), (236, 128, 40))
        self.assertEqual((tuple(maned[1, 1, :3]), tuple(maned[1, 5, :3]), tuple(maned[1, 4, :3])),
                         ((62, 62, 70), (236, 128, 40), (0, 0, 0)))
        self.assertIn("copies_received = {}", script.split("local function on_clear")[1])

    def test_chests_side_by_side_are_one_mark(self):
        # 3 m apart, one hid the other (test 67).
        places = {place["name"]: [s["name"] for s in place["sections"]]
                  for place in self.json("locations/locations.json")}
        self.assertEqual(places["Forest of Spirits - Stone Chest 1, Stone Chest 2"],
                         ["Forest of Spirits - Stone Chest 1", "Forest of Spirits - Stone Chest 2"])
        self.assertFalse(any("/" in name for name in places))

    def test_the_autotracker_knows_every_ap_location_and_item(self):
        data = self.pack.read("scripts/data.lua").decode()
        sections = dict(re.findall(r'\[(\d+)\] = "(@[^"]+)"', data.split("REQUIREMENTS")[0]))
        every = (self.cat.LOCATIONS + self.cat.KOROKS + self.cat.CHESTS + self.cat.MASTER_CHESTS + self.cat.QUESTS
                 + self.cat.OFFERINGS + self.cat.BOSSES)
        expected = {row["id"] for row in every
                    if row["name"] != self.cat.GOAL_LOCATION}
        self.assertEqual({int(key) for key in sections}, expected)
        places = {place["name"]: {s["name"] for s in place["sections"]}
                  for place in self.json("locations/locations.json")}
        for path in sections.values():
            place, section = path[1:].split("/", 1)
            self.assertIn(section, places[place])
        # The goal, no AP location, is cleared by the slot's goal status.
        place, section = re.search(r'GOAL_SECTION = "@([^"]+)"', data).group(1).split("/", 1)
        self.assertEqual(section, self.cat.GOAL_LOCATION)
        self.assertIn(section, places[place])

    def test_a_korok_a_chest_or_a_boss_is_shown_once_connected_to_a_seed_that_has_it(self):
        places = {place["name"]: place for place in self.json("locations/locations.json")}
        surface = [row for row in self.cat.CHESTS if not row.get("dungeon")]
        for rows, toggle, shape in ((self.cat.KOROKS, "show_koroks", "diamond"), (surface, "show_chests", "rect"),
                                    (self.cat.BOSSES, "show_bosses", "diamond")):
            for row in rows:
                # Marks side by side are one, a section each (build_poptracker.merged_marks).
                place = next(place for place in places.values()
                             if row["name"] in {s["name"] for s in place["sections"]})
                section = next(s for s in place["sections"] if s["name"] == row["name"])
                has = f"$botw_seed_has|{row['id']}"
                self.assertIn([toggle, has], place["visibility_rules"])
                self.assertEqual(section["visibility_rules"], [[has]])
                self.assertEqual(place["map_locations"][0]["shape"], shape)
        # A shrine's chests in one square beside it, shown with one of them.
        chests = [row for row in self.cat.CHESTS if row.get("dungeon") == "Shora Hah Shrine"]
        place = places["Shora Hah Shrine Chests"]
        self.assertEqual([section["name"] for section in place["sections"]], [row["name"] for row in chests])
        self.assertEqual(place["visibility_rules"], [["show_dungeon_chests", f"$botw_seed_has|{row['id']}"]
                                                     for row in chests])
        shrine = places["Shora Hah Shrine"]["map_locations"][0]
        self.assertEqual((place["map_locations"][0]["x"] - shrine["x"], place["map_locations"][0]["y"] - shrine["y"]),
                         (poptracker.DUNGEON_OFFSET, poptracker.DUNGEON_OFFSET))
        self.assertEqual(len(chests), 6)
        self.assertIn("return SEED_LOCATIONS ~= nil and SEED_LOCATIONS[tonumber(id)] == true",
                      self.pack.read("scripts/logic.lua").decode())
        # Its puzzle in its logic: a Korok of Magnesis asks for it.
        magnesis = next(row for row in self.cat.KOROKS if row["requires"] == ["Magnesis"])
        data = self.pack.read("scripts/data.lua").decode()
        line = next(line for line in data.splitlines() if line.strip().startswith(f"[{magnesis['id']}] = {{{{"))
        self.assertIn(f'"{poptracker.code("Magnesis")}"', line)
        # A chest behind every shrine: the count of shrines cleared.
        drena = next(row for row in self.cat.CHESTS if self.cat.ALL_SHRINES in row["requires"])
        line = next(line for line in data.splitlines() if line.strip().startswith(f"[{drena['id']}] = {{{{"))
        shrines = sum("Shrine" in row["category"] for row in self.cat.LOCATIONS)
        self.assertIn(f'{{{{"shrines_cleared"}}, {shrines}}}', line)

    def test_the_quests_given_at_one_place_share_a_mark_shown_once_connected(self):
        places = {place["name"]: place for place in self.json("locations/locations.json")}
        quests = [row for row in self.cat.QUESTS if row["name"].startswith("Kakariko Village - ")]
        place = places["Kakariko Village Quests"]
        self.assertEqual([section["name"] for section in place["sections"]], [row["name"] for row in quests])
        self.assertEqual(place["visibility_rules"], [["show_quests", f"$botw_seed_has|{row['id']}"] for row in quests])
        self.assertEqual(place["map_locations"][0]["shape"], "rect")
        self.assertEqual(len(quests), 9)
        # Beside the squares, a stable's or a stall's where its givers stand.
        marks = [place for place in places.values() if place["visibility_rules"]
                 and place["visibility_rules"][0][0] == "show_quests"]
        squares = [place for place in places.values() if place["map_locations"][0].get("size", 14) == 14]
        for mark in marks:
            at = mark["map_locations"][0]
            for other in squares + [other for other in marks if other is not mark]:
                there = other["map_locations"][0]
                self.assertTrue(abs(at["x"] - there["x"]) >= poptracker.QUEST_CLEAR
                                or abs(at["y"] - there["y"]) >= poptracker.QUEST_CLEAR, (mark["name"], other["name"]))
        # A quest alone at its place, by its name.
        alone = places["Kitano Bay - The Hero's Cache"]
        self.assertEqual([section["name"] for section in alone["sections"]], ["Kitano Bay - The Hero's Cache"])
        self.assertEqual(sum(len(place["sections"]) for place in places.values()
                             if place["visibility_rules"] and place["visibility_rules"][0][0] == "show_quests"),
                         len(self.cat.QUESTS))
        # A quest after a shrine cleared: that shrine's logic and maps, as the world's event.
        data = self.pack.read("scripts/data.lua").decode()
        trials = next(row for row in self.cat.QUESTS if "Cleared - Kuhn Sidajj Shrine" in row["requires"])
        shrine = next(row for row in self.cat.LOCATIONS if row["name"] == "Kuhn Sidajj Shrine")
        self.assertEqual(poptracker.world_requirements(self.cat, trials),
                         poptracker.world_requirements(self.cat, shrine))
        self.assertIn("Woodland Map", poptracker.world_map_keys(self.cat, trials))
        self.assertNotIn("shrines_cleared", next(line for line in data.splitlines()
                                                 if line.strip().startswith(f"[{trials['id']}] = {{{{")))

    def test_the_offerings_share_a_mark_at_the_statue_with_the_worlds_rule(self):
        places = {place["name"]: place for place in self.json("locations/locations.json")}
        place = places[poptracker.OFFERINGS_MARK[0]]
        self.assertEqual([section["name"] for section in place["sections"]],
                         [row["name"] for row in self.cat.OFFERINGS])
        self.assertEqual(place["visibility_rules"],
                         [["show_others", f"$botw_seed_has|{row['id']}"] for row in self.cat.OFFERINGS])
        # No other mark covers it.
        at = place["map_locations"][0]
        for other in places.values():
            if other is not place:
                there = other["map_locations"][0]
                reach = (at["size"] + there.get("size", poptracker.LOCATION_SIZE)) / 2
                self.assertTrue(abs(at["x"] - there["x"]) >= reach or abs(at["y"] - there["y"]) >= reach, other["name"])
        # Offering k: 4k orbs received and a shrine cleared, on the Great Plateau.
        data = self.pack.read("scripts/data.lua").decode()
        third = self.cat.OFFERINGS[2]
        self.assertIn(f'[{third["id"]}] = {{{{{{"spirit_orb"}}, 12}}, {{{{"shrines_cleared"}}, 1}}}},', data)
        self.assertNotIn(f"[{third['id']}] = {{", data.split("MAP_KEYS")[1].split("GOAL_REQUIREMENTS")[0])

    def test_each_category_of_the_map_has_its_toggle_on_at_first(self):
        toggles = {entry.get("codes"): entry for entry in self.json("items/items.json")
                   if str(entry.get("codes", "")).startswith("show_")}
        self.assertEqual(set(toggles), {"show_shrines", "show_towers", "show_shops", "show_others", "show_koroks",
                                        "show_chests", "show_dungeon_chests", "show_quests", "show_bosses",
                                        "show_regions", "show_link"})
        self.assertTrue(all(entry["initial_active_state"] for entry in toggles.values()))
        # A button each: a rounded square, its corners clear.
        for entry in toggles.values():
            self.assertEqual(self.pack.read(entry["img"])[:8], b"\x89PNG\r\n\x1a\n")
        image = poptracker.button(None, "#3a8fd6", "SHR")
        self.assertEqual((image.shape, image[0, 0, 3], image[32, 32, 3]), ((64, 64, 4), 0, 255))
        self.assertEqual(self.json("layouts/tracker.json")["map_toggles"]["rows"],
                         [list(toggles)[:6], list(toggles)[6:] + ["follow_region"]])
        follow = next(entry for entry in self.json("items/items.json") if entry.get("codes") == "follow_region")
        self.assertEqual(follow["name"], "Follow region")
        places = {place["name"]: place for place in self.json("locations/locations.json")}
        self.assertEqual(places["Hebra Tower"]["visibility_rules"], [["show_towers"]])
        self.assertEqual(places["Ja Baij Shrine"]["visibility_rules"], [["show_shrines"]])
        stall = places["Tarrey Town - Arrow Stall"]["visibility_rules"]
        self.assertTrue(stall and all(rule[0] == "show_shops" and rule[1].startswith("$botw_in_seed|")
                                      for rule in stall))
        for place in places.values():
            self.assertTrue(all(rule[0] in toggles for rule in place["visibility_rules"]), place["name"])
        for kind in poptracker.DOT:
            self.assertIn(poptracker.shown(kind), toggles)

    def test_link_has_a_mark_in_each_cell_found_from_his_position(self):
        link = self.json("locations/link.json")
        self.assertEqual([place["name"] for place in link], ["Link"])
        self.assertEqual(link[0]["visibility_rules"], [["show_link"]])
        self.assertEqual(link[0]["sections"], [{"name": "Link", "access_rules": [["{}"]]}])
        view = self.pack.read("scripts/view.lua").decode()
        grid = {key: float(value) for key, value in re.findall(r'\["(\w+)"\] = (-?[\d.]+)',
                                                                view.split("LINK_GRID")[1])}
        counters = {entry["codes"]: entry for entry in self.json("items/items.json")
                    if entry.get("codes") in ("link_row", "link_col")}
        self.assertEqual((counters["link_row"]["max_quantity"], counters["link_col"]["max_quantity"]),
                         (grid["rows"] + 1, grid["cols"] + 1))
        spots = link[0]["map_locations"]
        self.assertLessEqual(len(spots), grid["rows"] * grid["cols"])
        for spot in spots[::97]:
            (row, col), = [(int(r.split(":")[1]), int(c.split(":")[1])) for r, c in spot["restrict_visibility_rules"]]
            self.assertEqual(spot["force_invisibility_rules"], [[f"link_row:{row + 1}"], [f"link_col:{col + 1}"]])
            # The world position at the spot, its cell as scripts/uat.lua finds it.
            x = (spot["x"] + grid["left"]) / grid["scale"] + grid["origin_x"]
            z = (spot["y"] + grid["top"]) / grid["scale"] + grid["origin_z"]
            found = (int(((z - grid["origin_z"]) * grid["scale"] - grid["top"]) // grid["cell"]) + 1,
                     int(((x - grid["origin_x"]) * grid["scale"] - grid["left"]) // grid["cell"]) + 1)
            self.assertEqual(found, (row, col))
        uat = self.pack.read("scripts/uat.lua").decode()
        self.assertIn("math.floor(((x - grid.origin_x) * grid.scale - grid.left) / grid.cell) + 1", uat)
        self.assertIn("math.floor(((z - grid.origin_z) * grid.scale - grid.top) / grid.cell) + 1", uat)
        init = self.pack.read("scripts/init.lua").decode()
        self.assertIn('Tracker:AddLocations("locations/link.json")', init)
        self.assertIn('if ScriptHost.AddVariableWatch then\n    ScriptHost:LoadScript("scripts/uat.lua")', init)

    def test_a_region_view_frames_it_and_the_client_names_it_alike(self):
        where = np.full((100, 200), None, dtype=object)
        where[10:30, 20:60] = "Hebra"
        where[50:100, 0:200] = "Central"
        views = poptracker.region_views(where)
        self.assertEqual(views["Hebra"], [round(0.9 * min(200 / 40, 100 / 20), 2), 40, 20])
        self.assertEqual(views["Central"], [1.0, 100, 75])          # never below the whole map
        self.assertEqual(poptracker.region_views(None), {})
        lookup = poptracker.region_lookup()
        if lookup is None:
            return
        from botw_client.region_border import load_areas
        view = self.pack.read("scripts/view.lua").decode()
        named = set(re.findall(r'\["([^"]+)"\] = \{[\d.]+, \d+, \d+\}', view.split("LINK_GRID")[0]))
        self.assertIn(poptracker.START_REGION, named)
        self.assertTrue(set(self.cat.MAPS) <= named)
        self.assertTrue(named <= load_areas().regions)

    def test_every_code_the_logic_names_is_an_item_of_the_pack(self):
        codes = set()
        for entry in self.json("items/items.json"):
            codes.update(stage["codes"] for stage in entry.get("stages", [])) if "stages" in entry \
                else codes.add(entry["codes"])
        data = self.pack.read("scripts/data.lua").decode()
        named = set(re.findall(r'\{\{([^}]*)\}, \d+\}', data))
        for group in named:
            for item in re.findall(r'"([a-z0-9_]+)"', group):
                self.assertIn(item, codes)

    def test_with_regional_runes_a_rule_asks_for_the_copy_of_its_region(self):
        ids = {row["name"]: row["id"] for row in self.cat.ITEMS + self.cat.LOCATIONS}
        data = self.pack.read("scripts/data.lua").decode()
        line = data.split("REGIONAL_REQUIREMENTS = ")[1].split("\n")[0]
        starts = list(re.finditer(r"\[(\d+)\] = ", line))
        table = {int(m.group(1)): line[m.end():starts[k + 1].start() if k + 1 < len(starts) else None]
                 for k, m in enumerate(starts)}
        copies = {poptracker.code(self.cat.regional_rune(rune, region)): region
                  for rune in self.cat.REGIONAL_RUNES for region in poptracker.regional_regions()}
        rows = {row["id"]: row for row in poptracker.located_rows(self.cat)}
        self.assertGreater(len(table), 100)
        for location_id, rule in table.items():
            region = rows[location_id]["region"]
            names = re.findall(r'"([a-z0-9_]+)"', rule)
            self.assertFalse({"magnesis", "progressive_remote_bomb", "progressive_stasis", "cryonis"} & set(names))
            self.assertEqual({copies[name] for name in names if name in copies},
                             {self.cat.INNER_REGIONS.get(region, region)}, location_id)
        # Any copy lights its rune; Purah's upgrades are the rune's "+".
        self.assertIn(f'[{ids["Magnesis (Hebra)"]}] = "magnesis"', data.split("REGIONAL_ITEM_RUNES = ")[1])
        self.assertIn(f'[{ids["Stasis+"]}] = {{{{"progressive_stasis", 2}}}}', data.split("ITEM_COPIES = ")[1])
        self.assertEqual(data.split("REGIONAL_RUNE_COPIES = ")[1].split("\n")[0].count('"cryonis_'), 15)
        grid = self.json("layouts/tracker.json")["regional_runes"]["rows"]
        self.assertEqual(sorted(code for row in grid for code in row),
                         sorted(poptracker.code(self.cat.regional_rune(rune, region))
                                for rune in self.cat.REGIONAL_RUNES for region in poptracker.regional_regions()))
        logic = self.pack.read("scripts/logic.lua").decode()
        self.assertIn("REGIONAL_REQUIREMENTS[tonumber(id)] or groups", logic)
        self.assertIn("regional and REGIONAL_RUNE_COPIES[code] or {code}", logic)
        script = self.pack.read("scripts/autotracking/archipelago.lua").decode()
        self.assertIn("local rune = REGIONAL_ITEM_RUNES[item_id]", script)

    def test_with_vanilla_statues_four_spirit_orbs_count_as_a_heart_container(self):
        orb = next(row for row in self.cat.ITEMS if row["name"] == "Spirit Orb")
        entry = next(entry for entry in self.json("items/items.json") if entry["name"] == "Spirit Orb")
        self.assertEqual((entry["type"], entry["codes"], entry["max_quantity"]), ("consumable", "spirit_orb", 148))
        self.assertIn(f'[{orb["id"]}] = "spirit_orb"', self.pack.read("scripts/data.lua").decode())
        self.assertEqual(self.json("layouts/tracker.json")["item_grid"]["rows"][-1][-2], "spirit_orb")
        logic = self.pack.read("scripts/logic.lua").decode()
        self.assertIn('if code == "heart_container" and SLOT_DATA.spirit_orbs == VANILLA_STATUES then', logic)
        # botw_world/options.py: SpiritOrbs.option_vanilla_statues.
        self.assertIn("local VANILLA_STATUES, ORBS_PER_TRADE = 1, 4", logic)

    def test_a_region_without_its_map_is_a_sequence_break(self):
        sections = {section["name"]: section for place in self.json("locations/locations.json")
                    for section in place["sections"]}
        rows = {row["name"]: row for row in self.cat.LOCATIONS}
        self.assertEqual(sections["Rin Oyaa Shrine"]["access_rules"],
                         [[f"$botw_access|{rows['Rin Oyaa Shrine']['id']}",
                           f"$botw_regions|{rows['Rin Oyaa Shrine']['id']}",
                           f"[$botw_maps|{rows['Rin Oyaa Shrine']['id']}]"]])
        self.assertEqual(sections["Oman Au Shrine"]["access_rules"], [[f"$botw_access|{rows['Oman Au Shrine']['id']}"]])
        data = self.pack.read("scripts/data.lua").decode()
        keys = dict(re.findall(r'\[(\d+)\] = (\{"[a-z_]+_map"[^}]*\})', data.split("MAP_KEYS")[1]))
        # A tower asks for no map, but for its region with region_lock.
        self.assertNotIn(str(rows["Hebra Tower"]["id"]), keys)
        self.assertEqual(keys[str(rows["Tarrey Town - Arrow Stall Item 1"]["id"])],
                         '{"akkala_map", "hateno_map", "eldin_map", "wasteland_map", "tabantha_map"}')
        codes = {entry["codes"] for entry in self.json("items/items.json") if "codes" in entry}
        self.assertLessEqual({poptracker.code(name) for name in self.cat.MAPS.values()}, codes)
        logic = self.pack.read("scripts/logic.lua").decode()
        self.assertIn("function botw_maps(id)", logic)
        self.assertIn("SLOT_DATA.tower_maps", logic)
        # With towers_need_maps, its region's map.
        towers = data.split("TOWER_MAPS = ")[1].split("\n")[0]
        self.assertIn(f'[{rows["Hebra Tower"]["id"]}] = "hebra_map"', towers)
        self.assertNotIn(f'[{rows["Great Plateau Tower"]["id"]}]', towers)
        self.assertIn("SLOT_DATA.towers_need_maps", logic)

    def test_with_region_lock_a_region_out_of_reach_is_out_of_reach(self):
        sections = {section["name"]: section for place in self.json("locations/locations.json")
                    for section in place["sections"]}
        ids = {row["name"]: row["id"] for row in self.cat.LOCATIONS}
        hebra, goal = ids["Hebra Tower"], ids[self.cat.GOAL_LOCATION]
        self.assertEqual(sections["Hebra Tower"]["access_rules"], [[f"$botw_access|{hebra}", f"$botw_regions|{hebra}",
                                                                  f"[$botw_maps|{hebra}]"]])
        self.assertEqual(sections[self.cat.GOAL_LOCATION]["access_rules"], [["$botw_ganon", f"$botw_regions|{goal}",
                                                                           f"[$botw_maps|{goal}]"]])
        data = self.pack.read("scripts/data.lua").decode()
        table = data.split("REGION_KEYS = {")[1].split("\n}")[0]
        regions = dict(re.findall(r'\[(\d+)\] = (\{[^}]*\})', table))
        # Its own region, a tower's too, and those of a quest's maps; Ganon's, in Central's area.
        self.assertEqual(regions[str(hebra)], '{"Hebra"}')
        self.assertEqual(regions[str(ids["Tarrey Town - Arrow Stall Item 1"])],
                         '{"Akkala", "Hateno", "Eldin", "Wasteland", "Tabantha"}')
        self.assertEqual(regions[str(goal)], '{"Hyrule Castle"}')
        self.assertIn('INNER_REGIONS = {["Hyrule Castle"] = "Central"}', data)
        # The Great Plateau is always reached: its locations have no bracket.
        every = (self.cat.LOCATIONS + self.cat.KOROKS + self.cat.CHESTS + self.cat.MASTER_CHESTS + self.cat.QUESTS
                 + self.cat.OFFERINGS + self.cat.BOSSES)
        plateau = {str(row["id"]) for row in every if row["region"] == "Great Plateau"}
        self.assertFalse(plateau & set(regions))
        self.assertEqual(len(regions), len(every) - len(plateau))
        maps = dict(re.findall(r'\["([A-Za-z ]+)"\] = "([a-z_]+)"', data.split("REGION_MAPS = ")[1].split("\n")[0]))
        self.assertEqual(maps, {region: poptracker.code(item) for region, item in self.cat.MAPS.items()})
        # The seed's own borders, from its slot data.
        logic = self.pack.read("scripts/logic.lua").decode()
        self.assertIn("SLOT_DATA.region_lock", logic)
        self.assertIn("function botw_regions(id)", logic)
        self.assertIn("SLOT_DATA.region_borders", logic)
        # With map_travel_points, a region is reached by its map alone.
        self.assertIn("SLOT_DATA.map_travel_points", logic)

    def test_the_regions_panel_combines_each_map_with_its_region_reached(self):
        items = {entry["codes"]: entry for entry in self.json("items/items.json") if "codes" in entry}
        panel = [region for row in poptracker.REGION_PANEL for region in row]
        self.assertEqual(sorted(panel), sorted([*self.cat.MAPS, poptracker.START_REGION]))
        self.assertEqual(set(poptracker.REGION_LABELS), set(panel))
        for region, item in self.cat.MAPS.items():
            map_code = poptracker.code(item)
            self.assertEqual(items[map_code]["type"], "toggle")
            self.assertEqual(items[f"{map_code}_reached"]["type"], "toggle")
            tile = items[f"{map_code}_tile"]
            self.assertEqual((tile["type"], tile["item_left"], tile["item_right"]),
                             ("composite_toggle", map_code, f"{map_code}_reached"))
            # Grey until the map is received, amber while its region is out of reach.
            looks = {(image["left"], image["right"]): image["img"].rsplit("_", 1)[1] for image in tile["images"]}
            self.assertEqual(looks, {(False, False): "off.png", (False, True): "off.png",
                                     (True, False): "cut.png", (True, True): "lit.png"})
            for image in tile["images"]:
                self.assertIn(image["img"], self.pack.namelist())
            # Without the game's map, no mini-map.
            self.assertNotIn(f"{map_code}_piece", items)
        self.assertEqual(items["great_plateau_tile"]["type"], "static")
        layout = self.json("layouts/tracker.json")
        self.assertEqual(layout["region_tiles"]["rows"],
                         [[f"{poptracker.code(region)}_tile" if region == poptracker.START_REGION
                           else f"{poptracker.code(self.cat.MAPS[region])}_tile" for region in row]
                          for row in poptracker.REGION_PANEL])
        self.assertNotIn("_map", json.dumps(layout["item_grid"]))
        logic = self.pack.read("scripts/logic.lua").decode()
        self.assertIn("function botw_update_regions()", logic)
        self.assertIn('code .. "_reached"', logic)
        # Written from a watch, a "reached" toggle would turn its map back off through
        # its composite: the watches and the slot data only mark the panel stale, and a
        # frame handler updates it.
        init = self.pack.read("scripts/init.lua").decode()
        tracking = self.pack.read("scripts/autotracking/archipelago.lua").decode()
        self.assertNotIn("botw_update_regions", init + tracking)
        self.assertEqual(init.count("botw_regions_changed)"), 3)
        self.assertIn('AddOnFrameHandler("botw regions", botw_regions_frame)', init)
        self.assertIn("botw_regions_changed()", tracking)
        self.assertIn("function botw_regions_frame()", logic)

    def test_the_manifest_asks_for_archipelago_auto_tracking(self):
        manifest = self.json("manifest.json")
        self.assertEqual(manifest["game_name"], "Breath of the Wild")
        self.assertEqual(manifest["variants"]["map"]["flags"], ["ap", "uat"])
        self.assertIn("scripts/autotracking/archipelago.lua", self.pack.namelist())

    def test_without_the_base_game_the_map_is_a_plain_grid(self):
        self.assertFalse(self.game_map)
        self.assertIn("images/map.png", self.pack.namelist())


class IconTests(unittest.TestCase):
    def test_the_game_icons_are_found_by_name_and_the_rest_keep_a_badge(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "Zora Armor - BotW Icon.png").write_bytes(b"zora")
            (folder / "Armor").mkdir()
            (folder / "Armor/Climber-bandanna.png").write_bytes(b"bandanna")
            (folder / "Key Item").mkdir()
            (folder / "Key Item/Revali-gale+.png").write_bytes(b"gale+")
            (folder / "Key Item/Revali-gale.png").write_bytes(b"gale")
            (folder / "notes.txt").write_bytes(b"not an icon")
            found = poptracker.game_icons(folder)
            self.assertEqual(found, {"zora_set": b"zora", "progressive_climbing_gear_2": b"bandanna",
                                     "progressive_revalis_gale_1": b"gale", "progressive_revalis_gale_2": b"gale+"})
            _entries, images, _ids = poptracker.items(poptracker.catalog(), found)
            self.assertEqual(images["images/items/zora_set.png"], b"zora")
            self.assertEqual(images["images/items/progressive_climbing_gear_2.png"], b"bandanna")
            self.assertNotIsInstance(images["images/items/paraglider.png"], bytes)

    def test_a_regional_copy_shows_its_runes_icon_over_its_region(self):
        cat = poptracker.catalog()
        magnet = np.zeros((20, 30, 4), np.uint8)
        magnet[5:15, 5:25] = (200, 40, 40, 255)
        found = poptracker.regional_icons(cat, {"magnesis": magnet})
        copies = [poptracker.code(cat.regional_rune("Magnesis", region)) for region in poptracker.regional_regions()]
        self.assertEqual(sorted(found), sorted(copies))
        image = found[poptracker.code(cat.regional_rune("Magnesis", "Hebra"))]
        self.assertEqual(image.shape, (64, 64, 4))
        self.assertTrue((image[:48, :, 0] == 200).any())            # the rune, above
        self.assertTrue((image[48:] == (255, 255, 255, 255)).all(-1).any())  # its region's label, under
        _entries, images, _ids = poptracker.items(cat, found)
        self.assertIs(images[f"images/items/{copies[0]}.png"], found[copies[0]])
        cryonis = poptracker.code(cat.regional_rune("Cryonis", "Hebra"))
        self.assertNotIsInstance(images[f"images/items/{cryonis}.png"], bytes)  # no icon: its badge


class ReleaseIconTests(unittest.TestCase):
    def test_the_release_zip_is_made_then_fetched_once(self):
        with tempfile.TemporaryDirectory() as temp:
            source, player = Path(temp) / "source", Path(temp) / "player"
            (source / "Key Item").mkdir(parents=True)
            (source / "Key Item/Paraglider.png").write_bytes(b"glider")
            (source / "Magnesis.png").write_bytes(b"magnet")
            archive = Path(temp) / "tracker-icons.zip"
            missing = poptracker.package_icons(source, archive)
            self.assertNotIn("Paraglider", missing)
            self.assertIn("Cryonis", missing)
            url = archive.resolve().as_uri()
            self.assertTrue(poptracker.fetch_icons(player, url))
            self.assertFalse(poptracker.fetch_icons(player, url))       # once
            found = poptracker.game_icons(player)
            self.assertEqual((found["paraglider"], found["magnesis"]), (b"glider", b"magnet"))
            # An earlier version's folder (no keys.txt, an icon missing): fetched again.
            (player / "release" / poptracker.ICON_KEYS).unlink()
            (player / "release" / "Magnesis.png").unlink()
            self.assertTrue(poptracker.fetch_icons(player, url))
            self.assertEqual(poptracker.game_icons(player)["magnesis"], b"magnet")

    def test_an_archive_with_a_path_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "bad.zip"
            with zipfile.ZipFile(archive, "w") as bad:
                bad.writestr("../evil.png", b"x")
            with self.assertRaises(ValueError):
                poptracker.fetch_icons(Path(temp) / "player", archive.resolve().as_uri())
            self.assertFalse((Path(temp) / "player/release").exists())


UPDATE = poptracker.update_content()


@unittest.skipUnless(UPDATE is not None and (UPDATE / "Pack/Bootup.pack").is_file(), "update absent")
class InterfaceIconTests(unittest.TestCase):
    def test_every_interface_icon_is_in_the_game_and_decodes(self):
        found = poptracker.ui_icons(UPDATE)
        self.assertEqual(set(found), set(poptracker.UI_ICONS))
        heart = found["heart_container"]
        self.assertEqual(heart.shape, (48, 48, 4))
        # A white heart on nothing: transparent corners, an opaque white middle.
        self.assertEqual(heart[0, 0, 3], 0)
        self.assertTrue((heart[24, 24] == (255, 255, 255, 255)).all())
        # The Sensor in blue, the Sensor+ in green, where the white was.
        for key, tint in poptracker.UI_TINTS.items():
            drawn = {tuple(colour) for colour in found[key][found[key][..., 3] > 0][:, :3].tolist()}
            self.assertIn(tint, drawn)
            self.assertNotIn((255, 255, 255), drawn)

    def test_every_rune_icon_is_in_the_game_and_decodes(self):
        found = poptracker.stock_icons(UPDATE)
        self.assertEqual(set(found), set(poptracker.STOCK_ICONS))
        bomb = found["progressive_remote_bomb_2"]
        # Square, cut to what it draws (the inventory's margin gone), on nothing.
        self.assertEqual(bomb.shape[0], bomb.shape[1])
        self.assertLess(bomb.shape[0], 96)
        self.assertTrue(bomb[0, :, 3].any() or bomb[:, 0, 3].any())
        self.assertEqual(bomb[0, 0, 3], 0)
        # In colour: the bomb's blue, not a white mask.
        opaque = bomb[bomb[..., 3] == 255].astype(int)
        self.assertTrue((opaque[:, 2] > opaque[:, 0] + 100).any())

    def test_the_player_icons_come_first(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "Zora-armor.png").write_bytes(b"zora")
            found = {**poptracker.ui_icons(UPDATE), **poptracker.game_icons(Path(temp))}
            self.assertEqual(found["zora_set"], b"zora")
            self.assertIsInstance(found["flamebreaker_set"], type(found["heart_container"]))


class PositionTests(unittest.TestCase):
    def test_every_location_has_a_position(self):
        data = json.loads((ROOT / "data/location_positions.json").read_text(encoding="utf-8"))
        rows = (ROOT / "data/locations_master.csv").read_text(encoding="utf-8").splitlines()[1:]
        self.assertEqual(list(data), [row.split(",")[0] for row in rows])

    @unittest.skipUnless((positions.AOC / "Map/MainField/Static.smubin").is_file(), "DLC content absent")
    def test_the_positions_are_the_map_units(self):
        self.assertEqual(positions.encode(positions.build()),
                         (ROOT / "data/location_positions.json").read_text(encoding="utf-8"))


@unittest.skipUnless(BASE is not None and (BASE / maptex.FOLDER).is_dir(), "base game folder absent")
class MapTests(unittest.TestCase):
    def test_a_section_decodes_to_its_size(self):
        tile = maptex.decode((BASE / maptex.FOLDER / "MapTex2_E-4.sbmaptex").read_bytes())
        self.assertEqual(tile.shape, (200, 200, 3))
        self.assertGreater(tile.std(), 10)          # an image, not a blank


class RegionDrawingTests(unittest.TestCase):
    """tools/poptracker_regions.py on a map of three regions: West and East over
    Start, the bottom quarter."""

    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(1)
        image = rng.integers(40, 200, (200, 240, 3)).astype(np.uint8)

        def lookup(xs, ys):
            out = np.where(np.asarray(xs)[None, :] < 120, "West", "East").repeat(len(ys), 0).astype(object)
            out[np.asarray(ys) >= 150] = "Start"
            return out
        cls.drawn = regions.draw(image, lookup, (0, 0, 240, 200), ["West", "East"], "Start")

    def test_a_tile_has_its_frame_in_its_state_and_is_grey_without_its_map(self):
        tiles = self.drawn.tiles
        self.assertEqual(set(tiles), {(r, s) for r in ("West", "East") for s in regions.STATES} | {("Start", "lit")})
        width, height = regions.TILE
        for image in tiles.values():
            self.assertEqual(image.shape, (height, width, 4))
        red, green, blue = tiles["West", "lit"][height // 2, 0, :3].astype(int)
        self.assertGreater(green, red)
        red, green, blue = tiles["West", "cut"][height // 2, 0, :3].astype(int)
        self.assertGreater(red, green)
        self.assertGreater(green, blue)
        off = tiles["West", "off"]
        self.assertTrue((off[..., 0] == off[..., 1]).all() and (off[..., 1] == off[..., 2]).all())

    def test_the_pieces_lie_where_their_regions_do_on_the_mini_map(self):
        background = self.drawn.background
        self.assertEqual(background.shape, (round(regions.MINI_WIDTH * 200 / 240), regions.MINI_WIDTH, 4))
        west_left, west_top, west = self.drawn.pieces["West", "lit"]
        east_left, east_top, east = self.drawn.pieces["East", "lit"]
        self.assertEqual((west_left, west_top, east_top), (0, 0, 0))
        self.assertEqual(east_left, regions.MINI_WIDTH // 2)
        self.assertEqual(west.shape[1] + east.shape[1], regions.MINI_WIDTH)
        # Start is in the background, not in a piece (whose last row is partly covered).
        self.assertEqual(west.shape[0], -(-background.shape[0] * 150 // 200))
        for state in regions.STATES:
            _left, _top, piece = self.drawn.pieces["West", state]
            self.assertEqual(piece[piece.shape[0] // 2, piece.shape[1] // 2, 3], 255)

    def test_each_region_has_its_centre_inside_it_on_the_mini_map(self):
        width = regions.MINI_WIDTH
        height = self.drawn.background.shape[0]
        x, y = self.drawn.centres["West"]
        self.assertTrue(x < width // 2 and y < height * 150 // 200)
        x, y = self.drawn.centres["East"]
        self.assertTrue(x >= width // 2 and y < height * 150 // 200)
        x, y = self.drawn.centres["Start"]
        self.assertGreaterEqual(y, height * 150 // 200)

    def test_with_the_mini_map_the_regional_runes_lie_on_their_regions(self):
        cat = poptracker.catalog()
        order = poptracker.regional_regions()
        shape = self.drawn.background.shape
        centres = {region: (20 + 20 * (index % 14), 30 + 10 * index) for index, region in enumerate(order)}
        drawn = regions.Drawn({}, self.drawn.background, {(region, "lit"): (0, 0, self.drawn.background)
                                                          for region in cat.MAPS}, centres)
        canvas = poptracker.layouts(cat, drawn)["regional_runes"]
        self.assertEqual((canvas["type"], canvas["width"], canvas["height"]), ("canvas", shape[1], shape[0]))
        self.assertEqual(canvas["content"][0]["item"], "hyrule_regions")
        side = poptracker.RUNE_MARK
        for region in order:
            x, y = centres[region]
            marks = [mark for mark in canvas["content"][1:] if mark["item"] in
                     {poptracker.code(cat.regional_rune(rune, region)) for rune in cat.REGIONAL_RUNES}]
            self.assertEqual(len(marks), 4)
            for mark in marks:
                self.assertLessEqual(abs(mark["canvas_left"] + side / 2 - x), side)
                self.assertLessEqual(abs(mark["canvas_top"] + side / 2 - y), side)
                self.assertTrue(0 <= mark["canvas_left"] <= shape[1] - side and 0 <= mark["canvas_top"] <= shape[0] - side)
        magnet = np.zeros((20, 30, 4), np.uint8)
        magnet[5:15, 5:25] = (200, 40, 40, 255)
        marks = poptracker.regional_marks(cat, {"magnesis": magnet})
        hebra = marks[poptracker.code(cat.regional_rune("Magnesis", "Hebra"))]
        self.assertEqual(hebra.shape, (40, 40, 4))
        self.assertTrue((hebra[..., 0] == 200).any() and (hebra[..., :3] < 40).all(-1).any())  # icon, outline
        self.assertEqual(marks[poptracker.code(cat.regional_rune("Cryonis", "Hebra"))].shape, (32, 32, 4))  # disc

    def test_on_the_big_map_a_marker_stands_in_its_region_away_from_the_checks(self):
        where = np.where(np.arange(480)[None, :] < 240, "West", "East").repeat(400, 0).astype(object)
        rgb = np.full((400, 480, 3), 120, dtype=np.uint8)
        checks = [(120, 200), (360, 200)]
        markers = regions.on_map(rgb, where, ["West", "East"], checks, lambda text: poptracker.glyphs(text, 3, 2))
        self.assertEqual(set(markers), {"West", "East"})
        for region, (x, y) in markers.items():
            self.assertEqual(where[y, x], region)
            self.assertTrue(all(max(abs(x - cx), abs(y - cy)) >= regions.CLEARANCES[0] for cx, cy in checks))
        self.assertEqual(tuple(rgb[200, 240]), tuple(regions.LINE.astype(np.uint8)))   # the border

    def test_a_label_tile_frames_the_label(self):
        label = poptracker.icon("HEB", poptracker.MAP_COLOUR)
        tile = regions.label_tile(label, "cut")
        self.assertEqual(tile.shape[:2], regions.TILE[::-1])


@unittest.skipUnless(UPDATE is not None and (UPDATE / "Pack/Bootup.pack").is_file(), "update absent")
class TowerAreaTests(unittest.TestCase):
    def test_each_tower_stands_in_its_region(self):
        lookup = regions.tower_areas(UPDATE, poptracker.SCALE, maptex.ORIGIN)
        places = json.loads(poptracker.POSITIONS.read_text(encoding="utf-8"))
        for row in poptracker.catalog().LOCATIONS:
            if "Tower" in row["category"].split("|"):
                x, y = maptex.pixel(*places[row["name"]], poptracker.SCALE)
                self.assertEqual(lookup(np.array([x]), np.array([y]))[0, 0], row["region"], row["name"])



class LauncherStepTests(unittest.TestCase):
    """The pack each session keeps up to date in the data folder, one line a session."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = self.root / "PopTracker" / f"{poptracker.PACK_NAME}.zip"
        self.version = "v1"
        for name, value in (("PACK_FOLDER", self.root / "PopTracker"),
                            ("STAMP", self.root / "data/stamp.txt")):
            patcher = mock.patch.object(poptracker, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, kwargs in (("base_content", {"return_value": None}),
                             ("fetch_icons", {"return_value": False}),
                             ("stamp", {"side_effect": lambda content: self.version}),
                             ("build", {"side_effect": self.build})):
            patcher = mock.patch.object(poptracker, name, **kwargs)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def build(self, content, output):
        return self.build_file(), True

    def build_file(self):
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self.target.write_bytes(b"pack")
        return self.target

    def launch(self):
        said = []
        poptracker.ensure_pack(said.append)
        return said

    def test_the_first_pack_is_built_then_kept(self):
        said = self.launch()
        self.assertTrue(self.target.is_file())
        self.assertIn(f"PopTracker pack built: {self.target}", said)
        self.assertTrue(any("drag this file onto PopTracker's window" in line for line in said))
        said = self.launch()                                # the next session: one line, nothing built
        self.assertEqual(said, [f"PopTracker pack: up to date, not rebuilt ({self.target})"])
        self.assertEqual(self.build.call_count, 1)

    def test_an_out_of_date_pack_is_rebuilt(self):
        self.launch()
        self.version = "v2"
        said = self.launch()
        self.assertEqual(self.build.call_count, 2)
        self.assertIn(f"PopTracker pack rebuilt, it was out of date: {self.target}", said)
        self.assertTrue(any("again, to replace the one it has" in line for line in said))

    def test_a_map_not_read_is_built_again_at_the_next_session(self):
        # The game's drive disconnected while its map was read: a plain grid,
        # and a stamp that will not match once the game is back.
        self.base_content.return_value = Path("game")
        self.stamp.side_effect = lambda content: f"{self.version} {content}"
        self.build.side_effect = lambda content, output: (self.build_file(), False)
        said = self.launch()
        self.assertTrue(any("the base game could not be read in game" in line for line in said))
        self.build.side_effect = lambda content, output: (self.build_file(), True)   # the game is back
        said = self.launch()
        self.assertEqual(self.build.call_count, 2)
        self.assertIn(f"PopTracker pack rebuilt, it was out of date: {self.target}", said)

    def test_a_failure_is_one_line_and_never_stops_the_game(self):
        self.build.side_effect = OSError("disk full")
        said = self.launch()
        self.assertEqual(said[-1], "PopTracker pack: not built (disk full)")


if __name__ == "__main__":
    unittest.main()
