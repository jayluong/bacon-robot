"""Wake and dance-stop phrases, taken from docs/BUILD-LOG.md.

Every line here was a real miss or a real false trigger on the robot, and
each got its own fix. These tests keep those fixes from quietly breaking.

Run: ~/.local/share/uv/tools/stackchan-mcp/bin/python -m unittest discover -s tests/gateway -v
"""

import unittest

from stackchan_mcp.ears import build_wake, custom_wake, is_dance_stop, sentence_done, split_wake, split_wake_anywhere, stitch

# (what Whisper heard, the question that should be left over)
WAKES = [
    ("Hey Bacon", ""),
    ("Hey Bacon, what time is it in Tokyo?", "what time is it in Tokyo?"),
    ("Yo, Bacon.", ""),
    ("Okay Bacon, look at this", "look at this"),
    # Whisper mangling the name (gateway log, 29 November)
    ("Hey beacon what time is it", "what time is it"),
    ("Hey, Big N, good morning", "good morning"),
    # "a" is Whisper's spelling of a swallowed "hey"; the name itself is intact
    ("A bacon, what's the weather?", "what's the weather?"),
    # over a song through the robot's mic (13 Dec 2026)
    ("Say, Baker, what is the capital of Japan?", "what is the capital of Japan?"),
    ("Stay Bacon, play a video of a dog surfing.", "play a video of a dog surfing."),
    # in a busy room (18 Dec 2026)
    ("Hey vacant, I love you.", "I love you."),
    ("They vacant. It's gangster time.", "It's gangster time."),
    ("Say bacon, tell me a death joke.", "tell me a death joke."),
]

NOT_WAKES = [
    # talked about, not talked to
    "Bacon is cool",
    "I had bacon for breakfast",
    "A bacon sandwich please",
    # without STACKCHAN_WAKE_BARE=1 the bare name does not wake him
    "Bacon, tell me a joke",
    # ordinary speech
    "I think the latest model uses fewer tokens",
    "okay so the meeting is at three",
    "say bacon if you like bacon",
    "Say, what time does the baker open?",
    "The baker said hi",
    "stay baking cookies with me",
    "Say what you want",
    "Say bacon and eggs",
    "They began to leave",
    "They vacated the room at noon",
    "The house is vacant",
]

DANCE_STOPS = [
    "stop dancing", "Stop dancing.", "stop the dance", "that's enough", "okay enough", "Okay, that's enough.",
    "enough dancing", "quit dancing", "stop", "Stop.", "enough", "chill", "freeze", "halt",
    "Bacon, stop",
    "May the token stop",  # how Whisper once heard the name with "stop" over music
    "not dancing", "done dancing", "stopped dancing",
]

LYRICS = [
    "don't stop", "can't stop the feeling", "won't stop", "never stop", "I will not stop",
    "ain't stop till we get enough of this tonight",
    "we are gonna dance all night long until the morning comes",
    "",
]


class Wake(unittest.TestCase):
    def test_wakes(self):
        for text, rest in WAKES:
            with self.subTest(text=text):
                wake, question = split_wake(text)
                self.assertTrue(wake)
                self.assertEqual(question.lower(), rest.lower())

    def test_not_wakes(self):
        for text in NOT_WAKES:
            with self.subTest(text=text):
                self.assertFalse(split_wake(text)[0])

    def test_wake_inside_a_longer_segment_over_music(self):
        wake, question = split_wake_anywhere("la la la all night. Hey Bacon, what's the weather")
        self.assertTrue(wake)
        self.assertEqual(question, "what's the weather")
        self.assertFalse(split_wake_anywhere("dancing all night with the little things we love")[0])


class DanceStop(unittest.TestCase):
    def test_stops(self):
        for text in DANCE_STOPS:
            with self.subTest(text=text):
                self.assertTrue(is_dance_stop(text))

    def test_lyrics_do_not_stop_it(self):
        for text in LYRICS:
            with self.subTest(text=text):
                self.assertFalse(is_dance_stop(text))


class CustomName(unittest.TestCase):
    """The wake name, bacon. The misses are from the gateway log of 29 November."""

    def setUp(self):
        self.patterns = build_wake("bacon")

    def test_wakes(self):
        for text, rest in [
            ("Hey Bacon, can you dance?", "can you dance?"),
            ("Hey, bacon, good morning.", "good morning."),
            ("Hey bacon!", ""),
            ("Hey, Big N, good morning", "good morning"),        # heard at 10:25
            ("Hey Bake and Slop machine", "Slop machine"),       # heard at 10:34
            ("Hey beacon what time is it", "what time is it"),
            ("Well, hey there Bacon.", ""),
            ("A bacon, what's the weather?", "what's the weather?"),   # "hey" swallowed
            ("Bacon, tell me a joke", "tell me a joke"),               # no greeting, but addressed
            ("Bacon!", ""),
        ]:
            with self.subTest(text=text):
                self.assertEqual(custom_wake(text, self.patterns), (True, rest))

    def test_not_wakes(self):
        for text in [
            "I had bacon for breakfast",
            "A bacon sandwich please",
            "Bacon is the best part",
            "Bacon and eggs",
            "Hey baby, you can't do that",
            "Hey, bake the cookies",
            "They began to leave.",
            "Okay.",
            "Hey, what's for dinner?",
        ]:
            with self.subTest(text=text):
                self.assertFalse(custom_wake(text, self.patterns)[0])

    def test_name_alone_only_counts_first(self):
        self.assertFalse(custom_wake("Bacon, too.", self.patterns, bare=False)[0])


if __name__ == "__main__":
    unittest.main()


class WakeWhileDancing(unittest.TestCase):
    """The dance listener's overlapping windows, as heard on 13 Dec 2026."""

    def test_stitched_from_overlapping_windows(self):
        q = split_wake_anywhere("Hey Bacon, show me a picture of the re-")[1]
        self.assertFalse(sentence_done(q))
        q = stitch(q, "bacon. Show me a picture of the red finger.")
        self.assertEqual(q, "show me a picture of the red finger.")
        self.assertTrue(sentence_done(q))

    def test_unrelated_window_leaves_it_alone(self):
        self.assertEqual(stitch("show me a picture", "Duh, duh, duh, duh"), "show me a picture")
