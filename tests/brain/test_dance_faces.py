"""Dancing: he changes face every few seconds, and a dance left running by a
restart is stopped when the brain next finds the robot."""

import asyncio
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import music  # noqa: E402


class FakeMcp:
    def __init__(self, replies=None):
        self.calls, self.replies = [], replies or {}

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(self.replies.get(name, {"ok": True})))], isError=False)


class Faces(unittest.TestCase):
    def test_never_twice_in_a_row(self):
        for style in ("dance", "sway"):
            last = ""
            for _ in range(200):
                face, keep = music.dance_face(style, last)
                self.assertNotEqual(face, last)
                self.assertIn(face, music.DANCE_FACES[style])
                lo, hi = music.DANCE_FACE_S[style]
                self.assertTrue(lo <= keep <= hi)
                last = face

    def test_no_sad_face_on_the_dance_floor(self):
        for faces in music.DANCE_FACES.values():
            self.assertNotIn("sad", faces)
            self.assertGreaterEqual(len(set(faces)), 3)

    def test_dance_changes_faces(self):
        b, mcp = brain.Brain(), FakeMcp()
        b.overlays = True
        b.say = mock.AsyncMock()
        b.express = mock.AsyncMock()
        b.use_face = mock.AsyncMock()
        b.dance_file = Path(os.devnull)

        async def nothing(timeout):
            await asyncio.sleep(min(timeout, 0.02))

        b.next_utterance = nothing
        with mock.patch.dict(music.DANCE_FACE_S, {"dance": (0.03, 0.05)}), \
                mock.patch.object(brain.time, "monotonic", side_effect=_fast_clock()):
            asyncio.run(b.dance(mcp, intro=None, seconds=30, persona=music.PERSONAS["pop"]))
        names = [n for n, _ in mcp.calls]
        start, stop = names.index("beat_mode_start"), names.index("beat_mode_stop")
        during = [a["face"] for n, a in mcp.calls[start:stop] if n == "set_avatar"]
        self.assertGreaterEqual(len(during), 2)
        self.assertGreaterEqual(len(set(during)), 2)
        self.assertTrue(all(x != y for x, y in zip(during, during[1:])))
        self.assertEqual(mcp.calls[-1], ("set_avatar", {"face": "idle"}))   # and back to normal after


def _fast_clock():
    """A clock that jumps half a second on every look, so a 30 s dance is quick."""
    t = 1000.0
    while True:
        t += 0.5
        yield t


class Leftover(unittest.TestCase):
    def run_it(self, active):
        b = brain.Brain()
        mcp = FakeMcp({"get_status": {"connected": True, "session_id": "s1"}, "sensors_read": {"imu": {}},
                       "beat_meta_snapshot": {"active": active}})

        async def with_robot(fn):
            return await fn(mcp)

        b.with_robot = with_robot
        b.engaged = lambda: False
        asyncio.run(b.ensure_faces())
        return [n for n, _ in mcp.calls]

    def test_a_dance_left_running_is_stopped(self):
        self.assertIn("beat_mode_stop", self.run_it(True))

    def test_nothing_to_stop(self):
        self.assertNotIn("beat_mode_stop", self.run_it(False))


if __name__ == "__main__":
    unittest.main()
