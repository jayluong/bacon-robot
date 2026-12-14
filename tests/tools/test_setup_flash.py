"""tools/setup.py flash: never erase a robot without a complete backup of its own.

Run: PYTHONPATH=src/gateway .venv/bin/python -m unittest discover -s tests/tools -v

No test here talks to a robot: esptool is replaced by FakeEsptool, and any
other command (subprocess.run) fails the test.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("bacon_setup", ROOT / "tools" / "setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)

MAC = "7c:00:00:12:34:56"  # made up
TAG = MAC.replace(":", "")
FULL = setup.FLASH_BYTES


def flash_id_output(mac: str | None = MAC, size: str | None = "16MB") -> str:
    """What esptool 5 prints for flash-id, with the MAC or size line left out when None."""
    lines = ["esptool v5.7.0", "Connected to ESP32-S3 on /dev/cu.usbmodemTEST:",
             "Chip type:          ESP32-S3 (QFN56) (revision v0.2)",
             "Features:           Wi-Fi, BT 5 (LE), Dual Core + LP Core, 240MHz, Embedded PSRAM 8MB (AP_3v3)",
             "Crystal frequency:  40MHz", "USB mode:           USB-Serial/JTAG"]
    if mac:
        lines.append(f"MAC:                {mac}")
    lines += ["", "Stub flasher running.", "", "Flash Memory Information:", "=========================",
              "Manufacturer: c8", "Device: 4018"]
    if size:
        lines.append(f"Detected flash size: {size}")
    return "\n".join(lines) + "\n"


class FakeEsptool:
    """Stands in for setup.esptool and records what was asked of the robot."""

    COMMANDS = ("flash-id", "read-flash", "verify-flash", "erase-flash", "write-flash")

    def __init__(self, info: str | None = None, read_bytes: int = FULL, read_fails: bool = False,
                 verify_fails: bool = False) -> None:
        self.info = flash_id_output() if info is None else info
        self.read_bytes, self.read_fails, self.verify_fails = read_bytes, read_fails, verify_fails
        self.commands: list[str] = []

    def __call__(self, port: str, *args: str, capture: bool = False) -> subprocess.CompletedProcess:
        command = next(a for a in args if a in self.COMMANDS)
        self.commands.append(command)
        if command == "flash-id":
            return subprocess.CompletedProcess(args, 0, stdout=self.info, stderr="")
        if command == "read-flash":
            Path(args[-1]).write_bytes(b"\x5a" * self.read_bytes)
            if self.read_fails:  # the cable came out part way
                raise subprocess.CalledProcessError(2, ["esptool", *args])
        if command == "verify-flash" and self.verify_fails:
            raise subprocess.CalledProcessError(2, ["esptool", *args])
        return subprocess.CompletedProcess(args, 0)


def no_commands(*args, **kwargs):
    raise AssertionError(f"a test tried to run a real command: {args}")


class FlashCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.backups = self.tmp / "backups"
        self.backups.mkdir()
        fw = {"fw_built": "Dec 12 2026 18:55:10", "flash_args": ["--flash_mode", "dio"],
              "images": [{"file": "bacon-app.bin", "offset": "0x20000"}], "nvs": {"offset": "0x9000"}}
        for target, value in [("ROOT", self.tmp), ("BACKUPS", self.backups), ("manifest", lambda: fw),
                              ("usb_ports", lambda: ["/dev/cu.usbmodemTEST"]),
                              ("wifi_details", lambda args: ("", "")),
                              ("nvs_image", lambda folder, *a: folder / "nvs.bin"), ("say", lambda msg: None)]:
            patcher = mock.patch.object(setup, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        guard = mock.patch.object(setup.subprocess, "run", side_effect=no_commands)
        guard.start()
        self.addCleanup(guard.stop)

    def tearDown(self) -> None:
        for path in sorted(self.tmp.rglob("*"), reverse=True):
            path.rmdir() if path.is_dir() else path.unlink()
        self.tmp.rmdir()

    def run_flash(self, fake: FakeEsptool, **overrides) -> bool:
        args = argparse.Namespace(port=None, yes=True, no_backup=False, wifi="hotspot", wifi_ssid=None)
        for key, value in overrides.items():
            setattr(args, key, value)
        with mock.patch.object(setup, "esptool", fake):
            return setup.flash(args, {"STACKCHAN_TOKEN": "x" * 40}, True)

    def todays_backup(self) -> Path:
        return self.backups / f"stackchan-{TAG}-{date.today():%Y-%m-%d}.bin"

    def leftovers(self) -> list[str]:
        return sorted(p.name for p in self.backups.iterdir())


class Backups(FlashCase):
    def test_fresh_backup_is_complete_checked_and_saved_before_erasing(self) -> None:
        fake = FakeEsptool()
        self.assertTrue(self.run_flash(fake))
        self.assertEqual(fake.commands, ["flash-id", "read-flash", "verify-flash", "erase-flash", "write-flash"])
        backup = self.todays_backup()
        self.assertEqual(backup.stat().st_size, FULL)
        stored = backup.with_name(backup.name + ".sha256").read_text().split()[0]
        self.assertEqual(stored, hashlib.sha256(backup.read_bytes()).hexdigest())
        self.assertEqual(self.leftovers(), [backup.name, backup.name + ".sha256"])

    def test_zero_byte_backup_does_not_count(self) -> None:
        (self.backups / f"stackchan-{TAG}-2026-12-01.bin").write_bytes(b"")
        fake = FakeEsptool()
        self.run_flash(fake)
        self.assertIn("read-flash", fake.commands)
        self.assertLess(fake.commands.index("verify-flash"), fake.commands.index("erase-flash"))
        self.assertEqual(self.todays_backup().stat().st_size, FULL)

    def test_truncated_backup_does_not_count(self) -> None:
        (self.backups / f"stackchan-{TAG}-2026-12-01.bin").write_bytes(b"\x5a" * (FULL // 2))
        fake = FakeEsptool()
        self.run_flash(fake)
        self.assertIn("read-flash", fake.commands)

    def test_backup_not_matching_its_checksum_does_not_count(self) -> None:
        old = self.backups / f"stackchan-{TAG}-2026-12-01.bin"
        old.write_bytes(b"\x5a" * FULL)
        old.with_name(old.name + ".sha256").write_text("0" * 64 + f"  {old.name}\n")
        fake = FakeEsptool()
        self.run_flash(fake)
        self.assertIn("read-flash", fake.commands)

    def test_complete_backup_with_matching_checksum_is_used(self) -> None:
        old = self.backups / f"stackchan-{TAG}-2026-12-01.bin"
        old.write_bytes(b"\x5a" * FULL)
        old.with_name(old.name + ".sha256").write_text(hashlib.sha256(old.read_bytes()).hexdigest() + "\n")
        fake = FakeEsptool()
        self.run_flash(fake)
        self.assertEqual(fake.commands, ["flash-id", "erase-flash", "write-flash"])

    def test_complete_backup_from_before_checksums_is_used(self) -> None:
        (self.backups / f"stackchan-{TAG}-2026-12-01.bin").write_bytes(b"\x5a" * FULL)
        fake = FakeEsptool()
        self.run_flash(fake)
        self.assertEqual(fake.commands, ["flash-id", "erase-flash", "write-flash"])

    def test_another_robots_backup_does_not_count(self) -> None:
        (self.backups / "stackchan-aabbccddeeff-2026-12-01.bin").write_bytes(b"\x5a" * FULL)
        fake = FakeEsptool()
        self.run_flash(fake)
        self.assertIn("read-flash", fake.commands)

    def test_short_read_stops_before_erasing_and_leaves_no_backup(self) -> None:
        fake = FakeEsptool(read_bytes=4096)  # esptool said it was fine, but the file is short
        with self.assertRaises(setup.Stop):
            self.run_flash(fake)
        self.assertNotIn("erase-flash", fake.commands)
        self.assertEqual(self.leftovers(), [])

    def test_interrupted_read_stops_before_erasing_and_leaves_no_backup(self) -> None:
        fake = FakeEsptool(read_bytes=4096, read_fails=True)
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_flash(fake)
        self.assertNotIn("erase-flash", fake.commands)
        self.assertEqual(self.leftovers(), [])

    def test_backup_the_robot_disagrees_with_stops_before_erasing(self) -> None:
        fake = FakeEsptool(verify_fails=True)
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_flash(fake)
        self.assertNotIn("erase-flash", fake.commands)
        self.assertEqual(self.leftovers(), [])

    def test_interrupted_backup_is_not_used_next_time(self) -> None:
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_flash(FakeEsptool(read_bytes=4096, read_fails=True))
        fake = FakeEsptool()
        self.run_flash(fake)
        self.assertIn("read-flash", fake.commands)
        self.assertEqual(self.todays_backup().stat().st_size, FULL)


class Identity(FlashCase):
    def assert_stops_before_erasing(self, info: str) -> None:
        fake = FakeEsptool(info=info)
        with self.assertRaises(setup.Stop):
            self.run_flash(fake)
        self.assertEqual(fake.commands, ["flash-id"])
        self.assertEqual(self.leftovers(), [])

    def test_robot_without_a_mac_is_not_erased(self) -> None:
        self.assert_stops_before_erasing(flash_id_output(mac=None))

    def test_robot_without_a_mac_is_not_erased_even_with_no_backup(self) -> None:
        fake = FakeEsptool(info=flash_id_output(mac=None))
        with self.assertRaises(setup.Stop):
            self.run_flash(fake, no_backup=True)
        self.assertEqual(fake.commands, ["flash-id"])

    def test_robot_with_a_blank_mac_is_not_erased(self) -> None:
        self.assert_stops_before_erasing(flash_id_output(mac="00:00:00:00:00:00"))

    def test_unread_flash_size_is_not_erased(self) -> None:
        self.assert_stops_before_erasing(flash_id_output(size=None))

    def test_unknown_flash_size_is_not_erased(self) -> None:
        self.assert_stops_before_erasing(flash_id_output(size="Unknown"))

    def test_wrong_flash_size_is_not_erased(self) -> None:
        self.assert_stops_before_erasing(flash_id_output(size="4MB"))

    def test_mac_and_size_are_read(self) -> None:
        self.assertEqual(setup.robot_identity(flash_id_output(mac="7C:00:00:12:34:56")), (MAC, "16MB"))


class NoFlash(unittest.TestCase):
    def main(self, *argv: str) -> tuple[mock.Mock, mock.Mock]:
        flash, esptool = mock.Mock(return_value=True), mock.Mock()
        with mock.patch.object(setup, "flash", flash), mock.patch.object(setup, "esptool", esptool), \
                mock.patch.object(setup, "usb_ports", mock.Mock(side_effect=AssertionError("USB touched"))), \
                mock.patch.object(setup, "read_env", lambda: {"STACKCHAN_TOKEN": "x" * 40}), \
                mock.patch.object(setup, "say", lambda msg: None), \
                mock.patch.object(setup.subprocess, "run", side_effect=no_commands), \
                mock.patch.object(sys, "argv", ["setup.py", *argv]):
            try:
                setup.main()
            except SystemExit as stop:
                self.assertEqual(stop.code, 1)
        return flash, esptool

    def test_flash_with_no_flash_is_refused_before_usb(self) -> None:
        flash, esptool = self.main("flash", "--no-flash", "--yes")
        flash.assert_not_called()
        esptool.assert_not_called()

    def test_flash_alone_still_flashes(self) -> None:
        flash, _ = self.main("flash", "--yes")
        flash.assert_called_once()


if __name__ == "__main__":
    unittest.main()
