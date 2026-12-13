import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))
import moods


class Read(unittest.TestCase):
    def test_emoji_wins(self):
        self.assertEqual(moods.read("😠 Great, another meeting."), "angry")
        self.assertEqual(moods.read("🤩 Tickets are booked."), "excited")
        self.assertEqual(moods.read("😌 All quiet today."), "calm")

    def test_words_when_no_emoji(self):
        self.assertEqual(moods.read("Sorry, I could not find it."), "sad")
        self.assertEqual(moods.read("Let me check that."), "thinking")
        self.assertEqual(moods.read("That is awesome."), "excited")
        self.assertIsNone(moods.read("It is twelve degrees in Toronto."))

    def test_the_new_feelings(self):
        self.assertEqual(moods.read("😂 You did what?"), "laughing")
        self.assertEqual(moods.read("😏 Sure you did."), "cheeky")
        self.assertEqual(moods.read("😕 Which one is that?"), "confused")
        self.assertEqual(moods.read("😨 Please don't unplug me."), "scared")
        self.assertEqual(moods.read("Ha ha, good one."), "laughing")
        self.assertEqual(moods.read("Wait, what happened to the file."), "confused")

    def test_every_mood_has_a_face_and_an_animation_in_its_own_colour(self):
        faces = {"idle", "happy", "thinking", "sad", "surprised", "embarrassed"}
        for mood in moods.COLOURS:
            self.assertIn(moods.FACE[mood], faces, mood)
            frames = [moods.frame(mood, t / 6) for t in range(18)]
            for f in frames:
                self.assertEqual(len(f), 12, mood)
                self.assertTrue(all(len(c) == 3 and all(0 <= v <= 255 for v in c) for c in f), mood)
            self.assertGreater(len({str(f) for f in frames}), 3, mood)      # it moves

    def test_every_mood_has_a_colour(self):
        self.assertEqual(set(moods.EMOJI), set(moods.COLOURS))
        self.assertTrue(all(m in moods.COLOURS for m, _ in moods.WORDS))


if __name__ == "__main__":
    unittest.main()
