"""brain.EIGHT_ASK: the eight ball's direct route, including Whisper's mishearings."""

import os
import sys
import unittest
from pathlib import Path

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402


class EightAsk(unittest.TestCase):
    def test_heard_forms_start_the_ball(self):
        for said in ("magic eight ball. Will Sam win the lottery?", "magic 8-ball", "eightball, will it rain",
                     "magic a fall will Sam win the lottery", "magic 8 bowl", "magic ate ball", "magic ball"):
            self.assertTrue(brain.EIGHT_ASK.search(said), said)

    def test_ordinary_talk_does_not(self):
        for said in ("throw me the ball", "it was a bad fall", "that was magic", "a magic trick", "the ball is red"):
            self.assertFalse(brain.EIGHT_ASK.search(said), said)

    def test_the_question_counts_as_asked(self):
        rest = brain.EIGHT_ASK.sub("", "magic a fall will Sam win the lottery")
        self.assertGreaterEqual(len(rest.split()), 3)


class LightShowAsk(unittest.TestCase):
    def test_heard_forms(self):
        for said, pattern in (("Rainbow Light Show.", "rainbow"), ("Firelight Show.", "fire"), ("rainbow like show", "rainbow"),
                              ("do a light show", None), ("police lights show", "police")):
            m = brain.LIGHT_SHOW_ASK.search(said)
            self.assertTrue(m, said)
            self.assertEqual((m.group("p") or m.group("q") or "").lower() or None, pattern, said)

    def test_ordinary_talk(self):
        for said in ("I'd like show tickets", "the lights are too bright", "what a show"):
            self.assertFalse(brain.LIGHT_SHOW_ASK.search(said), said)


if __name__ == "__main__":
    unittest.main()
