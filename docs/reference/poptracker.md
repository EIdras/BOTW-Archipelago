# PopTracker pack

[PopTracker](https://github.com/black-sliver/PopTracker) shows the map of Hyrule with every location of the world,
colored by what the items received allow, and follows the multiworld by itself: its "AP" button connects to the room
with the slot's name, then items received and locations checked appear as they happen.

## Building and installing

The pack is built on the player's machine, never shipped: its map is the game's own, assembled from the player's base
game, so that no file of the game is in the repository.

- The pack is written to `PACK_FOLDER`, `<data>/poptracker`: the data folder, so that every installed version keeps
  the same pack up to date (the launcher's Settings shows it). The player installs it in PopTracker by hand (dragging
  the zip onto its window): finding PopTracker's packs folder depends on too much (a portable PopTracker, Documents
  moved to OneDrive...).
- The first pack is built when the player asks, in the launcher's **Settings** (not everyone uses PopTracker).
  Then, before each session, the launcher says in one line where it stands (`ensure_pack`): up to date, rebuilt
  because what it is made of changed (the stamp, `<data>/poptracker/stamp.txt`), or not built and why. A failure
  never blocks the game.
- By hand: `venv\Scripts\python tools\build_poptracker.py` (`--content <base game content>`, `--output <folder>`).

## What it is made of

- **The map** (`tools/maptex.py`): the base game's `UI/MapTex/MainField`, one Yaz0 BFRES a section (Z, A..K by 0..9,
  1000 world units each; the MainField spans x -6000..6000, z -5000..5000). Each holds one Wii U texture: BC1
  (`0x431`), tile mode 4, addressed as `tools/bitemico.py` does (for 64-bit blocks, the micro-tile order is
  x0 y0 x1 x2 y1 y2, checked on the map's roads). The layer `MapTex1` (560 px a section), averaged down to 400 px,
  gives a 4800 x 4000 map: twice the detail of `MapTex2` (200 px), every size in map pixels doubled (`ZOOM`). A
  section's variants (`_0`, `_16`...) are other states of the place; the plain name is used. Without a base game
  folder (a `.wud`/`.wua` game, or a NUS one: `title.tmd` and encrypted `.app` files), the map is a plain grid; so it is when the map cannot be read (its drive
  disconnected), and the stamp is then the one of no game, so that the next session builds it again.
- **The regions panel** (`tools/poptracker_regions.py`), the maps' place in the tracker: one mini-map of Hyrule made
  of a piece a region (a `canvas`, each piece cut to its region, transparent around it); without the game's map, and
  in the broadcast view, a tile a region laid out as Hyrule (the Great Plateau's always lit). Each is drawn from the game's map and the
  tower areas of the update's `Ecosystem/MapTower.sbeco` (`tools/map_regions.py`), in three states: the map not
  received (grey), received but its region out of reach with `region_lock` (amber, hatched), the region reached (the
  game's colours under a touch of green; a tile framed green or amber). A tile and a piece are `composite_toggle`s of
  the map (left: a click marks it by hand) and its `<map>_reached` toggle, which `botw_update_regions` keeps
  (`scripts/logic.lua`): the map received and, with
  `region_lock`, the region reached as the logic counts it. The watches of `scripts/init.lua` and the slot data only
  mark the panel stale; a frame handler updates it. Written from inside an item's change, a `<map>_reached` would
  reach its composite before the map, and the composite would write the map back off. Without the game's map or its update, the tiles are
  labels and there is no mini-map.
- **The regions on the big map** (`regions_on_map`, `poptracker_regions.on_map`): from the same tower areas, the
  regions' borders and names are drawn into `images/map.png`, and each region a gold ring, deep inside it and away
  from the checks' squares. In each ring, a marker, a large diamond, a location of no check
  (`locations/regions.json`): red its map not received, yellow received but the region out of reach with
  `region_lock`. Green would read as a check in logic: once the region is open, `botw_update_regions` checks its
  marker (grey, as a location done), the Great Plateau's from the start. The markers are hidden
  (`botw_regions_shown`) when the slot data's `tower_maps` is vanilla. Without the update, neither is drawn.
- **Link on the map** (`link_marks`, `scripts/uat.lua`): the pack's variant has the `uat` flag, and PopTracker reads
  the variables of the client's UAT server (`botw_client/uat.py`): `region`, `x`, `z` (whole units, MainField) and
  `heading` (degrees, 0 up the map). PopTracker draws a location as a shape, never an image, in its player's colors,
  and moves none: Link's mark is one location of no check (`locations/link.json`) with a diamond in each 100 m cell
  of the map, each shown only in its cell (`restrict_visibility_rules` and `force_invisibility_rules` on two hidden
  counters, `link_row` and `link_col`, that the script sets). A single `{}` section keeps it one blue; the script adds
  a white glow (PopTracker 0.32). The "Follow" toggle frames the region Link enters (`Zoom` and `Pan` UI hints,
  PopTracker 0.34; the views, `REGION_VIEWS` of `scripts/view.lua`, fit each region's tower area), never a move
  inside it.
- **Universal Tracker's map** (`botw_world/tracker.py`, the world's `tracker_world`): its Map tab reads this pack,
  found where the launcher writes it or asked for once (`botw_options.ut_pack_path` in `host.yaml`): the map, the
  locations' places, the items' icons; what is in logic is the world's. Link reaches it through the room's data
  storage, `botw_link_<team>_<slot>`, written by the client at most every 2 s, when he moved 50 m, turned 22.5° or
  changed region. His mark is the game map's own arrow (`Nt_MapPlayerIconNew_00^s` and its shadow, from the
  update's `Layout/Common.sblarc`), turned in 16 images, `images/link/NN.png`; the heading is the third column of
  the player actor's matrix. Universal Tracker draws only squares, which grow with the map as it zooms.
- **Positions** (`data/location_positions.json`, built by `tools/build_location_positions.py` from the DLC's map
  units, checked by a test): shrines and towers from their `LocationMarker`, a rune terminal at its plateau shrine,
  a Divine Beast and its heart at the beast's marker during its quest, the Great Fairies at their fountain, Beedle at
  his NPC, a stall at its merchant, the Master Sword at its pedestal, Purah's upgrades at her lab, a song of the
  Champions' Ballad at its Divine Beast's marker, Ganon at Hyrule Castle. A quest (`tools/quest_locations.py`) at its village's or stable's marker, with the
  place's other quests, or at its giver when the Adventure Log names only an area, whose name the map may put
  far from it. One square on the map can hold several
  locations: a stable's two Beedle items, a stall's, a beast and its heart, a plateau shrine and its terminal,
  Purah's three upgrades. Chests or Koroks within 10 world units of each other share one mark too, named after
  them all (`merged_marks`): none hides another. The Goddess Statue's offerings (`spirit_orbs` on `statue_checks`) share one small mark
  at the Temple of Time's statue (`OFFERINGS_MARK`), shown once connected to a seed that has them: any statue
  takes an offering (one flow, one counter), the mark stands at the one the logic counts on. Their rule is the
  world's, 4×k Spirit Orbs received, and one shrine cleared (the tracker's count, as the statue asks).
- **Logic**: `botw_world/catalog.requirements`, the world's own, generated into `scripts/data.lua`; a location is
  reachable when each of its groups is met by one of its items; a heart container, with the slot data's `spirit_orbs`
  on `vanilla_statues`, is four Spirit Orbs received (their counter, next to the shrines cleared). An event "Freed -
  Divine Beast X" counts as the world
  counts it, the beast reachable (its own groups), not checked: a heart container is picked up before the beast's
  control unit. The region maps (`catalog.map_keys`, `MAP_KEYS` in `data.lua`) are an optional rule in brackets,
  `[$botw_maps|<id>]`: when the slot data's `tower_maps` is `region_keys` (2) and a map is missing, the location is a
  sequence break (yellow), possible but out of logic; a tower asks for its region's map (`TOWER_MAPS`) only with the
  slot data's `towers_need_maps`. With the slot data's `region_lock`, a rule out of brackets,
  `$botw_regions|<id>`, asks too for the regions a location needs to reach: out of them, it is out of reach (red),
  since the client sends Link back from a closed region. The regions (`REGION_KEYS`: its own, a tower's and Ganon's
  too, and those of its maps) are reached as the world's region graph does: from the Great Plateau with the Paraglider, a region is reached once its
  map is received and it borders a reached one across the seed's open borders (slot data `region_borders`); Hyrule
  Castle with Central. With the slot data's `map_travel_points` too, a map opens a travel point in its region: the
  region is reached by its map alone, with the Paraglider. Ganon's square follows the sanctum's requirements of the
  slot data (none unless the goal is ganon), which count, as the game's gate does, the Divine Beasts freed and the shrines cleared: their squares,
  checked by Archipelago or by hand. Ganon is no
  AP location: his square is checked when the server's status of the slot (`_read_client_status_<team>_<slot>`, read
  and watched) says the goal is reached. Once a slot is released (on its goal, with the room's default), every
  location is checked: the whole map is grey.
- **Items**: the items that matter for the logic or the player. The game draws no icon of most of them (the
  inventory renders them from their models), so each image comes from the first of:
  1. the player's own icons, PNG, in `<data>/poptracker/icons` (`--icons`, subfolders too), found by name
     (`ICON_NAMES`: "Zora-armor.png" is the Zora Set's, "Climber-bandanna.png" the second piece of the climbing gear;
     a possessive "'s" is ignored, a "+" icon is the second stage of an upgraded rune or power; near ones where a wiki has none:
     the full stamina wheel "Energizing5", the Champions' Ballad emblems);
  2. the game's own interface icons (`tools/uitex.py`, `UI_ICONS`), from the update's `Pack/Bootup.pack` >
     `Layout/Common.sblarc`: the HUD's heart and stamina wheel, the sensor, the four Divine Beasts, the inventory's
     tab icons (sword, bow, shield, armour; the pouch upgrades take the first three), the map's horse for Epona, the
     effect icons its armour shows (fire, swimming, shock, cold, heat, climbing, noise, attack, ancient), the map's
     icons (shrine, tower, stable, store, castle) for the squares. Most
     are masks the game colours: they come out white. A progressive piece gets its number, an upgrade a "+";
     the sensor alone comes only from here, its HUD icon with every wave lit, in blue, then the Sensor+'s, which has
     its own "+", in green (`UI_TINTS`). Over them, under the player's: the inventory's own icons of the runes
     (`UI/StockItem`, `tools/bitemico.py`, `STOCK_ICONS`), in colour and cut to what they draw, the only source of
     the "+" of Remote Bomb and Stasis, and of Stasis itself (the wikis' is not square, and PopTracker stretches it);
  3. a label drawn by the builder, in the same style.

  The game draws no image of most items, and only stand-ins of the others (an armour's effect, an inventory tab,
  white masks): the icons of every item of the grid (`RELEASE_ICONS`, 50) are published apart from the code: `tracker-icons.zip`, the file attached to the GitHub release
  `tracker-icons` (Nintendo's images, never committed). The launcher, when it builds the pack, and the command by
  hand fetch it into `<data>/poptracker/icons/release` when some are missing, and again when an earlier version
  fetched it (`keys.txt` names the icons that version knew) (`fetch_icons`: PNG files only, no paths, 4 MB at most;
  the client's TLS roots, Windows' and certifi's, as a new Windows lacks GitHub's); offline, the game's stand-ins
  and the labels stay. The maintainer makes it from a folder of icons: `tools/build_poptracker.py --icons <folder> --package-icons
  tracker-icons.zip`. Removing that file withdraws the images without touching the code or its history.

  Wii U BFLIM: the image, then a 0x28-byte footer (`FLIM`, `imag`: size, format, a byte with the tile mode in its low
  5 bits and the swizzle in its high 3); formats A8, LA8 (luminance first), RGBA8, BC1, BC3, BC4, BC5; tile modes 2
  and 4, the pitch being AddrLib's alignment (the footer has none). The icons are never in the repository. Fillers
  and traps are not shown.
- **Shops and stalls**: shown only when the connected seed has them (its missing and checked locations).
- **Static parts**: `tools/poptracker/scripts/` (`init.lua`, `logic.lua`, `autotracking/archipelago.lua`).

`tests/test_poptracker.py` checks the pack's files; its Lua was also run against a fake PopTracker (an Archipelago
session, then what the logic answers).
