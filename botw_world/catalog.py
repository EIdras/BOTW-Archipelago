"""Explicit, append-only IDs and the logic, independent of AP imports."""
import csv
import json
from importlib.resources import files

GAME = "Breath of the Wild"
# The project's version, written into each seed's slot data for the client to compare.
WORLD_VERSION = json.loads(files(__package__).joinpath("archipelago.json").read_text(encoding="utf-8"))["world_version"]
LOCATIONS = json.loads(files(__package__).joinpath("data/locations.json").read_text(encoding="utf-8"))
ITEMS = json.loads(files(__package__).joinpath("data/items.json").read_text(encoding="utf-8"))
# The chests of Hyrule's surface, of the base game's shrines and of the Divine
# Beasts, with chest_sanity (data/chests.json, from tools/chest_locations.py): a
# location's id is CHEST_ID_BASE plus the chest's number, the one
# botw_patch/chests.py gives the item inside it. A chest inside a shrine or a
# Divine Beast names that location (its "dungeon").
CHEST_ID_BASE = 10000
# A chest's requirement that stands for every shrine cleared (tools/chest_locations.py).
ALL_SHRINES = "All Shrines"
CHESTS = [{**row, "id": CHEST_ID_BASE + row["number"], "category": "Chest"} for row in json.loads(
    files(__package__).joinpath("data/chests.json").read_text(encoding="utf-8"))]
# The Master Mode chests, with master_mode on chest_sanity (data/master_chests.json, the
# same tool): numbered after the others, each on the platform of an Octorok balloon.
MASTER_CHESTS = [{**row, "id": CHEST_ID_BASE + row["number"], "category": "Chest"} for row in json.loads(
    files(__package__).joinpath("data/master_chests.json").read_text(encoding="utf-8"))]
# Locations seeds of an earlier version have and no seed has now (data/retired_locations.json):
# chests nobody can reach. Their names keep their ids and the client sends them as found.
RETIRED_LOCATIONS = json.loads(files(__package__).joinpath("data/retired_locations.json").read_text(encoding="utf-8"))
# The Koroks, with korok_sanity (data/koroks.json, from tools/korok_locations.py):
# a location's id is KOROK_ID_BASE plus the Korok's number.
KOROK_ID_BASE = 20000
KOROKS = [{**row, "id": KOROK_ID_BASE + row["number"], "category": "Korok"} for row in json.loads(
    files(__package__).joinpath("data/koroks.json").read_text(encoding="utf-8"))]
# The side and shrine quests, with side_quest_sanity and shrine_quest_sanity (data/quests.json, from
# tools/quest_locations.py): a location's id is QUEST_ID_BASE plus the quest's number. A shrine quest
# names the shrine it raises (its "shrine"), whose logic it takes.
QUEST_ID_BASE = 30000
QUESTS = [{**row, "id": QUEST_ID_BASE + row["number"], "category": "Quest"} for row in json.loads(
    files(__package__).joinpath("data/quests.json").read_text(encoding="utf-8"))]
# The items a side quest asks for that are no progression otherwise (My Hero's Master Sword): with
# side_quest_sanity, progression.
SIDE_QUEST_ITEMS = frozenset(name for row in QUESTS if row["kind"] == "Side" for name in row["requires"])
# The Goddess Statues' offerings, with spirit_orbs on statue_checks: offering k, the k-th
# trade of four Spirit Orbs at any statue, is location OFFERING_ID_BASE + k, made once
# Npc_Goddess_UtuwaSum, which each trade raises by four, reaches 4k (botw_client/locations.py).
OFFERING_ID_BASE = 40000
ORBS_PER_TRADE = 4
OFFERINGS = [{"name": f"Goddess Statue - Offering {k}", "id": OFFERING_ID_BASE + k, "number": k,
              "region": "Great Plateau", "category": "Offering"} for k in range(1, 31)]
# The field bosses whose defeat the game saves, with boss_sanity (data/bosses.json, from
# tools/boss_locations.py): a location's id is BOSS_ID_BASE plus the boss's number.
BOSS_ID_BASE = 50000
BOSSES = [{**row, "id": BOSS_ID_BASE + row["number"], "category": "Boss"} for row in json.loads(
    files(__package__).joinpath("data/bosses.json").read_text(encoding="utf-8"))]
RUNES = ("Magnesis", "Progressive Remote Bomb", "Progressive Stasis", "Cryonis")
TRAPS = tuple(row["name"] for row in ITEMS if row.get("trap"))
# What reaching each location takes in the game (data/logic.csv, one row each):
# the climate to cross, the runes its shrine cannot be done without, and any
# other item or event.
LOGIC = {row["location"]: row for row in csv.DictReader(
    files(__package__).joinpath("data/logic.csv").read_text(encoding="utf-8").splitlines())}
# What a climate the game does not let the player through asks for: every group
# must be met, by one of its items. Only the volcano's heart burns Link within
# seconds; cold and desert heat are crossed with food and elixirs, found everywhere.
CLIMATES = {
    "none": (),
    "heat": (("Flamebreaker Set",),),                   # Death Mountain's burning zone
}
GOAL_LOCATION = "Defeat Calamity Ganon"
# The triforce goal's and the sanctum's item, as many as triforce_pieces_extra says.
TRIFORCE_PIECE = "Triforce Piece"
# The weapons of the filler: a group by its weight, then one of its weapons.
# Its level orders the weapons through the game (the weapon_order option):
# 1 first, 5 last; 0, the jokes, stay wherever the fill put them.
WEAPONS = {
    "medium": (20, 1, ("Soldier's Broadsword", "Soldier's Claymore", "Soldier's Spear", "Soldier's Bow",
                       "Soldier's Shield", "Zora Sword", "Gerudo Scimitar", "Gerudo Spear",
                       "Eightfold Blade", "Silver Bow")),
    "solid": (25, 2, ("Knight's Broadsword", "Knight's Claymore", "Knight's Bow", "Knight's Shield",
                      "Royal Broadsword", "Royal Claymore", "Royal Halberd", "Royal Bow", "Royal Shield")),
    "elemental": (20, 2, ("Flameblade", "Frostblade", "Thunderblade", "Great Flameblade",
                          "Great Frostblade", "Great Thunderblade", "Flamespear", "Frostspear",
                          "Thunderspear", "Fire Rod", "Ice Rod", "Lightning Rod", "Meteor Rod",
                          "Blizzard Rod", "Thunderstorm Rod")),
    # Strong, but they break fast.
    "fragile": (10, 3, ("Royal Guard's Sword", "Royal Guard's Claymore", "Royal Guard's Spear",
                        "Royal Guard's Bow", "Royal Guard's Shield", "Dragonbone Boko Bat",
                        "Dragonbone Moblin Club")),
    "ancient": (10, 3, ("Ancient Short Sword", "Ancient Bladesaw", "Ancient Spear", "Ancient Bow",
                        "Ancient Shield", "Guardian Sword++", "Ancient Battle Axe++", "Guardian Spear++",
                        "Guardian Shield++")),
    "mighty_lynel": (5, 3, ("Mighty Lynel Sword", "Mighty Lynel Crusher", "Mighty Lynel Spear",
                            "Mighty Lynel Bow", "Mighty Lynel Shield")),
    "savage_lynel": (5, 4, ("Savage Lynel Sword", "Savage Lynel Crusher", "Savage Lynel Spear",
                            "Savage Lynel Bow", "Savage Lynel Shield")),
    "special": (5, 3, ("Korok Leaf", "Giant Boomerang", "Sea-Breeze Boomerang", "Duplex Bow",
                       "Phrenic Bow", "Demon Carver", "Windcleaver", "Stone Smasher", "Torch",
                       "Moonlight Scimitar")),
    # The amiibo's: rare, and useful items.
    "treasure": (4, 5, ("Biggoron's Sword", "Fierce Deity Sword", "Sword of the Six Sages",
                        "Goddess Sword", "Sword", "Twilight Bow", "Hero's Shield")),
    "joke": (4, 0, ("Soup Ladle", "Boat Oar", "Farming Hoe", "Wooden Mop", "Tree Branch", "Pot Lid")),
}
WEAPON_LEVELS = {name: level for _weight, level, names in WEAPONS.values() for name in names}
# The generated filler, one draw per slot the other items leave: a family by
# its weight, then one of its items by theirs (smaller sums of rupees more often,
# a weapon by its group's weight).
FILLER = {
    "arrows": (30, {"10 Arrows": 1, "10 Fire Arrows": 1, "10 Ice Arrows": 1, "10 Shock Arrows": 1,
                    "10 Bomb Arrows": 1, "5 Ancient Arrows": 1}),
    "elixirs": (25, {name: 1 for name in (
        "Hasty Elixir", "Electro Elixir", "Tough Elixir", "Hearty Elixir", "Fireproof Elixir",
        "Chilly Elixir", "Spicy Elixir", "Mighty Elixir", "Sneaky Elixir", "Energizing Elixir",
        "Enduring Elixir", "Fairy Tonic")}),
    "weapons": (25, {name: weight / len(names) for weight, _level, names in WEAPONS.values()
                     for name in names}),
    "gems": (10, {name: 1 for name in ("Diamond", "Ruby", "Sapphire", "Topaz", "Opal", "Amber")}),
    "rupees": (10, {"Blue Rupee": 30, "Red Rupee": 35, "Purple Rupee": 20, "Silver Rupee": 10,
                    "Gold Rupee": 5}),
}
# extra_filler: the same families a little lighter, 20 Bomb Arrows among the arrows, and two more:
# what upgrades armor at the Great Fairies (the dragons' parts, the Lynels', the Guardians' and the
# Luminous Stone), and hearty and mighty food, raw or cooked.
EXTRA_FILLER = {
    "arrows": (25, {**FILLER["arrows"][1], "20 Bomb Arrows": 0.5}),
    "elixirs": (20, FILLER["elixirs"][1]),
    "weapons": (22, FILLER["weapons"][1]),
    "gems": (8, FILLER["gems"][1]),
    "rupees": (9, FILLER["rupees"][1]),
    "materials": (9, {name: 1 for name in (
        "Farosh's Scale", "Farosh's Claw", "Shard of Farosh's Fang", "Shard of Farosh's Horn",
        "Dinraal's Scale", "Dinraal's Claw", "Shard of Dinraal's Fang", "Shard of Dinraal's Horn",
        "Naydra's Scale", "Naydra's Claw", "Shard of Naydra's Fang", "Shard of Naydra's Horn",
        "Lynel Horn", "Lynel Hoof", "Lynel Guts", "Ancient Screw", "Ancient Spring", "Ancient Gear",
        "Ancient Shaft", "Luminous Stone")}),
    "food": (7, {name: 1 for name in (
        "Hearty Durian", "Big Hearty Truffle", "Mighty Bananas", "Silent Princess",
        "Hearty Simmered Fruit", "Hearty Mushroom Skewer", "Mighty Simmered Fruit")}),
}
PLATEAU_RUNES = {name: row["runes"] for name, row in LOGIC.items()
                 if name in ("Oman Au Shrine", "Ja Baij Shrine", "Owa Daim Shrine", "Keh Namut Shrine")}
# The map of each region but the Great Plateau, an item: {region: item}. A tower
# reveals the area of the game's map named after it (tools/map_regions.py); with
# tower_maps on region_keys, a region's locations are in logic once its map is in.
MAPS = {row["name"][:-len(" Map")]: row["name"] for row in ITEMS if "Map" in row.get("category", ())}
# The regions sanity_regions chooses among: those of the chests and the Koroks (the 15 of the towers'
# areas; Hyrule Castle's chests are in Central's).
SANITY_REGIONS = tuple(sorted({row["region"] for row in [*CHESTS, *MASTER_CHESTS, *KOROKS]}))
# The kinds of places chest_areas chooses among (the chests' area, tools/chest_locations.py).
CHEST_AREAS = ("Overworld", "Towns", "Hyrule Castle", "Shrines", "Divine Beasts")
# Regions whose locations need no map: the Plateau, where the game starts, and
# Hyrule Castle (Ganon), which the sanctum's own options gate.
MAPLESS_REGIONS = frozenset({"Great Plateau", "Hyrule Castle"})
# The maps an early_map of "gentle" draws from: the regions the game itself
# leads to first, from the Plateau to Kakariko, Hateno and Lake Hylia.
GENTLE_REGIONS = ("Dueling Peaks", "Hateno", "Lake", "Faron")
# Where two regions touch on the game's map, and the border's length in world
# units (data/region_borders.json, from tools/map_regions.py). With region_lock,
# the logic enters a region from its neighbours.
BORDERS = json.loads(files(__package__).joinpath("data/region_borders.json").read_text(encoding="utf-8"))
# The borders of the game's map the logic does not cross, and why. Where only one
# way is hard, the easy one opens nothing the region's other borders do not.
CLOSED_BORDERS = {
    frozenset({"Akkala", "Woodland"}): "a line of stray cells of Akkala's area on the Woodland-Eldin border, "
                                       "outside the playable area",
    frozenset({"Gerudo", "Tabantha"}): "mostly outside the playable area, across a deep ravine: no way the game leads",
    frozenset({"Central", "Gerudo"}): "Central to Gerudo means climbing the whole ravine under the Gerudo Highlands",
    frozenset({"Hebra", "Ridgeland"}): "Ridgeland to Hebra takes a glide over a chasm, then a climb that wants "
                                       "more stamina than the logic counts",
}
OPEN_BORDERS = tuple(tuple(row["regions"]) for row in BORDERS if frozenset(row["regions"]) not in CLOSED_BORDERS)
# {region: its neighbours}, across the open borders.
NEIGHBOURS = {name: frozenset(other for pair in OPEN_BORDERS if name in pair for other in pair if other != name)
              for name in sorted({name for pair in OPEN_BORDERS for name in pair})}
# The shrine whose travel point a region's map opens with map_travel_points: one
# near where the region begins, open from the start: its terminal is the plain
# one, not the one of the shrines a quest raises (Kam Urog, Sheem Dagoze...), and
# the game lets a program write its flags (IsProgramWritable: not Jee Noh's Location_).
# Not a shrine held in ice either (Kuh Takkar: the warp pushed Link out of the ice).
TRAVEL_SHRINES = {
    "Akkala": "Ze Kasho Shrine", "Central": "Kaam Ya'tak Shrine", "Dueling Peaks": "Bosh Kala Shrine",
    "Eldin": "Tah Muhl Shrine", "Faron": "Shoda Sah Shrine", "Gerudo": "Kema Kosassa Shrine",
    "Hateno": "Myahm Agana Shrine", "Hebra": "Rin Oyaa Shrine", "Lake": "Ya Naga Shrine",
    "Lanayru": "Kaya Wan Shrine", "Ridgeland": "Mogg Latan Shrine", "Tabantha": "Tena Ko'sah Shrine",
    "Wasteland": "Kay Noh Shrine", "Woodland": "Monya Toma Shrine",
}
# The flag a travel shrine's terminal sets once activated, with Open_ and Location_
# of the shrine: its actor and HashId in the map's units, as the client opens it.
TRAVEL_TERMINALS = {shrine: f"MainField_DgnObj_EntranceTerminal_A_01_{hash_id}" for shrine, hash_id in {
    "Ze Kasho Shrine": 4290992176, "Kaam Ya'tak Shrine": 2263739210, "Bosh Kala Shrine": 2462652737,
    "Tah Muhl Shrine": 1379190536, "Shoda Sah Shrine": 1797433301, "Kema Kosassa Shrine": 1913096172,
    "Myahm Agana Shrine": 4206609530, "Rin Oyaa Shrine": 2536831938, "Ya Naga Shrine": 2041042482,
    "Kaya Wan Shrine": 2501247945, "Mogg Latan Shrine": 742860559, "Tena Ko'sah Shrine": 3614581704,
    "Kay Noh Shrine": 3305154705, "Monya Toma Shrine": 3304413740,
}.items()}
# A region inside another's area, entered from it: Ganon's sanctum stands in Central's.
INNER_REGIONS = {"Hyrule Castle": "Central"}
# regional_runes: each rune an item per region of the towers' areas and the Plateau
# (SANITY_REGIONS), which works in that region only: {rune of RUNES: its regional name}.
REGIONAL_RUNES = {"Magnesis": "Magnesis", "Progressive Remote Bomb": "Remote Bomb",
                  "Progressive Stasis": "Stasis", "Cryonis": "Cryonis"}
# Purah's upgrades, which then work wherever their rune does: {progressive rune: upgrade}.
RUNE_UPGRADES = {"Progressive Remote Bomb": "Remote Bomb+", "Progressive Stasis": "Stasis+"}


def regional_rune(rune: str, region: str) -> str:
    """The item of rune (one of RUNES) that works in a location's region; a shrine's
    or a Divine Beast's is its entrance's, the sanctum's Central's."""
    region = INNER_REGIONS.get(region, region)
    return f"{REGIONAL_RUNES[rune]} ({region})"


def categories(row: dict) -> set[str]:
    """Exact categories of a row. The CSV stores them as one "|"-separated
    string: a substring test would make "Divine Beast Heart" a Divine Beast."""
    return {name for name in row["category"].split("|") if name}


def requirements(row: dict) -> tuple[tuple[tuple[str, ...], int], ...]:
    """What reaching a location takes: groups that must all be met, each by one
    of its items, `count` times. Outside the Great Plateau, the Paraglider; then
    its row of data/logic.csv. In its runes and extra, "|" separates what is all
    needed and "/" the ways of which one is enough ("Magnesis/Stasis"). A player
    may always do more than the logic asks (elixirs instead of armour): the logic
    only promises what it can rely on. A chest's are in its row of data/chests.json:
    the heat of its place and what the map says it takes, each of its requires
    one group ("/" again between ways: "Cryonis/Magnesis"); a chest inside a
    shrine or a Divine Beast has that location's row, with every rune (which one a
    side chest takes, no data tells), or the runes of its own row (what players
    found a few take). A Korok's, a side quest's and a boss's are in its
    row of data/koroks.json, data/quests.json or data/bosses.json, as a chest's of the surface (a quest's may
    name events: a Divine Beast freed, a shrine cleared); a shrine quest has its
    shrine's row, and a boss a Champion's Ballad trial creates its song's."""
    groups = [] if row["region"] == "Great Plateau" else [(("Paraglider",), 1)]
    if surface(row):
        groups += [(names, 1) for names in CLIMATES["heat" if row["heat"] else "none"]]
        shrines = [loc["name"] for loc in LOCATIONS if "Shrine" in categories(loc)]
        return tuple(groups + [((f"Cleared - {shrine}",), 1) for name in row["requires"] if name == ALL_SHRINES
                               for shrine in shrines]
                     + [(tuple(name.split("/")), 1) for name in row["requires"] if name != ALL_SHRINES])
    logic = {**LOGIC[row["dungeon"]], "runes": row.get("runes", "all")} if row["category"] == "Chest" \
        else LOGIC[row["shrine"]] if row["category"] == "Quest" \
        else LOGIC[row["ballad"]] if row["category"] == "Boss" else LOGIC[row["name"]]
    groups += [(names, 1) for names in CLIMATES[logic["climate"]]]
    runes = logic["runes"]
    groups += [(tuple(group.split("/")), 1) for group in
               (RUNES if runes == "all" else () if runes in ("", "none") else runes.split("|"))]
    for item in filter(None, logic["extra"].split("|")):
        names, _, count = item.partition(":")
        if names not in MAPS.values():          # maps: map_keys()
            groups.append((tuple(names.split("/")), int(count or 1)))
    return tuple(groups)


def map_keys(row: dict, towers: bool = False) -> tuple[str, ...]:
    """The maps a location asks for when the maps are region keys: its region's,
    but for the mapless regions and, unless `towers` (towers_need_maps), a tower,
    then any its logic.csv extra names (a quest that goes through another region),
    or a side quest's "maps"."""
    own = () if row["region"] in MAPLESS_REGIONS or "Tower" in categories(row) and not towers \
        else (MAPS[row["region"]],)
    if surface(row):
        return own + tuple(name for name in row.get("maps", ()) if name not in own)
    extra = tuple(name for name in LOGIC[row.get("dungeon") or row.get("shrine") or row.get("ballad")
                                         or row["name"]]["extra"].split("|")
                  if name in MAPS.values())
    return own + tuple(name for name in extra if name not in own)


def surface(row: dict) -> bool:
    """Whether a location's logic is read at its place (a chest of the surface, a
    Korok, a side quest, a boss but a Ballad trial's), not in a location's row of data/logic.csv."""
    return row["category"] in ("Chest", "Korok", "Quest", "Boss") and not row.get("dungeon") \
        and not row.get("shrine") and not row.get("ballad")


def required_names(row: dict) -> set[str]:
    """Every name a surface row's requires holds, each of its ways ("/")."""
    return {name for entry in row["requires"] for name in entry.split("/")}


def known_runes(runes: str) -> bool:
    """A runes cell of data/logic.csv: none, all, or runes ("|": all of them, "/": either)."""
    return runes in ("", "none", "all") or set(runes.replace("/", "|").split("|")) <= set(RUNES)


def required_items(row: dict) -> set[str]:
    """Every item or event named by a location's requirements."""
    return {name for names, _ in requirements(row) for name in names}


def _check_logic() -> None:
    """Every location has a valid row: a typo in data/logic.csv fails at load."""
    names = {row["name"] for row in LOCATIONS}
    if set(LOGIC) != names:
        raise ValueError(f"data/logic.csv rows differ from the locations: "
                         f"{sorted(set(LOGIC) ^ names)[:5]}")
    items = {row["name"] for row in ITEMS}
    events = {f"Freed - {row['name']}" for row in LOCATIONS if "Divine Beast" in categories(row)}
    regions = {row["region"] for row in LOCATIONS}
    if set(MAPS) != regions - MAPLESS_REGIONS:
        raise ValueError(f"the maps differ from the regions: {sorted(set(MAPS) ^ (regions - MAPLESS_REGIONS))}")
    areas = regions - set(INNER_REGIONS)
    if {name for row in BORDERS for name in row["regions"]} != areas or not set(INNER_REGIONS.values()) <= areas:
        raise ValueError("data/region_borders.json and INNER_REGIONS differ from the regions")
    if not set(CLOSED_BORDERS) <= {frozenset(row["regions"]) for row in BORDERS}:
        raise ValueError("a closed border is not a border of data/region_borders.json")
    shrines = {row["name"]: row for row in LOCATIONS if "Shrine" in categories(row)}
    if set(TRAVEL_SHRINES) != set(MAPS) or any(
            name not in shrines or shrines[name]["region"] != region for region, name in TRAVEL_SHRINES.items()):
        raise ValueError("TRAVEL_SHRINES names a shrine of each map's region")
    for row in LOCATIONS:
        logic = LOGIC[row["name"]]
        if logic["region"] != row["region"]:
            raise ValueError(f"{row['name']}: data/logic.csv says {logic['region']}, the locations {row['region']}")
        if logic["climate"] not in CLIMATES:
            raise ValueError(f"{row['name']}: unknown climate {logic['climate']!r}")
        if not known_runes(logic["runes"]):
            raise ValueError(f"{row['name']}: unknown runes {logic['runes']!r}")
        unknown = required_items(row) - items - events
        if unknown:
            raise ValueError(f"{row['name']}: unknown requirement {sorted(unknown)}")


def _check_weapons() -> None:
    """WEAPONS names exactly the items of the Weapon category."""
    weapons = {row["name"] for row in ITEMS if "Weapon" in row.get("category", ())}
    if set(WEAPON_LEVELS) != weapons or sum(len(names) for _, _, names in WEAPONS.values()) != len(weapons):
        raise ValueError(f"WEAPONS differs from the Weapon items: {sorted(set(WEAPON_LEVELS) ^ weapons)[:5]}")


def _check_chests() -> None:
    """Chest rows: unique names and ids above the other locations', known regions,
    shrines and Divine Beasts, and requirements among the items, the Divine Beasts
    freed and every shrine cleared; the Master Mode chests' too."""
    every = CHESTS + MASTER_CHESTS
    names, ids = {row["name"] for row in every}, {row["id"] for row in every}
    if len(names) != len(every) or len(ids) != len(every) or names & {row["name"] for row in LOCATIONS}:
        raise ValueError("chest names or ids are not unique")
    if min(ids) <= max(row["id"] for row in LOCATIONS):
        raise ValueError("chest ids overlap the other locations'")
    regions = {row["region"] for row in LOCATIONS}
    known = {*(row["name"] for row in ITEMS), ALL_SHRINES,
             *(f"Freed - {row['name']}" for row in LOCATIONS if "Divine Beast" in categories(row))}
    for row in every:
        inside = [row[key] for key in ("dungeon", "sent_with") if row.get(key) is not None]
        if row["region"] not in regions or not required_names(row) <= known or not set(inside) <= set(LOGIC) \
                or "runes" in row and not (row.get("dungeon") and known_runes(row["runes"])):
            raise ValueError(f"{row['name']}: unknown region, shrine, Divine Beast, requirement or runes")


def _check_koroks() -> None:
    """Korok rows: unique names, of no other location, ids above the chests',
    known regions, and requirements among the items."""
    names, ids = {row["name"] for row in KOROKS}, {row["id"] for row in KOROKS}
    if len(names) != len(KOROKS) or len(ids) != len(KOROKS) \
            or names & {row["name"] for row in [*LOCATIONS, *CHESTS, *MASTER_CHESTS]}:
        raise ValueError("Korok names or ids are not unique")
    if min(ids) <= max(row["id"] for row in CHESTS + MASTER_CHESTS):
        raise ValueError("Korok ids overlap the chests'")
    regions, known = {row["region"] for row in LOCATIONS}, {row["name"] for row in ITEMS}
    for row in KOROKS:
        if row["region"] not in regions or not required_names(row) <= known:
            raise ValueError(f"{row['name']}: unknown region or requirement")


def _check_quests() -> None:
    """Quest rows: unique names, of no other location, ids above the Koroks',
    known regions, requirements (items, Divine Beasts freed, shrines cleared) and
    maps, and a shrine quest in its shrine's region."""
    names, ids = {row["name"] for row in QUESTS}, {row["id"] for row in QUESTS}
    if len(names) != len(QUESTS) or len(ids) != len(QUESTS) \
            or names & {row["name"] for row in [*LOCATIONS, *CHESTS, *MASTER_CHESTS, *KOROKS]}:
        raise ValueError("Quest names or ids are not unique")
    if min(ids) <= max(row["id"] for row in KOROKS):
        raise ValueError("Quest ids overlap the Koroks'")
    shrines = {row["name"]: row["region"] for row in LOCATIONS if "Shrine" in categories(row)}
    regions = {row["region"] for row in LOCATIONS}
    known = {*(row["name"] for row in ITEMS), *(f"Cleared - {name}" for name in shrines),
             *(f"Freed - {row['name']}" for row in LOCATIONS if "Divine Beast" in categories(row))}
    for row in QUESTS:
        if row["region"] not in regions or not required_names(row) <= known \
                or not set(row["maps"]) <= set(MAPS.values()) - {MAPS.get(row["region"])} \
                or row["kind"] not in ("Side", "Shrine") or (row["kind"] == "Shrine") != ("shrine" in row) \
                or "shrine" in row and shrines.get(row["shrine"]) != row["region"]:
            raise ValueError(f"{row['name']}: unknown region, kind, shrine or requirement")


def _check_bosses() -> None:
    """Boss rows: unique names, of no other location, ids above the offerings', known regions, and
    a Ballad trial's boss in its song's region."""
    names, ids = {row["name"] for row in BOSSES}, {row["id"] for row in BOSSES}
    if len(names) != len(BOSSES) or len(ids) != len(BOSSES) \
            or names & {row["name"] for row in [*LOCATIONS, *CHESTS, *MASTER_CHESTS, *KOROKS, *QUESTS, *OFFERINGS]}:
        raise ValueError("Boss names or ids are not unique")
    if min(ids) <= max(row["id"] for row in OFFERINGS):
        raise ValueError("Boss ids overlap the offerings'")
    regions = {row["region"] for row in LOCATIONS}
    songs = {row["name"]: row["region"] for row in LOCATIONS if "Champions' Ballad" in categories(row)}
    for row in BOSSES:
        if row["region"] not in regions or row["requires"] \
                or "ballad" in row and songs.get(row["ballad"]) != row["region"]:
            raise ValueError(f"{row['name']}: unknown region or song, or a requirement")



def _check_regional_runes() -> None:
    """Every rune has an item in each region a location may be in, and nothing more."""
    names = {row["name"] for row in ITEMS if "Regional Rune" in row.get("category", ())}
    regions = {row["region"] for row in [*LOCATIONS, *CHESTS, *MASTER_CHESTS, *KOROKS, *QUESTS, *BOSSES]}
    if names != {regional_rune(rune, region) for rune in RUNES for region in regions}             or not set(RUNE_UPGRADES.values()) <= {row["name"] for row in ITEMS}:
        raise ValueError("the regional runes are not one per rune and region")


_check_logic()
_check_regional_runes()
_check_weapons()
_check_chests()
_check_koroks()
_check_quests()
_check_bosses()
