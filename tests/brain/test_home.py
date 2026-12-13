"""Home Assistant (brain/home.py): finding what a spoken name means, and what may be changed."""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "brain"))

import home  # noqa: E402


def ent(entity_id, name, state="off", **attrs):
    return {"entity_id": entity_id, "state": state, "attributes": {"friendly_name": name, **attrs}}


STATES = [
    ent("light.office_lamp", "Office Lamp", "on", brightness=128),
    ent("light.office_ceiling", "Office Ceiling"),
    ent("light.kitchen", "Kitchen Light"),
    ent("switch.coffee_maker", "Coffee Maker"),
    ent("lock.front_door", "Front Door", "locked"),
    ent("sensor.server_room_temperature", "Server Room Temperature", "24.5", unit_of_measurement="°C"),
    ent("scene.movie_time", "Movie Time", "scening"),
    ent("climate.hallway", "Hallway Thermostat", "heat", current_temperature=20, temperature=21),
]


class Home(unittest.TestCase):
    def ask(self, *args):
        calls = []

        async def request(method, path, body=None):
            if method == "GET":
                return STATES
            calls.append((path, body))
            return []

        with mock.patch.object(home, "URL", "https://ha.test"), mock.patch.object(home, "TOKEN", "t"), \
                mock.patch.object(home, "_request", request):
            return asyncio.run(home.home(*args)), calls

    def test_not_set_up_says_so(self):
        with mock.patch.object(home, "URL", ""), mock.patch.object(home, "TOKEN", ""):
            self.assertIn("not set up", asyncio.run(home.home("list")))

    def test_a_spoken_name_finds_the_entity(self):
        self.assertEqual(home.match(STATES, "the office lamp".replace("the ", ""))[0]["entity_id"], "light.office_lamp")
        self.assertEqual(home.match(STATES, "coffee maker")[0]["entity_id"], "switch.coffee_maker")
        self.assertEqual([s["entity_id"] for s in home.match(STATES, "office lights", home.DOMAINS)],
                         ["light.office_lamp", "light.office_ceiling"])

    def test_turning_off_calls_the_service(self):
        said, calls = self.ask("turn_off", "office lamp")
        self.assertEqual(calls, [("/api/services/light/turn_off", {"entity_id": "light.office_lamp"})])
        self.assertIn("Office Lamp", said)

    def test_a_group_of_lights_goes_together(self):
        _, calls = self.ask("turn_on", "office lights")
        self.assertEqual(len(calls), 2)

    def test_set_understands_percent_colour_and_temperature(self):
        _, calls = self.ask("set", "kitchen", "30 percent")
        self.assertEqual(calls[0][1]["brightness_pct"], 30)
        _, calls = self.ask("set", "kitchen", "blue")
        self.assertEqual(calls[0][1]["rgb_color"], [0, 0, 255])
        _, calls = self.ask("set", "hallway thermostat", "22")
        self.assertEqual(calls[0], ("/api/services/climate/set_temperature", {"entity_id": "climate.hallway", "temperature": 22.0}))

    def test_a_lock_can_be_read_but_never_changed(self):
        said, calls = self.ask("state", "front door")
        self.assertIn("locked", said)
        said, calls = self.ask("turn_off", "front door")
        self.assertEqual(calls, [])
        self.assertIn("not allowed", said)

    def test_a_sensor_reads_with_its_unit(self):
        said, _ = self.ask("state", "server room temperature")
        self.assertIn("24.5 °C", said)

    def test_a_scene_runs(self):
        _, calls = self.ask("scene", "movie time")
        self.assertEqual(calls, [("/api/services/scene/turn_on", {"entity_id": "scene.movie_time"})])


if __name__ == "__main__":
    unittest.main()
