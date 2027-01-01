from __future__ import annotations

import json
import tempfile
import unittest
from decimal import Decimal
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import ttl_ibkr_bridge

from ttl_ibkr_bridge import BridgeAuthorizationError, BridgeConfigurationError, BridgeTransportError, TTLIBKRBridge, load_config
from ttl_ibkr_bridge_paths import _sdk_candidates, find_ibkr_python_client, get_user_data_dir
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

    def test_windows_sdk_discovery_includes_versioned_installer_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            install_root = root / "C"
            versioned = install_root / "TWS API 10.37" / "source" / "pythonclient"
            package = versioned / "ibapi"
            package.mkdir(parents=True)
            for name in ("client.py", "contract.py", "wrapper.py"):
                (package / name).write_text("# official SDK fixture", encoding="utf-8")
            candidates = list(_sdk_candidates(
                system="Windows",
                home=home,
                windows_install_root=install_root,
            ))
            self.assertIn(versioned, candidates)
            self.assertEqual(find_ibkr_python_client(versioned), versioned.resolve())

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
                "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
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

    def test_bridge_config_defaults_local_ipc_to_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "connection.json"
            path.write_text(json.dumps({
                "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
                "pairing_token": "test-pairing-credential-that-is-long-enough",
                "workspace_id": 42,
                "connection_id": "workspace-42:ibkr-paper",
                "environment": "paper",
            }), encoding="utf-8")
            config = load_config(path)
            self.assertIs(config["local_ipc_enabled"], False)

    def test_bridge_config_requires_os_secret_when_local_ipc_is_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "connection.json"
            path.write_text(json.dumps({
                "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
                "pairing_token": "test-pairing-credential-that-is-long-enough",
                "workspace_id": 42,
                "connection_id": "workspace-42:ibkr-paper",
                "environment": "paper",
                "local_ipc_enabled": True,
            }), encoding="utf-8")
            with patch.object(
                ttl_ibkr_bridge,
                "load_local_ipc_secret",
                side_effect=ttl_ibkr_bridge.LocalIPCError("ipc_credential_not_provisioned"),
            ):
                with self.assertRaisesRegex(BridgeConfigurationError, "OS credential is not provisioned"):
                    load_config(path)

    def test_bridge_config_enables_local_ipc_only_after_os_secret_is_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "connection.json"
            data = {
                "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
                "pairing_token": "test-pairing-credential-that-is-long-enough",
                "workspace_id": 42,
                "connection_id": "workspace-42:ibkr-paper",
                "environment": "paper",
                "local_ipc_enabled": True,
            }
            with patch.object(ttl_ibkr_bridge, "load_local_ipc_secret", return_value="a5" * 32) as load_secret:
                config = load_config(data)
            load_secret.assert_called_once_with()
            self.assertIs(config["local_ipc_enabled"], True)

    def test_bridge_config_rejects_non_boolean_local_ipc_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "connection.json"
            path.write_text(json.dumps({
                "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
                "pairing_token": "test-pairing-credential-that-is-long-enough",
                "workspace_id": 42,
                "connection_id": "workspace-42:ibkr-paper",
                "environment": "paper",
                "local_ipc_enabled": "true",
            }), encoding="utf-8")
            with self.assertRaisesRegex(BridgeConfigurationError, "must be a boolean"):
                load_config(path)

    def test_bridge_config_rejects_non_https_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "connection.json"
            path.write_text(json.dumps({
                "bridge_endpoint": "http://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
                "pairing_token": "test-pairing-credential-that-is-long-enough",
                "workspace_id": 42,
                "connection_id": "workspace-42:ibkr-paper",
                "environment": "paper",
            }), encoding="utf-8")
            with self.assertRaisesRegex(BridgeConfigurationError, "official Trading Truth Layer HTTPS bridge URL"):
                load_config(path)

    def test_bridge_config_rejects_noncanonical_https_endpoints(self):
        invalid_endpoints = (
            "https://tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
            "https://evil.example/api/evidence-acquisition/ibkr-bridge",
            "https://www.tradingtruthlayer.com/other/path",
            "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge?target=evil",
            "https://user@www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
            "https://www.tradingtruthlayer.com:8443/api/evidence-acquisition/ibkr-bridge",
        )
        for endpoint in invalid_endpoints:
            with self.subTest(endpoint=endpoint), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "connection.json"
                path.write_text(json.dumps({
                    "bridge_endpoint": endpoint,
                    "pairing_token": "test-pairing-credential-that-is-long-enough",
                    "workspace_id": 42,
                    "connection_id": "workspace-42:ibkr-paper",
                    "environment": "paper",
                }), encoding="utf-8")
                with self.assertRaisesRegex(BridgeConfigurationError, "official Trading Truth Layer HTTPS bridge URL"):
                    load_config(path)

    def test_bridge_health_is_read_only_without_connecting(self):
        bridge = TTLIBKRBridge({
            "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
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
            "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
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


    def _bridge_config(self):
        return {
            "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
            "pairing_token": "test-pairing-credential-that-is-long-enough",
            "workspace_id": 42,
            "connection_id": "workspace-42:ibkr-paper",
            "environment": "demo",
            "local_port": 4002,
            "client_id": 1,
            "connection_name": "IBKR Paper",
        }

    def test_local_transport_uses_server_session_id_and_preserves_decimal_precision(self):
        class FakeResponse:
            def __init__(self, payload):
                self.payload = payload
            def raise_for_status(self):
                return None
            def json(self):
                return self.payload

        class FakeHTTP:
            def __init__(self):
                self.requests = []
            def post(self, url, content):
                self.requests.append((url, json.loads(content.decode("utf-8"))))
                operation = self.requests[-1][1]["operation"]
                request = self.requests[-1][1]
                envelope = {
                    "protocol_version": "1.0",
                    "request_id": request["request_id"],
                    "operation": operation,
                    "ok": True,
                    "error": None,
                }
                if operation == "heartbeat":
                    return FakeResponse({
                        **envelope,
                        "data": {
                            "session_id": "server-issued-session",
                            "gateway_connected": False,
                        },
                    })
                if operation == "poll":
                    return FakeResponse({
                        **envelope,
                        "data": None,
                    })
                raise AssertionError(f"Unexpected operation: {operation}")
            def close(self):
                return None

        bridge = TTLIBKRBridge(self._bridge_config())
        fake_http = FakeHTTP()
        bridge.http.close()
        bridge.http = fake_http

        heartbeat = bridge._post("heartbeat", {
            "environment": "demo",
            "decimal_value": Decimal("123.4500"),
            "observed_at": datetime(2026, 12, 31, 10, 0, tzinfo=timezone.utc),
        })
        poll = bridge._post("poll")

        self.assertEqual(heartbeat["session_id"], "server-issued-session")
        self.assertEqual(poll, {})
        self.assertEqual(fake_http.requests[0][0], self._bridge_config()["bridge_endpoint"])
        first = fake_http.requests[0][1]
        second = fake_http.requests[1][1]
        self.assertEqual(first["workspace_id"], 42)
        self.assertEqual(first["connection_id"], "workspace-42:ibkr-paper")
        self.assertEqual(first["payload"]["decimal_value"], "123.4500")
        self.assertEqual(first["payload"]["observed_at"], "2026-12-31T10:00:00+00:00")
        self.assertEqual(second["session_id"], "server-issued-session")
        self.assertTrue(first["request_id"])
        self.assertTrue(second["request_id"])
        self.assertNotEqual(first["request_id"], second["request_id"])
        fake_http.close()

    def test_local_transport_rejects_server_authentication_errors(self):
        class FakeResponse:
            def __init__(self, payload):
                self.payload = payload
            def raise_for_status(self):
                return None
            def json(self):
                return self.payload

        class FakeHTTP:
            def post(self, _url, content):
                self.body = json.loads(content.decode("utf-8"))
                return FakeResponse({
                    "protocol_version": "1.0",
                    "request_id": self.body["request_id"],
                    "operation": self.body["operation"],
                    "ok": False,
                    "error": {
                        "code": "IBKR_BRIDGE_UNAUTHORIZED",
                        "message": "The IBKR bridge credential or connection identity is invalid.",
                    },
                    "data": None,
                })
            def close(self):
                return None

        bridge = TTLIBKRBridge(self._bridge_config())
        bridge.http.close()
        bridge.http = FakeHTTP()
        with self.assertRaisesRegex(BridgeAuthorizationError, "invalid or revoked"):
            bridge._post("heartbeat", {"environment": "demo"})
        bridge.http.close()

    def test_local_transport_rejects_mismatched_response_request_id(self):
        class FakeResponse:
            def raise_for_status(self):
                return None
            def json(self):
                return {
                    "protocol_version": "1.0",
                    "request_id": "a-different-request",
                    "operation": "heartbeat",
                    "ok": True,
                    "data": {"session_id": "untrusted-session"},
                    "error": None,
                }

        class FakeHTTP:
            def post(self, _url, content):
                self.request = json.loads(content.decode("utf-8"))
                return FakeResponse()
            def close(self):
                return None

        bridge = TTLIBKRBridge(self._bridge_config())
        bridge.http.close()
        bridge.http = FakeHTTP()
        try:
            with self.assertRaisesRegex(BridgeTransportError, "different bridge request"):
                bridge._post("heartbeat", {"environment": "demo"})
        finally:
            bridge.http.close()

    def test_local_transport_rejects_mismatched_response_operation(self):
        class FakeResponse:
            def __init__(self, request):
                self.request = request
            def raise_for_status(self):
                return None
            def json(self):
                return {
                    "protocol_version": "1.0",
                    "request_id": self.request["request_id"],
                    "operation": "poll",
                    "ok": True,
                    "data": {},
                    "error": None,
                }

        class FakeHTTP:
            def post(self, _url, content):
                return FakeResponse(json.loads(content.decode("utf-8")))
            def close(self):
                return None

        bridge = TTLIBKRBridge(self._bridge_config())
        bridge.http.close()
        bridge.http = FakeHTTP()
        try:
            with self.assertRaisesRegex(BridgeTransportError, "different bridge operation"):
                bridge._post("heartbeat", {"environment": "demo"})
        finally:
            bridge.http.close()

    def test_local_transport_rejects_unsupported_response_protocol(self):
        class FakeResponse:
            def __init__(self, request):
                self.request = request
            def raise_for_status(self):
                return None
            def json(self):
                return {
                    "protocol_version": "99.0",
                    "request_id": self.request["request_id"],
                    "operation": self.request["operation"],
                    "ok": True,
                    "data": {},
                    "error": None,
                }

        class FakeHTTP:
            def post(self, _url, content):
                return FakeResponse(json.loads(content.decode("utf-8")))
            def close(self):
                return None

        bridge = TTLIBKRBridge(self._bridge_config())
        bridge.http.close()
        bridge.http = FakeHTTP()
        try:
            with self.assertRaisesRegex(BridgeTransportError, "unsupported bridge protocol version"):
                bridge._post("heartbeat", {"environment": "demo"})
        finally:
            bridge.http.close()

    def test_local_collector_dispatches_only_read_only_gateway_operations(self):
        class FakeSession:
            def isConnected(self):
                return True

        class FakeAdapter:
            def __init__(self):
                self.is_connected = False
                self.session = FakeSession()
                self.calls = []
            def connect(self):
                self.calls.append("connect")
                self.is_connected = True
            def discover_accounts(self):
                self.calls.append("discover_accounts")
                return ["DU123456"]
            def acquire(self):
                self.calls.append("acquire")
                return {"accounts": [{"account_id": "DU123456"}], "positions": []}
            def disconnect(self):
                self.calls.append("disconnect")
                self.is_connected = False
            def close(self):
                self.calls.append("close")

        bridge = TTLIBKRBridge(self._bridge_config())
        adapter = FakeAdapter()
        bridge.adapter = adapter
        self.addCleanup(bridge.http.close)

        self.assertEqual(bridge._execute({"operation": "connect"}), {"connected": True})
        self.assertEqual(bridge._execute({"operation": "discover_accounts"}), {
            "account_ids": ["DU123456"],
        })
        self.assertEqual(bridge._execute({"operation": "acquire"}), {
            "snapshot": {
                "accounts": [{"account_id": "DU123456"}],
                "positions": [],
            },
        })
        self.assertEqual(bridge._execute({"operation": "health"}), {
            "connected": True,
            "account_count": 1,
            "local_api_port": 4002,
        })
        self.assertEqual(bridge._execute({"operation": "disconnect"}), {"connected": False})
        self.assertEqual(adapter.calls, ["connect", "discover_accounts", "acquire", "disconnect"])
        self.assertEqual(bridge.account_ids, [])
        for operation in ("place_order", "modify_order", "cancel_order"):
            with self.subTest(operation=operation):
                with self.assertRaisesRegex(RuntimeError, "unsupported IBKR bridge command"):
                    bridge._execute({"operation": operation})


    def test_lpc_public_port_returns_only_summaries_from_gateway_adapter(self):
        class FakeSession:
            def isConnected(self):
                return True

        class FakeAdapter:
            def __init__(self):
                self.is_connected = True
                self.session = FakeSession()
                self.calls = []

            def discover_accounts(self):
                self.calls.append("discover_accounts")
                return ["DU123456", "U987654"]

            def acquire(self):
                self.calls.append("acquire")
                return {
                    "accounts": [{"account_id": "DU123456"}],
                    "balances": [{"account_id": "DU123456", "value": "100.00"}],
                    "positions": [{"position_id": "DU123456:ABC"}],
                }

            def disconnect(self):
                self.calls.append("disconnect")
                self.is_connected = False

            def connect(self):
                self.calls.append("connect")
                self.is_connected = True

        bridge = TTLIBKRBridge(self._bridge_config())
        bridge.adapter = FakeAdapter()
        self.addCleanup(bridge.http.close)

        health = bridge.execute_local_operation("health")
        discovered = bridge.execute_local_operation("discover_accounts")
        acquired = bridge.execute_local_operation("acquire")
        connected = bridge.execute_local_operation("connect")
        disconnected = bridge.execute_local_operation("disconnect")

        self.assertEqual(health, {"connected": True, "account_count": 0})
        self.assertEqual(discovered, {"account_count": 2})
        self.assertEqual(acquired, {
            "collection_counts": {"accounts": 1, "balances": 1, "positions": 1},
        })
        self.assertEqual(connected, {"connected": True})
        self.assertEqual(disconnected, {"connected": False})
        self.assertNotIn("DU123456", repr((health, discovered, acquired)))
        self.assertNotIn("U987654", repr((health, discovered, acquired)))
        self.assertNotIn("position_id", repr(acquired))

    def test_lpc_public_port_rejects_remote_commands_and_account_selection(self):
        bridge = TTLIBKRBridge(self._bridge_config())
        self.addCleanup(bridge.http.close)

        for operation in ("place_order", "modify_order", "cancel_order", "transfer", "withdraw"):
            with self.subTest(operation=operation):
                with self.assertRaisesRegex(RuntimeError, "Unsupported local IBKR bridge operation"):
                    bridge.execute_local_operation(operation)

        with self.assertRaisesRegex(RuntimeError, "payload is not supported"):
            bridge.execute_local_operation("health", {"account_id": "DU123456"})

    def test_lpc_public_port_refuses_work_during_bridge_shutdown(self):
        bridge = TTLIBKRBridge(self._bridge_config())
        self.addCleanup(bridge.http.close)
        bridge.stop_event.set()

        with self.assertRaisesRegex(RuntimeError, "Bridge is stopping"):
            bridge.execute_local_operation("health")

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
