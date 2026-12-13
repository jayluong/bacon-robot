"""The ears' endpointer: when does an utterance end?

Room noise right after a command used to hold the utterance open for over
two seconds (13 Dec 2026). The speech detector ends it on the pause.
"""

import array
import math
import random
import unittest
import wave
from pathlib import Path

from stackchan_mcp.ears import WIN_MS, Segmenter, StreamVad

FIXTURE = Path(__file__).parent / "fixtures" / "hey-bacon-spain.wav"
RATE = 16000


def noise(seconds: float, dbfs: float, seed: int = 1) -> bytes:
    """Steady noise, like a fan or a busy room."""
    rnd = random.Random(seed)
    amp = 32768 * 10 ** (dbfs / 20) * math.sqrt(3)
    return array.array("h", (int(rnd.uniform(-amp, amp)) for _ in range(int(seconds * RATE)))).tobytes()


def feed(seg: Segmenter, pcm: bytes, step: int = 1920) -> list[tuple[float, bytes, int]]:
    """Feed in network-sized pieces; return (time the utterance ended, pcm, speech_ms)."""
    out = []
    for i in range(0, len(pcm), step):
        for utt, ms in seg.feed(pcm[i:i + step]):
            out.append(((i + step) / 2 / RATE, utt, ms))
    return out


class ScriptedVad:
    """A detector that says speech exactly where the test says."""

    def __init__(self, speech: list[tuple[float, float]]):
        self.speech, self.t, self.prob = speech, 0.0, 0.0

    def feed(self, samples) -> float:
        self.t += len(samples) / RATE
        self.prob = 0.9 if any(a <= self.t < b for a, b in self.speech) else 0.05
        return self.prob


class Logic(unittest.TestCase):
    def test_loud_noise_after_speech_does_not_hold_it_open(self):
        # 1 s quiet, 2 s "speech" (loud), then 4 s of loud non-speech.
        pcm = noise(1, -60) + noise(2, -25, 2) + noise(4, -28, 3)
        seg = Segmenter(vad=ScriptedVad([(1.0, 3.0)]))
        got = feed(seg, pcm)
        self.assertEqual(len(got), 1)
        ended = got[0][0]
        self.assertLess(ended - 3.0, 0.8, f"ended {ended - 3.0:.2f}s after the speech")

    def test_loud_noise_alone_is_not_an_utterance(self):
        seg = Segmenter(vad=ScriptedVad([]))
        self.assertEqual(feed(seg, noise(1, -60) + noise(3, -25, 2) + noise(1, -60)), [])

    def test_short_pause_inside_a_command_does_not_end_it(self):
        pcm = noise(1, -60) + noise(1.2, -25, 2) + noise(0.3, -60, 3) + noise(1.2, -25, 4) + noise(2, -60, 5)
        seg = Segmenter(vad=ScriptedVad([(1.0, 2.2), (2.5, 3.7)]))
        got = feed(seg, pcm)
        self.assertEqual(len(got), 1)

    def test_without_a_detector_loudness_decides(self):
        seg = Segmenter(vad=False)
        got = feed(seg, noise(1, -60) + noise(1.5, -25, 2) + noise(2, -60, 3))
        self.assertEqual(len(got), 1)


@unittest.skipIf(StreamVad.load() is None, "speech detector not installed")
class RealSpeech(unittest.TestCase):
    def test_command_then_room_noise_ends_quickly(self):
        with wave.open(str(FIXTURE)) as w:
            speech = w.readframes(w.getnframes())
        spoken = len(speech) / 2 / RATE
        pcm = noise(1, -55) + speech + noise(4, -42, 7)   # noise loud enough to fool loudness
        got = feed(Segmenter(), pcm)
        self.assertTrue(got, "no utterance")
        ended, utt, _ = got[0]
        self.assertLess(ended - (1 + spoken), 1.0, f"ended {ended - 1 - spoken:.2f}s after the command")
        self.assertGreater(len(utt) / 2 / RATE, spoken - 0.2, "the command was cut short")
        # The old loudness endpointer kept going on the same noise.
        old = feed(Segmenter(vad=False), pcm)
        self.assertTrue(not old or old[0][0] - (1 + spoken) > 1.5)


class Posted(unittest.TestCase):
    def test_utterance_carries_word_times(self):
        """The brain cuts a command at a voice change from these (13 Dec 2026:
        a word count under the same name went out instead, and every wake failed)."""
        import asyncio
        from unittest import mock

        from stackchan_mcp.ears import Ears, MusicDetector

        e = Ears.__new__(Ears)
        e._stt_lock, e._voiced_ms, e._last_wake_post, e._last_start_post = asyncio.Lock(), 1500, 0.0, 0.0
        e.music, e.seg = MusicDetector(), Segmenter(vad=False)
        times = [[0.0, 0.4, "Hey"], [0.4, 0.8, "Bacon,"], [1.0, 1.3, "hello"]]

        def transcribe(pcm, vad=True):
            e._words = times
            return "Hey Bacon, hello", -0.2
        posted = []

        async def post(payload):
            posted.append(payload)
        with mock.patch.object(e, "_transcribe", side_effect=transcribe), \
                mock.patch.object(e, "_post", side_effect=post), mock.patch.object(e, "_save_utterance", return_value="c.wav"):
            asyncio.run(e._handle(b"\0\0" * 16000, 1500))
        self.assertEqual(posted[0]["words"], times)
        self.assertTrue(posted[0]["wake"])


class SpotterDuplicate(unittest.TestCase):
    def test_rest_of_a_spotted_command_is_recognised(self):
        import time

        from stackchan_mcp.ears import Ears

        e = Ears.__new__(Ears)
        e._spot_said = (time.monotonic(), "Say, Baker, what is the capital of Japan?")
        self.assertTrue(e.spotted_already("what is the capital of Japan?"))
        self.assertTrue(e.spotted_already("Baker, what is the capital of Japan? La la la"))
        self.assertFalse(e.spotted_already("and how many people live there?"))
        e._spot_said = (time.monotonic() - 30, "Say, Baker, what is the capital of Japan?")
        self.assertFalse(e.spotted_already("what is the capital of Japan?"))


if __name__ == "__main__":
    unittest.main()
