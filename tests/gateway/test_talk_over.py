"""Talk-over (ears.py): the robot's own words coming back are not the owner, and a bare "stop" is."""

import unittest

from stackchan_mcp import ears

SAID = "Keyboard Cat is a classic. It starts playing right now, enjoy the show."


class TalkOver(unittest.TestCase):
    def test_its_own_words_are_an_echo_even_with_gaps(self):
        self.assertTrue(ears.is_echo("it starts playing right now", SAID))
        self.assertTrue(ears.is_echo("Keyboard cat is classic, enjoy", SAID))

    def test_the_owners_words_are_not(self):
        for text in ("stop", "what time is it", "turn the lights off please"):
            self.assertFalse(ears.is_echo(text, SAID), text)
        self.assertFalse(ears.is_echo("stop", ""))

    def test_stop_words(self):
        for text in ("Stop.", "okay stop", "Shut up!", "that's enough", "hold on", "Stop talking please."):
            self.assertTrue(ears.OVER_STOP.match(text), text)
        for text in ("stop by the shop later", "I can't wait for the weekend", "enough food for two"):
            self.assertFalse(ears.OVER_STOP.match(text), text)


if __name__ == "__main__":
    unittest.main()
