"""Sass (brain/sass.py, Brain.sass_back): insults get a bleeped comeback."""

import asyncio
import os
import re
import sys
import unittest
from unittest import mock
import tempfile
from pathlib import Path
from types import SimpleNamespace

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import sass  # noqa: E402

SWEARS = re.compile(r"(?i)\b(fuck\w*|shit\w*|damn|ass\w*|bullshit|jackass|dumbass|crap)\b")


class Detect(unittest.TestCase):
    INSULTS = ["you're a joke", "you are such a bad joke", "what a joke", 
        "you're useless", "shut up", "fuck you", "you stupid robot", "stupid robot", "you suck",
        "you're so annoying", "screw you bacon", "you piece of junk", "bacon you are the worst",
        "go to hell", "you are a dumb toaster", "what a useless machine", "Hey Bacon, you're garbage.",
    ]
    FINE = ["can you tell me a dad joke", "Hey Bacon, tell me a dad joke.", "you got any terrible puns", "bacon tell us a dumb joke", 
        "what is the weather", "this stupid printer is broken", "that is a dumb question",
        "you are not stupid", "are you broken?", "you know that stupid show", "shut down the lights",
        "tell me a joke", "you are awesome", "turn off the slow cooker", "play some garbage day music",
    ]

    def test_insults_aimed_at_him_are_caught(self):
        self.assertEqual([t for t in self.INSULTS if not sass.is_insult(t)], [])

    def test_rude_words_about_something_else_are_not(self):
        self.assertEqual([t for t in self.FINE if sass.is_insult(t)], [])


class Bleeps(unittest.TestCase):
    def test_braced_words_become_bleeps(self):
        self.assertEqual(sass.pieces("Oh, {fuck} off."), ["Oh,", sass.BLEEP, "off."])
        self.assertEqual(sass.pieces("{damn}"), [sass.BLEEP])

    def test_no_spoken_part_of_any_comeback_contains_a_swear(self):
        for cue, line in sass.COMEBACKS + sass.FED_UP:
            for part in sass.pieces(line):
                if part != sass.BLEEP:
                    self.assertNotRegex(part, SWEARS, line)
            self.assertNotRegex(sass.plain(line), SWEARS, line)

    def test_every_comeback_has_at_least_one_bleep(self):
        for _, line in sass.COMEBACKS:
            self.assertIn(sass.BLEEP, sass.pieces(line), line)


class FakeMcp:
    def __init__(self, queue=True):
        self.calls = []
        self.queue = queue

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        out = "{}"
        if name == "say_push":
            out = '{"queued": 1}' if self.queue else '{"error": "no"}'
        return SimpleNamespace(content=[SimpleNamespace(text=out)], isError=False)


class SassBack(unittest.TestCase):
    def test_comeback_is_pushed_in_parts_with_bleeps_and_red_lights(self):
        b, mcp = brain.Brain(), FakeMcp()
        asyncio.run(b.sass_back(mcp))
        pushed = [a["text"] for n, a in mcp.calls if n == "say_push"]
        self.assertIn(sass.BLEEP, pushed)
        for text in pushed:
            self.assertNotRegex(text, SWEARS)
        names = [n for n, _ in mcp.calls]
        self.assertIn("say_wait", names)
        self.assertIn("move_head", names)                          # the head shake
        self.assertIn(("set_avatar", {"face": "embarrassed"}), mcp.calls)   # angry's face
        self.assertEqual(names[-2:], ["clear_leds", "set_avatar"])
        self.assertIsNone(b.mood)

    def test_without_the_queue_he_says_bleep_out_loud(self):
        b, mcp = brain.Brain(), FakeMcp(queue=False)
        asyncio.run(b.sass_back(mcp))
        said = [a["text"] for n, a in mcp.calls if n == "say"]
        self.assertEqual(len(said), 1)
        self.assertIn("bleep", said[0])
        self.assertNotRegex(said[0], SWEARS)

    def test_fed_up_turns_his_head_away(self):
        b, mcp = brain.Brain(), FakeMcp()
        asyncio.run(b.sass_back(mcp, fed_up=True))
        self.assertIn(("move_head", {"yaw": 70, "pitch": 40, "speed": "mid"}), mcp.calls)

    def test_big_insult_shows_the_finger_then_puts_the_face_back(self):
        b, mcp = brain.Brain(), FakeMcp()
        shown = []

        async def show(mcp_, path, seconds, fps=0, hold=False, up_for=None):
            shown.append(path)
            return True
        b.fun.show = show
        b.stop_video = mock.AsyncMock(return_value=True)
        asyncio.run(b.sass_back(mcp, big=True))
        self.assertEqual(len(shown), 1)
        self.assertTrue(Path(shown[0]).exists())
        b.stop_video.assert_awaited_once()

    def test_small_insult_keeps_the_face(self):
        b, mcp = brain.Brain(), FakeMcp()
        b.fun.show = mock.AsyncMock(return_value=True)
        asyncio.run(b.sass_back(mcp))
        b.fun.show.assert_not_awaited()


class BigInsults(unittest.TestCase):
    def test_swearing_and_hate_are_big(self):
        for t in ("fuck you bacon", "you piece of shit robot", "I hate you, you stupid robot", "screw you, toaster"):
            self.assertTrue(sass.is_big(t), t)

    def test_mild_ones_are_not(self):
        for t in ("you're useless", "shut up", "you stupid robot", "you're so slow"):
            self.assertFalse(sass.is_big(t), t)

    def test_finger_card_is_screen_sized(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            path = sass.finger_card(str(Path(d) / "f.png"))
            self.assertEqual(Image.open(path).size, (320, 240))


if __name__ == "__main__":
    unittest.main()
