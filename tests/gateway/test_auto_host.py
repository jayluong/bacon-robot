"""VISION_HOST=auto: the robot is handed the Mac address it actually connected to.

On 2026-12-03 the Mac's Wi-Fi came back on a new DHCP address and the robot,
pinned to the old one, stalled. These keep the auto address working.
"""

import unittest

from stackchan_mcp.esp32_client import resolve_auto_host


class AutoHost(unittest.TestCase):
    def test_uses_connection_address(self):
        self.assertEqual(resolve_auto_host("http://auto:8766/capture", "192.168.1.185"),
                         "http://192.168.1.185:8766/capture")

    def test_falls_back_to_a_lan_address(self):
        url = resolve_auto_host("http://auto:8766/capture")
        self.assertTrue(url.startswith("http://") and url.endswith(":8766/capture"))
        self.assertNotIn("auto", url)

    def test_fixed_host_unchanged(self):
        self.assertEqual(resolve_auto_host("http://192.168.1.205:8766/capture", "192.168.1.185"),
                         "http://192.168.1.205:8766/capture")


if __name__ == "__main__":
    unittest.main()
