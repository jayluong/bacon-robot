"""Conversation voice lock and unfinished-command joining (8 Dec 2026).

Whoever says the wake phrase owns the chat: follow-ups in another voice are
ignored, and a command that stops mid-sentence waits for the same speaker
to say the rest. No robot and no voice model: embeddings are faked.

Run: PYTHONPATH=src/gateway .venv/bin/python -m unittest tests/brain/test_voice_lock.py -v
"""

import asyncio
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

os.environ["BACON_AGENT"] = "0"  # never start a Claude session from a test
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import voice  # noqa: E402

# Two speakers: "jay-*" clips point one way, "tv-*" clips another.
JAY = np.array([1.0, 0.0, 0.0], dtype=np.float32)
TV = np.array([0.0, 1.0, 0.0], dtype=np.float32)


def fake_embed(path: str) -> np.ndarray:
    return JAY if "jay" in path else TV


def fake_seconds(path: str) -> float:
    return 0.5 if "short" in path else 3.0


def utt(text: str, clip: str) -> dict:
    return {"event": "utterance", "text": text, "clip": clip, "wake": False, "conf": -0.3, "speech_ms": 2000}


class UnfinishedTest(unittest.TestCase):
    def test_sounds_unfinished(self):
        for text in ["show me the", "Show me the...", "play", "what's the weather in", "show me",
                     "tell me about", "turn on the lights and", "remind me to call,", "What's the weather like in?"]:
            self.assertTrue(brain.unfinished(text), text)

    def test_sounds_finished(self):
        for text in ["what time is it", "What time is it?", "play some jazz.", "can you help me",
                     "show me Ninja Turtles eating pizza", "tell me a joke", ""]:
            self.assertFalse(brain.unfinished(text), text)


class SameSpeakerTest(unittest.TestCase):
    def setUp(self):
        patches = [mock.patch.object(voice.Voice, "embed", lambda self, p: fake_embed(p)),
                   mock.patch.object(voice, "clip_seconds", fake_seconds),
                   mock.patch.object(voice, "SESSION_LOCK", True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.v = voice.Voice()

    def test_the_wake_voice_owns_the_chat(self):
        self.v.begin_session("jay-wake.wav")
        self.assertTrue(self.v.same_speaker("jay-2.wav"))
        self.assertFalse(self.v.same_speaker("tv-1.wav"))

    def test_a_short_wake_locks_on_the_first_long_follow_up(self):
        self.v.begin_session("jay-short.wav")
        self.assertIsNone(self.v.session)
        self.assertTrue(self.v.same_speaker("jay-2.wav"))
        self.assertFalse(self.v.same_speaker("tv-1.wav"))

    def test_short_clips_are_never_judged(self):
        self.v.begin_session("jay-wake.wav")
        self.assertTrue(self.v.same_speaker("tv-short.wav"))

    def test_the_lock_ends_with_the_chat(self):
        self.v.begin_session("jay-wake.wav")
        self.v.end_session()
        self.assertTrue(self.v.same_speaker("tv-1.wav"))  # a new chat locks to the new voice

    def test_lock_off(self):
        with mock.patch.object(voice, "SESSION_LOCK", False):
            self.v.begin_session("jay-wake.wav")
            self.assertTrue(self.v.same_speaker("tv-1.wav"))


class FinishThoughtTest(unittest.TestCase):
    def setUp(self):
        patches = [mock.patch.object(voice.Voice, "embed", lambda self, p: fake_embed(p)),
                   mock.patch.object(voice, "clip_seconds", fake_seconds),
                   mock.patch.object(voice, "SESSION_LOCK", True),
                   mock.patch.object(brain, "CONTINUE_START_S", 0.3),
                   mock.patch.object(brain, "CONTINUE_MAX_S", 2.0)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_with(self, first: str, later: list[tuple[float, dict]], speech_start_at: float | None = None):
        async def go():
            b = brain.Brain()
            b.voice.begin_session("jay-wake.wav")

            async def feed():
                for delay, u in later:
                    await asyncio.sleep(delay)
                    await b.utterances.put(u)

            async def start():
                await asyncio.sleep(speech_start_at)
                b.speech_started = time.monotonic()

            tasks = [asyncio.create_task(feed())]
            if speech_start_at is not None:
                tasks.append(asyncio.create_task(start()))
            text = await b.finish_thought(first)
            for t in tasks:
                t.cancel()
            return text, b.held_utt
        return asyncio.run(go())

    def test_the_rest_of_the_command_is_joined(self):
        text, held = self.run_with("show me the", [(0.1, utt("Ninja Turtles eating pizza.", "jay-2.wav"))])
        self.assertEqual(text, "show me the Ninja Turtles eating pizza.")
        self.assertIsNone(held)

    def test_whispers_stray_question_mark_is_dropped(self):
        text, _ = self.run_with("what's the weather like in?", [(0.1, utt("Toronto today", "jay-2.wav"))])
        self.assertEqual(text, "what's the weather like in Toronto today")

    def test_another_voice_is_not_joined(self):
        text, _ = self.run_with("show me the", [(0.1, utt("and now the weather", "tv-1.wav")),
                                                (0.1, utt("Ninja Turtles.", "jay-2.wav"))])
        self.assertEqual(text, "show me the Ninja Turtles.")

    def test_a_finished_command_does_not_wait(self):
        text, _ = self.run_with("tell me a joke", [(0.05, utt("something else", "jay-2.wav"))])
        self.assertEqual(text, "tell me a joke")

    def test_gives_up_when_nobody_goes_on(self):
        text, _ = self.run_with("show me the", [])
        self.assertEqual(text, "show me the")

    def test_speech_under_way_extends_the_wait(self):
        # The rest arrives after CONTINUE_START_S, but the ears said someone started talking.
        text, _ = self.run_with("show me the", [(0.8, utt("cat video.", "jay-2.wav"))], speech_start_at=0.1)
        self.assertEqual(text, "show me the cat video.")

    def test_a_tap_is_handed_back(self):
        tap = {"event": "wake", "wake_word": "tap"}
        text, held = self.run_with("show me the", [(0.1, tap)])
        self.assertEqual(text, "show me the")
        self.assertEqual(held, tap)


if __name__ == "__main__":
    unittest.main()
