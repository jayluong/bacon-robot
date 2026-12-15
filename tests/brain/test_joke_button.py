"""After a joke's punchline, one button: a rimshot or an awkward chuckle (brain.JOKE_BUTTONS)."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402


class JokeButton(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b = brain.Brain()
        self.b.stream_speech = True
        self.calls = []

        async def call(mcp, name, **args):
            self.calls.append((name, args))
            return {"lines": [{"text": "x"}], "queued": 1} if name in ("say_wait", "say_push") else {"ok": True}

        self.b.call = call
        self.b.gestures_done = mock.AsyncMock()
        self.b.draw_picture = mock.AsyncMock()
        self.b.show_mood = mock.AsyncMock()

    def pushed(self):
        return [a["text"] for n, a in self.calls if n == "say_push"]

    async def test_the_button_is_queued_before_the_wait_for_the_answer(self):
        self.b.joke_round = self.b.speaking = True
        with mock.patch.object(brain.random, "choice", return_value=("say", "Hehe!")):
            await self.b.speech_done("mcp")
        names = [n for n, _ in self.calls]
        self.assertLess(names.index("say_push"), names.index("say_wait"))

    async def test_after_a_joke_one_button_follows(self):
        self.b.joke_round = self.b.speaking = True
        with mock.patch.object(brain.random, "choice", return_value=("say", "Hehe!")):
            await self.b.speech_done("mcp")
            await self.b.speech_done("mcp")          # a second wait in the same round: no second button
        self.assertEqual(self.pushed(), ["Hehe!"])

    async def test_the_rimshot_plays_as_a_sound(self):
        self.b.joke_round = self.b.speaking = True
        with mock.patch.object(brain.random, "choice", return_value=brain.JOKE_BUTTONS[0]), \
                mock.patch.object(brain.sounds, "effect", return_value="/tmp/rimshot.wav"):
            await self.b.speech_done("mcp")
        self.assertEqual(self.pushed(), ["*sound:/tmp/rimshot.wav*"])

    async def test_no_button_after_an_ordinary_answer_or_a_cut_one(self):
        await self.b.speech_done("mcp")
        self.b.joke_round, self.b.cut_round, self.b.speaking = True, True, True
        await self.b.speech_done("mcp")
        self.assertEqual(self.pushed(), [])


if __name__ == "__main__":
    unittest.main()
