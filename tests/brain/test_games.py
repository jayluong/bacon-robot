"""Party games (brain/games.py): Simon says and doodle guess, against a fake robot."""

import asyncio
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import fun  # noqa: E402
import games  # noqa: E402


class FakeMcp:
    def __init__(self, on_say=None):
        self.calls = []
        self.on_say = on_say

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        if name == "say" and self.on_say:
            self.on_say(args["text"])
        out = '{"ok": true}'
        return SimpleNamespace(content=[SimpleNamespace(text=out)], isError=False)


def make_brain(d):
    b = brain.Brain()
    b.fun._state = lambda: getattr(b, "_st", {})
    b.fun._save = lambda st: setattr(b, "_st", st)
    b.attention = mock.AsyncMock()
    return b


class SimonPlan(unittest.TestCase):
    def test_plan_rules(self):
        for seed in range(50):
            plan = games.simon_plan(rng=random.Random(seed))
            self.assertEqual(len(plan), games.SIMON_ROUNDS)
            self.assertTrue(plan[0][1] and plan[1][1])                     # the first two are real
            for (a, s), (b, t) in zip(plan, plan[1:]):
                self.assertNotEqual(a, b)                                  # never the same action twice
                self.assertTrue(s or t)                                    # never two traps in a row

    def test_time_to_act_shrinks_to_a_floor(self):
        self.assertEqual(games.simon_window(1), games.SIMON_FIRST_S)
        self.assertGreater(games.simon_window(3), games.simon_window(8))
        self.assertEqual(games.simon_window(50), games.SIMON_MIN_S)


class SimonGame(unittest.TestCase):
    def play(self, plan, player):
        """player(action, said) -> robot event kind to send, or None."""
        with tempfile.TemporaryDirectory() as d:
            b = make_brain(d)
            rounds = iter(plan)
            current = {}

            spoken = {v[0] for v in games.SIMON_ACTIONS.values()}

            def on_say(text):
                words = text.split("] ")[-1].rstrip("!").lower()
                if words.removeprefix("simon says, ") in spoken:
                    action, said = next(rounds)
                    kind = player(action, said)
                    if kind is not None:
                        b.fun.offer(kind)

            mcp = FakeMcp(on_say)
            with mock.patch.object(games, "simon_plan", lambda: list(plan)), \
                    mock.patch.object(games, "simon_window", lambda n: 0.15), \
                    mock.patch.object(fun.Fun, "show", mock.AsyncMock(return_value=True)):
                score = asyncio.run(games.simon_says(b, mcp))
            return score, b, mcp

    def test_doing_every_real_one_and_skipping_traps_scores_each_round(self):
        plan = [("head", True), ("shake", True), ("wave", False), ("lift", True)]
        first = lambda a, s: next(iter(games.SIMON_ACTIONS[a][2])) if s else None
        score, b, _ = self.play(plan, first)
        self.assertEqual(score, 4)
        self.assertEqual(b._st["simon_best"], 4)
        self.assertIsNone(b.fun.game_events)

    def test_falling_for_a_trap_ends_it(self):
        plan = [("head", True), ("shake", True), ("wave", False), ("lift", True)]
        always = lambda a, s: next(iter(games.SIMON_ACTIONS[a][2]))
        score, _, _ = self.play(plan, always)
        self.assertEqual(score, 2)

    def test_too_slow_ends_it(self):
        plan = [("head", True), ("shake", True)]
        score, _, _ = self.play(plan, lambda a, s: None)
        self.assertEqual(score, 0)

    def test_a_different_sensor_firing_does_not_knock_you_out(self):
        # A tap on the head also jolts the motion sensor: only the named action counts.
        plan = [("head", True), ("lift", False), ("shake", True)]
        sent = {"head": ("touch", "tap"), "lift": ("touch", "tap"), "shake": ("motion", "shake")}
        score, _, _ = self.play(plan, lambda a, s: sent[a])
        self.assertEqual(score, 3)


class DoodleGuess(unittest.TestCase):
    def test_every_drawing_renders_every_shape(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "PHOTOS", Path(d)):
            for word, (_, bg, shapes) in games.DRAWINGS.items():
                clip, final, n = fun.doodle(shapes, bg, "guess", 1400)
                self.assertEqual(n, len(shapes), word)
                self.assertTrue(Path(clip).exists())

    def test_guesses(self):
        right = [("ice cream", "is it an ice cream cone?"), ("cat", "A cat!"), ("car", "cars"), ("boat", "sailboat"),
                 ("rocket", "a space ship")]
        wrong = [("sun", "sunday"), ("moon", "moonlight"), ("cat", "dog"), ("car", "scary")]
        for word, heard in right:
            self.assertTrue(games.is_guess_right(word, heard), (word, heard))
        for word, heard in wrong:
            self.assertFalse(games.is_guess_right(word, heard), (word, heard))

    def run_round(self, guesses):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "PHOTOS", Path(d)):
            b = make_brain(d)
            mcp = FakeMcp()

            async def go():
                async def shout():
                    await asyncio.sleep(0.15)       # after his "shout your guesses" line
                    for g in guesses:
                        await asyncio.sleep(0.05)
                        await b.utterances.put({"event": "utterance", "text": g, "question": g})
                asyncio.create_task(shout())
                with mock.patch.object(games, "DOODLE_GUESS_S", 0.6), mock.patch.object(games, "DOODLE_HINT_AT", 0.3), \
                        mock.patch.object(fun.Fun, "show", mock.AsyncMock(return_value=True)):
                    return await games.doodle_guess(b, mcp, word="snowman")
            return asyncio.run(go()), mcp

    def test_right_guess_wins_after_wrong_ones(self):
        (word, got), mcp = self.run_round(["a ghost?", "is it a snow man"])
        self.assertEqual((word, got), ("snowman", True))
        said = [a["text"] for n, a in mcp.calls if n == "say"]
        self.assertTrue(any("snowman" in t for t in said), said)
        self.assertIn(("set_all_leds", {"r": 255, "g": 0, "b": 0}), mcp.calls)    # the red flash for "a ghost?"

    def test_nobody_gets_it_hint_then_reveal(self):
        (word, got), mcp = self.run_round(["a dog", "a cloud"])
        self.assertFalse(got)
        said = " ".join(a["text"] for n, a in mcp.calls if n == "say")
        self.assertIn("starts with S", said)
        self.assertIn("snowman", said)


class Drawings(unittest.TestCase):
    def test_every_drawing_takes_at_least_six_steps(self):
        # Jay, 14 Dec 2026: the banana was three shapes and obvious at once.
        for word, (_, _, shapes) in games.DRAWINGS.items():
            self.assertGreaterEqual(len(shapes), 6, word)


class Triggers(unittest.TestCase):
    def test_asks(self):
        for q in ("let's play simon says", "Simon says", "play simon says with us"):
            self.assertTrue(games.SIMON_ASK.search(q), q)
        for q in ("pictionary", "let's play doodle guess", "draw something and we'll guess",
                  "Hey bacon, let's play dictionary", "can we play a game of dictionary"):
            self.assertTrue(games.DOODLE_ASK.search(q), q)
        for q in ("draw me a cat", "what did simon say about the meeting", "look it up in the dictionary",
                  "what does the dictionary say about play"):
            self.assertFalse(games.SIMON_ASK.search(q) or games.DOODLE_ASK.search(q), q)


if __name__ == "__main__":
    unittest.main()


class FollowRoute(unittest.TestCase):
    """"Follow me" and "stop following" are switched by the brain, not the model."""

    def test_requests(self):
        for q in ("follow me", "Follow me.", "please follow me", "keep your eyes on me"):
            self.assertTrue(brain.FOLLOW_ASK.search(q) and not brain.UNFOLLOW_ASK.search(q), q)
        for q in ("stop following me", "Stop following.", "stop watching me", "quit tracking me"):
            self.assertTrue(brain.UNFOLLOW_ASK.search(q), q)

    def test_not_requests(self):
        for q in ("I will follow up later", "can you follow the recipe", "stop it", "who do you follow on youtube"):
            self.assertFalse(brain.FOLLOW_ASK.search(q) or brain.UNFOLLOW_ASK.search(q), q)


class KeepPhotoWithoutCard(unittest.TestCase):
    """A robot with no memory card still keeps the photo, on the computer."""

    def test_falls_back_to_the_computer(self):
        import sdcard
        with tempfile.TemporaryDirectory() as d:
            shot = Path(d) / "shot.jpg"
            shot.write_bytes(b"jpeg")

            async def call(mcp, tool, /, **args):           # like Brain.call: the tool name is positional-only
                if tool == "sd":
                    return {"ok": False, "error": "no card"}
                if tool == "take_photo":
                    return {"ok": True, "image_path": str(shot)}
                return {"ok": True}
            with mock.patch.object(sdcard, "PHOTOS", Path(d) / "photos"), \
                    mock.patch.object(sdcard, "_sd", lambda call, mcp, **a: call(mcp, "sd", **a)):
                kept = asyncio.run(sdcard.keep_photo(call, "mcp", "us at the desk"))
            self.assertTrue(kept.endswith("-us-at-the-desk.jpg"), kept)
            self.assertEqual(Path(kept).read_bytes(), b"jpeg")


class KeepPhotoWithCard(unittest.TestCase):
    """14 Dec 2026: downloads from the card restarted the robot, so nothing is downloaded."""

    def test_saved_on_the_card_and_the_computer_copy_is_a_plain_photo(self):
        import sdcard
        with tempfile.TemporaryDirectory() as d:
            shot = Path(d) / "shot.jpg"
            shot.write_bytes(b"jpeg")
            tools = []

            async def call(mcp, tool, /, **args):
                tools.append(tool if tool != "sd" else f"sd {args.get('op')}")
                if tool == "sd":
                    return {"ok": True, "path": f"p/{args['name']}.jpg"}
                if tool == "take_photo":
                    return {"ok": True, "image_path": str(shot)}
                return {"ok": True}
            with mock.patch.object(sdcard, "PHOTOS", Path(d) / "photos"), \
                    mock.patch.object(sdcard, "_sd", lambda call, mcp, **a: call(mcp, "sd", **a)):
                kept = asyncio.run(sdcard.keep_photo(call, "mcp", "us"))
                synced = asyncio.run(sdcard.sync_photos(call, "mcp"))
            self.assertEqual(tools, ["sd photo", "take_photo"])
            self.assertTrue(Path(kept).name.startswith("card-keep-"), kept)
            self.assertEqual(synced, 0)


class PictureRoute(unittest.TestCase):
    """"Show me a picture of X" is handled by the brain, not the model."""

    def test_requests(self):
        for q, what in (("show me a picture of a red panda.", "a red panda"),
                        ("Can you show me a photo of the Eiffel Tower?", "the Eiffel Tower"),
                        ("find me pictures of cats", "cats")):
            m = brain.PICTURE_ASK.match(q)
            self.assertTrue(m, q)
            self.assertEqual(m.group("what"), what)

    def test_not_requests(self):
        for q in ("show me what you see", "take a picture of us", "what does a picture of a cat look like"):
            self.assertIsNone(brain.PICTURE_ASK.match(q), q)
