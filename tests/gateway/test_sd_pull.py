"""sd_cache.pull: a card file the robot uploads to this computer."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stackchan_mcp import sd_cache


class Gateway:
    avatar_set_base_url = "http://mac:8766"


class Pull(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.inbox = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def run_pull(self, robot):
        async def go():
            with mock.patch.object(sd_cache, "INBOX", self.inbox), \
                    mock.patch.object(sd_cache, "_video_quiet", mock.AsyncMock(return_value=True)), \
                    mock.patch.object(sd_cache, "robot_sd", robot):
                return await asyncio.wait_for(sd_cache.pull(Gateway(), "p/keep-1.jpg", "p", "keep-1.jpg", limit_s=30), 10)
        return asyncio.run(go())

    def test_the_file_landing_is_enough_when_the_robot_goes_quiet(self):
        # 14 Dec 2026: the robot restarted right after sending; its "done" never came.
        async def robot(gateway, timeout=20, **args):
            if args["op"] == "upload":
                (self.inbox / "p").mkdir(exist_ok=True)
                (self.inbox / "p" / "keep-1.jpg").write_bytes(b"jpeg")
                return {"ok": True}
            await asyncio.sleep(timeout)      # the robot is gone: every poll times out
            return {}
        got = self.run_pull(robot)
        self.assertEqual(got, self.inbox / "p" / "keep-1.jpg")

    def test_an_old_copy_does_not_count(self):
        (self.inbox / "p").mkdir()
        (self.inbox / "p" / "keep-1.jpg").write_bytes(b"old")

        async def robot(gateway, timeout=20, **args):
            if args["op"] == "upload":
                return {"ok": True}
            return {"path": "p/keep-1.jpg", "state": "failed"}
        self.assertIsNone(self.run_pull(robot))


class NfcAndCard(unittest.TestCase):
    """14 Dec 2026: an NFC poll during a card download hung the robot until it restarted."""

    def test_nfc_polls_are_refused_during_a_transfer_and_just_after(self):
        async def go():
            seen = []
            async with sd_cache._lock:
                seen.append(sd_cache.transfer_busy())
                sd_cache._transfer_done()
            seen.append(sd_cache.transfer_busy())               # the tail
            with mock.patch.object(sd_cache, "_after_transfer", 0.0):
                seen.append(sd_cache.transfer_busy())
            return seen
        self.assertEqual(asyncio.run(go()), [True, True, False])

    def test_a_transfer_waits_for_a_poll_already_on_its_way(self):
        async def go():
            sd_cache.nfc_in_flight = 1
            order = []

            async def poll_ends():
                await asyncio.sleep(0.2)
                order.append("poll done")
                sd_cache.nfc_in_flight = 0
            task = asyncio.create_task(poll_ends())
            await sd_cache._nfc_clear()
            order.append("transfer starts")
            await task
            return order
        self.assertEqual(asyncio.run(go()), ["poll done", "transfer starts"])


if __name__ == "__main__":
    unittest.main()
