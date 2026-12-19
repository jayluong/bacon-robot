"""Flattery (brain/flattery.py): compliments make him blush, big ones bring
heart eyes, three in a chat turn him into a diva."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import flattery  # noqa: E402


class FakeMcp:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(content=[SimpleNamespace(text='{"ok": true}')], isError=False)


class Detect(unittest.TestCase):
    def test_compliments(self):
        for t in ("you are so cute", "you're the best robot ever", "I love you Bacon", "good job", "you rock",
                  "what a cute robot", "you look amazing today", "marry me bacon", "you're smart"):
            self.assertTrue(flattery.is_compliment(t), t)

    def test_not_compliments(self):
        for t in ("you're so smart, what is 2+2?", "are you smart?", "you are not cute", "I love pizza",
                  "best way to cook rice", "I don't like you", "you're so smart, look up the news",
                  "set a timer, good job", "you're useless"):
            self.assertFalse(flattery.is_compliment(t), t)

    def test_big_ones(self):
        for t in ("I love you bacon", "you're the best robot ever", "marry me", "you're my favorite"):
            self.assertTrue(flattery.is_big(t), t)
        for t in ("you're cute", "good job", "you're smart"):
            self.assertFalse(flattery.is_big(t), t)

    def test_hearts_clip(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            im = Image.open(flattery.hearts_clip(str(Path(d) / "h.gif")))
            self.assertEqual(im.size, (320, 240))
            self.assertEqual(im.n_frames, 12)


class Flattered(unittest.TestCase):
    def run_it(self, **kw):
        b, mcp = brain.Brain(), FakeMcp()
        b.overlays = True               # the robot's firmware draws outfits over the face
        b.fun.show = mock.AsyncMock(return_value=True)
        b.stop_video = mock.AsyncMock(return_value=True)
        b._diva_off = mock.AsyncMock()
        asyncio.run(b.flattered(mcp, **kw))
        return b, mcp

    def test_compliment_blushes_ducks_and_puts_the_face_back(self):
        b, mcp = self.run_it()
        self.assertIn(("set_avatar", {"face": "embarrassed"}), mcp.calls)
        self.assertIn(("move_head", {"yaw": 22, "pitch": 24, "speed": "low"}), mcp.calls)   # the shy duck
        said = [a["text"] for n, a in mcp.calls if n == "say"]
        self.assertEqual(len(said), 1)
        self.assertTrue(any(line in said[0] for _, line in flattery.FLUSTERED))
        self.assertEqual(mcp.calls[-1], ("set_avatar", {"face": "idle"}))
        b.fun.show.assert_not_awaited()
        self.assertIsNone(b.mood)

    def test_big_one_shows_heart_eyes_then_takes_them_down(self):
        b, mcp = self.run_it(big=True)
        b.fun.show.assert_awaited_once()
        self.assertTrue(b.fun.show.await_args.args[1].endswith("bacon-hearts.gif"))
        b.stop_video.assert_awaited_once()
        said = [a["text"] for n, a in mcp.calls if n == "say"][0]
        self.assertTrue(any(line in said for _, line in flattery.SWOON))

    def test_diva_puts_on_crown_and_shades(self):
        b, mcp = self.run_it(diva=True)
        self.assertIn(("load_avatar_set", {"archive_path": str(brain.OVERLAYS / "diva.overlay"), "mode": "overlay"}),
                      mcp.calls)
        self.assertEqual(b.face_set, "diva")
        said = [a["text"] for n, a in mcp.calls if n == "say"][0]
        self.assertTrue(any(line in said for _, line in flattery.DIVA))

    def test_the_diva_outfit_exists(self):
        self.assertTrue((brain.OVERLAYS / "diva.overlay").exists())
        self.assertEqual((brain.OVERLAYS / "diva.overlay").stat().st_size, 160 * 120 * 3)


if __name__ == "__main__":
    unittest.main()


class Spree(unittest.TestCase):
    """18 Dec 2026: three compliments, each with its own "Hey Bacon", and no crown."""

    def test_compliments_a_minute_apart_count_together_across_chats(self):
        times = []
        self.assertEqual([flattery.count(times, t) for t in (0, 50, 100)], [1, 2, 3])

    def test_a_long_gap_starts_again(self):
        times = []
        flattery.count(times, 0)
        flattery.count(times, 30)
        self.assertEqual(flattery.count(times, 30 + flattery.SPREE_S + 1), 1)
