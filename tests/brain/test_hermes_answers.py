"""What the Hermes mind lets reach the speaker (brain/hermes_mind.py)."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ["BACON_AGENT"] = "0"
os.environ.setdefault("BACON_HERMES_KEY", "test-key")
os.environ.setdefault("BACON_TOOLS_TOKEN", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import hermes_mind  # noqa: E402

# The model's whole answer to "what's the capital of Japan?" on 14 Dec 2026.
WRITTEN_CALL = '(mcpbacongoogle) (command: websearch, args: {"query": "capital of Japan"})'


class Answers(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        with mock.patch.object(hermes_mind, "HERMES_KEY", "k"), mock.patch.object(hermes_mind, "TOOLS_TOKEN", "t"):
            self.mind = hermes_mind.HermesAgent(brain.Brain())
        self.mind.ready = lambda: True
        self.mind.serve_tools = mock.AsyncMock()
        self.said, self.prompts = [], []

    def replies(self, *texts):
        answers = list(texts)

        async def run(prompt, on_delta, on_tool):
            self.prompts.append(prompt)
            text = answers.pop(0)
            await on_delta(text)
            return text
        self.mind._run = run

    async def ask(self):
        async def say(line):
            self.said.append(line)
        rec = {}
        final = await self.mind.ask(None, "what's the capital of Japan?", rec, say)
        return final, rec

    async def test_a_tool_call_written_as_words_is_never_said_and_he_is_asked_again(self):
        self.replies(WRITTEN_CALL, "Tokyo. Easy one.")
        final, rec = await self.ask()
        self.assertEqual(self.said, ["Tokyo.", "Easy one."])
        self.assertTrue(rec.get("fake_tool") and rec.get("nudged"))
        self.assertIn("tool call out as text", self.prompts[1])
        self.assertEqual(final, "Tokyo. Easy one.")

    async def test_the_nudge_stays_in_the_same_conversation_and_repeats_the_question(self):
        sessions = []
        answers = [WRITTEN_CALL, "Tokyo."]

        async def run(prompt, on_delta, on_tool):
            sessions.append(self.mind._session())
            self.prompts.append(prompt)
            text = answers.pop(0)
            await on_delta(text)
            return text
        self.mind._run = run
        await self.ask()                      # the first question since he started
        self.assertEqual(len(set(sessions)), 1)
        self.assertIn("capital of Japan", self.prompts[1])

    async def test_nothing_after_the_written_call_is_said_either(self):
        self.replies('Let me look. mcp__bacon__web_search {"query": "x"}. Tokyo is it.', "Tokyo.")
        await self.ask()
        self.assertEqual(self.said, ["Let me look.", "Tokyo."])

    async def test_a_plain_answer_goes_straight_through(self):
        self.replies("The capital of Japan is Tokyo. Command me anytime!")
        final, rec = await self.ask()
        self.assertEqual(self.said, ["The capital of Japan is Tokyo.", "Command me anytime!"])
        self.assertNotIn("fake_tool", rec)
        self.assertEqual(len(self.prompts), 1)


if __name__ == "__main__":
    unittest.main()
