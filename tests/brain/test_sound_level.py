"""Sound effects are no louder than EFFECT_PEAK (brain/sounds.py)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import sounds  # noqa: E402


class Level(unittest.TestCase):
    def test_a_loud_effect_is_brought_down_and_a_quiet_one_left_alone(self):
        # 22 Dec 2026: a rimshot peaking at -0.9 dB cracked on the robot's speaker.
        loud = (np.sin(np.linspace(0, 400, 16000)) * 0.9 * 32767).astype(np.int16)
        self.assertLessEqual(int(np.abs(sounds.leveled(loud)).max()), int(sounds.EFFECT_PEAK * 32767) + 1)
        quiet = (loud * 0.2).astype(np.int16)
        self.assertIs(sounds.leveled(quiet), quiet)

    def test_an_effect_made_before_is_leveled_when_it_is_used(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sounds, "EFFECTS_DIR", Path(tmp)):
            loud = (np.sin(np.linspace(0, 400, 16000)) * 0.9 * 32767).astype(np.int16)
            what = "a comedy drum rimshot"
            import hashlib
            name = hashlib.sha1(f"{what}|".encode()).hexdigest()[:10]
            path = Path(tmp) / f"{sounds._slug(what)}-{name}.wav"
            sounds._write(path, loud)
            with mock.patch.object(sounds, "_post") as post:
                self.assertEqual(sounds.effect(what), str(path))
                post.assert_not_called()
            self.assertLessEqual(int(np.abs(sounds.read(str(path))).max()), int(sounds.EFFECT_PEAK * 32767) + 1)


if __name__ == "__main__":
    unittest.main()
