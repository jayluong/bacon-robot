"""After a reconnect the brain fills the robot's overlay cache with show=False,
so the hats and badges no longer flash past on his face one by one (12 Dec 2026)."""

import asyncio
import json
import unittest

from stackchan_mcp.esp32_client import ESP32Connection


class _Ws:
    def __init__(self):
        self.sent = []

    async def send(self, data):
        self.sent.append(data)


def _fetch(conn, **extra):
    return conn.send_avatar_set_fetch(url="http://x/avatar_set/a", token="t", mode="overlay",
                                      checksum="sha256:c", expected_size=57600, timeout=1.0, **extra)


class OverlayPreload(unittest.TestCase):
    def sent(self, **extra):
        async def run():
            ws = _Ws()
            conn = ESP32Connection(ws, session_id="s")  # type: ignore[arg-type]
            conn._connected = True
            task = asyncio.create_task(_fetch(conn, **extra))
            await asyncio.sleep(0)
            conn.handle_avatar_set_loaded({"ok": True, "checksum": "sha256:c"})
            await task
            return json.loads(ws.sent[0])
        return asyncio.run(run())

    def test_default_message_unchanged(self):
        self.assertNotIn("show", self.sent())

    def test_show_false_is_sent(self):
        self.assertIs(self.sent(show=False)["show"], False)


if __name__ == "__main__":
    unittest.main()
