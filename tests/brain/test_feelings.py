"""Feelings (brain.feel / express / calm_down): canned lines come with a face
and an animated base ring, and the ring goes dark and the face goes back after."""

import asyncio
import os
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["BACON_AGENT"] = "0"  # never start a Claude session from a test
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import moods  # noqa: E402


class FakeMcp:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        if name == "say":
            await asyncio.sleep(0.4)  # the line takes a moment to speak
        return SimpleNamespace(content=[SimpleNamespace(text="{}")], isError=False)


class Feelings(unittest.TestCase):
    def setUp(self):
        self.b = brain.Brain()
        self.mcp = FakeMcp()

    def names(self):
        return [n for n, _ in self.mcp.calls]

    def test_express_shows_the_face_animates_the_ring_then_calms_down(self):
        with mock.patch.object(moods, "FPS", 20.0):
            asyncio.run(self.b.express(self.mcp, "again"))   # an "embarrassed" line
        names = self.names()
        self.assertEqual(self.mcp.calls[0], ("set_avatar", {"face": "embarrassed"}))
        self.assertIn("say", names)
        self.assertGreaterEqual(names.count("set_leds"), 2, names)   # it moved while he spoke
        self.assertEqual(names[-2:], ["clear_leds", "set_avatar"])
        self.assertEqual(self.mcp.calls[-1][1], {"face": "idle"})
        self.assertIsNone(self.b.mood)
        self.assertIsNone(self.b.mood_task)

    def test_a_canned_line_moves_the_head_in_its_mood_with_lights_to_match_then_faces_front(self):
        import gestures
        real = self.mcp.call_tool

        async def call(name, args):
            if name == "get_head_angles":
                self.mcp.calls.append((name, args))
                return SimpleNamespace(content=[SimpleNamespace(text='{"yaw": 5, "pitch": 30}')], isError=False)
            return await real(name, args)

        self.mcp.call_tool = call
        chin_up = ("chin_up", gestures._steps(gestures.POSTURES["proud"][0][1], 1))
        with mock.patch.object(moods, "FPS", 30.0), mock.patch.object(gestures, "pick", return_value=chin_up) as pick, \
                mock.patch.object(brain.phrases, "pick", return_value=("proud", "[smug] Nailed it.")):
            asyncio.run(self.b.express(self.mcp, "dance_done"))
        self.assertEqual(pick.call_args.args[0], "Nailed it.")              # the voice cue is not part of the words
        self.assertEqual(pick.call_args.kwargs["mood"], "proud")
        moves = [a for n, a in self.mcp.calls if n == "move_head"]
        self.assertEqual((moves[0]["yaw"], moves[0]["pitch"]), (5, 41))     # chin up, from where the head was
        self.assertEqual((moves[-1]["yaw"], moves[-1]["pitch"]), (5, 30))   # and back
        gold = [a["colors"] for n, a in self.mcp.calls if n == "set_leds" and [255, 170, 0] in a["colors"]]
        self.assertTrue(gold, "the ring never showed the gesture's own colour")
        self.assertIsNone(self.b.accent)
        self.assertEqual(self.b.gesture_tasks, [])
        self.assertIsNone(self.b.gesture_base)

    def test_no_gesture_while_the_head_is_busy(self):
        self.b.life.hold(30)
        asyncio.run(self.b.express(self.mcp, "again"))
        self.assertNotIn("move_head", self.names())
        self.assertNotIn("get_head_angles", self.names())

    def test_a_cancelled_robot_call_still_runs_to_its_reply(self):
        """Dropping a request as its reply arrives closes the MCP session, so calls are never abandoned."""
        finished = []

        class Slow:
            async def call_tool(self, name, args):
                await asyncio.sleep(0.05)
                finished.append(name)
                return SimpleNamespace(content=[SimpleNamespace(text="{}")], isError=False)

        async def go():
            task = asyncio.create_task(self.b.call(Slow(), "set_leds", colors=[]))
            await asyncio.sleep(0.01)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(finished, [])
            await asyncio.sleep(0.1)
        asyncio.run(go())
        self.assertEqual(finished, ["set_leds"])

    def test_a_filler_keeps_the_feeling_and_leaves_the_screen_alone(self):
        async def go():
            await self.b.express(self.mcp, "search", keep=True, face=False)
            running = self.b.mood_task is not None and not self.b.mood_task.done()
            await self.b.calm_down(self.mcp)
            return running
        self.assertTrue(asyncio.run(go()))
        self.assertNotIn("set_avatar", self.names())

    def test_no_face_change_over_a_camera_view(self):
        async def go():
            await self.b.call(self.mcp, "camera_preview", seconds=3, restore=False)
            await self.b.feel(self.mcp, "happy")
            await self.b.calm_down(self.mcp)
        asyncio.run(go())
        self.assertNotIn("set_avatar", self.names())

    def test_the_same_mood_twice_does_not_restart_the_animation(self):
        async def go():
            await self.b.feel(self.mcp, "love")
            first = self.b.mood_task
            await self.b.feel(self.mcp, "love")
            same = self.b.mood_task is first
            await self.b.calm_down(self.mcp)
            return same
        self.assertTrue(asyncio.run(go()))
        self.assertEqual(self.names().count("set_avatar"), 2)   # happy face once, then idle

    def test_lights_off_leaves_the_ring_alone(self):
        with mock.patch.object(moods, "ENABLED", False):
            asyncio.run(self.b.express(self.mcp, "yeah"))
        self.assertNotIn("set_leds", self.names())
        self.assertNotIn("clear_leds", self.names())

    def test_turning_its_own_head_is_remembered_for_the_lift_filter(self):
        before = time.monotonic()
        asyncio.run(self.b.call(self.mcp, "move_head", yaw=0, pitch=30, speed="mid"))
        self.assertGreaterEqual(self.b.last_self_move, before)


if __name__ == "__main__":
    unittest.main()
