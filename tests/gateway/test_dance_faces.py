"""While Bacon dances every face is a smile (4 Dec 2026: a 😅 in a dance line
put the sweaty "embarrassed" face on him mid-dance)."""

import unittest
from unittest import mock

from stackchan_mcp.tts import emoji_expression as ee


class DanceFaces(unittest.TestCase):
    def test_sweat_smile_is_happy(self):
        self.assertEqual(ee.detect_emoji_face("Let's go 😅"), "happy")

    def test_not_dancing_keeps_faces(self):
        with mock.patch("stackchan_mcp.beat.mode.get_beat_mode_snapshot", return_value={"active": False}):
            self.assertEqual(ee.detect_emoji_face("oops 😳"), "embarrassed")
            self.assertEqual(ee.dance_safe_face("thinking"), "thinking")

    def test_dancing_turns_every_face_happy(self):
        with mock.patch("stackchan_mcp.beat.mode.get_beat_mode_snapshot", return_value={"active": True}):
            for text in ("oops 😳", "hmm 🤔", "no 😢", "whoa 😱"):
                self.assertEqual(ee.detect_emoji_face(text), "happy", text)
            self.assertEqual(ee.dance_safe_face("sad"), "happy")
            self.assertEqual(ee.dance_safe_face("idle"), "idle")


if __name__ == "__main__":
    unittest.main()
