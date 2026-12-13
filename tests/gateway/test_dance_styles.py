"""Dance styles: hip hop gets the C-walk, everything else the mixed moves."""

import random
import unittest

from stackchan_mcp.beat.mode import DANCE_MOVES, STYLES, BeatModeConfig, next_dance_move


class Styles(unittest.TestCase):
    def test_c_walk_only_picks_c_walk_moves(self):
        rng = random.Random(1)
        seen = {next_dance_move(None, rng, "c_walk") for _ in range(200)}
        self.assertTrue(seen <= set(STYLES["c_walk"]))
        self.assertIn("cw_pivot", seen)

    def test_mixed_never_c_walks(self):
        rng = random.Random(2)
        self.assertFalse(any(next_dance_move(None, rng).startswith("cw_") for _ in range(200)))

    def test_moves_stay_in_range_and_never_repeat(self):
        for name in STYLES["c_walk"]:
            for yaw, pitch in DANCE_MOVES[name]:
                self.assertLessEqual(abs(yaw), 1.6)
                self.assertLessEqual(abs(pitch), 1.6)
        self.assertNotEqual(next_dance_move("cw_v", random.Random(3), "c_walk"), "cw_v")

    def test_config_default(self):
        self.assertEqual(BeatModeConfig().style, "mixed")


if __name__ == "__main__":
    unittest.main()
