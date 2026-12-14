"""The Claude mind never waits for ever (Astra review, 14 Dec 2026).

A warm-up whose reply never came held the session lock for good, and every
question after it waited in silence.
"""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import agent  # noqa: E402


class StalledClient:
    """Takes the query, never answers."""

    async def query(self, prompt):
        pass

    async def receive_response(self):
        await asyncio.Event().wait()
        yield None

    async def disconnect(self):
        pass


class Limits(unittest.IsolatedAsyncioTestCase):
    async def test_a_stalled_warm_up_lets_go(self):
        a = agent.Agent(mock.Mock())
        a.client = StalledClient()
        a._ensure = mock.AsyncMock(return_value=a.client)
        with mock.patch.object(agent, "WARM_TIMEOUT_S", 0.2):
            await asyncio.wait_for(a.warm(), 2)
        self.assertFalse(a.lock.locked())
        self.assertIsNone(a.client)                      # the stuck session was dropped

    async def test_a_question_does_not_wait_for_ever_behind_a_busy_mind(self):
        a = agent.Agent(mock.Mock())
        await a.lock.acquire()                           # something else holds the mind
        with mock.patch.object(agent, "ANSWER_TIMEOUT_S", 0.2):
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(a.ask(None, "hello", {}, mock.AsyncMock()), 2)

    async def test_a_session_that_never_connects_gives_up(self):
        a = agent.Agent(mock.Mock())

        async def hang():
            await asyncio.Event().wait()

        a._ensure = hang
        with mock.patch.object(agent, "CONNECT_TIMEOUT_S", 0.2):
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(a.ask(None, "hello", {}, mock.AsyncMock()), 2)
        self.assertFalse(a.lock.locked())


if __name__ == "__main__":
    unittest.main()


class VoiceCutWithoutModels(unittest.IsolatedAsyncioTestCase):
    """No Torch or SpeechBrain: the question is answered uncut, not dropped."""

    async def test_answers_uncut(self):
        import brain
        b = brain.Brain()
        b.voice.may_cut = lambda words, question: True

        def broken(*a):
            raise ModuleNotFoundError("No module named 'torch'")

        b.voice.own_words = broken
        utt = {"wake": True, "clip": "/tmp/x.wav", "words": [[0, 0.4, "hey"], [0.4, 0.8, "bacon"], [0.9, 4, "hello"]]}
        await b.start_voice_lock(utt, "hello")
        self.assertEqual(b.cut_question, "")
