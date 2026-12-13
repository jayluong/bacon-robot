"""Touch and motion reactions (brain/senses.py): the lines and their voice directions."""

import asyncio
import time
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ["BACON_AGENT"] = "0"
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "brain"))

import lines  # noqa: E402
import moods  # noqa: E402
import senses  # noqa: E402

FISH = (ROOT / "src" / "gateway" / "stackchan_mcp" / "tts" / "fish_audio.py").read_text()
CACHE_MAX = int(re.search(r"DEFAULT_CACHE_MAX_CHARS = (\d+)", FISH).group(1))


class FakeBrain:
    def __init__(self):
        self.busy = asyncio.Lock()
        self.said = []

    async def quick_say(self, text, face="happy"):
        self.said.append((text, face))


class Reactions(unittest.TestCase):
    def test_every_line_has_a_cue_and_plain_words(self):
        for kind, (face, lines) in senses.REACTIONS.items():
            self.assertIn(face, moods.COLOURS, kind)
            self.assertGreaterEqual(len(lines), 1 if face == "dizzy" else 2, kind)
            for cue, line in lines:
                self.assertTrue(cue.strip() and line.strip(), kind)
                for text in (cue, line):
                    self.assertNotRegex(text, r"[\[\]<>]", f"{kind}: {text!r}")

    def test_directed_puts_the_cue_in_brackets_before_the_line(self):
        self.assertEqual(senses.directed("startled", "Hey, I'm airborne!", on=True), "[startled] Hey, I'm airborne!")

    def test_directions_off_sends_the_plain_line(self):
        self.assertEqual(senses.directed("startled", "Hey, I'm airborne!", on=False), "Hey, I'm airborne!")
        self.assertEqual(senses.directed("", "Hey, I'm airborne!", on=True), "Hey, I'm airborne!")

    def test_directed_lines_still_fit_the_speech_cache(self):
        # A line past the gateway's cache limit is synthesised again on every
        # reaction, and a directed drama-3 line can take seconds.
        for kind, (_, lines) in senses.REACTIONS.items():
            for cue, line in lines:
                sent = senses.directed(cue, line, on=True)
                self.assertLessEqual(len(sent), CACHE_MAX, f"{kind}: {sent!r} is {len(sent)} characters")

    def test_a_pick_up_speaks_a_directed_line_with_the_surprised_face(self):
        brain = FakeBrain()
        s = senses.Senses(brain)
        with mock.patch.object(senses, "VOICE_DIRECTIONS", True):
            asyncio.run(s.on_robot_event({"event_type": "motion", "subtype": "picked_up"}))
        self.assertEqual(len(brain.said), 1)
        text, face = brain.said[0]
        self.assertEqual(face, "surprised")
        self.assertRegex(text, r"^\[[a-z, ]+\] \S")
        sent = {senses.directed(c, l, on=True) for c, l in senses.REACTIONS[("motion", "picked_up")][1]}
        self.assertIn(text, sent)

    def test_the_same_reaction_does_not_repeat_within_twenty_seconds(self):
        brain = FakeBrain()
        s = senses.Senses(brain)
        ev = {"event_type": "touch", "subtype": "stroke"}
        asyncio.run(s.on_robot_event(ev))
        asyncio.run(s.on_robot_event(ev))
        self.assertEqual(len(brain.said), 1)

    def test_a_stroke_mid_chat_is_a_pet_only_while_listening(self):
        import time

        async def go(listening_since):
            brain = FakeBrain()
            brain.utterances = asyncio.Queue()
            brain.listening_since = listening_since
            await brain.busy.acquire()
            await senses.Senses(brain).on_robot_event({"event_type": "touch", "subtype": "stroke"})
            return brain.utterances.qsize()

        with mock.patch.object(senses, "STROKE_BYE", False):
            self.assertEqual(asyncio.run(go(0.0)), 0)                      # talking: the sensor, not a hand
            self.assertEqual(asyncio.run(go(time.monotonic() - 5)), 1)     # listening: a pet

    def test_a_lift_that_comes_with_a_touch_is_the_jolt_not_a_lift(self):
        lift = {"event_type": "motion", "subtype": "picked_up"}

        async def touch_then_lift():
            brain = FakeBrain()
            s = senses.Senses(brain)
            s.last_touch = time.monotonic()
            await s.on_robot_event(lift)
            return brain.said

        async def lift_then_touch():
            brain = FakeBrain()
            s = senses.Senses(brain)
            t = asyncio.create_task(s.on_robot_event(lift))
            await asyncio.sleep(0.05)
            s.last_touch = time.monotonic()  # the tap's own handling, minus its turn
            await t
            return brain.said

        async def lift_then_put_down_quickly():
            brain = FakeBrain()
            s = senses.Senses(brain)
            t = asyncio.create_task(s.on_robot_event(lift))
            await asyncio.sleep(0.05)
            await s.on_robot_event({"event_type": "motion", "subtype": "put_down"})
            await t
            return brain.said

        with mock.patch.object(senses, "LIFT_CONFIRM_S", 0.2):
            self.assertEqual(asyncio.run(touch_then_lift()), [])
            self.assertEqual(asyncio.run(lift_then_touch()), [])
            self.assertEqual(asyncio.run(lift_then_put_down_quickly()), [])

    def test_no_lift_reaction_during_a_video_and_no_thanks_without_a_lift(self):
        class Watching(FakeBrain):
            video_on = True

        brain = Watching()
        s = senses.Senses(brain)
        with mock.patch.object(senses, "LIFT_CONFIRM_S", 0.0):
            asyncio.run(s.on_robot_event({"event_type": "motion", "subtype": "picked_up"}))
        asyncio.run(s.on_robot_event({"event_type": "motion", "subtype": "put_down"}))
        self.assertEqual(brain.said, [])

    def test_a_real_lift_then_put_down_gets_both_lines(self):
        brain = FakeBrain()
        s = senses.Senses(brain)
        with mock.patch.object(senses, "LIFT_CONFIRM_S", 0.0):
            asyncio.run(s.on_robot_event({"event_type": "motion", "subtype": "picked_up"}))
        asyncio.run(s.on_robot_event({"event_type": "motion", "subtype": "put_down"}))
        self.assertEqual([f for _, f in brain.said], ["surprised", "proud"])

    def test_only_a_robot_kept_in_the_air_counts_as_lifted(self):
        def run(motions):
            readings = [{"motion": m} for m in motions]

            class Robot(FakeBrain):
                async def with_robot(self, fn):
                    return await fn(None)

                async def call(self, mcp, name, **kw):
                    return readings.pop(0)

            brain = Robot()
            s = senses.Senses(brain)
            with mock.patch.object(senses, "LIFT_CONFIRM_S", 0.0):
                asyncio.run(s.on_robot_event({"event_type": "motion", "subtype": "picked_up"}))
            return len(brain.said)

        self.assertEqual(run([0.005] * 6), 0)                               # a bump: still at once
        self.assertEqual(run([0.3, 0.2, 0.08, 0.006, 0.005, 0.004]), 0)     # a slide, or up and straight back down
        self.assertEqual(run([0.2, 0.09, 0.05, 0.04, 0.06, 0.03]), 1)       # in a hand the whole time
        self.assertEqual(run([0.2, 0.09, 0.012, 0.04, 0.06, 0.03]), 1)      # one steady moment is allowed

    def test_a_lift_right_after_its_own_head_moved_is_ignored(self):
        brain = FakeBrain()
        brain.last_self_move = time.monotonic()
        s = senses.Senses(brain)
        with mock.patch.object(senses, "LIFT_CONFIRM_S", 0.0):
            asyncio.run(s.on_robot_event({"event_type": "motion", "subtype": "picked_up"}))
        self.assertEqual(brain.said, [])

    def test_a_touch_two_seconds_before_still_cancels_the_lift(self):
        brain = FakeBrain()
        s = senses.Senses(brain)
        s.last_touch = time.monotonic() - 2.0
        with mock.patch.object(senses, "LIFT_CONFIRM_S", 0.0):
            asyncio.run(s.on_robot_event({"event_type": "motion", "subtype": "picked_up"}))
        self.assertEqual(brain.said, [])


class SampleFields(dict):
    """Typical values for the {fields} in a line: short words and numbers."""
    def __missing__(self, key):
        return {"wake": "Bacon", "coins": "20", "level": "15", "said": "yes", "answer": "ice cream"}.get(key, "12")


class PhraseBook(unittest.TestCase):
    def all_pools(self):
        return list(lines.LINES.items()) + list(lines.REACTIONS.items())

    def test_every_pool_has_a_known_mood_and_lines_that_fit_the_cache(self):
        for key, (mood, options) in self.all_pools():
            self.assertIn(mood, moods.COLOURS, key)
            self.assertTrue(options, key)
            for cue, line in options:
                self.assertNotRegex(cue + line, r"[\[\]<>]", key)
                sent = senses.directed(cue, line.format_map(SampleFields()), on=True)
                if key not in ("slot_open", "eight_ask", "battery_low", "eight_said"):
                    self.assertLessEqual(len(sent), CACHE_MAX, f"{key}: {sent!r}")

    def test_pick_never_repeats_the_last_line(self):
        for _ in range(30):
            a = lines.pick("yeah", directed=lambda c, l: l)[1]
            b = lines.pick("yeah", directed=lambda c, l: l)[1]
            self.assertNotEqual(a, b)

    def test_pick_fills_in_fields_and_returns_the_mood(self):
        mood, text = lines.pick("slot_open", directed=lambda c, l: l, coins=37)
        self.assertEqual(mood, "excited")
        self.assertIn("37 coins", text)
        self.assertIn("Bacon", lines.pick("rest", directed=lambda c, l: l, wake="Bacon")[1])

    def test_no_line_says_the_owner(self):
        for key, (_, options) in self.all_pools():
            for _, line in options:
                self.assertNotIn("the owner", line, key)


class MoodLights(unittest.TestCase):
    def test_every_mood_has_a_face_and_twelve_valid_colours_over_time(self):
        for mood in moods.COLOURS:
            self.assertIn(moods.FACE[mood], {"idle", "happy", "thinking", "sad", "surprised", "embarrassed"})
            for t in (0.0, 0.1, 0.5, 1.0, 2.7, 9.9):
                frame = moods.frame(mood, t)
                self.assertEqual(len(frame), 12, mood)
                for c in frame:
                    self.assertEqual(len(c), 3)
                    self.assertTrue(all(isinstance(x, int) and 0 <= x <= 255 for x in c), (mood, t, c))

    def test_moving_moods_change_over_time(self):
        for mood in ("calm", "thinking", "excited", "love", "dizzy", "curious"):
            self.assertNotEqual(moods.frame(mood, 0.2), moods.frame(mood, 0.7), mood)

    def test_asleep_only_a_touch_wakes_it(self):
        class Sleeper(FakeBrain):
            asleep = True
            woken = 0

            async def wake_up(self):
                self.woken += 1

        brain = Sleeper()
        s = senses.Senses(brain)
        asyncio.run(s.on_robot_event({"event_type": "motion", "subtype": "picked_up"}))
        asyncio.run(s.on_robot_event({"event_type": "proximity", "subtype": "wave"}))
        self.assertEqual((brain.woken, brain.said), (0, []))
        asyncio.run(s.on_robot_event({"event_type": "touch", "subtype": "stroke"}))
        self.assertEqual((brain.woken, brain.said), (1, []))


if __name__ == "__main__":
    unittest.main()
