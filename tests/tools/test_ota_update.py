"""tools/ota_update.py: a reboot is only a success if the robot runs the image sent.

Run: PYTHONPATH=src/gateway .venv/bin/python -m unittest discover -s tests/tools -v

No test here talks to a robot or the gateway: the gateway call, the LAN
lookup, the file server and the waits are all replaced.
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import ota_update as ota  # noqa: E402

OLD = "Dec 12 2026 18:55:10"
NEW = "Dec 14 2026 09:30:00"


class Outcome(unittest.TestCase):
    def test_new_build_running_is_success(self) -> None:
        self.assertEqual(ota.outcome(OLD, NEW, NEW)[0], 0)

    def test_old_build_after_reboot_is_a_rollback(self) -> None:
        code, verdict = ota.outcome(OLD, OLD, NEW)
        self.assertEqual(code, 1)
        self.assertIn("old firmware", verdict)

    def test_some_other_build_is_a_failure(self) -> None:
        self.assertEqual(ota.outcome(OLD, "Jan  1 2026 00:00:00", NEW)[0], 1)

    def test_robot_not_reporting_a_build_is_a_failure(self) -> None:
        self.assertEqual(ota.outcome(OLD, "", NEW)[0], 1)

    def test_image_without_stamp_cannot_be_confirmed(self) -> None:
        self.assertEqual(ota.outcome(OLD, OLD, "")[0], 2)

    def test_same_stamp_as_old_cannot_be_confirmed(self) -> None:
        self.assertEqual(ota.outcome(OLD, OLD, OLD)[0], 2)


class Update(unittest.TestCase):
    """main() from start to verdict, with the robot's answers scripted."""

    def run_update(self, stamp: str, answers: list[dict]) -> tuple[int, list]:
        calls: list = []
        answers = list(answers)

        async def call(token, tool, args, timeout=12):
            calls.append((tool, args))
            if tool == "firmware_update":
                return {"error": "TimeoutError()"}  # the robot is busy downloading
            return answers.pop(0) if answers else {"error": "gone"}

        async def no_wait(seconds):
            return None

        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "xiaozhi.bin"
            image.write_bytes(b"\xe9" + b"\0" * 200 + stamp.encode() + b"\0" * 200)
            with mock.patch.object(ota, "call", call), \
                    mock.patch.object(ota, "lan_address", lambda: "127.0.0.1"), \
                    mock.patch.object(ota, "dotenv_values", lambda *a, **k: {"STACKCHAN_TOKEN": "t"}), \
                    mock.patch.object(ota.http.server, "ThreadingHTTPServer") as server, \
                    mock.patch.object(ota.asyncio, "sleep", no_wait), \
                    mock.patch.object(sys, "argv", ["ota_update.py", str(image)]), \
                    mock.patch("builtins.print"):
                code = asyncio.run(ota.main())
            server.return_value.shutdown.assert_called_once()
        return code, calls

    def before(self) -> dict:
        return {"uptime_s": 5000, "fw_built": OLD}

    def test_rollback_is_reported_as_failure(self) -> None:
        code, calls = self.run_update(NEW, [self.before(), {"error": "gone"}, {"uptime_s": 12, "fw_built": OLD}])
        self.assertEqual(code, 1)
        self.assertEqual(calls[1], ("firmware_update", {"url": "http://127.0.0.1:8790/xiaozhi.bin"}))

    def test_new_image_running_is_success(self) -> None:
        code, _ = self.run_update(NEW, [self.before(), {"error": "gone"}, {"uptime_s": 12, "fw_built": NEW}])
        self.assertEqual(code, 0)

    def test_same_build_resent_cannot_be_confirmed(self) -> None:
        code, _ = self.run_update(OLD, [self.before(), {"error": "gone"}, {"uptime_s": 12, "fw_built": OLD}])
        self.assertEqual(code, 2)

    def test_reconnect_without_reboot_is_failure(self) -> None:
        code, _ = self.run_update(NEW, [self.before(), {"error": "gone"}, {"uptime_s": 5010, "fw_built": OLD}])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
