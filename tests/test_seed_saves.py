import inspect
import json
import tempfile
import unittest
from pathlib import Path

from tools import seed_saves
from tools.seed_saves import Account, put_back, store_of, take, tree_hashes


class SeedSavesTests(unittest.TestCase):
    """Each seed plays its own game in the one play account."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.folder)
        self.seeds = self.folder / "play-seeds"
        self.account = Account(self.folder / "user/80000003", "101c9400",
                               self.folder / "play-saves-101c9400.json", self.folder / "save-backups")
        self.account.live.mkdir(parents=True)
        (self.account.live / "option.sav").write_bytes(b"settings")

    def seed(self, name: str) -> Path:
        folder = self.seeds / name
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def play(self, slot: str, content: bytes) -> None:
        """The game saves in a slot of the live account."""
        (self.account.live / slot).mkdir(exist_ok=True)
        (self.account.live / slot / "game_data.sav").write_bytes(content)

    def game(self) -> dict:
        return {name: (self.account.live / name).read_bytes()
                for name in tree_hashes(self.account.live) if name != "option.sav"}

    def session(self, seed: Path, *saves: tuple[str, bytes]) -> dict:
        report = take(self.account, seed)
        for slot, content in saves:
            self.play(slot, content)
        put_back(self.account, seed)
        return report

    def test_a_new_seed_starts_on_an_empty_account_with_the_settings(self):
        report = take(self.account, self.seed("A"))
        self.assertEqual(report["event"], "new")
        self.assertEqual(self.game(), {})
        self.assertEqual((self.account.live / "option.sav").read_bytes(), b"settings")

    def test_each_seed_finds_its_own_game_again(self):
        a, b = self.seed("A"), self.seed("B")
        self.session(a, ("0", b"A1"))
        self.assertEqual(self.session(b, ("0", b"B1"), ("6", b"B master"))["event"], "new")
        self.assertEqual(take(self.account, a)["event"], "loaded")
        self.assertEqual(self.game(), {"0/game_data.sav": b"A1"})
        put_back(self.account, a)
        take(self.account, b)
        self.assertEqual(self.game(), {"0/game_data.sav": b"B1", "6/game_data.sav": b"B master"})
        self.assertFalse((store_of(self.account, a) / "option.sav").exists())

    def test_the_same_seed_keeps_the_account_as_it_is(self):
        a = self.seed("A")
        self.session(a, ("0", b"A1"))
        self.assertEqual(take(self.account, a)["event"], "kept")
        self.assertFalse(self.account.backups.exists())

    def test_a_session_that_never_stored_its_saves_is_stored_at_the_next_start(self):
        a, b = self.seed("A"), self.seed("B")
        take(self.account, a)
        self.play("0", b"A, window closed before Cemu")
        report = take(self.account, b)
        self.assertEqual(report["put_away"], "A")
        self.assertEqual((store_of(self.account, a) / "0/game_data.sav").read_bytes(),
                         b"A, window closed before Cemu")
        self.assertEqual(self.game(), {})

    def test_saves_no_seed_holds_go_to_the_seed_launched_after_a_backup(self):
        a = self.seed("A")
        self.session(a, ("0", b"A1"))
        self.play("0", b"forged by a tool")
        report = take(self.account, a)
        self.assertTrue(report["adopted"])
        self.assertEqual(self.game(), {"0/game_data.sav": b"forged by a tool"})
        backup = Path(report["backup"])
        self.assertEqual((backup / "account/0/game_data.sav").read_bytes(), b"forged by a tool")
        self.assertEqual((backup / "seed/0/game_data.sav").read_bytes(), b"A1")

    def test_the_shared_account_of_before_goes_to_the_seed_that_left_it(self):
        a, b = self.seed("A"), self.seed("B")
        self.play("0", b"A, played before seeds had saves")
        session = a / "sessions/20261120T100000.000000Z"
        session.mkdir(parents=True)
        (session / "session.json").write_text(json.dumps(
            {"play_saves_after": tree_hashes(self.account.live)}), encoding="utf-8")
        report = take(self.account, b)
        self.assertEqual(report["put_away"], "A")
        self.assertNotIn("backup", report)
        self.assertEqual(self.game(), {})
        self.assertEqual((store_of(self.account, a) / "0/game_data.sav").read_bytes(),
                         b"A, played before seeds had saves")

    def test_the_shared_account_of_before_without_its_session_is_kept_for_the_seed_launched(self):
        self.play("0", b"unknown")
        report = take(self.account, self.seed("A"))
        self.assertTrue(report["adopted"])
        self.assertEqual(self.game(), {"0/game_data.sav": b"unknown"})

    def test_a_deleted_seeds_stored_game_goes_with_it(self):
        a, b = self.seed("A"), self.seed("B")
        self.session(a, ("0", b"A1"))
        __import__("shutil").rmtree(a)
        take(self.account, b)
        self.assertEqual(self.game(), {})
        self.assertFalse(self.account.backups.exists())

    def test_a_deleted_seeds_unstored_game_is_backed_up(self):
        a, b = self.seed("A"), self.seed("B")
        take(self.account, a)
        self.play("0", b"A, never stored")
        __import__("shutil").rmtree(a)
        take(self.account, b)
        backups = list(self.account.backups.iterdir())
        self.assertEqual((backups[0] / "account/0/game_data.sav").read_bytes(), b"A, never stored")

    def test_a_load_that_did_not_finish_never_replaces_the_game_stored_before(self):
        from unittest.mock import patch
        a, b = self.seed("A"), self.seed("B")
        self.session(b, ("0", b"B1"), ("1", b"B2"))
        take(self.account, a)
        self.play("0", b"A, window closed before Cemu")
        real, calls = __import__("shutil").copytree, []

        def copytree(source, destination):      # A's slot stored, B's first slot loaded, then a lock
            calls.append(source)
            if len(calls) == 3:
                raise OSError("locked")
            return real(source, destination)
        with patch("tools.seed_saves.shutil.copytree", side_effect=copytree):
            with self.assertRaises(OSError):
                take(self.account, b)            # A stored, then B's load stops halfway
        self.assertEqual(take(self.account, b)["event"], "loaded")
        self.assertEqual((store_of(self.account, a) / "0/game_data.sav").read_bytes(),
                         b"A, window closed before Cemu")
        self.assertEqual(self.game(), {"0/game_data.sav": b"B1", "1/game_data.sav": b"B2"})

    def test_a_deleted_seeds_unstored_game_is_reported_where_it_went(self):
        from tools.play_session import saves_line
        a, b = self.seed("A"), self.seed("B")
        take(self.account, a)
        self.play("0", b"A, never stored")
        __import__("shutil").rmtree(a)
        report = take(self.account, b)
        self.assertIn("save-backups", report["put_away_backup"])
        self.assertIn("deleted seed A", saves_line(report))

    def test_the_session_takes_the_seeds_saves_before_cemu_and_puts_them_back_after(self):
        from tools import play_session
        source = inspect.getsource(play_session.run)
        self.assertLess(source.index("if prepare_only:"), source.index("seed_saves.take("))
        self.assertLess(source.index("seed_saves.take("), source.index("subprocess.Popen("))
        self.assertLess(source.index("process.wait()"), source.index("seed_saves.put_back("))
        self.assertLess(source.index('result["play_saves_after"]'), source.index("seed_saves.put_back("))


if __name__ == "__main__":
    unittest.main()
