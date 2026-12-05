# Trackers

[Setup](setup_en.md) · [In the game](ingame_en.md) · [Options](en_Breath%20of%20the%20Wild.md) · [Hosting](hosting_en.md) ·
**Trackers** · [Mods](mods_en.md) · [Troubleshooting](troubleshooting_en.md)

Two trackers follow a Breath of the Wild game: [PopTracker](#poptracker), a map of Hyrule, and
[Universal Tracker](#universal-tracker), a list and a map in Archipelago's own client.

<!-- ![The PopTracker pack](../../docs/images/poptracker.png) -->

## PopTracker

[PopTracker](https://github.com/black-sliver/PopTracker) shows a map of Hyrule with every location of your seed,
colored by what your items let you reach. It connects to the Archipelago room by itself: the items you receive and
the locations you check appear as you play, with nothing to click.

There is no pack to download: the launcher builds it from your own copy of the game, and you install it in
PopTracker yourself.

### Setting it up

1. **Install PopTracker**, version 0.26.2 or later, from its
   [releases page](https://github.com/black-sliver/PopTracker/releases) (on Windows, the `win64` zip: unzip it
   anywhere; on Linux, its `x86_64.AppImage`, made executable with `chmod +x`).
2. **Build the pack**: in the launcher, **Settings** > **PopTracker pack** > **Build the pack** (a few seconds,
   once the game profile is made). The card then shows where the pack is, `botw_archipelago.zip`, and
   **Open its folder** opens it.
3. **Install the pack**: open PopTracker and drag `botw_archipelago.zip` onto its window. (You can also copy it into
   PopTracker's `packs` folder.)

<!-- ![The PopTracker pack in the launcher's Settings](../../docs/images/launcher-settings.png) -->

You do this once. Each session then checks the pack before Cemu starts, and builds it again when what it is made
of changed (an update of BOTW Archipelago, your icons, your game); its log says where the pack stands:

| The session's log says | What it means |
|---|---|
| `PopTracker pack: up to date, not rebuilt (...)` | Nothing to do: the pack is the latest. |
| `PopTracker pack rebuilt, it was out of date: ...` | Drag the new file onto PopTracker again. |
| `PopTracker pack: not built (...)` | Something went wrong, the reason is in brackets; the game starts all the same. |

### Connecting to the room

1. Open PopTracker and click **Load** (the folder icon at the top left).
2. Choose **Breath of the Wild Archipelago**, variant **Map tracker**.
3. Click **AP** in the top bar and enter:
   - the room's address, as the room's page shows it (`archipelago.gg:38281`);
   - your slot name, as in your YAML;
   - the room's password, or nothing.

The tracker then fills in by itself: the items you already have, the locations already checked, and the seed's
options (which locations exist, whether region maps are needed, what Ganon asks for). The same pack serves every
seed of a version: next time, load it and click **AP** again.

### Reading the map

Each square is a place on the map; hover it to see its locations, click it to see them in a list.

| Color | Meaning |
|---|---|
| Green | Reachable with your items |
| Red | Not reachable yet (with `region_lock`, also a location in a region not reached: the game sends you back) |
| Yellow | Possible, but out of logic (a region's map is missing) |
| Grey | Already checked |

A square holding several locations (a stable's two Beedle items, a plateau shrine and its terminal) can show more
than one color. Shops and stalls only appear when your seed has them. With `korok_sanity`, the Koroks your seed
drew are small diamonds, and with `chest_sanity` the chests are small squares; the chests inside a shrine or a
Divine Beast share one square beside it. With `side_quest_sanity` or `shrine_quest_sanity`, the quests are
squares where they are given, those of one village or stable together, beside its other squares. With
`spirit_orbs` on `statue_checks`, the offerings share one square at the Temple of Time's Goddess Statue:
any Goddess Statue takes them, and the square stands at the one the logic counts on, which asks for a shrine
cleared first. With `boss_sanity`, the bosses are red diamonds, a little larger than the Koroks'. They appear
once the tracker is connected to the room. The buttons of "Shown on
the map", on the left, hide or show each kind: shrines, towers, shops and stalls, the others (the offerings with
them), Koroks, chests, chests of the shrines and Divine Beasts, quests, bosses, and
the regions' diamonds. Once your slot has reached its goal and is
released, every location is checked and the whole map turns grey.

While you play from the BOTW Archipelago window, two more buttons follow Link. **Show Link** shows where he is: a blue
diamond with a white glow, on the 100 m square he stands in (in a shrine, where he went in). **Follow region** frames each
region he enters on the map (PopTracker 0.34 or later); the map stays where it is while he walks inside a region.

### The items panel

The panel next to the map shows the items that matter for the logic (runes, Paraglider, armor, Divine Beasts
freed, shrines cleared...), and a few that it does not need but you may want to follow: Master Cycle Zero, the
Travel Medallion, Epona, the Korok Mask and the pouch upgrades (with `progressive_horse`, Epona's button shows
the horse received: the Giant Horse in black, the White Horse in white, then Epona, each with its mane; the
fourth lights the Master Cycle Zero). A bright icon is an item you have; a number is how
many you have (a progressive item, a pouch upgrade, the Spirit Orbs received: with `spirit_orbs` on
`vanilla_statues`, the logic counts four as a heart container).

### The regions panel

The region maps have a panel of their own: a small map of Hyrule cut into its regions. A region stays grey until its map is received, then shows the
game's own colours. With `region_lock`, a region whose map is received but that is not reached yet is amber and
hatched. The Great Plateau is always lit. A left click marks a map by hand. When the map is a plain grid (see
below), the panel is one plain label per region instead.

With `regional_runes`, the panel's "Regional runes" tab holds a button for each rune in each region. On the
mini-map, each region shows its four runes, as the game's map shows them under its tower: a rune's icon, or a
disc of its colour with no icons added (Magnesis red, Remote Bomb blue, Stasis yellow, Cryonis cyan). Without the
game's map, a grid of the regions' labels. A copy received lights its button and the rune's own in the items,
and a location asks for the copy of its region.

The big map shows the regions too: their borders, their names, and a large diamond in a gold ring in each. Red,
its map is not received; yellow, with `region_lock` only, its map is received but the region is not reached yet;
grey, the region is open, as a location done (the Great Plateau always is). The diamonds are not locations of the
seed. There are none when the towers reveal the maps (`tower_maps: vanilla`).

Everything is updated from the room; you never need to click anything. Without a connection, you can still mark
items and locations by hand with the mouse.

### Icons

The map and part of the icons (hearts, stamina, Divine Beasts, shrines...) are drawn from your own game. The
launcher downloads the rest once, when it builds the pack, from the `tracker-icons` release of this project.
Without an internet connection, those items show the game's white stand-ins or a text label instead, which work
just as well.

You can also use your own icons: put PNG files named after the items (`Paraglider.png`, `Zora Armor.png`...;
subfolders are fine) in `%LOCALAPPDATA%\BOTW Archipelago\poptracker\icons` on Windows,
`~/.local/share/BOTW Archipelago/poptracker/icons` on Linux (the data folder's `poptracker` folder, when you moved it
in **Storage**). The next session rebuilds the pack with them.

### Troubleshooting

- **No pack to drag.** Build it in **Settings** > **PopTracker pack**; when it fails, the launcher says why.
- **PopTracker still shows the old pack.** Drag the new `botw_archipelago.zip` onto its window again, then load the
  pack.
- **The map is a plain grid.** The session's log says why. Either your game is a `.wud` or `.wua` file, or a folder of `title.tmd` and `.app` files (the map
  is drawn from a game installed as a folder, with `code`, `content` and `meta`), or the drive holding it was not
  connected while the pack was built: plug it back, and the next session builds the map again. The tracker works
  all the same.
- **Nothing updates.** Click **AP** again and check the address and the slot name. The room's address changes
  when it restarts on archipelago.gg: take the new one from the room's page.
- **A location is red but you could get it.** The tracker follows the world's logic, which can be stricter than
  the game. You can do it anyway: it is checked all the same.

## Universal Tracker

[Universal Tracker](https://github.com/FarisTheAncient/Archipelago/releases) lists, in Archipelago's own client, what
your items let you reach.

1. Install Universal Tracker, and put `botw.apworld` in your Archipelago installation's `custom_worlds` folder
   (on Linux, `~/.local/share/Archipelago/worlds`).
2. Connect it to the room with your slot name. It needs no YAML: it reads the seed's options from the room.

`/explain <location>` says what a location still asks for. A location out of logic but possible (a region's map
missing) shows as "glitched".

With Universal Tracker 0.3.8 or later, its **Map** tab shows the PopTracker pack's map of Hyrule: your seed's
locations colored by the world's logic, your items and maps beside it, and Link as an arrow facing where he faces,
updated every few seconds while you play. It takes the map from the pack the launcher builds (Settings > PopTracker
pack); the first time, if it cannot find it, it asks for `botw_archipelago.zip`. Universal Tracker draws every
location as a square, which grows with the map as you zoom in.

---

Next: [Mods](mods_en.md).
