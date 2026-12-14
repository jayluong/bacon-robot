"""Play (brain/fun.py): lights, body games, room light, battery, and the screen gestures in senses.py."""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["BACON_AGENT"] = "0"
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "brain"))

import fun  # noqa: E402
import senses  # noqa: E402


class FakeBrain:
    def __init__(self):
        self.busy = asyncio.Lock()
        self.starting = False
        self.asleep = False
        self.video_on = False
        self.sleep_task = None
        self.calls, self.said, self.announced, self.woken = [], [], [], []
        self.fun = fun.Fun(self)

    def engaged(self):
        return self.busy.locked() or self.starting or self.asleep

    async def with_robot(self, fn):
        return await fn("mcp")

    async def call(self, mcp, name, **args):
        self.calls.append((name, args))
        return {"ok": True}

    async def sleep(self):
        await asyncio.sleep(3600)

    async def wake_up(self, quiet=False):
        self.woken.append(quiet)
        self.asleep = False

    async def stop_video(self):
        was, self.video_on = self.video_on, False
        return was

    def video_for(self, seconds):
        return 0

    def video_ended(self, gen):
        self.video_on = False

    async def quick_say(self, text, face="happy"):
        self.said.append(text)

    async def say(self, mcp, text):
        self.said.append(text)

    def announce(self, text, **kw):
        self.announced.append(text)
        return True


class Lights(unittest.TestCase):
    def test_every_pattern_gives_twelve_colours_in_range(self):
        for pattern in fun.PATTERNS:
            for t in (0.0, 0.37, 5.2):
                frame = fun.led_frame(pattern, t)
                self.assertEqual(len(frame), 12, pattern)
                self.assertTrue(all(len(c) == 3 and all(0 <= v <= 255 for v in c) for c in frame), pattern)

    def test_bar_lights_the_fraction(self):
        lit = lambda f: sum(1 for c in fun.bar(f) if any(c))
        self.assertEqual([lit(0), lit(0.01), lit(0.5), lit(1.0)], [0, 1, 6, 12])

    def test_unknown_pattern_is_refused_with_the_list(self):
        async def go():
            return fun.Fun(FakeBrain()).light_show("disco inferno")
        self.assertIn("rainbow", asyncio.run(go()))


class Pictures(unittest.TestCase):
    def test_card_and_every_style_make_a_screen_sized_picture(self):
        from PIL import Image
        src = fun.card("12:45", "Friday")
        with Image.open(src) as im:
            self.assertEqual(im.size, (320, 240))
        with tempfile.TemporaryDirectory() as d:
            for style in fun.STYLES:
                out = fun.stylise(src, style, str(Path(d) / f"{style}.jpg"))
                with Image.open(out) as im:
                    self.assertEqual(im.size, (320, 240), style)


class Doodle(unittest.TestCase):
    def test_shapes_are_drawn_and_bad_ones_skipped(self):
        from PIL import Image
        shapes = [{"type": "circle", "x": 160, "y": 120, "r": 60, "fill": "orange"},
                  {"type": "line", "points": [[10, 10], [300, 200]], "color": "no such colour"},
                  {"type": "polygon", "points": [[0, 0], [50, "x"]]}, {"type": "squiggle"}, "junk",
                  {"type": "text", "x": 5, "y": 5, "text": "hi"}]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "PHOTOS", Path(d)):
            clip, final, drawn = fun.doodle(shapes, "sky blue", "A test!")
            self.assertEqual(drawn, 3)
            with Image.open(final) as im:
                self.assertEqual(im.size, (320, 240))
                self.assertEqual(im.getpixel((160, 120)), (255, 165, 0))
            with Image.open(clip) as gif:
                self.assertGreater(gif.n_frames, drawn)
            self.assertEqual(fun.doodle([{"type": "squiggle"}], "white"), ("", "", 0))


class Games(unittest.TestCase):
    def test_a_waiting_game_takes_its_event_and_nothing_else(self):
        async def go():
            f = fun.Fun(FakeBrain())
            wait = asyncio.create_task(f.wait_for_body("shake", 5))
            await asyncio.sleep(0)
            self.assertFalse(f.offer(("touch", "tap")))
            self.assertTrue(f.offer(("motion", "shake")))
            said = await wait
            self.assertFalse(f.offer(("motion", "shake")))   # nobody is waiting any more
            return said
        self.assertIn("shake", asyncio.run(go()))

    def test_no_event_in_time_says_so(self):
        async def go():
            f = fun.Fun(FakeBrain())
            with mock.patch.object(f, "wait_event", mock.AsyncMock(return_value=None)):
                return await f.wait_for_body("pet", 2)
        self.assertIn("Nothing happened", asyncio.run(go()))


class EightBall(unittest.TestCase):
    def brain(self):
        b = FakeBrain()
        b.life = mock.Mock()
        return b

    def test_the_clips_are_screen_sized_and_every_answer_fits(self):
        from PIL import Image
        self.assertEqual(Image.open(fun.eight_ball_clip()).size, (320, 240))
        for answer in fun.EIGHT_ANSWERS:
            clip = Image.open(fun.eight_answer_clip(answer, 3))
            self.assertEqual(clip.size, (320, 240))
            self.assertGreaterEqual(clip.n_frames, 24)

    def test_a_shake_turns_the_ball_over_and_returns_the_answer(self):
        async def go():
            b = self.brain()
            task = asyncio.create_task(b.fun.eight_ball("mcp"))
            for _ in range(200):
                await asyncio.sleep(0.01)
                if b.fun.offer(("motion", "shake")):
                    break
            return b, await task
        b, said = asyncio.run(go())
        plays = [a for n, a in b.calls if n == "play_video"]
        self.assertEqual(len(plays), 2)
        self.assertTrue(plays[0]["loop"] and plays[0]["hold"])
        self.assertTrue(any(answer in said for answer in fun.EIGHT_ANSWERS))
        b.fun.stop_show()
        if b.fun.face_task:
            b.fun.face_task.cancel()

    def test_no_shake_puts_the_ball_away(self):
        async def go():
            b = self.brain()
            with mock.patch.object(b.fun, "wait_event", mock.AsyncMock(return_value=None)):
                return b, await b.fun.eight_ball("mcp")
        b, said = asyncio.run(go())
        self.assertIn("never shook", said)
        self.assertEqual(b.calls[-1][0], "stop_video")


class SlotMachine(unittest.TestCase):
    def test_payouts(self):
        self.assertEqual(fun.slot_pay(("bacon", "bacon", "bacon")), (50, "JACKPOT"))
        self.assertEqual(fun.slot_pay(("seven", "seven", "seven"))[0], 25)
        self.assertEqual(fun.slot_pay(("star", "star", "star"))[0], 10)
        self.assertEqual(fun.slot_pay(("star", "lemon", "star")), (2, "PAIR"))
        self.assertEqual(fun.slot_pay(("star", "lemon", "cherry")), (0, "NO LUCK"))

    def session(self, events, coins=None, idle_s=None):
        """Open the machine, send robot events one by one, return the fake brain."""
        async def go():
            b = FakeBrain()
            b.life = mock.Mock()
            if coins is not None:
                b.fun._save({"slot_coins": coins})
            real = fun.slot_spin_clip
            with mock.patch.object(fun.random, "choices", return_value=["star", "star", "star"]), \
                    mock.patch.object(fun, "slot_spin_clip", lambda *a: (real(*a, hold_s=0.5)[0], -1.25)), \
                    mock.patch.object(fun, "SLOT_IDLE_S", idle_s or 30), \
                    mock.patch.object(fun, "SLOT_SOUND", False), \
                    mock.patch.object(fun.asyncio, "sleep", mock.AsyncMock()):
                said = await b.fun.slot_machine("mcp")
                again = await b.fun.slot_machine("mcp")
                for kind in events:
                    self.assertTrue(b.fun.offer(kind))
                    for _ in range(200):
                        await asyncio.wait({b.fun.slot_task}, timeout=0.01)
                        if b.fun.slot_queue is None or b.fun.slot_queue.empty():
                            break
                    await asyncio.wait({b.fun.slot_task}, timeout=0.3)
                await asyncio.wait({b.fun.slot_task}, timeout=2 if idle_s else 1)
            b.fun.stop_show()
            return b, said, again
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "STATE", Path(d) / "fun.json"):
            b, said, again = asyncio.run(go())
            return b, said, again, json.loads((Path(d) / "fun.json").read_text()) if (Path(d) / "fun.json").exists() else {}

    def test_head_taps_spin_until_a_screen_tap_closes_it(self):
        b, said, again, state = self.session([("touch", "tap"), ("touch", "tap"), ("screen", "tap")])
        self.assertIn("stays there", said)
        self.assertIn("already open", again)                 # a second call never opens a second machine
        self.assertEqual(state["slot_coins"], 38)            # 20 - 1 + 10, twice
        spins = [a for n, a in b.calls if n == "play_video" and a.get("fps") == 10]
        self.assertEqual(len(spins), 2)
        self.assertTrue(any("Three of a kind" in t or "Winner" in t for t in b.said))
        self.assertIn("Cashing out with 38 coins. Come back soon.", b.said)
        self.assertEqual(b.calls[-1][0], "stop_video")
        self.assertIsNone(b.fun.slot_queue)
        self.assertTrue(b.fun.slot_open())                   # the closing tap's wake is still ignored for a moment
        self.assertFalse(b.fun.offer(("touch", "tap")))      # closed: a head tap is a head tap again

    def test_broke_gets_a_new_stake(self):
        b, _, _, state = self.session([("touch", "tap"), ("screen", "tap")], coins=0)
        self.assertTrue(any(t.startswith("Fresh twenty") for t in b.said))
        self.assertEqual(state["slot_coins"], 29)

    def test_sound_track_has_ticks_clunks_and_a_jingle(self):
        import numpy as np
        for verdict, won in (("JACKPOT", 50), ("THREE OF A KIND", 10), ("PAIR", 2), ("NO LUCK", 0)):
            samples, seconds = fun.slot_sounds((1.4, 2.2, 3.0), won, verdict)
            self.assertEqual(len(samples), int(fun.SFX_RATE * seconds))
            self.assertLessEqual(int(np.max(np.abs(samples.astype(int)))), 32767)
            after = samples[int(3.3 * fun.SFX_RATE):]
            self.assertGreater(float(np.abs(after).mean()), 200, verdict)   # something plays after the last reel

    def test_left_alone_it_closes_itself(self):
        b, _, _, _ = self.session([], idle_s=0.05)
        self.assertIsNone(b.fun.slot_queue)
        self.assertIn("Closing the slot machine.", b.said)


class EarlyShake(unittest.TestCase):
    def test_a_shake_during_shake_me_still_counts(self):
        async def go():
            f = fun.Fun(FakeBrain())
            since = fun.time.monotonic()
            f.offer(("motion", "shake"))                       # shaken while he was still saying "shake me"
            hit = await f.wait_event({("motion", "shake"), ("screen", "tap")}, 0.2,
                                     early={("motion", "shake")}, since=since - 1)
            old = await f.wait_event({("motion", "shake")}, 0.05,
                                     early={("motion", "shake")}, since=fun.time.monotonic() + 1)
            tap_first = fun.Fun(FakeBrain())
            tap_first.offer(("screen", "tap"))                 # the tap that woke him is not a shake
            tap = await tap_first.wait_event({("motion", "shake"), ("screen", "tap")}, 0.05,
                                             early={("motion", "shake")}, since=since - 1)
            return hit, old, tap
        hit, old, tap = asyncio.run(go())
        self.assertEqual(hit[0], ("motion", "shake"))
        self.assertIsNone(old)
        self.assertIsNone(tap)


class Reflex(unittest.TestCase):
    """The clock starts when the screen goes green, not after the lights are sent."""

    def play(self, tap_during_lights_after_s):
        async def go():
            b = FakeBrain()
            b.life = SimpleNamespace(hold=lambda s: None)
            f = b.fun
            real_call = b.call

            async def call(mcp, name, **args):
                if name == "video_state":
                    return {"ok": True, "frames_sent": 10_000}       # the green frame is out at once
                if name == "set_all_leds" and args.get("g") == 255:
                    # The lights command is slow over Wi-Fi; the player taps while it is in flight.
                    await asyncio.sleep(tap_during_lights_after_s)
                    f.offer(("touch", "tap"))
                    await asyncio.sleep(0.4)
                return await real_call(mcp, name, **args)
            b.call = call

            async def show(*a, **k):
                return True
            f.show = show
            with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "STATE", Path(d) / "fun.json"), \
                    mock.patch.object(fun, "reflex_clip", lambda delay: "clip.gif"), \
                    mock.patch.object(fun.random, "uniform", return_value=0.01):
                said = await f.reflex("mcp")
            return said, f.reflex_last
        return asyncio.run(go())

    def test_tap_while_the_lights_are_sent_is_timed_from_green(self):
        said, last = self.play(0.25)
        self.assertEqual(last[0], "record")
        self.assertGreaterEqual(last[1], 200)                 # about 250 ms, never negative
        self.assertIn("milliseconds", said)

    def test_impossibly_fast_tap_is_too_soon(self):
        said, last = self.play(0.0)
        self.assertEqual(last[0], "soon")
        self.assertIn("Too soon", said)


class Guard(unittest.TestCase):
    def brain(self, d):
        b = FakeBrain()
        b.shot = Path(d) / "shot.jpg"

        async def quiet_photo():
            b.shot.write_bytes(b"jpeg")
            return str(b.shot)

        b.quiet_photo = quiet_photo
        b.life = mock.Mock()
        return b

    def test_the_patrol_pans_both_ways_and_tilts_up_and_down_slowly(self):
        async def go(d):
            b = self.brain(d)
            b.senses = mock.Mock(_faces=lambda path: 0)      # nobody there: he just keeps patrolling
            real_sleep = asyncio.sleep
            with mock.patch.object(fun.asyncio, "sleep", lambda s: real_sleep(0)), \
                    mock.patch.object(fun, "sentry_clip", lambda: "clip.gif"), \
                    mock.patch.object(fun, "GUARD_MINUTES", 0.0005):
                await b.fun._guard()
            return b

        with tempfile.TemporaryDirectory() as d:
            b = asyncio.run(go(d))
        moves = [a for n, a in b.calls if n == "move_head" and a.get("speed") == fun.Fun.PATROL_DPS]
        self.assertGreaterEqual(len(moves), len(fun.Fun.PATROL))             # at least one full figure of eight
        self.assertLessEqual(fun.Fun.PATROL_DPS, 30)                         # slow: his own sensors stay quiet
        yaws, pitches = {m["yaw"] for m in moves}, {m["pitch"] for m in moves}
        self.assertTrue(min(yaws) <= -35 and max(yaws) >= 35)                # pans both ways
        self.assertTrue(min(pitches) < 22 < max(pitches))                    # and looks up and down
        for a, c in zip(fun.Fun.PATROL, fun.Fun.PATROL[1:] + fun.Fun.PATROL[:1]):
            self.assertLessEqual(abs(a[0] - c[0]), 20)                       # no leap between two spots

    def test_touch_still_counts_while_he_patrols(self):
        async def go():
            b = FakeBrain()
            b.fun.armed = True
            b.fun._alarm = mock.AsyncMock()
            await b.fun._patrol_move("mcp", 20, 12)
            await asyncio.sleep(0.45)                                         # the start-up twitch window is over
            hit = await b.fun.guard_event(("touch", "tap"))
            await asyncio.sleep(0)
            return hit, b.fun._alarm.await_count

        self.assertEqual(asyncio.run(go()), (True, 1))

    def test_swiping_left_on_the_lens_stands_him_down_without_an_alarm(self):
        async def go():
            b = FakeBrain()
            b.fun._alarm = mock.AsyncMock()

            async def forever():
                await asyncio.sleep(60)
            b.fun.guard_task = asyncio.create_task(forever())
            b.fun.armed = True
            b.fun.sightings = [{"why": "touch", "at": "00:16"}]
            await senses.Senses(b).on_robot_event({"event_type": "screen", "subtype": "swipe_left"})
            await asyncio.sleep(0)
            return b

        b = asyncio.run(go())
        self.assertFalse(b.fun.guarding())
        b.fun._alarm.assert_not_awaited()
        self.assertEqual(len(b.said), 1)
        self.assertIn("1 intruder", b.said[0])

    def test_words_that_end_sentry_mode(self):
        for t in ("stand down", "Bacon, stand down please", "sentry mode off", "stop sentry mode", "turn off century mode",
                  "exit sentry mode", "who came by?", "at ease"):
            self.assertTrue(fun.GUARD_OFF.search(t), t)
        for t in ("sentry mode", "guard my desk", "sit down", "who is that"):
            self.assertFalse(fun.GUARD_OFF.search(t), t)

    def test_a_face_sounds_the_alarm_and_keeps_the_photo(self):
        async def go(d):
            b = self.brain(d)
            b.senses = mock.Mock(_faces=lambda path: 1)
            real_sleep = asyncio.sleep
            with mock.patch.object(fun.asyncio, "sleep", lambda s: real_sleep(0)), \
                    mock.patch.object(b.fun, "light_show", mock.Mock()), mock.patch.object(fun, "GUARD_MINUTES", 0.003):
                b.fun.guard(True)
                await asyncio.wait_for(b.fun.guard_task, 5)
                await real_sleep(0.05)
            return b
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "PHOTOS", Path(d) / "photos"):
            b = asyncio.run(go(d))
            self.assertGreaterEqual(len(b.said), 1)
            self.assertEqual(b.fun.sightings[0]["why"], "face")
            self.assertTrue(Path(b.fun.sightings[0]["photo"]).exists())
            self.assertIn("saw a face", b.fun.guard_report())
            self.assertIn(("play_video", mock.ANY), b.calls)
            self.assertFalse(b.fun.armed)

    def test_an_alert_shows_the_live_camera_then_flashes_snaps_and_shows_a_mugshot(self):
        from PIL import Image

        async def go(d):
            b = self.brain(d)
            snap = Path(d) / "snap.jpg"
            Image.new("RGB", (320, 240), (10, 120, 200)).save(snap)
            plain_call = b.call

            async def call(mcp, name, **args):
                await plain_call(mcp, name, **args)
                return {"image_path": str(snap)} if name == "take_photo" else {"ok": True}

            b.call = call
            real_sleep = asyncio.sleep
            with mock.patch.object(fun.asyncio, "sleep", lambda s: real_sleep(0)), \
                    mock.patch.object(b.fun, "light_show", mock.Mock()):
                await b.fun._alarm("touch")
            return b
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "PHOTOS", Path(d) / "photos"):
            b = asyncio.run(go(d))
            names = [n for n, _ in b.calls]
            preview = names.index("camera_preview")
            flash = b.calls.index(("set_all_leds", {"r": 255, "g": 255, "b": 255}))
            self.assertEqual(b.calls[preview][1], {"seconds": 4, "restore": False})   # live view first
            self.assertLess(preview, flash)
            self.assertEqual(names[flash + 1], "take_photo")                            # flash, then the shot
            shown = [a["source"] for n, a in b.calls if n == "play_video"]
            self.assertTrue(any(src.endswith("bacon-gotcha.png") for src in shown), shown)
            kept = b.fun.sightings[0]["photo"]
            self.assertTrue(kept.endswith("-touch.jpg") and Path(kept).exists())
            self.assertEqual(len(b.said), 1)

    def test_mugshot_is_screen_sized(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "p.jpg"
            Image.new("RGB", (640, 480), "green").save(src)
            with Image.open(fun.mugshot(str(src), "9:41 PM", "lift")) as im:
                self.assertEqual(im.size, (320, 240))
                self.assertEqual(im.getpixel((2, 120)), (150, 0, 0))

    def test_a_touch_while_armed_is_an_alert_but_its_own_head_move_is_not(self):
        async def go(d):
            b = self.brain(d)
            b.fun.armed = True
            s = senses.Senses(b)
            real_sleep = asyncio.sleep
            with mock.patch.object(b.fun, "light_show", mock.Mock()), \
                    mock.patch.object(fun.asyncio, "sleep", lambda t: real_sleep(0)):
                b.fun.guard_moved_at = fun.time.monotonic()          # the head just turned: the sensor, not a hand
                await s.on_robot_event({"event_type": "touch", "subtype": "stroke"})
                await real_sleep(0.01)
                quiet = len(b.fun.sightings)
                b.fun.guard_moved_at = 0.0
                await s.on_robot_event({"event_type": "motion", "subtype": "picked_up"})
                await real_sleep(0.05)
                await s.on_robot_event({"event_type": "touch", "subtype": "tap"})   # inside the same alert
                await real_sleep(0.05)
            return quiet, b
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "PHOTOS", Path(d) / "photos"):
            quiet, b = asyncio.run(go(d))
            self.assertEqual(quiet, 0)
            self.assertEqual([x["why"] for x in b.fun.sightings], ["lift"])
            self.assertEqual(len(b.said), 1)


class Room(unittest.TestCase):
    def test_screen_dims_only_after_two_dark_readings(self):
        async def go():
            b = FakeBrain()
            await b.fun._room_light(120, 75)
            await b.fun._room_light(2, 75)          # a hand over the sensor
            first = [c for c in b.calls if c[0] == "set_brightness"]
            await b.fun._room_light(2, 75)
            return first, [c for c in b.calls if c[0] == "set_brightness"]
        first, second = asyncio.run(go())
        self.assertEqual(first, [])
        self.assertEqual(second, [("set_brightness", {"brightness": 25})])

    def test_lights_out_at_night_sleeps_and_light_wakes_quietly(self):
        async def go():
            b = FakeBrain()
            night = mock.Mock(now=mock.Mock(return_value=mock.Mock(hour=23)))
            with mock.patch.object(fun.dt, "datetime", night):
                for _ in range(8):
                    await b.fun._room_light(0, 75)
                slept = b.asleep
                await b.fun._room_light(90, 15)
                await b.fun._room_light(90, 15)
            b.sleep_task.cancel()
            return slept, b.woken
        self.assertEqual(asyncio.run(go()), (True, [True]))

    def test_dark_in_the_daytime_does_not_sleep(self):
        async def go():
            b = FakeBrain()
            day = mock.Mock(now=mock.Mock(return_value=mock.Mock(hour=14)))
            with mock.patch.object(fun.dt, "datetime", day):
                for _ in range(12):
                    await b.fun._room_light(0, 75)
            return b.asleep
        self.assertFalse(asyncio.run(go()))

    def test_battery_speaks_on_unplug_low_and_plug(self):
        b = FakeBrain()
        f = b.fun
        f._battery(True, 100)
        f._battery(False, 100)     # full: the charger rests, nobody pulled the plug
        f._battery(False, 99)
        self.assertEqual(b.announced, [])
        f._battery(False, 97)      # really draining
        f._battery(False, 18)
        f._battery(False, 15)      # said once
        f._battery(True, 16)
        self.assertEqual(len(b.announced), 3)
        self.assertIn("18 percent", b.announced[1])


class Screen(unittest.TestCase):
    def run_event(self, brain, kind):
        asyncio.run(senses.Senses(brain).on_robot_event({"event_type": kind[0], "subtype": kind[1]}))

    def test_a_swipe_up_raises_the_volume(self):
        b = FakeBrain()
        b.fun.volume = 60
        with mock.patch.object(fun.asyncio, "sleep", mock.AsyncMock()), mock.patch.object(fun, "SPEAKER_VOLUME", 0):
            self.run_event(b, ("screen", "swipe_up"))
        self.assertIn(("set_volume", {"volume": 75}), b.calls)

    def test_with_the_volume_locked_a_swipe_down_keeps_it_at_100(self):
        b = FakeBrain()
        b.fun.volume = 100
        with mock.patch.object(fun.asyncio, "sleep", mock.AsyncMock()), mock.patch.object(fun, "SPEAKER_VOLUME", 100):
            self.run_event(b, ("screen", "swipe_down"))
        self.assertIn(("set_volume", {"volume": 100}), b.calls)
        self.assertNotIn(("set_volume", {"volume": 85}), b.calls)

    def test_a_screen_tap_wakes_it_and_being_moved_does_not(self):
        b = FakeBrain()
        b.asleep = True
        self.run_event(b, ("motion", "head_turned_left"))
        self.assertEqual(b.woken, [])
        self.run_event(b, ("screen", "tap"))
        self.assertEqual(b.woken, [False])

    def test_a_tap_puts_a_card_away_but_a_swipe_keeps_its_meaning(self):
        b = FakeBrain()
        b.fun.volume = 60
        b.video_on = True
        with mock.patch.object(fun.asyncio, "sleep", mock.AsyncMock()), mock.patch.object(fun, "SPEAKER_VOLUME", 0):
            self.run_event(b, ("screen", "swipe_down"))
        self.assertIn(("set_volume", {"volume": 45}), b.calls)
        b.video_on = True
        self.run_event(b, ("screen", "tap"))
        self.assertFalse(b.video_on)

    def test_a_head_turned_by_hand_gets_a_remark(self):
        b = FakeBrain()
        self.run_event(b, ("motion", "head_tilted_down"))
        self.assertEqual(len(b.said), 1)

    def test_a_long_press_puts_it_to_sleep(self):
        async def go():
            b = FakeBrain()
            await senses.Senses(b).on_robot_event({"event_type": "screen", "subtype": "hold"})
            asleep = b.asleep
            b.sleep_task.cancel()
            return asleep
        self.assertTrue(asyncio.run(go()))


if __name__ == "__main__":
    unittest.main()


class ProfileFolder(unittest.TestCase):
    """Everything that is one robot's own moves into its profile folder, once, without overwriting."""

    def test_migrate_moves_files_and_folders_and_keeps_what_is_there(self):
        import tempfile
        from pathlib import Path

        import paths

        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "profile"
            (old / "state").mkdir(parents=True)
            (old / "memory.md").write_text("- likes tea\n")
            (old / "state" / "fun.json").write_text("{}")
            (old / "state" / "voice.json").write_text("old")
            (new / "state").mkdir(parents=True)
            (new / "state" / "voice.json").write_text("kept")
            pairs = [(old / "memory.md", new / "memory.md"), (old / "state", new / "state"), (old / "nope", new / "nope")]
            self.assertEqual(sorted(paths.migrate(pairs)), ["fun.json", "memory.md"])
            self.assertEqual((new / "memory.md").read_text(), "- likes tea\n")
            self.assertEqual((new / "state" / "voice.json").read_text(), "kept")
            self.assertTrue((old / "state" / "voice.json").exists())
            self.assertEqual(paths.migrate(pairs), [])


class Redraw(unittest.TestCase):
    """The photo booth redraw: the home image model when set, the filter otherwise."""

    def photo(self, d):
        from PIL import Image
        p = str(Path(d) / "in.jpg")
        Image.new("RGB", (320, 240), (90, 120, 160)).save(p)
        return p

    def test_no_model_uses_the_filter(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "IMAGE_MODEL", ""):
            out = str(Path(d) / "out.jpg")
            self.assertEqual(fun.redraw(self.photo(d), "cartoon", out), "filter")
            self.assertTrue(Path(out).exists())

    def test_model_redraws_and_sends_the_photo(self):
        import base64, io, music
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (1024, 1024), (255, 0, 0)).save(buf, format="PNG")
        post = mock.Mock(return_value={"data": [{"b64_json": base64.b64encode(buf.getvalue()).decode()}]})
        env = {"BACON_LITELLM_URL": "http://gw", "ANTHROPIC_AUTH_TOKEN": "k"}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "IMAGE_MODEL", "img-x"), \
                mock.patch.object(music, "_post", post), mock.patch.dict(os.environ, env):
            out = str(Path(d) / "out.jpg")
            self.assertEqual(fun.redraw(self.photo(d), "comic", out), "model")
            self.assertEqual(Image.open(out).size, (640, 480))
        url, key, body, ctype, _ = post.call_args[0]
        self.assertEqual(url, "http://gw/v1/images/edits")
        self.assertIn(b'name="model"\r\n\r\nimg-x', body)
        self.assertIn(b"comic book", body)
        self.assertIn(b'name="image"; filename="photo.jpg"', body)
        self.assertTrue(ctype.startswith("multipart/form-data; boundary="))

    def test_a_failing_model_falls_back_to_the_filter(self):
        import music
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "IMAGE_MODEL", "img-x"), \
                mock.patch.object(music, "_post", mock.Mock(side_effect=OSError("down"))), \
                mock.patch.dict(os.environ, {"BACON_LITELLM_URL": "http://gw", "ANTHROPIC_AUTH_TOKEN": "k"}):
            out = str(Path(d) / "out.jpg")
            self.assertEqual(fun.redraw(self.photo(d), "sketch", out), "filter")
            self.assertTrue(Path(out).exists())


class PhotoPose(unittest.TestCase):
    def test_he_tilts_up_and_keeps_facing_where_he_was(self):
        b = SimpleNamespace(life=SimpleNamespace(hold=lambda s: None, find_face=mock.AsyncMock(return_value=False)),
                            use_face=mock.AsyncMock())
        calls = []

        async def call(mcp, name, **args):
            calls.append((name, args))
            if name == "get_head_angles":
                return {"yaw": 23, "pitch": 30}
            return {}          # no photo path: the booth stops after the shot

        b.call = call
        f = fun.Fun(b)
        with mock.patch.object(fun.asyncio, "sleep", mock.AsyncMock()):
            said, _ = asyncio.run(f.photo_booth(None))
        moves = [a for n, a in calls if n == "move_head"]
        self.assertEqual(moves, [{"yaw": 23, "pitch": fun.PHOTO_PITCH, "speed": "mid"}])
        b.life.find_face.assert_awaited_once_with(None, looks=3, search=False)   # no looking around
        self.assertEqual(said, "the camera did not fire")


class ElevenRedraw(unittest.TestCase):
    def test_sends_the_photo_polls_and_saves(self):
        import base64, io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (1024, 768), (0, 200, 0)).save(buf, format="PNG")
        sent = []

        class Reply(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False

        states = iter([{"id": "g1", "status": "pending"}, {"id": "g1", "status": "generating"},
                       {"id": "g1", "status": "completed", "content_url": "https://files.example/g1"}])

        def urlopen(req, timeout=0):
            if isinstance(req, str):
                self.assertEqual(req, "https://files.example/g1")
                return Reply(buf.getvalue())
            sent.append((req.full_url, req.get_header("Xi-api-key"), json.loads(req.data) if req.data else None))
            return Reply(json.dumps(next(states)).encode())

        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "IMAGE_MODEL", "elevenlabs:some-model"), \
                mock.patch("urllib.request.urlopen", urlopen), mock.patch.object(fun.time, "sleep"), \
                mock.patch.dict(os.environ, {"STACKCHAN_ELEVENLABS_KEY": "k"}):
            src = str(Path(d) / "in.jpg")
            Image.new("RGB", (320, 240), (9, 9, 9)).save(src)
            out = str(Path(d) / "out.jpg")
            self.assertEqual(fun.redraw(src, "cartoon", out), "model")
            self.assertEqual(Image.open(out).size, (640, 480))
        url, key, body = sent[0]
        self.assertEqual((url, key), (fun.ELEVEN_IMAGES, "k"))
        self.assertEqual(body["model_id"], "some-model")
        self.assertEqual(body["images"][0]["type"], "inline_base64")
        self.assertEqual(base64.b64decode(body["images"][0]["content_base64"])[:2], b"\xff\xd8")   # the JPEG itself
        self.assertEqual([u for u, _, _ in sent[1:]], [fun.ELEVEN_IMAGES + "/g1"] * 2)

    def test_no_permission_falls_back_to_the_filter(self):
        import urllib.error
        from PIL import Image

        def urlopen(req, timeout=0):
            import io
            raise urllib.error.HTTPError(req.full_url, 401, "no", {}, io.BytesIO(b'{"detail":"missing_permissions"}'))

        with tempfile.TemporaryDirectory() as d, mock.patch.object(fun, "IMAGE_MODEL", "elevenlabs:some-model"), \
                mock.patch("urllib.request.urlopen", urlopen), mock.patch.dict(os.environ, {"STACKCHAN_ELEVENLABS_KEY": "k"}):
            src = str(Path(d) / "in.jpg")
            Image.new("RGB", (320, 240), (9, 9, 9)).save(src)
            self.assertEqual(fun.redraw(src, "cartoon", str(Path(d) / "out.jpg")), "filter")
