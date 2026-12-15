"""A second robot's checkout on the same Mac (docs/SECOND_ROBOT.md): its services,
gateway name and ports must not collide with the first one's.

Run: PYTHONPATH=src/gateway .venv/bin/python -m unittest discover -s tests/tools -v
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("bacon_setup_second", ROOT / "tools" / "setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class ServiceNames(unittest.TestCase):
    def test_the_first_robot_keeps_its_names(self):
        self.assertEqual(setup.label("gateway", {}), "com.bacon.gateway")
        self.assertEqual(setup.label("mind", {"BACON_INSTANCE": ""}), "com.bacon.mind")

    def test_a_second_robot_gets_its_own(self):
        env = {"BACON_INSTANCE": "kid"}
        self.assertEqual([setup.label(n, env) for n in ("gateway", "brain", "mind")],
                         ["com.bacon.kid.gateway", "com.bacon.kid.brain", "com.bacon.kid.mind"])

    def test_only_the_main_services_get_the_claude_login_folder(self):
        self.assertIn("CLAUDE_CONFIG_DIR", setup.service_plist("com.bacon.kid.brain", ["x"], "b.log")["EnvironmentVariables"])
        self.assertNotIn("CLAUDE_CONFIG_DIR", setup.service_plist("com.bacon.kid.mind", ["x"], "m.log")["EnvironmentVariables"])


class GatewayName(unittest.TestCase):
    def name_with(self, value):
        sys.path.insert(0, str(ROOT / "src" / "gateway"))
        import stackchan_mcp.mdns_advertiser as adv
        with mock.patch.dict(os.environ, {"STACKCHAN_MDNS_NAME": value}):
            return importlib.reload(adv).SERVICE_NAME

    def tearDown(self):
        import stackchan_mcp.mdns_advertiser as adv
        importlib.reload(adv)

    def test_default_and_own_name(self):
        self.assertTrue(self.name_with("").startswith("stackchan-mcp."))
        self.assertTrue(self.name_with("bacon-kid").startswith("bacon-kid._stackchan-mcp._tcp"))


if __name__ == "__main__":
    unittest.main()
