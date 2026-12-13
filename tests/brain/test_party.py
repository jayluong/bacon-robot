"""Gangsta party (brain/party.py, Brain.gangsta_party)."""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import life  # noqa: E402
import party  # noqa: E402


class Trigger(unittest.TestCase):
    def test_asks(self):
        for q in ("it's a gangsta party", "Hey Bacon, it's a gangster party!", "do the crip walk", "can you c-walk", "it's gangsta time"):
            self.assertTrue(party.ASK.search(q), q)
        for q in ("what a party", "gangsta rap is cool", "walk me through it"):
            self.assertFalse(party.ASK.search(q), q)


class Groove(unittest.TestCase):
    def test_beat_is_loud_long_and_in_range(self):
        import numpy as np
        b = party.beat(4 * party.BEAT_S * 2)            # two bars
        self.assertEqual(b.dtype, np.int16)
        self.assertEqual(len(b), int(8 * party.BEAT_S * party.RATE))
        self.assertGreater(int(np.abs(b).max()), 20000)

    def test_one_step_per_beat_for_the_whole_beat_and_head_stays_in_range(self):
        s = party.steps()
        self.assertAlmostEqual(len(s) * party.STEP_S, party.SECONDS)
        self.assertGreaterEqual(party.STEP_S, 1.0)            # laid back, not frantic
        for yaw, pitch in s:
            self.assertLessEqual(abs(yaw), 35)
            self.assertTrue(10 <= pitch <= 50)


class FakeMcp:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        out = '{"queued": 1}' if name == "say_push" else "{}"
        return SimpleNamespace(content=[SimpleNamespace(text=out)], isError=False)


class Party(unittest.TestCase):
    def run_party(self, stop_after=None):
        b, mcp = brain.Brain(), FakeMcp()
        b.use_face = mock.AsyncMock()

        async def go():
            if stop_after is not None:
                async def tap():
                    await asyncio.sleep(stop_after)
                    await b.utterances.put({"event": "wake", "wake_word": "head tap"})
                asyncio.create_task(tap())
            with mock.patch.object(party, "STEP_S", 0.01), mock.patch.object(brain.asyncio, "sleep", mock.AsyncMock()):
                await b.gangsta_party(mcp)
        asyncio.run(go())
        return b, mcp

    def test_outfit_beat_steps_lights_then_back_to_normal(self):
        b, mcp = self.run_party()
        self.assertEqual(b.use_face.await_args_list[0].args[1], "hiphop")
        self.assertEqual(b.use_face.await_args_list[-1].args[1], "default")
        pushed = [a["text"] for n, a in mcp.calls if n == "say_push"]
        self.assertTrue(any(t.startswith("*sound:") and t.endswith(".wav*") for t in pushed), pushed)
        moves = [a for n, a in mcp.calls if n == "move_head" and a.get("speed") == party.SPEED and a.get("pitch") != life.EYE_LEVEL]
        self.assertEqual(len(moves), len(party.steps()))
        # The party's own frames are blue only: no red, no green. (The opening
        # line's mood may still land a frame of its own colour before them.)
        frames = [a["colors"] for n, a in mcp.calls if n == "set_leds"
                  and all(r == 0 and g <= b and b > 0 for r, g, b in a["colors"])]
        self.assertEqual(len(frames), len(party.steps()))
        self.assertTrue(all(len(frame) == 12 for frame in frames))
        self.assertIn("say_wait", [n for n, _ in mcp.calls])
        # The beat is not speech: the mouth stays shut but for a short part of the lips per step.
        seq = [a["steps"] for n, a in mcp.calls if n == "set_mouth_sequence"]
        self.assertEqual(len(seq), 1)
        self.assertLessEqual(len(seq[0]), 256)
        self.assertNotIn("open", {s["shape"] for s in seq[0]})
        self.assertGreaterEqual(sum(s["duration_ms"] for s in seq[0]), party.SECONDS * 1000)
        self.assertGreater(sum(s["duration_ms"] for s in seq[0] if s["shape"] == "closed"), party.SECONDS * 800)

    def test_a_tap_is_seen_even_when_the_steps_run_late(self):
        b, mcp = brain.Brain(), FakeMcp()
        b.use_face = mock.AsyncMock()
        real_call = mcp.call_tool

        async def slow(name, args):                    # every call slower than a whole step
            if name == "move_head" and args.get("speed") == party.SPEED:
                if sum(1 for n, a in mcp.calls if n == "move_head") == 3:
                    b.utterances.put_nowait({"event": "wake", "wake_word": "tap"})
            return await real_call(name, args)

        mcp.call_tool = slow
        with mock.patch.object(party, "STEP_S", 0.0), mock.patch.object(brain.asyncio, "sleep", mock.AsyncMock()):
            asyncio.run(b.gangsta_party(mcp))
        moves = [a for n, a in mcp.calls if n == "move_head" and a.get("speed") == party.SPEED and a.get("pitch") != life.EYE_LEVEL]
        self.assertLess(len(moves), 6)
        self.assertIn("say_stop", [n for n, _ in mcp.calls])

    def test_a_tap_stops_the_music_at_once(self):
        b, mcp = self.run_party(stop_after=0.05)
        names = [n for n, _ in mcp.calls]
        self.assertIn("say_stop", names)
        moves = [a for n, a in mcp.calls if n == "move_head" and a.get("speed") == party.SPEED and a.get("pitch") != life.EYE_LEVEL]
        self.assertLess(len(moves), len(party.steps()))


if __name__ == "__main__":
    unittest.main()
