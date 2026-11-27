"""Each seed's own Breath of the Wild game.

The play profile has one Cemu account for every seed (cemu_profile.PLAY_ACCOUNT),
and the game keeps one game per account (and a Master Mode one beside it): a new
game for one seed would overwrite another's. So a session puts its seed's saves
in the account before Cemu starts (take) and stores them back in the seed's
folder once Cemu closes (put_back), under play-seeds/<seed>/saves/<title>/. A
seed played for the first time starts on an empty account. The game's settings
(option.sav) stay in the account for every seed.

The account's holder is written in the profile, one file per version of the
game, with the hashes of the saves stored. The next session's start then knows
what the account holds, even after a session whose window closed before Cemu
(still "playing": its saves are stored then). Saves no seed holds go to the
seed launched, after a copy in the profile's save-backups/: saves written in
by hand or by a tool, or those of the versions before this one, shared by
every seed (they are the seed's whose last session left exactly them, when
one did). The client still refuses a save started for another seed
(APSeedToken).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

SHARED = frozenset({"option.sav"})      # the game's settings, kept for every seed
STORE = "saves"                         # in the seed's folder, one folder per title


@dataclass(frozen=True)
class Account:
    live: Path          # the play account's saves for one version of the game
    title: str          # that version's title id (101c9400...)
    holder_file: Path   # who the saves in `live` belong to
    backups: Path       # copies of the saves no seed held


def of_profile() -> Account:
    from tools import cemu_profile as profile
    title = profile.region().title
    return Account(profile.saves() / f"{profile.PLAY_ACCOUNT:08x}", title,
                   profile.PROFILE / f"play-saves-{title}.json", profile.PROFILE / "save-backups")


def tree_hashes(folder: Path) -> dict[str, str]:
    if not folder.is_dir():
        return {}
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob("*")) if path.is_file()}


def store_of(account: Account, seed: Path) -> Path:
    return seed / STORE / account.title


def take(account: Account, seed: Path) -> dict:
    """Put the saves of `seed` (a folder of play-seeds/) in the play account,
    the saves it held stored first with their seed; what was done."""
    holder = _read_holder(account)
    live = _game(tree_hashes(account.live))
    report: dict = {"seed": seed.name, "title": account.title}
    if holder and holder.get("state") == "loading":
        name, stored = None, True                 # a load that did not finish: loaded again
    elif holder and holder.get("state") == "playing":
        name, stored = holder["seed"], False      # its session ended without storing them
    elif holder and live == holder.get("hashes"):
        name, stored = holder["seed"], True       # stored (or deleted with its seed since)
    elif not live:
        name, stored = None, True
    else:
        name = None if holder else last_session_holder(seed.parent, live)
        stored = False
        if name is None:
            report["backup"] = str(_backup(account, seed))
            report["adopted"] = True
            name = seed.name
    if name != seed.name:
        if name is not None and not stored:
            report["put_away"] = name
            where = _store(account, seed.parent / name)
            if where != store_of(account, seed.parent / name):
                report["put_away_backup"] = str(where)     # its seed was deleted
            _write_holder(account, {"seed": name, "state": "stored", "hashes": live})
        # Until the load is done, the account holds part of a game.
        _write_holder(account, {"seed": seed.name, "state": "loading"})
        _load(account, seed)
        report["event"] = "loaded" if store_of(account, seed).is_dir() else "new"
    else:
        report["event"] = "kept"
    _write_holder(account, {"seed": seed.name, "state": "playing"})
    return report


def put_back(account: Account, seed: Path) -> dict:
    """Store the play account's saves in `seed`'s folder, once Cemu is closed."""
    _store(account, seed)
    hashes = _game(tree_hashes(account.live))
    _write_holder(account, {"seed": seed.name, "state": "stored", "hashes": hashes})
    return {"stored": seed.name, "files": len(hashes)}


def last_session_holder(seeds: Path, live: dict[str, str]) -> str | None:
    """The seed whose last session left the account exactly as it is, if one
    seed's did (the account of the versions before, shared by every seed)."""
    found = []
    for folder in sorted(seeds.iterdir()) if seeds.is_dir() else ():
        for session in sorted((folder / "sessions").glob("*"), reverse=True):
            try:
                after = json.loads((session / "session.json").read_text(encoding="utf-8"))["play_saves_after"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if _game(after) == live:
                found.append(folder.name)
            break
    return found[0] if len(found) == 1 else None


def _game(hashes: dict[str, str]) -> dict[str, str]:
    """The hashes of the game's files, without the settings every seed shares."""
    return {name: value for name, value in hashes.items() if name.split("/")[0] not in SHARED}


def _read_holder(account: Account) -> dict | None:
    try:
        holder = json.loads(account.holder_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return holder if isinstance(holder, dict) and isinstance(holder.get("seed"), str) else None


def _write_holder(account: Account, holder: dict) -> None:
    account.holder_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = account.holder_file.with_name(account.holder_file.name + ".new")
    temporary.write_text(json.dumps(holder, indent=1) + "\n", encoding="utf-8")
    temporary.replace(account.holder_file)


def _game_entries(folder: Path) -> list[Path]:
    return [entry for entry in sorted(folder.iterdir()) if entry.name not in SHARED] if folder.is_dir() else []


def _copy_game(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for entry in _game_entries(source):
        if entry.is_dir():
            shutil.copytree(entry, destination / entry.name)
        else:
            shutil.copy2(entry, destination / entry.name)


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _store(account: Account, seed: Path) -> Path:
    """The account's game into the seed's folder, in place of the one there
    (kept as .old until the new one is in place); into the backups when the
    seed was deleted. Where it went."""
    if not seed.is_dir():
        return _backup(account, seed)
    destination = store_of(account, seed)
    temporary, old = (destination.with_name(destination.name + suffix) for suffix in (".new", ".old"))
    _remove(temporary)
    _copy_game(account.live, temporary)
    if destination.is_dir():
        _remove(old)
        destination.rename(old)
    temporary.rename(destination)
    _remove(old)
    return destination


def _load(account: Account, seed: Path) -> None:
    """The account emptied of its game, then given the seed's, if it has one."""
    for entry in _game_entries(account.live):
        _remove(entry)
    source = store_of(account, seed)
    if not source.is_dir():
        source = source.with_name(source.name + ".old")   # a store stopped before its rename
    if source.is_dir():
        _copy_game(source, account.live)


def _backup(account: Account, seed: Path) -> Path:
    """A copy of the account's game, and of the seed's own saves its own would
    replace, in the backups."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    destination = account.backups / f"{stamp}-{account.title}-{seed.name}"
    _copy_game(account.live, destination / "account")
    if store_of(account, seed).is_dir():
        _copy_game(store_of(account, seed), destination / "seed")
    return destination
