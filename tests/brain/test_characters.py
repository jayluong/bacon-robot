"""Character cards (brain/characters.py): tap an NFC card, Bacon becomes someone else."""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import characters  # noqa: E402


class Order(unittest.TestCase):
    def test_each_tap_steps_through_every_character_then_back(self):
        seen, cur = [], None
        for _ in range(len(characters.ORDER) + 1):
            cur = characters.Characters.after(cur)
            seen.append(cur)
        self.assertEqual(seen, characters.ORDER + [None])

    def test_every_character_has_a_face_on_disk(self):
        for c in characters.CHARACTERS.values():
            self.assertIn(c["look"], brain.CHARACTER_FACES)
            self.assertEqual(brain.FACES[c["look"]].stat().st_size, 537600)


class Switching(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b = brain.Brain()
        self.b.characters = characters.Characters(self.b)
        self.said, self.calls = [], []

        async def with_robot(fn):
            return await fn("mcp")

        async def call(mcp, name, **args):
            self.calls.append((name, args))
            return {"ok": True}

        async def say(mcp, text):
            self.said.append((text, self.b.voice_args().get("speaker_id")))

        self.b.with_robot, self.b.call, self.b.say = with_robot, call, say
        self.b.play_sound = mock.AsyncMock(return_value=True)
        self.b.overlays = True
        self.b.face_set = "default"
        real_sleep = asyncio.sleep

        async def quick(*_a, **_k):                               # head moves without the waits
            await real_sleep(0)

        self.p_sleep = mock.patch.object(characters.asyncio, "sleep", new=quick)
        self.p_sleep.start()
        self.addCleanup(self.p_sleep.stop)

    async def test_tap_switches_in_and_round_to_bacon(self):
        ch = self.b.characters
        with mock.patch.object(brain, "TTS_ENGINE", "elevenlabs"):
            await ch.tapped("aa:bb")
            self.assertEqual(ch.current, "grandpa")
            self.assertEqual(self.said[-1][1], characters.CHARACTERS["grandpa"]["voice"])   # his first line, in his voice
            self.assertIn("GRANDPA", ch.note())
            self.assertEqual(self.b.voice_args()["speaker_id"], characters.CHARACTERS["grandpa"]["voice"])
            self.assertIn(("load_avatar_set", {"archive_path": str(brain.FACES["char_grandpa"]),
                                               "mode": "layered"}), self.calls)        # his whole face goes on
            ch.current = characters.ORDER[-1]                         # the last one: next tap is Bacon
            await ch.tapped("aa:bb")
            self.assertIn(("load_avatar_set", {"archive_path": str(brain.FACES["default"]),
                                               "mode": "layered"}), self.calls)        # and Bacon's comes back
            self.assertIsNone(ch.current)
            self.assertIsNone(self.said[-1][1])                   # back in his own voice
            self.assertEqual(ch.note(), "")
            self.assertNotIn("speaker_id", self.b.voice_args())

    async def test_the_second_tap_is_the_dj(self):
        ch = self.b.characters
        await ch.tapped("aa:bb")
        await ch.tapped("aa:bb")
        self.assertEqual(ch.current, "dj")
        self.assertTrue(any(name == "set_leds" for name, _ in self.calls))   # party lights

    async def test_rogue_lights_are_red_and_orange(self):
        ch = self.b.characters
        ch.current = "dj"                                          # the one before the rogue
        await ch.tapped("aa:bb")
        self.assertEqual(ch.current, "rogue")
        rings = [args["colors"] for name, args in self.calls if name == "set_leds"]
        self.assertTrue(rings)
        colours = {tuple(c) for c in rings[-1]}
        self.assertEqual(colours, {(255, 0, 0), (255, 90, 0)})

    async def test_the_mood_ring_stays_red_and_orange_for_the_rogue(self):
        self.b.characters.current = "rogue"
        rings = []

        async def call(mcp, tool, **args):
            if tool == "set_leds":
                rings.append(args["colors"])
                raise asyncio.CancelledError
            return {}
        self.b.call = call
        with mock.patch.object(brain.moods, "frame", return_value=[[0, 0, 255]] * 12):   # calm blue
            with self.assertRaises(asyncio.CancelledError):
                await self.b._mood_lights("mcp", "calm")
        self.assertEqual({tuple(c) for c in rings[0]}, {(255, 0, 0), (255, 90, 0)})

    async def test_a_card_resting_on_his_head_counts_once(self):
        ch = self.b.characters
        ch.tapped = mock.AsyncMock()
        for _ in range(3):
            await ch.seen("aa:bb")
            await asyncio.sleep(0)
        self.assertEqual(ch.tapped.await_count, 1)


class TouchOrCard(unittest.IsolatedAsyncioTestCase):
    async def test_a_card_tap_is_not_a_pat(self):
        b = brain.Brain()
        b.characters.last_seen = characters.time.monotonic()      # a card was just on his head
        b.start_turn = mock.Mock(return_value=True)
        await b.senses.on_robot_event({"event_type": "touch", "subtype": "tap"})
        b.start_turn.assert_not_called()

    async def test_a_plain_pat_still_wakes_him(self):
        b = brain.Brain()
        b.start_turn = mock.Mock(return_value=True)
        await b.senses.on_robot_event({"event_type": "touch", "subtype": "tap"})
        b.start_turn.assert_called_once()


class BusyReader(unittest.IsolatedAsyncioTestCase):
    async def test_a_poll_held_back_for_a_card_transfer_keeps_the_reader_ready(self):
        b = brain.Brain()

        async def call(mcp, tool, **args):
            return {"ok": False, "error": "busy"}
        b.call = call
        b.characters.reader = characters.nfc.Reader(call)
        b.characters.reader.ready = True
        self.assertIsNone(await b.characters.look("mcp"))
        self.assertTrue(b.characters.reader.ready)


class LostSession(unittest.IsolatedAsyncioTestCase):
    """18 Dec 2026: after the robot dropped off Wi-Fi, every look failed with
    "Session terminated" once a minute for seven hours on the same dead session."""

    async def test_a_dead_session_is_replaced(self):
        from mcp.shared.exceptions import McpError
        from mcp.types import ErrorData
        b = brain.Brain()
        sessions = []

        async def call(mcp, tool, **args):
            if mcp == "dead":
                raise McpError(ErrorData(code=32600, message="Session terminated"))
            raise asyncio.CancelledError          # the second session works: stop the test here
        b.call = call

        async def with_robot(fn):
            sessions.append("dead" if not sessions else "new")
            return await fn(sessions[-1])
        b.with_robot = with_robot
        with mock.patch.object(characters.asyncio, "sleep", mock.AsyncMock()):
            with self.assertRaises(asyncio.CancelledError):
                await b.characters.watch()
        self.assertEqual(sessions, ["dead", "new"])

    async def test_a_reader_that_says_no_keeps_the_session(self):
        b = brain.Brain()

        async def call(mcp, tool, **args):
            return {"ok": False, "error": "i2c"}
        b.call = call
        self.assertIsNone(await b.characters.look("mcp"))
        self.assertFalse(b.characters.reader.ready)


if __name__ == "__main__":
    unittest.main()
