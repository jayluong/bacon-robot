import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))
import gestures


class Pick(unittest.TestCase):
    def name(self, text):
        return gestures.pick(text, random.Random(1))[0]

    def test_words_choose_the_gesture(self):
        self.assertEqual(self.name("No, that's not on your calendar."), "shake")
        self.assertEqual(self.name("😄 Yeah, all set."), "nod")
        self.assertEqual(self.name("Let me check that."), "glance")
        self.assertEqual(self.name("Want me to dig deeper?"), "tilt")
        self.assertEqual(self.name("That is huge!"), "bob")
        self.assertEqual(self.name("It is twelve degrees and cloudy in Toronto with a light wind today."), "sweep")
        self.assertEqual(self.name("😄"), "none")

    def test_more_words_more_moves(self):
        self.assertEqual(self.name("I don't know, maybe Tuesday."), "shrug")
        self.assertEqual(self.name("No idea."), "shrug")                    # not a head shake
        self.assertEqual(self.name("Whoa, that is a lot of email."), "recoil")
        self.assertEqual(self.name("No way!"), "recoil")
        self.assertEqual(self.name("😄 Hey, welcome back."), "perk")
        self.assertEqual(self.name("Ha ha, good one."), "chuckle")
        self.assertEqual(self.name("Here it is."), "present")

    def test_the_feeling_sets_the_posture(self):
        def name(text, mood):
            return gestures.pick(text, random.Random(3), mood=mood)[0]
        for mood, postures in gestures.POSTURES.items():
            self.assertIn(name("The meeting moved to four.", mood), [n for n, _ in postures], mood)
        self.assertIn(name("Is that really the price?", "angry"), ("glare", "huff"))   # a feeling beats the question tilt
        self.assertEqual(name("No, that is wrong.", "angry"), "shake")                 # words beat the feeling
        self.assertEqual(name("Is that the price?", "calm"), "tilt")                   # calm has no posture of its own
        self.assertEqual(name("Is that the price?", None), "tilt")

    def test_a_feeling_does_not_always_look_the_same(self):
        seen = {gestures.pick("Fine.", random.Random(i), mood="proud")[0] for i in range(30)}
        self.assertEqual(seen, {"chin_up", "strut"})

    def test_every_move_is_short_and_within_reach(self):
        import moods
        self.assertEqual(set(moods.COLOURS) - set(gestures.POSTURES), {"calm", "happy"})
        every = list(gestures.WORD_MOVES.items()) + [p for ps in gestures.POSTURES.values() for p in ps]
        for name, moves in every:
            self.assertLessEqual(len(moves), 5, name)                       # each step is a trip over the Wi-Fi
            for side in (-1, 1):
                for yaw, pitch, speed, wait in gestures._steps(moves, side):
                    self.assertTrue(abs(yaw) <= 25 and abs(pitch) <= 14, (name, yaw, pitch))
                    self.assertIn(speed, ("low", "mid", "high"))
                    self.assertLessEqual(wait, 1.0)
        self.assertEqual(gestures._steps([("10s", 1, "mid", 0.0), ("-10s", 1, "mid", 0.0)], -1)[0][0], -10)

    def test_moves_that_return_end_at_base(self):
        for text in ("No.", "Yes.", "Wow!"):
            self.assertEqual(gestures.pick(text, random.Random(2))[1][-1][:2], (0, 0))

    def test_targets_stay_inside_the_neck_limits(self):
        self.assertEqual(gestures.target((68, 10), (20, -10, "mid", 0)), (70, 8))
        self.assertEqual(gestures.target((-68, 58), (-20, 10, "mid", 0)), (-70, 60))


class Ring(unittest.TestCase):
    def test_every_gesture_with_lights_paints_twelve_real_colours_then_lets_go(self):
        names = set(gestures.WORD_MOVES) | {n for ps in gestures.POSTURES.values() for n, _ in ps}
        self.assertEqual(set(gestures.ACCENTS), names)
        for name, (_, _, seconds) in gestures.ACCENTS.items():
            self.assertTrue(0.5 <= seconds <= 2.0, name)
            for t in (0.0, seconds / 3, seconds * 0.99):
                frame = gestures.ring(name, t, (0, 70, 200))
                self.assertEqual(len(frame), 12, name)
                self.assertTrue(all(len(c) == 3 and all(0 <= v <= 255 for v in c) for c in frame), name)
                if t < seconds / 2:                                         # some die away by the end
                    self.assertGreater(max(max(c) for c in frame), 60, name)
            self.assertIsNone(gestures.ring(name, seconds))
        self.assertIsNone(gestures.ring("drift", 0.1))
        self.assertIsNone(gestures.ring("sweep", 0.1))

    def test_the_colours_match_the_gesture(self):
        nod = gestures.ring("nod", 0.9)
        self.assertTrue(all(g > r and g > b for r, g, b in nod))            # yes is green
        shake = gestures.ring("shake", 0.0)
        self.assertEqual({tuple(c) for c in shake[:6]}, {(255, 0, 0)})      # no is red, one side at a time
        self.assertLess(max(shake[6]), 40)
        self.assertNotEqual(gestures.ring("shake", 0.0), gestures.ring("shake", 0.3))
        self.assertEqual(gestures.ring("recoil", 0.0)[0], [255, 255, 255])
        # A gesture with no colour of its own borrows the mood's.
        self.assertTrue(all(c[0] == 0 and c[2] > c[1] for c in gestures.ring("glance", 0.3, (0, 70, 200))))

    def test_can_be_turned_off(self):
        from unittest import mock
        with mock.patch.object(gestures, "RING", False):
            self.assertIsNone(gestures.ring("nod", 0.1))


if __name__ == "__main__":
    unittest.main()
