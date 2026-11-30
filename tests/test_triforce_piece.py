"""The Triforce Piece's actor (botw_patch/triforce_piece.py), on the game's own files."""
from pathlib import Path
import unittest

from botw_patch import triforce_piece as piece

UPDATE = Path.home() / "AppData/Roaming/Cemu/mlc01/usr/title/0005000e/101c9500/content"


class OptionTests(unittest.TestCase):
    def test_only_a_seed_with_pieces_gets_the_actor(self):
        self.assertFalse(piece.enabled(None))
        self.assertFalse(piece.enabled({"slot_data": {"goal": 0}}))
        self.assertFalse(piece.enabled({"slot_data": {"goal": 1, "goal_triforce_pieces": 15}}))
        self.assertTrue(piece.enabled({"slot_data": {"goal": 3, "goal_triforce_pieces": 15}}))
        self.assertTrue(piece.enabled({"slot_data": {"goal": 0, "sanctum_triforce_pieces": 5}}))

    def test_the_texts_fit_the_item_window_in_every_language(self):
        from botw_patch.ap_quest import LANGUAGES
        from botw_patch.shop_items import DESCRIPTION_LINES, DESCRIPTION_WIDTH
        self.assertEqual(set(piece.NAMES), set(LANGUAGES) | {"JPja"})
        self.assertEqual(set(piece.DESCRIPTIONS), set(piece.NAMES))
        for language, text in piece.DESCRIPTIONS.items():
            with self.subTest(language=language):
                lines = text.split("\n")
                self.assertLessEqual(len(lines), DESCRIPTION_LINES)
                if language != "JPja":
                    self.assertLessEqual(max(map(len, lines)), DESCRIPTION_WIDTH)

    def test_the_item_map_gives_the_actor_as_a_spirit_orb(self):
        from botw_client.items import load_item_map
        mapping = load_item_map()
        self.assertEqual(mapping["Triforce Piece"]["delivery"], {"kind": "actors", "actors": [piece.ACTOR]})
        self.assertEqual(mapping["Triforce Piece"]["display_actor"], piece.ACTOR)
        self.assertEqual(mapping["Spirit Orb"]["delivery"]["kind"], "actors")


@unittest.skipUnless((UPDATE / piece.MODEL_PACK).is_file(), "Wii U update absent")
class ActorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files, cls.changes = piece.generate({piece.TABLE: (UPDATE / piece.TABLE).read_bytes()}, UPDATE)

    def test_the_actor_is_declared_as_the_orb(self):
        import oead
        from botw_patch.resources import unpack
        actors = {str(a["name"]): a for a in oead.byml.from_binary(unpack(self.files[piece.ACTOR_INFO]))["Actors"]}
        new, orb = actors[piece.ACTOR], actors[piece.MODEL_ACTOR]
        self.assertEqual({k: new[k] for k in new.keys() if k not in ("name", "tags")},
                         {k: orb[k] for k in orb.keys() if k not in ("name", "tags")})
        # The orb's tags, but the get window's: high-grade (the paraglider's), not deluxe.
        deluxe, high = piece.tag(piece.DELUXE), piece.tag(piece.HIGH_GRADE)
        self.assertEqual(deluxe[0], "tag1c0c8d23")
        self.assertEqual(high[0], "tag7025851a")
        orb_tags = {k: int(orb["tags"][k]) for k in orb["tags"].keys()}
        self.assertEqual({k: int(new["tags"][k]) for k in new["tags"].keys()},
                         {**{k: v for k, v in orb_tags.items() if k != deluxe[0]}, high[0]: int(high[1])})
        self.assertIn(high[0], {k for k in actors["PlayerStole2"]["tags"].keys()})

    def test_its_pack_icon_and_sizes(self):
        import oead
        import rstb
        from botw_patch.resources import unpack
        pack = oead.Sarc(unpack(self.files[f"Actor/Pack/{piece.ACTOR}.sbactorpack"]))
        self.assertEqual([m.name for m in pack.get_files()], [f"Actor/ActorLink/{piece.ACTOR}.bxml"])
        self.assertEqual(self.files[f"UI/StockItem/{piece.ACTOR}.sbitemico"], piece.ICON.read_bytes())
        table = rstb.ResourceSizeTable(unpack(self.files[piece.TABLE]), True)
        for name in (f"Actor/Pack/{piece.ACTOR}.bactorpack", f"Actor/ActorLink/{piece.ACTOR}.bxml",
                     f"UI/StockItem/{piece.ACTOR}.bitemico"):
            self.assertTrue(table.is_in_table(name), name)

    def test_its_name_and_description_in_every_language(self):
        import oead
        from botw_patch.ap_quest import LANGUAGES
        from botw_patch.resources import unpack
        from botw_patch.shop_items import MSBT, read_labels
        for language in LANGUAGES:
            with self.subTest(language=language):
                boot = oead.Sarc(unpack(self.files[f"Pack/Bootup_{language}.pack"]))
                messages = oead.Sarc(unpack(bytes(boot.get_file(f"Message/Msg_{language}.product.ssarc").data)))
                labels = read_labels(bytes(messages.get_file(MSBT).data))
                self.assertTrue(labels[f"{piece.ACTOR}_Name"].endswith(piece.NAMES[language] + "\x00"))
                self.assertEqual(labels[f"{piece.ACTOR}_Desc"], piece.DESCRIPTIONS[language] + "\x00")


if __name__ == "__main__":
    unittest.main()
