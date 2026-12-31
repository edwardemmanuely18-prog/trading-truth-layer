from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ttl_ibkr_bridge_paths import find_ibkr_python_client, get_user_data_dir


class BridgePathTests(unittest.TestCase):
    def test_windows_profile_uses_local_app_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            result = get_user_data_dir(system="Windows", home=home, environ={"LOCALAPPDATA": str(home / "Local")})
            self.assertEqual(result, home / "Local" / "Trading Truth Layer" / "IBKR Bridge")

    def test_macos_profile_uses_application_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            result = get_user_data_dir(system="Darwin", home=home, environ={})
            self.assertEqual(result, home / "Library" / "Application Support" / "Trading Truth Layer" / "IBKR Bridge")

    def test_linux_profile_uses_xdg_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            result = get_user_data_dir(system="Linux", home=home, environ={"XDG_CONFIG_HOME": str(home / ".config-test")})
            self.assertEqual(result, home / ".config-test" / "Trading Truth Layer" / "IBKR Bridge")

    def test_ibkr_sdk_detects_official_pythonclient_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "source" / "pythonclient"
            package = root / "ibapi"
            package.mkdir(parents=True)
            for name in ("client.py", "contract.py", "wrapper.py"):
                (package / name).write_text("# SDK fixture", encoding="utf-8")
            self.assertEqual(find_ibkr_python_client(root), root.resolve())

    def test_ibkr_sdk_rejects_incomplete_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ibapi").mkdir()
            (root / "ibapi" / "client.py").write_text("# partial", encoding="utf-8")
            self.assertIsNone(find_ibkr_python_client(root))


if __name__ == "__main__":
    unittest.main()
