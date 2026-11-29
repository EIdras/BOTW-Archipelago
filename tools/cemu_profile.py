"""The isolated Cemu profile that play sessions run in.

    python tools/cemu_profile.py --cemu <Cemu.exe> [--user-data <Cemu user folder>]

Creating it copies, once, the Cemu executable, the BOTW update and DLC, the
BOTW saves and the accounts of an existing Cemu installation, found and checked
by tools/cemu_install.py, into cemu-validation/ of the data folder
(botw_client/paths.py): nothing links back to the installation, which is never
modified. An existing profile is never reset. The base game is not copied:
Cemu launches it where it is. The profile plays one version of the game
(botw_client/regions.py, recorded in isolation.json): --region switches it to
another, whose titles and saves it then copies too.

A play session (tools/play_session.py) then uses its own Cemu account
(PLAY_ACCOUNT), derived from the copied one (SOURCE_ACCOUNT), so that a new
game never overwrites the copied saves, the verified pack of its seed, and
copies of the graphic packs the installation runs (tools/player_packs.py:
read and copied at each session, never changed in the installation).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import posixpath
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from botw_client import regions  # noqa: E402
from botw_client.paths import DATA  # noqa: E402
from tools import cemu_install  # noqa: E402
from tools.cemu_install import CemuInstall  # noqa: E402

PROFILE = DATA / "cemu-validation"
PORTABLE = PROFILE / "portable"
SOURCE_ACCOUNT = 0x80000001     # the account copied from the Cemu installation
PLAY_ACCOUNT = 0x80000003       # the account of play sessions
ACCOUNTS = PORTABLE / "mlc01/usr/save/system/act"
PACK_PREFIX = "AP_Ledger_"
CONTROLLER = "controllerProfiles/controller0.xml"     # player 1's controller, set in Cemu's input settings
WINDOWS_EXECUTABLE = "Cemu.exe"     # also the one of the profiles made before isolation.json named it
# Where a Flatpak or a Snap keeps its Cemu: a sandbox whose memory the client cannot read.
SANDBOXES = ("/var/lib/flatpak/", "/.local/share/flatpak/", "/.var/app/", "/snap/")


def executable_name(source: Path, platform: str = sys.platform) -> str:
    """The name of Cemu's executable in the profile. Cemu finds its portable
    folder next to it, or next to the AppImage it runs from."""
    if platform == "win32":
        return WINDOWS_EXECUTABLE
    return "Cemu.AppImage" if source.suffix.lower() == ".appimage" else "Cemu"


def check_reachable(executable: Path, platform: str = sys.platform) -> None:
    """Refuse a sandboxed Linux Cemu: the client must read the memory of a Cemu it starts."""
    if platform != "win32" and any(part in Path(executable).resolve().as_posix() for part in SANDBOXES):
        raise ValueError(f"this Cemu runs in a Flatpak or Snap sandbox, which the client cannot reach: "
                         f"use Cemu's AppImage or its Linux zip instead ({executable})")


# What an AppImage's runtime gives the programs it starts, and so the ones they start.
APPIMAGE_VARIABLES = ("APPIMAGE", "APPDIR", "ARGV0", "OWD")


def _inside(entry: str, root: str) -> bool:
    entry, root = posixpath.normpath(entry), posixpath.normpath(root)
    return entry == root or entry.startswith(root.rstrip("/") + "/")


def cemu_environment(environ=os.environ, platform: str = sys.platform,
                     frozen_executable: str | None = None) -> dict[str, str] | None:
    """The environment to start Cemu with, or None for this process's own.

    Run from Archipelago's AppImage, Cemu would inherit Archipelago's libraries
    (its AppRun adds them to LD_LIBRARY_PATH; Archipelago clears that itself
    before it starts a program) and $APPIMAGE, next to which Cemu looks for its
    portable folder: a Cemu from the Linux zip would leave the profile for the
    player's own Cemu folders. The player's own LD_LIBRARY_PATH entries stay.
    """
    if platform == "win32":
        return None
    if frozen_executable is None and getattr(sys, "frozen", False):
        frozen_executable = sys.executable
    roots = [root for root in (environ.get("APPDIR"),
                               frozen_executable and posixpath.dirname(frozen_executable)) if root]
    paths = environ.get("LD_LIBRARY_PATH")
    kept = paths
    if paths is not None and roots:
        kept = ":".join(entry for entry in paths.split(":")
                        if entry and not any(_inside(entry, root) for root in roots))
    if kept == paths and not any(name in environ for name in APPIMAGE_VARIABLES):
        return None
    clean = {name: value for name, value in environ.items()
             if name not in APPIMAGE_VARIABLES and name != "LD_LIBRARY_PATH"}
    if kept:
        clean["LD_LIBRARY_PATH"] = kept
    return clean


def cemu_executable() -> Path:
    """Cemu's executable in the profile."""
    return PROFILE / _manifest().get("executable", WINDOWS_EXECUTABLE)


def create(executable: Path, install: CemuInstall | None = None, target: Path = PROFILE,
           platform: str = sys.platform) -> Path:
    """Copy what BOTW needs from a Cemu installation into a new profile."""
    target = target.resolve()
    if not target.is_relative_to(DATA.resolve()):
        raise ValueError(f"the profile must be inside the data folder: {DATA}")
    if target.exists():
        raise FileExistsError(f"the profile already exists; refusing to reset it: {target}")
    if not executable.is_file():
        raise FileNotFoundError(f"{'Cemu.exe' if platform == 'win32' else 'Cemu'} not found: {executable}")
    check_reachable(executable, platform)
    cemu_name = executable_name(executable, platform)
    install = install or cemu_install.detect(executable)
    mlc, user_data = install.mlc, install.user_data
    # The update and DLC wherever Cemu has them, the game's saves and the
    # accounts (the play account is derived from the first one) from mlc01.
    copies = {**_title_copies(install), mlc / "usr/save/system/act": "usr/save/system/act",
              mlc / "sys": "sys"}
    portable = target / "portable"
    portable.mkdir(parents=True)
    shutil.copy2(executable, target / cemu_name)
    if platform != "win32":     # copy2 keeps the mode: an AppImage downloaded without it still runs
        (target / cemu_name).chmod((target / cemu_name).stat().st_mode | 0o111)
    for name in ("resources", "gameProfiles"):
        if (executable.parent / name).is_dir():
            shutil.copytree(executable.parent / name, target / name)
    for source, name in copies.items():
        if source.exists():
            print(f"Copying {name}...", flush=True)
            shutil.copytree(source, portable / "mlc01" / name)
    for name in ("controllerProfiles",):
        if (user_data / name).exists():
            shutil.copytree(user_data / name, portable / name)
    write_settings(isolated_settings(user_data, portable), portable / "settings.xml")
    saves = mlc / "usr/save/00050000" / install.region.title
    manifest = {"schema": 1, "source_cemu": str(executable.resolve()),
                "source_user_data": str(user_data.resolve()), "game": str(install.game),
                "title": install.region.title, "executable": cemu_name,
                "source_save_hashes": {
                    path.relative_to(saves).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in sorted(saves.rglob("*")) if path.is_file()}}
    (target / "isolation.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Isolated Cemu profile ready: {target}")
    if not (portable / CONTROLLER).is_file():
        print("Your Cemu has no controller set up for player 1: when the game starts, set it in Cemu's "
              "Options > Input settings (the profile keeps it).")
    return target


def isolated_settings(user_data: Path, portable: Path) -> ET.ElementTree:
    """The installation's settings, keeping graphics and input preferences, but
    never pointing back to its saves nor loading its graphic packs."""
    settings = ET.parse(user_data / "settings.xml")
    config = settings.getroot()
    if config.find("mlc_path") is None:
        ET.SubElement(config, "mlc_path")
    config.find("mlc_path").text = (portable / "mlc01").as_posix()
    packs = config.find("GraphicPack")
    if packs is not None:
        packs.clear()
    return settings


def profile_settings() -> ET.ElementTree:
    """The profile's settings; when Cemu left them empty or broken (closed while
    saving them), made again from the installation's, as the profile was."""
    try:
        return ET.parse(PORTABLE / "settings.xml")
    except (OSError, ET.ParseError):
        pass
    print("The profile's Cemu settings are empty or unreadable: copying them again "
          "from your Cemu.", flush=True)
    try:
        return isolated_settings(source_user_data(), PORTABLE)
    except (OSError, ET.ParseError, KeyError) as error:
        raise RuntimeError(
            f"The profile's Cemu settings ({PORTABLE / 'settings.xml'}) are empty or unreadable, "
            f"and so are your Cemu's ({error}): open your Cemu once, close it, then play again."
        ) from error


def write_settings(settings: ET.ElementTree, path: Path) -> None:
    """Written beside, then put in place: a stop in between leaves the old file."""
    partial = path.with_name(path.name + ".partial")
    settings.write(partial, encoding="utf-8", xml_declaration=True)
    os.replace(partial, path)


def _title_copies(install: CemuInstall) -> dict[Path, str]:
    """What the profile copies of a version: its update, DLC and saves."""
    title = install.region.title
    return {install.update: f"usr/title/0005000e/{title}", install.dlc: f"usr/title/0005000c/{title}",
            install.mlc / f"usr/save/00050000/{title}": f"usr/save/00050000/{title}"}


def _manifest() -> dict:
    return json.loads((PROFILE / "isolation.json").read_text(encoding="utf-8"))


def region() -> regions.Region:
    """The version the profile plays (profiles made before it was recorded: EUR)."""
    try:
        title = _manifest().get("title", regions.EUR.title)
    except (OSError, ValueError):
        return regions.EUR
    return regions.by_title(title) or regions.EUR


def switch(install: CemuInstall) -> Path:
    """Play the version of `install` in the existing profile: its update, DLC
    and saves are copied in the first time (never over what is there)."""
    manifest = _manifest()
    for source, name in _title_copies(install).items():
        if source.exists() and not (PORTABLE / "mlc01" / name).exists():
            print(f"Copying {name}...", flush=True)
            shutil.copytree(source, PORTABLE / "mlc01" / name)
    manifest.update({"game": str(install.game), "title": install.region.title})
    (PROFILE / "isolation.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"The profile now plays the {install.region.name} version: {install.game}")
    return PROFILE


def source_user_data() -> Path:
    """The user folder of the Cemu the profile was copied from."""
    return Path(_manifest()["source_user_data"])


def game() -> Path:
    """What Cemu launches: the game found when the profile was made, else
    found again in the installation it was copied from."""
    manifest = _manifest()
    recorded = manifest.get("game")
    if recorded and Path(recorded).exists():
        return Path(recorded)
    return cemu_install.base_game(Path(manifest["source_user_data"]), region())


def update() -> Path:
    """The profile's copy of the update, which packs are built from."""
    return PORTABLE / "mlc01/usr/title/0005000e" / region().title


def base_content() -> Path | None:
    """The base game's content/ (the shrines' packs are the base game's, not the
    update's), when Cemu launches it as a folder (code/U-King.rpx); None for a
    .wua or .wud file, or without a profile."""
    try:
        launched = game()
    except (OSError, KeyError, ValueError, RuntimeError):
        return None
    content = launched.parent.parent / "content"
    if launched.name.lower() != "u-king.rpx" or not (content / "Pack").is_dir():
        return None
    return content


def saves() -> Path:
    """The game's saves in the profile, one folder per account."""
    return PORTABLE / "mlc01/usr/save/00050000" / region().title / "user"


def __getattr__(name: str):
    # SAVES follows the profile's version, which a switch changes.
    if name == "SAVES":
        return saves()
    raise AttributeError(name)


def console_language(settings: Path | None = None) -> str:
    """The game's language in the profile's Cemu, as its message archives name
    it: one the version has texts for, else, as the game, its English."""
    version = region()
    try:
        value = ET.parse(settings or PORTABLE / "settings.xml").getroot().findtext("console_language")
        return version.console.get(int(value), version.main)
    except (OSError, ET.ParseError, TypeError, ValueError):
        return version.main


def check_isolated() -> None:
    """The profile exists and no link leads out of it; Cemu is not running."""
    if not (PROFILE / "isolation.json").is_file():
        raise RuntimeError("No Cemu profile: run tools/cemu_profile.py")
    for path in (PROFILE, PORTABLE, PORTABLE / "settings.xml", PORTABLE / "mlc01",
                 PORTABLE / "mlc01/usr/save"):
        if (not path.resolve().is_relative_to(PROFILE.resolve()) or path.is_symlink()
                or path.is_junction()):
            raise RuntimeError(f"Profile path not isolated: {path}")
    if cemu_running():
        raise RuntimeError("Close Cemu before preparing a session "
                           "(no process is stopped automatically).")


def cemu_running() -> bool:
    """A Cemu runs, whichever installation it comes from."""
    if sys.platform != "win32":
        from tools.cemu.linuxmem import cemu_pids
        return bool(cemu_pids())
    running = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-Process Cemu -ErrorAction SilentlyContinue "
                              "| Select-Object -ExpandProperty Id"],
                             capture_output=True, text=True, check=False,
                             # No console flashing up when a window asks (the launcher's).
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return bool(running.stdout.strip())


def play_account_dat(source_account: str) -> str:
    """account.dat of the play account, derived from the copied one."""
    lines = source_account.splitlines()
    fields = dict(line.split("=", 1) for line in lines[1:] if "=" in line)
    if fields.get("PersistentId") != f"{SOURCE_ACCOUNT:08x}":
        raise ValueError("unexpected copied account")
    suffix = f"{PLAY_ACCOUNT & 0xFFFFFF:06x}"
    out = []
    for line in lines:
        key = line.split("=", 1)[0]
        if key == "PersistentId":
            line = f"PersistentId={PLAY_ACCOUNT:08x}"
        elif key == "TransferableIdBase":
            line = f"TransferableIdBase={fields[key][:-6]}{suffix}"
        elif key == "Uuid":
            line = f"Uuid={fields[key][:-6]}{suffix}"
        out.append(line)
    return "\n".join(out) + "\n"


def ensure_play_account() -> dict:
    """Create the play account in the profile if it is absent."""
    folder = ACCOUNTS / f"{PLAY_ACCOUNT:08x}"
    target = folder / "account.dat"
    if not target.resolve().is_relative_to(PROFILE.resolve()):
        raise RuntimeError("play account outside the profile")
    created = False
    if not target.is_file():
        raw = (ACCOUNTS / f"{SOURCE_ACCOUNT:08x}" / "account.dat").read_bytes()
        folder.mkdir(parents=True, exist_ok=True)
        text = play_account_dat(raw.decode("utf-8").replace("\r\n", "\n"))
        if b"\r\n" in raw:          # keep Cemu's own line endings
            text = text.replace("\n", "\r\n")
        target.write_bytes(text.encode("utf-8"))
        created = True
    return {"account": f"{PLAY_ACCOUNT:08x}", "created": created,
            "account_dat_sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def prune_packs(folder: Path, keep: str) -> list[str]:
    """Remove the copies of other seed packs (PACK_PREFIX) from `folder`, all
    but `keep`: a copy is made at each new pack and Cemu lists every one
    (seen: 166 of them, 22 GB). One still in use (a Cemu open on it) stays.
    The packs themselves are not touched. Returns the names removed."""
    removed = []
    for copy in sorted(folder.glob(PACK_PREFIX + "*")):
        if copy.name == keep or not copy.is_dir():
            continue
        try:
            shutil.rmtree(copy)
        except OSError:
            continue
        removed.append(copy.name)
    return removed


def prepare_play(pack: Path) -> Path:
    """Install a verified seed pack as the profile's only graphic pack, on the
    play account (a session then adds the player's, tools/player_packs.py).
    Returns the portable folder Cemu runs from."""
    from tools.build_pack_from_source import verify_pack
    check_isolated()
    manifest = verify_pack(pack)
    if "patch_apInject.asm" not in manifest["native_files"]:
        raise RuntimeError("the pack lacks the base injection")
    settings = profile_settings()
    root = settings.getroot()
    if root.find("mlc_path") is None:
        ET.SubElement(root, "mlc_path")
    root.find("mlc_path").text = (PORTABLE / "mlc01").as_posix()
    account = root.find("Account")
    if account is None:
        account = ET.SubElement(root, "Account")
    persistent = account.find("PersistentId")
    if persistent is None:
        persistent = ET.SubElement(account, "PersistentId")
    persistent.text = str(PLAY_ACCOUNT)
    packs = root.find("GraphicPack")
    if packs is None:
        packs = ET.SubElement(root, "GraphicPack")
    kept = kept_presets(packs, manifest["seed_binding"])
    packs.clear()
    destination = PORTABLE / "graphicPacks" / (PACK_PREFIX + pack.name)
    prune_packs(destination.parent, destination.name)
    if not destination.exists():
        shutil.copytree(pack, destination)
    # An installed copy is checked like the pack itself: any change refuses it.
    verify_pack(destination, manifest["seed_binding"])
    ET.SubElement(packs, "Entry", filename=f"graphicPacks/{destination.name}/rules.txt").extend(kept)
    write_settings(settings, PORTABLE / "settings.xml")
    return PORTABLE


def kept_presets(packs: ET.Element, binding: dict) -> list[ET.Element]:
    """The presets chosen in Cemu for a pack of the same seed (the Cutscenes mode,
    botw_patch/cutscene_skip.py): a session, or a rebuild, keeps them."""
    kept = []
    for entry in packs:
        folder = Path(entry.get("filename") or "").parent
        if folder.parent.as_posix() != "graphicPacks" or not folder.name.startswith(PACK_PREFIX):
            continue
        try:
            manifest = json.loads((PORTABLE / folder / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if manifest.get("seed_binding") == binding:
            kept += entry.findall("Preset")
    return kept


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cemu", type=Path, required=True, help="Cemu.exe of the installation")
    parser.add_argument("--user-data", type=Path,
                        help="Cemu's user folder (the one holding settings.xml), when it is not found")
    parser.add_argument("--output", type=Path, default=PROFILE)
    parser.add_argument("--region", choices=[r.key for r in regions.REGIONS],
                        help="the version to play, when Cemu has several; with a profile, switch it to it")
    arguments = parser.parse_args()
    try:
        found = cemu_install.detect(arguments.cemu, arguments.user_data,
                                    region=regions.by_key(arguments.region) if arguments.region else None)
    except cemu_install.CemuInstallError as exc:
        raise SystemExit(str(exc))
    if arguments.region and arguments.output == PROFILE and (PROFILE / "isolation.json").is_file():
        switch(found)
    else:
        create(arguments.cemu, found, arguments.output)
