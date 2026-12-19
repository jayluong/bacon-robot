"""Jokes he told lately go with the next request for one (brain.py)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402


class ToldJokes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(brain, "JOKES_FILE", Path(tmp.name) / "jokes.json")
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_setup_is_kept_and_sent_with_the_next_request(self):
        # 18 Dec 2026: the same egg joke at 10:48 and again at 18:49.
        brain.keep_joke("😄 Why don't eggs tell jokes? *beat* They'd crack each other up. *chuckle*")
        asked = brain.with_told_jokes("tell me a dad joke")
        self.assertTrue(asked.startswith("tell me a dad joke ["))
        self.assertIn("Why don't eggs tell jokes?", asked)
        self.assertNotIn("crack", asked)

    def test_an_opener_is_not_taken_for_the_setup(self):
        # 18 Dec 2026, for "tell me a dad told".
        brain.keep_joke("🤔 A dad joke, huh? Alright, here we go. Why don't scientists trust atoms? *beat* "
                        "Because they make up everything.")
        self.assertEqual(brain.recent_jokes(), ["Why don't scientists trust atoms?"])

    def test_no_jokes_yet_leaves_the_question_alone(self):
        self.assertEqual(brain.with_told_jokes("tell me a joke"), "tell me a joke")

    def test_a_joke_is_kept_once_and_only_the_latest_are_kept(self):
        for n in range(brain.JOKES_KEPT + 5):
            brain.keep_joke(f"Joke number {n} goes here?")
        brain.keep_joke("Joke number 34 goes here? Yes.")
        jokes = brain.recent_jokes()
        self.assertEqual(len(jokes), brain.JOKES_KEPT)
        self.assertEqual(jokes[-1], "Joke number 34 goes here?")
        self.assertEqual(jokes.count("Joke number 34 goes here?"), 1)

    def test_a_short_reply_is_not_a_joke(self):
        brain.keep_joke("Nope.")
        self.assertEqual(brain.recent_jokes(), [])


if __name__ == "__main__":
    unittest.main()
