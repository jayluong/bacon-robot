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

    async def test_a_tool_name_written_before_the_real_call_does_not_silence_the_answer(self):
        # GLM 5.4 on 22 Dec 2026: "*mcp__bacon__web_search*", then the real search, then the forecast.
        async def run(prompt, on_delta, on_tool):
            self.prompts.append(prompt)
            await on_tool("mcp__bacon__weather")
            await on_delta("*mcp__bacon__web_search*")
            await on_tool("mcp__bacon__web_search")
            await on_delta("Sixty six and sunny. Rain from Christmas Eve.")
            return "Sixty six and sunny. Rain from Christmas Eve."
        self.mind._run = run
        final, rec = await self.ask()
        self.assertEqual(self.said, ["Sixty six and sunny.", "Rain from Christmas Eve."])
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(final, "Sixty six and sunny. Rain from Christmas Eve.")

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

    async def test_a_second_look_from_the_same_spot_ends_the_answer(self):
        stopped = []
        self.mind.interrupt_quietly = mock.AsyncMock(side_effect=lambda: stopped.append(1))

        async def run(prompt, on_delta, on_tool):
            await on_tool("look")
            await on_delta("It's dark over here. ")
            await on_tool("look")                  # no head move in between
            await on_delta("Still dark. ")
            return ""
        self.mind._run = run
        _, rec = await self.ask()
        self.assertEqual(self.said, ["It's dark over here."])
        self.assertTrue(stopped and rec.get("stopped_repeat"))

    async def test_looking_again_after_aiming_is_fine(self):
        async def run(prompt, on_delta, on_tool):
            await on_tool("look")
            await on_delta("Too dark. ")
            await on_tool("move_head")
            await on_tool("look")
            await on_delta("A mug. ")
            return ""
        self.mind._run = run
        _, rec = await self.ask()
        self.assertEqual(rec.get("tools"), ["look", "move_head", "look"])
        self.assertFalse(rec.get("stopped_repeat"))

    async def test_an_announcement_with_no_tool_is_followed_up(self):
        # 14 Dec 2026: "Starting sentry mode now." and no sentry.
        self.replies("Starting sentry mode now.", "Sentry on.")
        _, rec = await self.ask()
        self.assertTrue(rec.get("nudged"))
        self.assertIn("called no tool", self.prompts[1])

    async def test_a_claim_that_it_is_done_with_no_tool_is_followed_up_at_any_length(self):
        # 18 Dec 2026, both with no tool call and no sentry.
        for claim in ("Starting guard desk protocol. Red lens active. Monitoring for intruders.",
                      "Sentry mode engaged. Red lens locked. Stand by."):
            self.prompts.clear()
            self.replies(claim, "Sentry on.")
            _, rec = await self.ask()
            self.assertTrue(rec.get("nudged"), claim)
            self.assertIn("called no tool", self.prompts[1])

    async def test_ordinary_answers_are_not_taken_for_claims(self):
        from agent import unkept
        for line in ("Tokyo, obviously.", "I'm feeling great, battery's at eighty percent and I've been up two hours.",
                     "Let me tell you, that's the best joke I've heard all week and I've heard a lot of them.",
                     "Why did the egg cross the road? Because it was set on it."):
            self.assertFalse(unkept(line), line)

    async def test_the_promise_pattern(self):
        from agent import PROMISE
        for line in ("Writing your sad coffee song now.", "Starting sentry mode now.", "Cooking up a song.", "Drawing it now."):
            self.assertTrue(PROMISE.match(line), line)
        for line in ("Tokyo.", "Nothing much.", "Settings are fine.", "Thinking about it, yes."):
            self.assertFalse(PROMISE.match(line), line)

    async def test_a_plain_answer_goes_straight_through(self):
        self.replies("The capital of Japan is Tokyo. Command me anytime!")
        final, rec = await self.ask()
        self.assertEqual(self.said, ["The capital of Japan is Tokyo.", "Command me anytime!"])
        self.assertNotIn("fake_tool", rec)
        self.assertEqual(len(self.prompts), 1)


if __name__ == "__main__":
    unittest.main()
