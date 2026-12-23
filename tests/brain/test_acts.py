"""Demo acts (brain/acts.py): colour thief and ticklish, against a fake robot."""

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
os.environ["BACON_SOUNDS"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import acts  # noqa: E402
import brain  # noqa: E402

def picture(path, centre, background=(128, 128, 128)):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), background)
    if centre:
        ImageDraw.Draw(im).rectangle((100, 60, 220, 180), fill=centre)
    im.save(path)
    return path


class Pure(unittest.TestCase):
    def test_colour_names(self):
        self.assertEqual(acts.colour_name((230, 20, 30)), "red")
        self.assertEqual(acts.colour_name((250, 140, 0)), "orange")
        self.assertEqual(acts.colour_name((240, 220, 20)), "yellow")
        self.assertEqual(acts.colour_name((30, 200, 40)), "green")
        self.assertEqual(acts.colour_name((20, 60, 230)), "blue")
        self.assertEqual(acts.colour_name((140, 30, 200)), "purple")
        self.assertEqual(acts.colour_name((250, 60, 160)), "pink")
        self.assertEqual(acts.colour_name((250, 10, 40)), "red")     # wraps past pink

    def test_dominant_colour(self):
        with tempfile.TemporaryDirectory() as d:
            got = acts.dominant_colour(picture(f"{d}/can.jpg", (220, 30, 30)))
            self.assertIsNotNone(got)
            self.assertEqual(got[1], "red")
            self.assertGreater(got[2], 0.2)
            self.assertIsNone(acts.dominant_colour(picture(f"{d}/grey.jpg", None)))
            self.assertIsNone(acts.dominant_colour(picture(f"{d}/dark.jpg", (40, 0, 0), background=(5, 5, 5))))
            # A colourful edge does not win over the thing held up in the middle.
            from PIL import Image, ImageDraw
            im = Image.new("RGB", (320, 240), (20, 180, 40))
            ImageDraw.Draw(im).rectangle((70, 40, 250, 200), fill=(30, 60, 220))
            im.save(f"{d}/mix.jpg")
            self.assertEqual(acts.dominant_colour(f"{d}/mix.jpg")[1], "blue")

    def test_led_colour_is_bold(self):
        r, g, b = acts.led_colour((150, 60, 60))
        self.assertEqual(max(r, g, b), 255)
        self.assertLess(min(r, g, b), 60)

    def test_strip_layout(self):
        frame = acts.strips([(1, 0, 0)] + [acts.OFF] * 5, [(0, 2, 0)] + [acts.OFF] * 5)
        self.assertEqual(frame[0], [1, 0, 0])            # left front
        self.assertEqual(frame[11], [0, 2, 0])           # right front (that strip runs back to front)
        self.assertEqual(acts.rows_lit(2, (9, 9, 9)).count([9, 9, 9]), 4)

    def test_fill_frames(self):
        frames = acts.fill_frames((255, 0, 0))
        self.assertEqual(len(frames), acts.ROWS)
        self.assertEqual(frames[-1], [[255, 0, 0]] * 12)
        self.assertEqual(frames[0][0], [255, 0, 0])
        self.assertEqual(frames[0][1], [255, 255, 255])           # the sparkle leads, front to back
        back = acts.fill_frames((255, 0, 0), reverse=True)
        self.assertEqual(back[-1][0], [255, 255, 255])            # drains out at the front
        self.assertEqual(back[-1].count([255, 0, 0]), 0)

    def test_tickle_meter(self):
        levels = (75, 280, 560)
        self.assertAlmostEqual(acts.tickle_fill(560, 0, levels), 2 / 3)          # the sneeze level is where red starts
        self.assertEqual(acts.tickle_stage(acts.tickle_fill(559, 0, levels)), 1)
        self.assertEqual(acts.tickle_stage(acts.tickle_fill(560, 0, levels)), 2)
        self.assertEqual(acts.tickle_fill(2000, 0, levels), 1.0)
        self.assertAlmostEqual(acts.tickle_fill(75, 0, levels), 1 / 6)
        self.assertEqual(acts.tickle_fill(0, 3.0, levels), 0.5)                # strokes count too
        self.assertEqual([acts.tickle_stage(f) for f in (0.1, 0.5, 0.9)], [0, 1, 2])
        self.assertEqual(acts.tickle_frame(1.0), [[255, 0, 0]] * 12)
        self.assertEqual(sum(1 for c in acts.tickle_frame(0.3) if c != [0, 0, 0]), 4)   # two rows, both strips

    def test_sneeze_timeline_finds_the_choo(self):
        import numpy as np
        rate = 16000
        x = np.zeros(int(rate * 2.5))
        for at, size, dur in ((0.2, 0.2, 0.2), (0.7, 0.25, 0.25), (1.5, 1.0, 0.3)):   # ah, ah, CHOO
            i = int(at * rate)
            x[i:i + int(dur * rate)] = size * np.sin(np.arange(int(dur * rate)) * 0.3)
        inhales, choo, length = acts.sneeze_timeline((x * 20000).astype(np.int16), rate)
        self.assertAlmostEqual(choo, 1.5, delta=0.06)
        self.assertEqual(len(inhales), 2)
        self.assertAlmostEqual(inhales[0], 0.2, delta=0.06)
        self.assertAlmostEqual(inhales[1], 0.7, delta=0.06)
        self.assertAlmostEqual(length, 2.5)
        quiet_ahs = acts.sneeze_timeline((np.where(np.arange(len(x)) > rate * 1.5, x, 0) * 20000).astype(np.int16), rate)
        self.assertEqual(len(quiet_ahs[0]), 2)                  # none heard: two spaced before the choo
        self.assertLess(quiet_ahs[0][1], quiet_ahs[1])

    def test_sneeze_mouth_and_spray(self):
        steps = acts.sneeze_mouth([0.2, 0.7], 1.5, lag=0.3)
        self.assertEqual([st["shape"] for st in steps], ["closed", "half", "open", "closed", "open", "closed"])
        opened = sum(st["duration_ms"] for st in steps[:4]) / 1000
        self.assertAlmostEqual(opened, 1.8, delta=0.01)          # wide open right on the choo (lag + 1.5)
        spray = acts.sneeze_spray((255, 255, 255))
        self.assertEqual(spray[0], [[255, 255, 255]] * 12)
        self.assertEqual(spray[-1][0], [0, 0, 0])                # the front goes dark first

class FakeRobot:
    def __init__(self, sensors=None, photo=""):
        self.calls = []
        self.sensors = sensors or (lambda n: {})
        self.reads = 0
        self.photo = photo

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        out = {"ok": True}
        if name == "sensors_read":
            self.reads += 1
            await asyncio.sleep(0.005)
            out = self.sensors(self.reads)
        elif name == "take_photo":
            out = {"image_path": self.photo}
        elif name == "get_head_angles":
            out = {"yaw": 0, "pitch": 50}
        elif name == "say_push":
            out = {"queued": True}
        return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(out))], isError=False)

    def said(self):
        return [a["text"] for n, a in self.calls if n == "say"]

    def lights(self):
        return [a["colors"] for n, a in self.calls if n == "set_leds"]


def make_brain():
    b = brain.Brain()
    b.acts.cal = acts.Calibration()
    b.with_robot = mock.AsyncMock()
    return b


class Acts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(acts, "CALIBRATION", Path(self.tmp.name) / "acts.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    async def test_steal_and_give_back(self):
        b = make_brain()
        with tempfile.TemporaryDirectory() as d:
            robot = FakeRobot(photo=picture(f"{d}/p.jpg", (230, 30, 30)))
            got = await b.acts.steal_colour(robot)
        self.assertEqual(got, "red")
        self.assertIn([255, 0, 0][0], [c[0] for c in robot.lights()[-1]])
        self.assertTrue(any("Red" in s for s in robot.said()))
        self.assertEqual(b.acts.stolen_colour()[1], "red")
        self.assertIsNone(b.fun.game_events)                     # body events go back to normal
        self.assertEqual(b.act_route("give it back!"), "colour_back")
        self.assertTrue(await b.acts.give_back(robot))
        self.assertIsNone(b.acts.stolen_colour())
        self.assertEqual(b.act_route("give it back!"), "")      # nothing to give back now
        b.acts.stop_glow()

    async def test_nothing_colourful(self):
        b = make_brain()
        with tempfile.TemporaryDirectory() as d:
            robot = FakeRobot(photo=picture(f"{d}/p.jpg", None))
            self.assertEqual(await b.acts.steal_colour(robot), "none")
        self.assertIsNone(b.acts.stolen_colour())
        # "Hold it closer!", then a second look before he gives up (22 Dec 2026)
        self.assertEqual(sum(1 for n, _ in robot.calls if n == "take_photo"), 2)
        self.assertEqual(sum(1 for n, _ in robot.calls if n == "camera_preview"), 2)

    def test_misheard_steal_still_starts_it(self):
        for heard in ("seal the color", "steel a colour", "steal a colour", "feel the color", "Hey bacon feel the color"):
            self.assertTrue(acts.COLOUR_ASK.search(heard), heard)
        self.assertFalse(acts.COLOUR_ASK.search("seal the envelope"))
        self.assertFalse(acts.COLOUR_ASK.search("can you feel the color of music?"))

    async def test_held_closer_on_the_second_look(self):
        b = make_brain()
        with tempfile.TemporaryDirectory() as d:
            grey, red = picture(f"{d}/grey.jpg", None), picture(f"{d}/red.jpg", (230, 30, 30))
            robot = FakeRobot(photo=grey)
            real = robot.call_tool

            async def call_tool(name, args):
                out = await real(name, args)
                if name == "take_photo":
                    robot.photo = red                 # held closer for the second photo
                return out
            robot.call_tool = call_tool
            self.assertEqual(await b.acts.steal_colour(robot), "red")
        b.acts.stop_glow()

    async def test_tickle_sneezes_when_the_finger_pulls_away(self):
        b = make_brain()

        def nose(n):            # each approach: rest, closer, at his nose, gone
            step = n % 20
            ps = 20 if step < 4 else 200 if step < 8 else 1200 if step < 12 else 20
            return {"proximity": ps, "proximity_sensor": True}
        robot = FakeRobot(sensors=nose)
        self.assertEqual(await b.acts.tickle(robot), acts.TICKLE_SNEEZES)
        said = " ".join(robot.said())
        self.assertIn("ACHOO", said)                             # no sound file: the sneeze is said
        self.assertIn("Seriously", said)
        self.assertTrue(any(n == "move_head" and a.get("speed") == "high" and a.get("pitch") == 5
                            for n, a in robot.calls))           # head all the way down on the choo
        heads = [a["pitch"] for n, a in robot.calls if n == "move_head"]
        self.assertGreater(max(heads), 60)                       # up with the "ah"s first
        self.assertIn([[255, 0, 0]] * 12, robot.lights())        # the meter reached red
        self.assertIsNone(b.fun.game_events)

    async def test_tickle_by_stroking_his_head(self):
        b = make_brain()
        robot = FakeRobot()                                      # no proximity reading at all

        async def stroking():
            while True:                                          # a stroke every 0.2 s
                await asyncio.sleep(0.2)
                if b.fun.game_events is not None:
                    b.fun.offer(("touch", "stroke"))
        hands = asyncio.create_task(stroking())
        try:
            sneezes = await b.acts.tickle(robot)
        finally:
            hands.cancel()
        self.assertEqual(sneezes, acts.TICKLE_SNEEZES)

    async def test_tickle_gives_up_when_nobody_touches(self):
        b = make_brain()
        robot = FakeRobot()
        with mock.patch.object(acts, "TICKLE_IDLE_S", 0.5):
            self.assertEqual(await b.acts.tickle(robot), 0)
        self.assertIn("Not ticklish", " ".join(robot.said()))

    async def test_sneeze_shuts_his_eyes_then_opens_them(self):
        b = make_brain()
        b.overlays, b.face_set = True, "default"
        robot = FakeRobot()
        await b.acts.sneeze(robot, 1)
        names = [n for n, _ in robot.calls]
        shut = next(i for i, (n, a) in enumerate(robot.calls)
                    if n == "load_avatar_set" and a["archive_path"].endswith(f"sneeze_{os.environ.get('BACON_FACE', 'bacon')}.overlay"))
        down = next(i for i, (n, a) in enumerate(robot.calls) if n == "move_head" and a.get("pitch") == 5)
        opened = names.index("clear_overlay")
        self.assertLess(shut, names.index("set_mouth_sequence"))    # shut before the sound starts
        self.assertLess(shut, down)
        self.assertGreater(opened, down)                          # open again after the choo

    async def test_sneeze_blows_out_a_stolen_colour(self):
        b = make_brain()
        b.acts.stolen = ((0, 0, 255), "blue", __import__("time").monotonic())
        robot = FakeRobot()
        await b.acts.sneeze(robot, 1)
        self.assertIn([[0, 0, 255]] * 12, robot.lights())
        self.assertIsNone(b.acts.stolen_colour())
        self.assertTrue(any("blue" in s for s in robot.said()))

    async def test_body_events_belong_to_the_act(self):
        b = make_brain()
        b.fun.game_events = asyncio.Queue()
        self.assertTrue(b.fun.offer(("motion", "tipped")))
        self.assertTrue(b.fun.offer(("proximity", "wave")))
        b.fun.game_events = None
        self.assertFalse(b.fun.offer(("motion", "tipped")))

    def test_routes(self):
        b = make_brain()
        for q, want in (("Hey Bacon, steal this colour", "colour_thief"), ("can you steal my color?", "colour_thief"),
                        ("colour thief!", "colour_thief"), ("are you ticklish?", "tickle"),
                        ("let me tickle you", "tickle"), ("let's catch a firefly", ""),
                        ("give it back", ""), ("tell me about colour theory", "")):
            self.assertEqual(b.act_route(q), want, q)


if __name__ == "__main__":
    unittest.main()
