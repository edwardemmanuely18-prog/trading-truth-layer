from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ttl_ibkr_bridge import BridgeConfigurationError, TTLIBKRBridge, load_config
from ttl_ibkr_bridge_paths import find_ibkr_python_client, get_user_data_dir
from ttl_ibkr_bridge_security import get_secure_keyring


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



    def test_ibkr_sdk_rejects_each_missing_core_module(self):
        for missing in ("client.py", "contract.py", "wrapper.py"):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "pythonclient"
                package = root / "ibapi"
                package.mkdir(parents=True)
                for name in ("client.py", "contract.py", "wrapper.py"):
                    if name != missing:
                        (package / name).write_text("# SDK fixture", encoding="utf-8")
                self.assertIsNone(find_ibkr_python_client(root))

    def test_ibkr_sdk_accepts_direct_ibapi_package_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "ibapi"
            package.mkdir()
            for name in ("client.py", "contract.py", "wrapper.py"):
                (package / name).write_text("# SDK fixture", encoding="utf-8")
            self.assertEqual(find_ibkr_python_client(package), package.parent.resolve())

    def test_bridge_config_accepts_paper_as_demo_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "connection.json"
            path.write_text(json.dumps({
                "bridge_endpoint": "https://ttl.example/api/evidence-acquisition/ibkr-bridge",
                "pairing_token": "test-pairing-credential-that-is-long-enough",
                "workspace_id": 42,
                "connection_id": "workspace-42:ibkr-paper",
                "environment": "paper",
                "local_port": 4002,
                "client_id": 1,
                "connection_name": "IBKR Paper",
            }), encoding="utf-8")
            config = load_config(path)
            self.assertEqual(config["environment"], "demo")
            self.assertEqual(config["workspace_id"], 42)
            self.assertEqual(config["local_port"], 4002)

    def test_bridge_config_rejects_non_https_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "connection.json"
            path.write_text(json.dumps({
                "bridge_endpoint": "http://ttl.example/ibkr-bridge",
                "pairing_token": "test-pairing-credential-that-is-long-enough",
                "workspace_id": 42,
                "connection_id": "workspace-42:ibkr-paper",
                "environment": "paper",
            }), encoding="utf-8")
            with self.assertRaisesRegex(BridgeConfigurationError, "must use HTTPS"):
                load_config(path)

    def test_bridge_health_is_read_only_without_connecting(self):
        bridge = TTLIBKRBridge({
            "bridge_endpoint": "https://ttl.example/api/evidence-acquisition/ibkr-bridge",
            "pairing_token": "test-pairing-credential-that-is-long-enough",
            "workspace_id": 42,
            "connection_id": "workspace-42:ibkr-paper",
            "environment": "demo",
            "local_port": 4002,
            "client_id": 1,
            "connection_name": "IBKR Paper",
        })
        self.addCleanup(bridge.http.close)
        self.assertEqual(bridge._execute({"operation": "health"}), {
            "connected": False,
            "account_count": 0,
            "local_api_port": 4002,
        })

    def test_bridge_rejects_order_modification_commands(self):
        bridge = TTLIBKRBridge({
            "bridge_endpoint": "https://ttl.example/api/evidence-acquisition/ibkr-bridge",
            "pairing_token": "test-pairing-credential-that-is-long-enough",
            "workspace_id": 42,
            "connection_id": "workspace-42:ibkr-paper",
            "environment": "demo",
            "local_port": 4002,
            "client_id": 1,
            "connection_name": "IBKR Paper",
        })
        self.addCleanup(bridge.http.close)
        for operation in ("place_order", "modify_order", "cancel_order"):
            with self.subTest(operation=operation):
                with self.assertRaisesRegex(RuntimeError, "unsupported IBKR bridge command"):
                    bridge._execute({"operation": operation, "payload": {}})

    def test_secure_keyring_accepts_windows_credential_manager_backend(self):
        class WinVaultKeyring:
            __module__ = "keyring.backends.Windows"
            __name__ = "WinVaultKeyring"
            priority = 1
        class FakeKeyring:
            selected = None
            @staticmethod
            def get_keyring():
                return WinVaultKeyring()
            @staticmethod
            def set_keyring(backend):
                FakeKeyring.selected = backend
        selected_backend = WinVaultKeyring()
        self.assertIs(get_secure_keyring(system="Windows", keyring_module=FakeKeyring, backend=selected_backend), FakeKeyring)
        self.assertIs(FakeKeyring.selected, selected_backend)

    def test_secure_keyring_accepts_macos_keychain_backend(self):
        class Keyring:
            __module__ = "keyring.backends.macOS"
            __name__ = "Keyring"
            priority = 1
        class FakeKeyring:
            selected = None
            @staticmethod
            def get_keyring():
                return Keyring()
            @staticmethod
            def set_keyring(backend):
                FakeKeyring.selected = backend
        selected_backend = Keyring()
        self.assertIs(get_secure_keyring(system="Darwin", keyring_module=FakeKeyring, backend=selected_backend), FakeKeyring)
        self.assertIs(FakeKeyring.selected, selected_backend)

    def test_secure_keyring_rejects_plaintext_fallback(self):
        class PlaintextKeyring:
            __module__ = "keyring.backends.fail"
            priority = 1
        class FakeKeyring:
            @staticmethod
            def get_keyring():
                return PlaintextKeyring()
        with self.assertRaises(RuntimeError):
            get_secure_keyring(system="Windows", keyring_module=FakeKeyring, backend=PlaintextKeyring())

if __name__ == "__main__":
    unittest.main()
