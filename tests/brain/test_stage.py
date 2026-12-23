"""Stage directions (brain/stage.py): the model acts out its own answers."""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import gestures  # noqa: E402
import moods  # noqa: E402
import stage  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class Parse(unittest.TestCase):
    def test_directions_are_taken_out_of_the_words(self):
        self.assertEqual(stage.parse("*shrug* No idea."), ("No idea.", {"move": "shrug"}))
        self.assertEqual(stage.parse("I missed you. *hearts*"), ("I missed you.", {"emote": "hearts"}))
        self.assertEqual(stage.parse("*lights rainbow* Ta-da!"), ("Ta-da!", {"lights": "rainbow"}))
        self.assertEqual(stage.parse("😏 *smirk* *horns* Oh really."), ("😏 Oh really.", {"move": "smirk", "emote": "horns"}))
        self.assertEqual(stage.parse("Well *sigh*, fine."), ("Well, fine.", {"move": "sigh"}))

    def test_read_loosely(self):
        self.assertEqual(stage.parse("*nods slowly* Sure.")[1], {"move": "nod"})
        self.assertEqual(stage.parse("*heart eyes*"), ("", {"emote": "hearts"}))
        self.assertEqual(stage.parse("*blushes and ducks* Stop it.")[1], {"move": "duck", "emote": "blush"})
        self.assertEqual(stage.parse("*rolls eyes* Sure you did.")[1], {"move": "look_up"})
        self.assertEqual(stage.parse("*shakes head* Nope.")[1], {"move": "shake"})
        self.assertEqual(stage.parse("*flashes red lights* Intruder!")[1], {"lights": "red"})
        self.assertEqual(stage.parse("*looks to the left*")[1], {"move": "look_left"})

    def test_emphasis_stays_and_unknown_directions_are_never_spoken(self):
        self.assertEqual(stage.parse("That is *really* big."), ("That is *really* big.", {}))
        self.assertEqual(stage.parse("*spins around three times* Whee."), ("Whee.", {}))
        self.assertEqual(stage.parse("*pause* He was outstanding in his field."), ("He was outstanding in his field.", {"pause": "before"}))
        self.assertEqual(stage.parse("😏 Why the long face? *beat*"), ("😏 Why the long face?", {"pause": "after"}))
        self.assertEqual(stage.parse("*chuckle* *dramatic pause* Because."), ("Because.", {"move": "chuckle", "pause": "before"}))
        self.assertEqual(stage.parse("*deadpan* Sure."), ("Sure.", {}))
        self.assertEqual(stage.parse("*Sure* thing. **Hello** there."), ("*Sure* thing. **Hello** there.", {}))
        # 18 Dec 2026: "scans No intruder detected." was spoken.
        self.assertEqual(stage.parse("*scans* No intruder detected."), ("No intruder detected.", {}))
        self.assertEqual(stage.parse("Nope. *squints* Not today."), ("Nope. Not today.", {}))
        self.assertEqual(brain.clean_for_speech("*does a backflip* That is *really* big. *hearts*"), "That is really big.")

    def test_every_name_it_can_return_exists(self):
        for _, name in stage.MOVES:
            self.assertIn(name, gestures.ALL, name)
        for name in {n for _, n in stage.EMOTES} | set(stage.MOOD_EMOTE.values()):
            path = ROOT / "avatar" / "overlays" / f"emote_{name}.overlay"
            self.assertEqual(path.stat().st_size, 160 * 120 * 3, name)       # the firmware's overlay size
        self.assertTrue(set(stage.MOOD_EMOTE) <= set(moods.COLOURS))
        import fun
        self.assertEqual(set(stage.PATTERNS), set(fun.PATTERNS))

    def test_every_direction_in_the_prompt_means_something(self):
        import agent
        line = next(ln for ln in agent.SYSTEM.splitlines() if "stage direction between asterisks" in ln)
        tags = stage.TAG.findall(line)
        self.assertGreater(len(tags), 35)
        for tag in tags:
            self.assertTrue(stage.read(tag) or stage.PAUSE.match(tag), tag)

    def test_lights(self):
        self.assertEqual(len(stage.lights_frame("rainbow", 0.5)), 12)
        pink = stage.lights_frame("pink", 0.3)
        self.assertTrue(all(c[0] > c[2] > c[1] for c in pink), pink)
        self.assertIsNone(stage.lights_frame("pink", stage.LIGHTS_S))
        self.assertIsNone(stage.lights_frame("plaid", 0.1))

    def test_named_moves(self):
        self.assertEqual(gestures.pick("Yes, done.", move="droop")[0], "droop")      # asked for by name beats the words
        self.assertLess(gestures.pick("", move="look_left")[1][0][0], 0)             # his own left
        self.assertEqual(gestures.pick("", move="moonwalk"), ("none", []))


class FakeMcp:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        out = {"say_push": '{"queued": 1}', "get_head_angles": '{"yaw": 0, "pitch": 30}', "load_avatar_set": '{"ok": true}'}.get(name, "{}")
        return SimpleNamespace(content=[SimpleNamespace(text=out)], isError=False)


class Acting(unittest.TestCase):
    def setUp(self):
        self.b, self.mcp = brain.Brain(), FakeMcp()
        self.b.overlays, self.b.face_set = True, "default"

    def play(self, *sentences, settle=True):
        async def go():
            for s in sentences:
                await self.b.push_line(self.mcp, s)
            await asyncio.sleep(1.3)
            if settle:
                await self.b.gestures_done(self.mcp)
        with mock.patch.object(moods, "FPS", 30.0):
            asyncio.run(go())
        return [n for n, _ in self.mcp.calls]

    def args(self, name):
        return [a for n, a in self.mcp.calls if n == name]

    def test_a_direction_is_performed_not_spoken(self):
        names = self.play("😍 I missed you. *hearts* *swoon*")
        self.assertEqual([a["text"] for a in self.args("say_push")], ["😍 I missed you."])
        self.assertTrue(self.args("load_avatar_set")[0]["archive_path"].endswith("emote_hearts.overlay"))
        self.assertEqual(self.args("load_avatar_set")[0]["mode"], "overlay")
        self.assertGreaterEqual(len(self.args("move_head")), 3)                     # the swoon, then back to front
        self.assertIn("clear_overlay", names)                                        # the hearts come off afterwards
        self.assertIsNone(self.b.emote)

    def test_the_feeling_brings_its_own_face_extra_once_an_answer(self):
        self.play("😴 So tired.", "😴 Really tired.")
        loads = self.args("load_avatar_set")
        self.assertEqual(len(loads), 1)
        self.assertTrue(loads[0]["archive_path"].endswith("emote_zzz.overlay"))

    def test_what_the_model_asks_for_beats_the_feelings_own(self):
        self.play("😍 Aw. *blush*")
        self.assertTrue(self.args("load_avatar_set")[0]["archive_path"].endswith("emote_blush.overlay"))

    def test_lights_paint_the_ring(self):
        self.play("*lights police* Pull over.", settle=False)
        frames = [a["colors"] for a in self.args("set_leds")]
        self.assertTrue(any([255, 0, 0] in f or [0, 0, 255] in f for f in frames), frames[:3])

    def spoken_in_order(self, *sentences, joke=False):
        self.b.joke_round = joke
        with mock.patch.object(brain, "BEAT_S", 0.0):
            self.play(*sentences)
        return [(n, a.get("text", "")) for n, a in self.mcp.calls if n in ("say_push", "say_wait")]

    def test_a_beat_waits_for_the_setup_to_finish_before_the_punchline(self):
        setup, punch = ("say_push", "Why did the bacon laugh?"), ("say_push", "Because the egg cracked a yolk.")
        for lines in (("Why did the bacon laugh? *beat*", "Because the egg cracked a yolk."),      # after the setup
                      ("Why did the bacon laugh?", "*beat* Because the egg cracked a yolk."),      # before the punchline
                      ("Why did the bacon laugh?", "*beat*", "Because the egg cracked a yolk.")):  # on its own
            self.mcp.calls.clear()
            self.b.pause_next = False
            self.assertEqual(self.spoken_in_order(*lines), [setup, ("say_wait", ""), punch], lines)

    def test_a_joke_gets_its_pause_even_when_the_model_forgets_it(self):
        got = self.spoken_in_order("😏 Why did the bacon laugh?", "Because the egg cracked a yolk.", "I'll be here all week?", "Yes.", joke=True)
        self.assertEqual([n for n, _ in got], ["say_push", "say_wait", "say_push", "say_push", "say_push"])   # once a joke
        self.mcp.calls.clear()
        self.b.joke_paused = self.b.pause_next = False
        got = self.spoken_in_order("😏 Did you sleep well?", "I did.")                                # not a joke: no pause
        self.assertEqual([n for n, _ in got], ["say_push", "say_push"])

    def test_a_direction_alone_is_a_whole_answer(self):
        names = self.play("*shrug*")
        self.assertNotIn("say_push", names)
        self.assertNotIn("say", names)
        self.assertGreaterEqual(len(self.args("move_head")), 3)

    def test_no_face_extra_over_an_outfit_or_a_picture(self):
        self.b.face_set = "hiphop"
        names = self.play("😍 Love it. *hearts*")
        self.assertNotIn("load_avatar_set", names)
        self.assertNotIn("clear_overlay", names)

    def test_an_outfit_put_on_meanwhile_is_not_taken_off(self):
        async def go():
            await self.b.push_line(self.mcp, "😍 Love it. *hearts*")
            await asyncio.sleep(1.0)
            self.b.face_set = "diva"
            await self.b.gestures_done(self.mcp)
        asyncio.run(go())
        self.assertNotIn("clear_overlay", [n for n, _ in self.mcp.calls])

    def test_a_tap_while_the_face_changes_drops_the_line(self):
        # 23 Dec 2026: the tap came while show_mood waited on the robot; the line still went out.
        async def tap_meanwhile(mcp, raw):
            self.b.cut_round = True
        self.b.show_mood = tap_meanwhile
        asyncio.run(self.b.push_line(self.mcp, "Papa bear's porridge was too hot."))
        self.assertNotIn("say_push", [n for n, _ in self.mcp.calls])

    def test_can_be_turned_off(self):
        with mock.patch.object(stage, "EMOTES_ON", False):
            names = self.play("😍 Love it. *hearts*")
        self.assertNotIn("load_avatar_set", names)


class Listening(unittest.TestCase):
    def test_the_ring_pulses_blue_while_he_listens(self):
        frames = [moods.frame("listening", t / 10) for t in range(12)]            # a little over one pulse
        for f in frames:
            self.assertEqual(len(f), 12)
            self.assertTrue(all(c == f[0] for c in f))                            # the whole ring together
            r, g, b = f[0]
            self.assertTrue(r == 0 and b >= g and b > 0, f[0])                    # blue, never dark
        blues = [f[0][2] for f in frames]
        self.assertLess(min(blues), 60)
        self.assertGreater(max(blues), 230)

    def test_listening_starts_the_pulse_and_ends_with_the_ring_off(self):
        b, mcp = brain.Brain(), FakeMcp()
        b.attention = mock.AsyncMock()

        async def go():
            with mock.patch.object(brain, "EARS", True), mock.patch.object(moods, "FPS", 30.0):
                return await b.await_speech(mcp, 0.4, cue=True)
        self.assertEqual(asyncio.run(go()), "")
        names = [n for n, _ in mcp.calls]
        self.assertGreaterEqual(names.count("set_leds"), 3)                        # several frames, not one colour
        self.assertNotIn("set_all_leds", names)
        self.assertEqual(names[-2:], ["clear_leds", "set_avatar"])


class State(unittest.TestCase):
    def test_how_he_is_in_plain_facts(self):
        b = brain.Brain()
        self.assertIn("first chat since you woke", b.state_line())
        self.assertIn("awake 0 minutes", b.state_line())
        b.fun.battery_now = (63, False)
        b.fun.unplugged = True
        b.last_chat["end"] = brain.time.monotonic() - 40 * 60
        b.started_at = brain.time.monotonic() - 5 * 3600
        line = b.state_line()
        self.assertIn("battery 63%, unplugged", line)
        self.assertIn("awake 5 hours", line)
        self.assertIn("last talked 40 minutes ago", line)


if __name__ == "__main__":
    unittest.main()
