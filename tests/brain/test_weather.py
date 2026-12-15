"""The weather tool (skills.weather): Open-Meteo, summarised for him to say."""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

import skills  # noqa: E402

SPOT = {"name": "Toronto", "admin1": "Ontario", "country": "Canada", "latitude": 43.7, "longitude": -79.4}
DATA = {"current": {"temperature_2m": 2.2, "apparent_temperature": -3.1, "weather_code": 3, "wind_speed_10m": 19},
        "daily": {"temperature_2m_max": [2.0], "temperature_2m_min": [-0.4], "precipitation_probability_max": [69]}}


class Summary(unittest.TestCase):
    def test_reads_out_both_scales_and_the_chance_of_rain(self):
        text = skills.weather_summary(SPOT, DATA)
        self.assertIn("Toronto, Ontario, Canada: now overcast, 2°C (36°F)", text)
        self.assertIn("feels like -3°C (26°F)", text)
        self.assertIn("69% chance", text)


class HomePlace(unittest.TestCase):
    def test_city_from_the_time_zone(self):
        with mock.patch.object(skills, "TZ", ZoneInfo("America/Los_Angeles")), mock.patch.dict(os.environ, {"BACON_HOME_PLACE": ""}):
            self.assertEqual(skills.home_place(), "Los Angeles")

    def test_no_city_in_utc_so_he_asks(self):
        with mock.patch.object(skills, "TZ", ZoneInfo("UTC")), mock.patch.dict(os.environ, {"BACON_HOME_PLACE": ""}):
            self.assertEqual(skills.home_place(), "")
            self.assertIn("Which place", asyncio.run(skills.weather("")))

    def test_the_setting_wins(self):
        with mock.patch.dict(os.environ, {"BACON_HOME_PLACE": "Vancouver"}):
            self.assertEqual(skills.home_place(), "Vancouver")


if __name__ == "__main__":
    unittest.main()
