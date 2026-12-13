"""Sounds and songs made to order (brain/sounds.py, Brain.perform_song)."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

os.environ["BACON_AGENT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import brain  # noqa: E402
import life  # noqa: E402
import party  # noqa: E402
import sounds  # noqa: E402
from test_party import FakeMcp  # noqa: E402


def stereo(seconds: float = 1.0, freq: float = 440.0, volume: float = 0.2) -> bytes:
    t = np.arange(int(seconds * sounds.RATE)) / sounds.RATE
    mono = (np.sin(2 * np.pi * freq * t) * volume * 32767).astype(np.int16)
    return np.repeat(mono, 2).tobytes()


class Audio(unittest.TestCase):
    def test_two_channels_become_one_and_loud(self):
        m = sounds.to_mono(stereo(1.0))
        self.assertEqual(len(m), sounds.RATE)
        self.assertAlmostEqual(int(np.abs(m).max()) / 32767, 0.9, places=2)

    def test_silence_stays_silent(self):
        self.assertEqual(int(np.abs(sounds.to_mono(bytes(4000))).max()), 0)

    def test_tempo_of_known_beats(self):
        self.assertAlmostEqual(sounds.tempo(party.beat()), party.BPM, delta=2)
        t = np.arange(sounds.RATE * 12) / sounds.RATE
        for bpm in (75, 120, 150):
            click = (np.sin(2 * np.pi * 200 * t) * np.exp(-(t % (60 / bpm)) * 30) * 20000).astype(np.int16)
            self.assertAlmostEqual(sounds.tempo(click), bpm, delta=2)

    def test_tempo_without_a_beat_or_enough_audio(self):
        self.assertEqual(sounds.tempo(np.zeros(sounds.RATE * 10, dtype=np.int16)), 100.0)
        self.assertEqual(sounds.tempo(np.zeros(sounds.RATE, dtype=np.int16)), 100.0)

    def test_dance_fits_the_song_and_the_head(self):
        for bpm in (70, 100, 128, 160):
            step, steps = sounds.dance_plan(bpm, 30)
            self.assertGreaterEqual(step, sounds.MIN_STEP_S)
            self.assertAlmostEqual(step / (60 / bpm), round(step / (60 / bpm)), places=6)   # on the beat
            self.assertLessEqual(len(steps) * step, 30)
            self.assertGreater(len(steps) * step, 30 - step - 0.01)
            for yaw, pitch in steps:
                self.assertTrue(-45 <= yaw <= 45 and 10 <= pitch <= 50, (yaw, pitch))


    def test_the_ring_changes_its_show_with_each_figure(self):
        frames = [sounds.ring(i) for i in range(40)]
        for f in frames:
            self.assertEqual(len(f), 12)
            self.assertTrue(all(len(c) == 3 and all(0 <= v <= 255 for v in c) for c in f))
            self.assertTrue(any(max(c) > 100 for c in f))                 # never dark
        self.assertEqual(len({len({tuple(c) for c in frames[k * 8]}) > 2 for k in range(5)}), 2)   # some many-coloured, some not
        self.assertEqual(len({str(f) for f in frames}), 40)

    def test_the_dance_has_a_step_on_the_beat_at_ordinary_tempos(self):
        self.assertAlmostEqual(sounds.dance_plan(120, 30)[0], 0.5)
        self.assertEqual(len(sounds.MOVES) % 8, 0)


    def test_the_snore_mouth_lasts_the_snore_and_ends_shut(self):
        for seconds in (1.0, 3.0, 9.5):
            steps = sounds.snore_mouth(seconds)
            self.assertGreaterEqual(sum(s["duration_ms"] for s in steps), seconds * 1000)
            self.assertLessEqual(len(steps), 256)
            self.assertEqual(steps[-1]["shape"], "closed")

    def test_no_snores_without_a_key(self):
        with mock.patch.object(sounds, "enabled", lambda: False):
            self.assertEqual(sounds.snores(), [])


class Making(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d = Path(self.dir.name)
        for p in (mock.patch.object(sounds, "EFFECTS_DIR", d / "fx"), mock.patch.object(sounds, "SONGS_DIR", d / "songs")):
            p.start()
            self.addCleanup(p.stop)

    def test_an_effect_is_made_once_then_reused(self):
        with mock.patch.object(sounds, "_post", return_value=stereo(1.0)) as post:
            a = sounds.effect("  Long   cartoon fart ")
            b = sounds.effect("long cartoon fart")
            c = sounds.effect("long cartoon fart", seconds=99)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args_list[0].args[:2], ("sound-generation", {"text": "Long cartoon fart"}))
        self.assertEqual(post.call_args_list[1].args[1]["duration_seconds"], sounds.EFFECT_MAX_S)
        self.assertAlmostEqual(sounds.seconds_of(a), 1.0, places=2)
        self.assertEqual(len(sounds.read(a)), sounds.RATE)

    def test_an_effect_that_runs_long_is_cut(self):
        with mock.patch.object(sounds, "_post", return_value=stereo(14.0)):
            self.assertAlmostEqual(sounds.seconds_of(sounds.effect("rain")), sounds.EFFECT_MAX_S, places=2)

    def test_no_description_no_call(self):
        with mock.patch.object(sounds, "_post") as post:
            with self.assertRaises(ValueError):
                sounds.effect("   ")
            with self.assertRaises(ValueError):
                sounds.song("")
        post.assert_not_called()

    def test_a_song_is_kept_in_the_profile(self):
        with mock.patch.object(sounds, "_post", return_value=stereo(3.0)) as post:
            path = sounds.song("Jay's cold coffee", "country ballad", seconds=20)
        self.assertEqual(Path(path).parent, sounds.SONGS_DIR)
        self.assertIn("jay-s-cold-coffee", Path(path).name)
        name, body = post.call_args.args[:2]
        self.assertEqual(name, "music")
        self.assertEqual(body["music_length_ms"], 20000)
        self.assertIn("country ballad song about Jay's cold coffee", body["prompt"])

    def test_a_refused_prompt_is_retried_with_the_suggested_one(self):
        calls = []

        def post(path, body, timeout):
            calls.append(body["prompt"])
            if len(calls) == 1:
                raise sounds.Refused("ElevenLabs 400: bad_prompt", "A bouncy pop song about bacon")
            return stereo(2.0)

        with mock.patch.object(sounds, "_post", side_effect=post):
            sounds.song("bacon, like that famous band")
        self.assertEqual(calls[1], "A bouncy pop song about bacon")

    def test_a_refusal_with_nothing_offered_is_an_error(self):
        with mock.patch.object(sounds, "_post", side_effect=sounds.Refused("ElevenLabs 402: no credits")):
            with self.assertRaises(sounds.Refused):
                sounds.song("bacon")

    def test_off_without_a_key(self):
        with mock.patch.dict(os.environ, {"STACKCHAN_ELEVENLABS_KEY": "", "ELEVENLABS_API_KEY": ""}):
            self.assertFalse(sounds.enabled())
        with mock.patch.dict(os.environ, {"STACKCHAN_ELEVENLABS_KEY": "k", "BACON_SOUNDS": "0"}):
            self.assertFalse(sounds.enabled())
        with mock.patch.dict(os.environ, {"STACKCHAN_ELEVENLABS_KEY": "k", "BACON_SOUNDS": "1"}):
            self.assertTrue(sounds.enabled())


class Performance(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.wav = Path(self.dir.name) / "song.wav"
        sounds._write(self.wav, party.beat(8.0))

    def perform(self, make=None, stop_after: float | None = None, wait_s: float = 5.0):
        b, mcp = brain.Brain(), FakeMcp()
        b.express = mock.AsyncMock()
        b.feel = mock.AsyncMock()

        async def go():
            b.song_task = asyncio.create_task(make() if make else asyncio.sleep(0, str(self.wav)))
            if stop_after is not None:
                async def tap(sleep=asyncio.sleep):          # the real one: the brain's is patched below
                    await sleep(stop_after)
                    await b.utterances.put({"event": "wake", "wake_word": "head tap"})
                asyncio.create_task(tap())
            with mock.patch.object(brain, "SONG_WAIT_S", wait_s), \
                    mock.patch.object(sounds, "dance_plan", lambda bpm, s: (0.01, [(0, 30)] * 12)), \
                    mock.patch.object(brain.asyncio, "sleep", mock.AsyncMock()):
                await b.perform_song(mcp)
        asyncio.run(go())
        return b, mcp

    def said(self, b):
        return [c.args[1] for c in b.express.await_args_list]

    def test_plays_dances_and_bows(self):
        b, mcp = self.perform()
        pushed = [a["text"] for n, a in mcp.calls if n == "say_push"]
        self.assertEqual(pushed, [f"*sound:{self.wav}*"])
        moves = [a for n, a in mcp.calls if n == "move_head"]
        self.assertEqual(len(moves), 12 + 1)                         # the dance, then back to rest
        self.assertEqual((moves[-1]["yaw"], moves[-1]["pitch"]), (0, life.EYE_LEVEL))
        frames = [a["colors"] for n, a in mcp.calls if n == "set_leds"]
        self.assertEqual(len(frames), 12)
        self.assertTrue(all(len(f) == 12 for f in frames))
        names = [n for n, _ in mcp.calls]
        self.assertIn("say_wait", names)
        self.assertEqual(names[-2:], ["clear_leds", "move_head"])
        self.assertEqual(self.said(b), ["song_over"])
        self.assertIsNone(b.song_task)

    def test_asleep_he_snores_with_the_mouth_set_before_the_sound(self):
        b, mcp = brain.Brain(), FakeMcp()
        b.asleep = True
        ticks = []

        async def with_robot(fn):
            return await fn(mcp)

        async def tick(s=0):                                 # every wait in the loop: three, then he is woken
            ticks.append(s)
            if len(ticks) >= 3:
                b.asleep = False

        b.with_robot = with_robot
        b.fun.set_screen_now = mock.AsyncMock()

        async def go():
            real_sleep = asyncio.sleep

            async def patched(s=0, *a):
                await real_sleep(0)                          # lets the snores arrive
                await tick(s)
            with mock.patch.object(sounds, "snores", lambda: [str(self.wav)]), \
                    mock.patch.object(brain, "SNORE_FIRST_S", (0.0, 0.0)), \
                    mock.patch.object(brain.asyncio, "sleep", patched):
                await b.sleep()
        asyncio.run(go())
        names = [n for n, _ in mcp.calls]
        self.assertEqual(names.count("say_push"), 1)         # one snore, then the random gap
        self.assertLess(names.index("set_mouth_sequence"), names.index("say_push"))
        self.assertTrue(b.snoring)

    def test_a_tap_stops_the_song(self):
        b, mcp = self.perform(stop_after=0.04)
        self.assertIn("say_stop", [n for n, _ in mcp.calls])
        self.assertLess(len([1 for n, _ in mcp.calls if n == "set_leds"]), 12)
        self.assertEqual(self.said(b), ["dance_stop"])

    def test_a_song_that_fails_is_owned_up_to(self):
        async def broken():
            raise sounds.Refused("ElevenLabs 402: no credits")
        b, mcp = self.perform(make=broken)
        self.assertEqual(self.said(b), ["song_failed"])
        self.assertNotIn("say_push", [n for n, _ in mcp.calls])

    def test_a_song_that_never_comes_is_given_up_on(self):
        async def forever():
            await asyncio.Event().wait()
        b, mcp = self.perform(make=forever, wait_s=0.0)
        self.assertEqual(self.said(b), ["song_failed"])

    def test_a_tap_while_it_is_being_written_cancels_it(self):
        async def forever():
            await asyncio.Event().wait()
        b, mcp = self.perform(make=forever, stop_after=0.02, wait_s=30)
        self.assertEqual(self.said(b), ["dance_stop"])
        self.assertNotIn("say_push", [n for n, _ in mcp.calls])

    def test_nothing_pending_nothing_happens(self):
        b, mcp = brain.Brain(), FakeMcp()
        asyncio.run(b.perform_song(mcp))
        self.assertEqual(mcp.calls, [])


if __name__ == "__main__":
    unittest.main()
