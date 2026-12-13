"""Eye contact maths (brain/life.py). The camera scale was measured on the robot."""

import os
import sys
import unittest
import unittest.mock
from pathlib import Path

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import life  # noqa: E402


class Aim(unittest.TestCase):
    def test_a_centred_face_needs_no_move(self):
        self.assertIsNone(life.aim_step(160, 105, 0, 22))
        self.assertIsNone(life.aim_step(170, 115, 0, 22))      # inside the deadband

    def test_face_on_the_right_turns_the_head_right(self):
        yaw, pitch = life.aim_step(280, 105, 0, 22)
        self.assertGreater(yaw, 0)
        self.assertEqual(pitch, 22)

    def test_face_high_in_the_picture_tilts_the_head_up(self):
        yaw, pitch = life.aim_step(160, 20, 0, 22)
        self.assertEqual(yaw, 0)
        self.assertGreater(pitch, 22)

    def test_steps_are_partial_so_it_does_not_overshoot(self):
        full_error_deg = (300 - 160) / life.PX_PER_DEG_YAW
        yaw, _ = life.aim_step(300, 105, 0, 22)
        self.assertLess(yaw, full_error_deg)

    def test_the_head_stays_inside_safe_angles(self):
        yaw, pitch = life.aim_step(319, 0, 58, 54)
        self.assertLessEqual(yaw, life.YAW_LIMIT)
        self.assertLessEqual(pitch, life.PITCH_MAX)
        yaw, pitch = life.aim_step(0, 239, -58, 9)
        self.assertGreaterEqual(yaw, -life.YAW_LIMIT)
        self.assertGreaterEqual(pitch, life.PITCH_MIN)

    def test_it_looks_at_the_nearest_person(self):
        faces = [[10, 10, 20, 20, 0.9], [100, 60, 80, 90, 0.8]]   # x, y, w, h
        self.assertEqual(life.largest_face(faces), (140.0, 105.0))
        self.assertIsNone(life.largest_face(None))
        self.assertIsNone(life.largest_face([]))


if __name__ == "__main__":
    unittest.main()


class Framing(unittest.TestCase):
    """Before a photo he finds the face and centres it (Life.find_face)."""

    def run_it(self, seen, **kw):
        """seen: what each framing photo shows, a face centre in 320x240 terms or None."""
        import asyncio
        from types import SimpleNamespace
        seen, calls, pose = list(seen), [], [0.0, 18.0]

        async def call(mcp, name, **args):
            calls.append((name, args))
            if name == "move_head":
                pose[:] = [args["yaw"], args["pitch"]]
            if name == "take_photo":
                return {"image_path": "/nonexistent/framing.jpg"}
            if name == "get_head_angles":
                return {"yaw": pose[0], "pitch": pose[1]}
            return {"ok": True}

        def detect(path):
            c = seen.pop(0) if seen else None
            return None if c is None else [(c[0] - 20, c[1] - 20, 40, 40)]

        brain = SimpleNamespace(call=call, senses=SimpleNamespace(detect=detect, last_size=(320, 240)))
        with unittest.mock.patch.object(life.asyncio, "sleep", unittest.mock.AsyncMock()):
            found = asyncio.run(life.Life(brain).find_face(None, **kw))
        return found, calls, pose

    def test_a_centred_face_takes_one_look_and_no_move(self):
        found, calls, _ = self.run_it([(160, 105)])
        self.assertTrue(found)
        self.assertEqual([n for n, _ in calls], ["take_photo", "get_head_angles"])

    def test_a_face_off_to_the_side_is_centred(self):
        found, calls, pose = self.run_it([(290, 40), (165, 100)])
        self.assertTrue(found)
        self.assertGreater(pose[0], 10)      # turned right
        self.assertGreater(pose[1], 18)      # and up
        self.assertEqual(sum(n == "take_photo" for n, _ in calls), 2)

    def test_nobody_in_view_looks_elsewhere(self):
        found, calls, pose = self.run_it([None, None, (160, 105)])
        self.assertTrue(found)
        self.assertEqual([a for n, a in calls if n == "move_head"][:2],
                         [{"yaw": y, "pitch": p, "speed": "high"} for y, p in life.FIND_POSES[:2]])

    def test_nobody_anywhere_gives_up(self):
        found, calls, _ = self.run_it([None] * 10)
        self.assertFalse(found)
        self.assertLessEqual(sum(n == "take_photo" for n, _ in calls), 6)

    def test_sentry_does_not_go_looking(self):
        found, calls, _ = self.run_it([None, None], looks=2, search=False)
        self.assertFalse(found)
        self.assertEqual([n for n, _ in calls], ["take_photo"])

    def test_framing_stays_inside_safe_angles(self):
        yaw, pitch = life.frame_step(319, 0, (58, 54))
        self.assertLessEqual(yaw, life.YAW_LIMIT)
        self.assertLessEqual(pitch, life.PITCH_MAX)
