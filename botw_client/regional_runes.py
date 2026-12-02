"""regional_runes: which runes the game's gate refuses where Link is.

A regional rune ("Magnesis (Hebra)", the world's REGIONAL_RUNES) makes its rune work in
its region only. The client reads Link's region in the MainField (region_border.Areas,
each area named after its tower, the Great Plateau's too) and writes the gate's mask
(botw_patch/regional_runes.py: bit N refuses rune N) from the runes received for it. In
a shrine or a Divine Beast, out of the MainField, the last region stands: the logic puts
them in the region of their entrance. The region is kept with the client's state, so
that a client started in a shrine knows it.
"""
from __future__ import annotations

# The gate's N of each rune's item: both bombs for Remote Bomb. The camera (5), the
# motorcycle (6) and amiibo (7) are never refused.
RUNE_BITS = {"Magnesis": (2,), "Progressive Remote Bomb": (0, 1), "Progressive Stasis": (3,), "Cryonis": (4,)}
REFUSABLE = sum(1 << bit for bits in RUNE_BITS.values() for bit in bits)


def regional_items(item_map: dict[str, dict]) -> dict[str, tuple[str, str]]:
    """{item: (its rune's item, its region)} of the regional runes of the item map."""
    return {name: (entry["delivery"]["rune"], entry["delivery"]["region"])
            for name, entry in item_map.items() if entry.get("delivery", {}).get("kind") == "regional_rune"}


def allowed(received, region: str | None, item_map: dict[str, dict]) -> list[str]:
    """The regional items received for `region`, in RUNE_BITS' order: the runes that work there."""
    found = {rune: name for name, (rune, where) in regional_items(item_map).items()
             if where == region and name in set(received)}
    return [found[rune] for rune in RUNE_BITS if rune in found]


def mask(received, region: str | None, item_map: dict[str, dict]) -> int:
    """The gate's mask: every rune but those received for `region` (all, without a region)."""
    works = {regional_items(item_map)[name][0] for name in allowed(received, region, item_map)}
    return REFUSABLE & ~sum(1 << bit for rune in works for bit in RUNE_BITS[rune])


def line(region: str, names: list[str]) -> str:
    """The journal's line on entering a region: the runes that work there."""
    runes = ", ".join(name.rsplit(" (", 1)[0] for name in names)
    return f"{{1}}{region}{{/}}: {runes or 'no rune works here'}"
