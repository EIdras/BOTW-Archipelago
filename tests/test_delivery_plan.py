import json
from pathlib import Path
import unittest

from botw_client.backend import DeliveryCommand
from botw_client.delivery_plan import (
    MutationKind, compile_all_delivery_plans, compile_delivery_plan)
from botw_client.items import load_item_map

ROOT = Path(__file__).resolve().parents[1]


class DeliveryPlanTests(unittest.TestCase):
    def test_every_mapped_item_compiles(self):
        # regional_runes' items have no plan of their own: no client delivers them yet.
        mapping = {name: entry for name, entry in load_item_map().items()
                   if entry["delivery"]["kind"] not in ("regional_rune", "rune_upgrade")}
        plans = compile_all_delivery_plans(mapping)
        self.assertEqual(set(plans), set(mapping))
        self.assertTrue(all(plan.steps for plan in plans.values()))

    def test_three_piece_set_commits_one_capacity_checked_piece_per_step(self):
        plan = compile_delivery_plan("Snowquill Set")
        self.assertEqual(len(plan.steps), 3)
        self.assertEqual([step.capacity_actor for step in plan.steps], [
            "Armor_009_Head", "Armor_009_Upper", "Armor_009_Lower"])
        # Each piece through the game's own get window.
        self.assertTrue(all(step.mutations[0].kind is
                            MutationKind.GET_DEMO_ACTOR for step in plan.steps))

    def test_horse_tack_is_not_a_pouch_item_and_stays_silent(self):
        plan = compile_delivery_plan("Ancient Bridle")
        self.assertIs(plan.steps[0].mutations[0].kind, MutationKind.GRANT_ACTOR)

    def test_progressive_actor_depends_on_prior_received_count(self):
        expected = ["Armor_014_Upper", "Armor_014_Head", "Armor_014_Lower",
                    "Armor_014_Lower"]
        actual = [compile_delivery_plan(
            "Progressive Climbing Gear", count).steps[0].capacity_actor
                  for count in range(4)]
        self.assertEqual(actual, expected)

    def test_the_sensor_is_one_guarded_download_that_sets_its_flags(self):
        plan = compile_delivery_plan("Progressive Sheikah Sensor")
        self.assertEqual(len(plan.steps), 1)
        self.assertIsNone(plan.steps[0].capacity_actor)
        # The first tower's download (Demo004_0): its flag, then the start flags.
        self.assertEqual([(m.kind, m.target, m.value) for m in plan.steps[0].mutations], [
            (MutationKind.SENSOR_DOWNLOAD, "IsGet_Obj_SheikSensor",
             ("IsStart_Obj_SheikSensor", "App_SeakSensor_IsEnabled"))])

    def test_rune_unlock_and_selection_share_one_guarded_step(self):
        plan = compile_delivery_plan("Progressive Stasis")
        self.assertEqual(len(plan.steps), 1)
        self.assertEqual([
            (mutation.kind, mutation.target, mutation.value)
            for mutation in plan.steps[0].mutations], [
                # The terminal's presentation sets the flag (Demo003_0 Item03).
                (MutationKind.RUNE_DOWNLOAD, "IsGet_Obj_StopTimer", 2),
                (MutationKind.SET_S32, "PlayerEquipItemType", 3),
            ])

    def test_a_second_copy_is_the_runes_upgrade_and_a_third_gives_it_again(self):
        for received_before in (1, 2):
            (step,) = compile_delivery_plan("Progressive Stasis", received_before).steps
            self.assertEqual([(m.kind, m.target, m.value) for m in step.mutations], [
                (MutationKind.RUNE_POWER_UP, "IsGet_Obj_StopTimerLv2", 2),
                (MutationKind.SET_S32, "PlayerEquipItemType", 3)])
        (step,) = compile_delivery_plan("Progressive Sheikah Sensor", 1).steps
        self.assertEqual([(m.kind, m.target, m.value) for m in step.mutations],
                         [(MutationKind.SENSOR_POWER_UP, "IsGet_Obj_SheikSensorLv2", ())])

    def test_the_master_cycle_downloads_as_a_rune_without_taking_the_hand(self):
        # Demo645_0 (Event63, Event73): the download screen, type 5, then its flag;
        # the rune the player holds stays selected.
        # Selected only when no rune is in hand: owned, but nothing selected, the
        # Slate had no module to use (measured).
        (step,) = compile_delivery_plan("Master Cycle Zero").steps
        self.assertEqual([(m.kind, m.target, m.value) for m in step.mutations],
                         [(MutationKind.RUNE_DOWNLOAD, "IsGet_Obj_Motorcycle", 5),
                          (MutationKind.SELECT_IF_NONE, "PlayerEquipItemType", 6)])

    def test_epona_is_written_at_the_stables_then_flagged_registered(self):
        (step,) = compile_delivery_plan("Epona").steps
        self.assertEqual([(m.kind, m.target, m.value) for m in step.mutations], [
            (MutationKind.REGISTER_HORSE, "GameRomHorseEpona",
             ("Horse_Link_Mane", "GameRomHorseSaddle_06", "GameRomHorseReins_06")),
            (MutationKind.SET_BOOL, "Horse_Is_Registration", True)])
        self.assertIsNone(step.capacity_actor)

    def test_the_progressive_horse_gives_three_horses_then_the_master_cycle_zero(self):
        # Each horse as Epona: written at the stables, then flagged registered.
        horses = [("GameRomHorse00L", "Horse_Link_Mane_00L", "GameRomHorseSaddle_00L", "GameRomHorseReins_00L"),
                  ("GameRomHorseZelda", "Horse_Link_Mane", "GameRomHorseSaddle_02", "GameRomHorseReins_02"),
                  ("GameRomHorseEpona", "Horse_Link_Mane", "GameRomHorseSaddle_06", "GameRomHorseReins_06")]
        for received_before, (actor, *gear) in enumerate(horses):
            (step,) = compile_delivery_plan("Progressive Horse", received_before).steps
            self.assertEqual([(m.kind, m.target, m.value) for m in step.mutations], [
                (MutationKind.REGISTER_HORSE, actor, tuple(gear)),
                (MutationKind.SET_BOOL, "Horse_Is_Registration", True)])
        for received_before in (3, 4):
            self.assertEqual(compile_delivery_plan("Progressive Horse", received_before).steps,
                             compile_delivery_plan("Master Cycle Zero").steps)
        # As many copies in the world as stages.
        world = json.loads((ROOT / "botw_world/data/items.json").read_text(encoding="utf-8"))
        self.assertEqual(next(row["count"] for row in world if row["name"] == "Progressive Horse"),
                         len(load_item_map()["Progressive Horse"]["delivery"]["stages"]))

    def test_heart_uses_vanilla_getdemo_actor(self):
        mutation = compile_delivery_plan(
            "Heart Container").steps[0].mutations[0]
        self.assertEqual((mutation.kind, mutation.target, mutation.value),
                         (MutationKind.GET_DEMO_ACTOR,
                          "Obj_HeartUtuwa_A_01", 1))

    def test_a_trap_calls_its_entry_and_carries_its_text(self):
        plan = compile_delivery_plan("Weapon Shatter")
        self.assertTrue(plan.automatic)
        (step,) = plan.steps
        (mutation,) = step.mutations
        self.assertEqual((mutation.kind, mutation.target, mutation.value),
                         (MutationKind.TRAP, "APTrapWeaponShatter", "Your weapon shatters!"))
        self.assertIsNone(step.capacity_actor)

    def test_a_manual_prompt_is_never_automatic(self):
        mapping = {"Prompt": {"delivery": {"kind": "manual_prompt", "text": "Do it."}}}
        plan = compile_delivery_plan("Prompt", mapping=mapping)
        self.assertFalse(plan.automatic)
        self.assertIs(plan.steps[0].mutations[0].kind, MutationKind.MANUAL)

    def test_packed_cursor_advances_substeps_then_next_item(self):
        first = DeliveryCommand("seed", 1, 7, "Snowquill Set", 0, 3)
        middle = DeliveryCommand("seed", 1, 7, "Snowquill Set", 1, 3)
        final = DeliveryCommand("seed", 1, 7, "Snowquill Set", 2, 3)
        self.assertEqual((first.cursor, first.next_cursor),
                         ((7 << 8), (7 << 8) | 1))
        self.assertEqual((middle.cursor, middle.next_cursor),
                         ((7 << 8) | 1, (7 << 8) | 2))
        self.assertEqual((final.cursor, final.next_cursor),
                         ((7 << 8) | 2, 8 << 8))


if __name__ == "__main__":
    unittest.main()
