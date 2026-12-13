"""Cutting a command where another voice carries on (13 Dec 2026)."""

import asyncio
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))
import voice  # noqa: E402

RATE = 16000


def tone_clip(parts: list[tuple[float, float, int]], seconds: float) -> str:
    """A WAV with a tone per (start, end, Hz): one pitch stands for one voice."""
    t = np.arange(int(seconds * RATE)) / RATE
    audio = np.zeros_like(t)
    for start, end, hz in parts:
        on = (t >= start) & (t < end)
        audio[on] += 0.3 * np.sin(2 * np.pi * hz * t[on])
    path = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes((audio * 32767).astype(np.int16).tobytes())
    return path


def fake_embed(audio: np.ndarray) -> np.ndarray:
    """Stand-in voice model: how much of the slice is the 200 Hz 'voice' vs the 600 Hz one."""
    spec = np.abs(np.fft.rfft(audio))
    f = np.fft.rfftfreq(len(audio), 1 / RATE)
    v = np.array([spec[(f > 150) & (f < 250)].sum(), spec[(f > 550) & (f < 650)].sum()]) + 1e-9
    return v / np.linalg.norm(v)


WORDS_ONE = [[0.0, 0.5, "Hey"], [0.5, 0.8, "Bacon,"], [1.2, 1.5, "what's"], [1.5, 1.6, "the"],
             [1.6, 1.9, "capital"], [1.9, 2.1, "of"], [2.1, 2.3, "Italy?"]]
WORDS_TWO = WORDS_ONE + [[3.1, 3.2, "I"], [3.2, 3.4, "think"], [3.4, 3.6, "the"], [3.6, 3.8, "game"],
                         [3.8, 4.2, "starts"], [4.2, 4.5, "at"], [4.5, 4.7, "eight."]]
QUESTION_TWO = "what's the capital of Italy? I think the game starts at eight."


class Cut(unittest.TestCase):
    def setUp(self):
        self.v = voice.Voice()
        self.v.profile = None
        patcher = mock.patch.object(self.v, "embed_audio", side_effect=fake_embed)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_another_voice_after_the_command_is_cut_off(self):
        clip = tone_clip([(0, 2.3, 200), (3.1, 4.7, 600)], 5.2)
        self.assertTrue(self.v.may_cut(WORDS_TWO, QUESTION_TWO))
        self.assertEqual(self.v.own_words(clip, WORDS_TWO, QUESTION_TWO), "what's the capital of Italy?")
        self.assertIsNotNone(self.v.session)   # the chat is locked to the wake speaker

    def test_one_voice_is_left_whole(self):
        clip = tone_clip([(0, 4.7, 200)], 5.2)
        self.assertEqual(self.v.own_words(clip, WORDS_TWO, QUESTION_TWO), QUESTION_TWO)

    def test_cut_lands_on_the_pause_not_inside_the_owners_last_word(self):
        # Word times from a real clip (13 Dec 2026): the other voice began 0.58 s
        # after "Italy?", and the slice starting at "Italy?" already scored low.
        words = [[0.0, 0.42, "Hey"], [0.42, 0.74, "Bacon,"], [1.06, 1.22, "what"], [1.22, 1.38, "is"],
                 [1.38, 1.54, "the"], [1.54, 1.82, "capital"], [1.82, 2.08, "of"], [2.08, 2.24, "Italy?"],
                 [2.82, 2.94, "I"], [2.94, 3.16, "think"], [3.16, 3.36, "the"], [3.36, 3.58, "game"],
                 [3.58, 3.96, "starts"], [3.96, 4.22, "at"], [4.22, 4.40, "8."], [4.40, 4.90, "Did"],
                 [4.90, 5.04, "you"], [5.04, 5.32, "remember"]]
        question = "what is the capital of Italy? I think the game starts at 8. Did you remember"
        clip = tone_clip([(0, 2.24, 200), (2.82, 5.32, 600)], 5.6)
        self.assertEqual(self.v.own_words(clip, words, question), "what is the capital of Italy?")

    def test_cut_ignores_word_times_stretched_over_the_pause(self):
        # The live transcript gave "I" 2.28-2.94 s; the room was quiet 2.45-2.83.
        words = [[0.0, 0.42, "Hey"], [0.42, 0.74, "Bacon,"], [1.06, 1.22, "what"], [1.22, 1.42, "is"],
                 [1.42, 1.56, "the"], [1.56, 1.86, "capital"], [1.86, 2.12, "of"], [2.12, 2.28, "Italy?"],
                 [2.28, 2.94, "I"], [2.94, 3.20, "think"], [3.20, 3.40, "the"], [3.40, 3.62, "game"],
                 [3.62, 4.00, "starts"], [4.00, 4.30, "now."], [4.30, 4.80, "Did"], [4.80, 5.00, "you"]]
        question = "what is the capital of Italy? I think the game starts now. Did you"
        clip = tone_clip([(0, 2.45, 200), (2.83, 5.0, 600)], 5.4)
        self.assertEqual(self.v.own_words(clip, words, question), "what is the capital of Italy?")

    def test_no_word_times_is_not_checked(self):
        for words in (None, 7, "x", []):
            self.assertFalse(self.v.may_cut(words, QUESTION_TWO))

    def test_short_command_is_not_checked(self):
        self.assertFalse(self.v.may_cut(WORDS_ONE, "what's the capital of Italy?"))

    def test_locked_voiceprint_comes_from_the_wake_speaker_only(self):
        clip = tone_clip([(0, 2.3, 200), (3.1, 4.7, 600)], 5.2)
        self.v.own_words(clip, WORDS_TWO, QUESTION_TWO)
        self.assertGreater(self.v.session[0], 0.9)


class Lock(unittest.TestCase):
    def test_short_wake_does_not_wait_for_the_voiceprint(self):
        import brain
        b = brain.Brain.__new__(brain.Brain)
        b.voice = voice.Voice()
        b.voice_task, b.cut_question = None, ""

        def slow_begin(clip):
            import time
            time.sleep(0.3)

        async def run():
            with mock.patch.object(b.voice, "begin_session", side_effect=slow_begin):
                t = asyncio.get_running_loop().time()
                await b.start_voice_lock({"wake": True, "clip": "x.wav", "words": WORDS_ONE}, "what's the capital of Italy?")
                waited = asyncio.get_running_loop().time() - t
                await b.voice_settled()
                return waited
        self.assertLess(asyncio.run(run()), 0.1)


if __name__ == "__main__":
    unittest.main()
