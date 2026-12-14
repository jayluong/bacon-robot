"""The "a video has the screen" flag ends when the video does.

It used to end only on a stop: after the swipe clock played out by itself the
next chat ended after one reply and pick-up reactions stayed muted (Astra
review, 14 Dec 2026).
"""

import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402


class VideoFlag(unittest.IsolatedAsyncioTestCase):
    def test_starts_off(self):
        self.assertFalse(brain.Brain().video_on)

    def test_ends_when_the_robot_says_so(self):
        b = brain.Brain()
        b.video_on = True
        gen = b.video_for(6)
        self.assertTrue(b.video_on)
        b.video_ended(gen)
        self.assertFalse(b.video_on)

    def test_an_old_video_ending_leaves_a_new_one(self):
        b = brain.Brain()
        b.video_on = True
        old = b.video_for(6)
        b.video_on = True
        b.video_for(30)
        b.video_ended(old)
        self.assertTrue(b.video_on)

    def test_expires_by_itself(self):
        b = brain.Brain()
        b.video_on = True
        b.video_for(6)
        with mock.patch.object(brain.time, "monotonic", return_value=time.monotonic() + 10):
            self.assertFalse(b.video_on)

    async def test_watch_clears_it(self):
        b = brain.Brain()
        b.video_on = True
        gen = b.video_for(5)

        async def with_robot(fn):
            return {"playing": False}

        b.with_robot = with_robot
        with mock.patch.object(brain.asyncio, "sleep", new=mock.AsyncMock()):
            await b.watch_video(gen, 5)
        self.assertFalse(b.video_on)


if __name__ == "__main__":
    unittest.main()
