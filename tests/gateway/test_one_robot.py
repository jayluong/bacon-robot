"""One gateway, one robot.

On 2026-12-14 an old robot left switched on in the next room said hello and
took the gateway over mid-demo; the robot on the desk was marked disconnected
but its socket was never closed, so it never reconnected. A live robot now
keeps the gateway, and a robot that is replaced is told so (socket closed).
"""

import asyncio
import json
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from stackchan_mcp import esp32_client
from stackchan_mcp.esp32_client import ESP32Connection, ESP32Manager, refuse_reason

DESK, SPARE = "7c:00:00:00:00:01", "7c:00:00:00:00:02"


class FakeWs:
    """Says hello, then stays open until closed."""

    def __init__(self, device_id):
        self.request = SimpleNamespace(headers={"Device-Id": device_id})
        self.sent, self.closed = [], asyncio.Event()
        self.close_code = None
        self.close_reason = None
        self.remote_address = ("10.0.0.9", 5000)
        self.local_address = ("10.0.0.2", 8765)
        self._hello = json.dumps({"type": "hello", "version": 1, "features": {"mcp": True}})

    async def send(self, data):
        self.sent.append(data)

    async def close(self, code=1000, reason=""):
        self.close_code, self.close_reason = code, reason
        self.closed.set()

    def __aiter__(self):
        return self._messages()

    async def _messages(self):
        yield self._hello
        await self.closed.wait()


def conn(device_id, quiet_s=0.0):
    c = ESP32Connection(FakeWs(device_id), "s")
    c.device_id = device_id
    c.last_rx = time.monotonic() - quiet_s
    return c


class Rule(unittest.TestCase):
    def test_free_gateway(self):
        self.assertEqual(refuse_reason(None, SPARE, time.monotonic()), "")

    def test_live_robot_keeps_it(self):
        self.assertIn(DESK, refuse_reason(conn(DESK), SPARE, time.monotonic()))

    def test_same_robot_reconnecting_is_welcome(self):
        self.assertEqual(refuse_reason(conn(DESK), DESK.upper(), time.monotonic()), "")

    def test_quiet_robot_can_be_replaced(self):
        self.assertEqual(refuse_reason(conn(DESK, quiet_s=esp32_client.ROBOT_STICKY_S + 1), SPARE, time.monotonic()), "")

    def test_disconnected_robot_can_be_replaced(self):
        c = conn(DESK)
        c.disconnect()
        self.assertEqual(refuse_reason(c, SPARE, time.monotonic()), "")

    def test_pinned_robot_only(self):
        with mock.patch.object(esp32_client, "ROBOT_ID", DESK):
            self.assertIn("belongs", refuse_reason(None, SPARE, time.monotonic()))
            self.assertEqual(refuse_reason(None, DESK, time.monotonic()), "")


class Handler(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.m = ESP32Manager(notify_config=mock.MagicMock())
        patcher = mock.patch.object(ESP32Manager, "_init_device", new=mock.AsyncMock())
        patcher.start()
        self.addCleanup(patcher.stop)

    async def connect(self, device_id):
        ws = FakeWs(device_id)
        task = asyncio.create_task(self.m._handler(ws))
        for _ in range(50):
            await asyncio.sleep(0.01)
            if ws.sent or ws.closed.is_set():
                break
        return ws, task

    async def test_second_robot_is_turned_away(self):
        desk, desk_task = await self.connect(DESK)
        spare, spare_task = await self.connect(SPARE)
        await asyncio.wait_for(spare_task, 2)
        self.assertTrue(spare.closed.is_set())
        self.assertEqual(spare.close_code, 1008)
        self.assertEqual(spare.sent, [])                         # no hello reply
        self.assertEqual(self.m._connection.device_id, DESK)
        self.assertTrue(self.m._connection.connected)
        self.assertFalse(desk.closed.is_set())
        await desk.close()
        await asyncio.wait_for(desk_task, 2)

    async def test_replaced_robot_is_told(self):
        old, old_task = await self.connect(DESK)
        self.m._connection.last_rx -= esp32_client.ROBOT_STICKY_S + 1   # gone quiet
        new, new_task = await self.connect(SPARE)
        await asyncio.wait_for(old.closed.wait(), 2)              # its socket is closed: it will reconnect
        self.assertEqual(self.m._connection.device_id, SPARE)
        await asyncio.wait_for(old_task, 2)
        self.assertEqual(self.m._connection.device_id, SPARE)     # the old handler ending leaves the new one
        await new.close()
        await asyncio.wait_for(new_task, 2)

    async def test_same_robot_reconnects(self):
        first, first_task = await self.connect(DESK)
        second, second_task = await self.connect(DESK)
        await asyncio.wait_for(first.closed.wait(), 2)
        self.assertIs(self.m._connection._ws, second)
        await second.close()
        await asyncio.wait_for(asyncio.gather(first_task, second_task), 2)


if __name__ == "__main__":
    unittest.main()
