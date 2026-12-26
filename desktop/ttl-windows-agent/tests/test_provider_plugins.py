from __future__ import annotations

import json
import socket
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

import pytest

from ttl_windows_agent.catalogue import DESKTOP_PROVIDER_SPECS
from ttl_windows_agent.models import RunningProcess
from ttl_windows_agent import provider_plugins as plugins


def _envelope(url: str, *, operation: str, data: dict) -> plugins._HttpResult:
    request_id = parse_qs(urlsplit(url).query).get("request_id", [""])[0]
    return plugins._HttpResult(
        200,
        {
            "protocol_version": "1.0",
            "request_id": request_id,
            "operation": operation,
            "ok": True,
            "data": data,
            "error": None,
        },
    )


def test_registry_contains_exactly_ten_desktop_plugins_and_excludes_ibkr():
    expected = {item.key for item in DESKTOP_PROVIDER_SPECS}
    assert set(plugins.DESKTOP_PROVIDER_PLUGINS) == expected
    assert len(plugins.DESKTOP_PROVIDER_PLUGINS) == 10
    assert "ibkr" not in plugins.DESKTOP_PROVIDER_PLUGINS


@pytest.mark.parametrize(
    ("provider_key", "expected"),
    [
        ("mt4", "application_not_detected"),
        ("mt5", "application_not_detected"),
        ("ctrader", "application_not_detected"),
        ("motivewave", "application_not_detected"),
        ("multicharts", "application_not_detected"),
        ("ninjatrader", "application_not_detected"),
        ("quantower", "application_not_detected"),
        ("sierra-chart", "application_not_detected"),
        ("tradestation", "application_not_detected"),
        ("trading-technologies", "application_not_detected"),
    ],
)
def test_all_plugins_fail_closed_when_provider_is_not_installed(provider_key: str, expected: str):
    result = plugins.DESKTOP_PROVIDER_PLUGINS[provider_key].probe(installed=False, running=())
    assert result.status == expected
    assert result.accounts == ()


@pytest.mark.parametrize(
    ("provider_key", "expected"),
    [
        ("mt4", "ttl_bridge_pairing_required"),
        ("ctrader", "oauth_authorization_managed_by_ttl"),
        ("tradestation", "oauth_authorization_managed_by_ttl"),
        ("trading-technologies", "sdk_authorization_managed_by_ttl"),
    ],
)
def test_existing_credential_lifecycle_boundaries_are_preserved(provider_key: str, expected: str):
    running = (RunningProcess(101, "vendor.exe", r"C:\Vendor\vendor.exe"),)
    result = plugins.DESKTOP_PROVIDER_PLUGINS[provider_key].probe(installed=True, running=running)
    assert result.status == expected
    assert result.accounts == ()


def test_account_projection_never_contains_raw_account_identity():
    record = {
        "account_id": "1234567890123456",
        "account_name": "Primary",
        "broker": "Example Broker",
        "server": "Broker-Demo",
        "environment": "demo",
        "currency": "USD",
        "connection_status": "connected",
    }
    account = plugins._account_snapshot(record, source="test")
    assert account is not None
    assert account.account_label == "Account ••••3456"
    safe = account.to_safe_dict()
    serialized = json.dumps(safe)
    assert "1234567890123456" not in serialized
    assert "account_id" not in safe
    assert safe["environment"] == "demo"
    assert safe["connection_state"] == "connected"


def test_account_snapshot_rejects_unmasked_labels():
    with pytest.raises(ValueError):
        plugins.ProviderAccountSnapshot(
            account_id="12345",
            account_label="12345",
        )


def test_mt5_plugin_requires_explicit_local_consent_before_native_attachment(monkeypatch):
    monkeypatch.setattr(plugins, "_MT5_LOCAL_SESSION_DISCOVERY_ENABLED", False)
    monkeypatch.setattr(
        plugins,
        "_probe_mt5",
        lambda _running: (_ for _ in ()).throw(AssertionError("must not attach without consent")),
    )
    running = (RunningProcess(1234, "terminal64.exe", r"C:\MetaTrader 5\terminal64.exe"),)
    plugin = plugins.DESKTOP_PROVIDER_PLUGINS["mt5"]

    denied = plugin.probe(installed=True, running=running)
    assert denied.status == "native_session_consent_required"
    assert denied.reason_code == "mt5_local_session_discovery_not_enabled"

    expected = plugins.ProviderProbeResult(
        "native_session_attached",
        "mt5_terminal_attached_read_only",
    )
    monkeypatch.setattr(plugins, "_MT5_LOCAL_SESSION_DISCOVERY_ENABLED", True)
    monkeypatch.setattr(plugins, "_probe_mt5", lambda _running: expected)
    allowed = plugin.probe(installed=True, running=running)
    assert allowed is expected


def test_mt5_does_not_import_vendor_api_without_a_matching_live_terminal(monkeypatch):
    imported: list[str] = []
    monkeypatch.setattr(plugins.importlib, "import_module", lambda name: imported.append(name))
    result = plugins._probe_mt5(())
    assert result.status == "native_session_attachment_required"
    assert imported == []


def test_mt5_native_attachment_uses_existing_process_and_discovers_masked_account(tmp_path, monkeypatch):
    executable = tmp_path / "terminal64.exe"
    executable.write_bytes(b"test")
    process = RunningProcess(1234, "terminal64.exe", str(executable))

    class FakeProcess:
        def exe(self):
            return str(executable)

    monkeypatch.setattr(plugins.psutil, "Process", lambda _pid: FakeProcess())
    monkeypatch.setattr(plugins.Path, "is_file", lambda _self: True)

    mt5 = Mock()
    mt5.initialize.return_value = True
    mt5.terminal_info.return_value = Mock(connected=True, path=str(tmp_path))
    mt5.account_info.return_value = Mock(
        login=1234567890,
        company="MetaQuotes",
        server="Broker-Demo",
        trade_mode=0,
        currency="USD",
    )
    monkeypatch.setattr(plugins.importlib, "import_module", lambda name: mt5 if name == "MetaTrader5" else None)

    result = plugins._probe_mt5((process,))

    assert result.status == "native_session_attached"
    assert len(result.accounts) == 1
    assert result.accounts[0].account_label == "Account ••••7890"
    assert result.accounts[0].environment == "demo"
    mt5.initialize.assert_called_once_with(str(executable), timeout=5_000)
    mt5.shutdown.assert_called_once()


def test_mt5_rejects_terminal_info_from_a_different_installation(tmp_path, monkeypatch):
    executable = tmp_path / "terminal64.exe"
    executable.write_bytes(b"test")
    process = RunningProcess(1234, "terminal64.exe", str(executable))

    class FakeProcess:
        def exe(self):
            return str(executable)

    monkeypatch.setattr(plugins.psutil, "Process", lambda _pid: FakeProcess())
    mt5 = Mock()
    mt5.initialize.return_value = True
    mt5.terminal_info.return_value = Mock(
        connected=True,
        path=str(tmp_path / "different-terminal"),
    )
    mt5.account_info.return_value = Mock(login=1234567890)
    monkeypatch.setattr(plugins.importlib, "import_module", lambda _name: mt5)

    result = plugins._probe_mt5((process,))

    assert result.status == "native_session_attachment_required"
    assert result.accounts == ()
    mt5.shutdown.assert_called_once()


def test_mt5_never_launches_from_installation_only(monkeypatch):
    imported: list[str] = []
    monkeypatch.setattr(plugins.importlib, "import_module", lambda name: imported.append(name))
    result = plugins.DESKTOP_PROVIDER_PLUGINS["mt5"].probe(installed=True, running=())
    assert result.status == "application_not_running"
    assert imported == []


def test_motivewave_requires_correlated_handshake_and_heartbeat(monkeypatch):
    calls: list[str] = []

    def fake_http(url: str, **_kwargs):
        calls.append(url)
        operation = urlsplit(url).path.rsplit("/", 1)[-1]
        data = (
            {"session_id": "mw-session"} if operation == "handshake"
            else {"state": "active"} if operation == "heartbeat"
            else {"account_id": "MW123456", "account_name": "MotiveWave Demo", "environment": "demo"}
        )
        return _envelope(url, operation=operation, data=data)

    monkeypatch.setattr(plugins, "_http_json", fake_http)
    result = plugins._probe_motivewave()
    assert result.status == "local_bridge_healthy"
    assert len(calls) == 3
    assert calls[0].startswith("http://127.0.0.1:17841/v1/handshake")
    assert calls[1].startswith("http://127.0.0.1:17841/v1/heartbeat")
    assert calls[2].startswith("http://127.0.0.1:17841/v1/account")
    assert result.accounts[0].account_label == "Account ••••3456"


def test_multicharts_requires_correlated_handshake_and_heartbeat(monkeypatch):
    def fake_http(url: str, **_kwargs):
        operation = urlsplit(url).path.rsplit("/", 1)[-1]
        data = (
            {"session_id": "mc-session"} if operation == "handshake"
            else {"state": "active"} if operation == "heartbeat"
            else {"account_id": "MC123456", "account_name": "MultiCharts Demo", "environment": "demo"}
        )
        return _envelope(url, operation=operation, data=data)

    monkeypatch.setattr(plugins, "_http_json", fake_http)
    result = plugins._probe_multicharts()
    assert result.status == "local_bridge_healthy"
    assert len(result.accounts) == 1
    assert result.accounts[0].account_label == "Account ••••3456"


def test_ninjatrader_probe_uses_configured_bridge_authentication(monkeypatch):
    calls: list[tuple[str, dict | None]] = []
    token = "local-bridge-secret-test-only"
    monkeypatch.setenv("NINJATRADER_BRIDGE_API_KEY", token)

    def fake_http(url: str, **kwargs):
        calls.append((url, kwargs.get("headers")))
        if url.endswith("/health"):
            return plugins._HttpResult(200, {"ok": True, "runtime_ready": True})
        return plugins._HttpResult(200, [{
            "account_id": "987654321",
            "account_name": "Primary",
            "connection_status": "connected",
            "environment": "demo",
        }])

    monkeypatch.setattr(plugins, "_http_json", fake_http)
    result = plugins._probe_ninjatrader()

    assert result.status == "local_bridge_healthy"
    assert calls == [
        ("http://127.0.0.1:17843/health", {"Authorization": f"Bearer {token}"}),
        ("http://127.0.0.1:17843/accounts", {"Authorization": f"Bearer {token}"}),
    ]


def test_ninjatrader_account_snapshot_keeps_install_path_local_only(monkeypatch):
    install_path = r"C:\Program Files\NinjaTrader 8"

    def fake_http(url: str, **_kwargs):
        if url.endswith("/health"):
            return plugins._HttpResult(200, {"ok": True, "runtime_ready": True})
        return plugins._HttpResult(200, [{
            "account_id": "987654321",
            "account_name": "Primary",
            "connection_status": "connected",
            "environment": "demo",
            "installation_path": install_path,
        }])

    monkeypatch.setattr(plugins, "_http_json", fake_http)
    result = plugins._probe_ninjatrader()

    assert result.accounts[0].installation_identity == install_path
    assert "installation_path" not in result.accounts[0].to_safe_dict()
    assert install_path not in str(result.accounts[0].to_safe_dict())


def test_ninjatrader_requires_addon_health_before_accounts(monkeypatch):
    calls: list[str] = []

    def fake_http(url: str, **_kwargs):
        calls.append(url)
        if url.endswith("/health"):
            return plugins._HttpResult(200, {"ok": True, "runtime_ready": True})
        return plugins._HttpResult(200, [{"account_id": "987654321", "account_name": "Primary", "connection_status": "connected"}])

    monkeypatch.setattr(plugins, "_http_json", fake_http)
    result = plugins._probe_ninjatrader()
    assert result.status == "local_bridge_healthy"
    assert calls == ["http://127.0.0.1:17843/health", "http://127.0.0.1:17843/accounts"]
    assert result.accounts[0].account_label == "Account ••••4321"


def test_quantower_requires_health_before_snapshot_and_masks_accounts(monkeypatch):
    calls: list[str] = []

    def fake_http(url: str, **_kwargs):
        calls.append(url)
        if url.endswith("/health"):
            return plugins._HttpResult(200, {"ok": True, "runtime_ready": True})
        return plugins._HttpResult(200, {"accounts": [{"account_id": "456789", "account_name": "Quantower Demo", "environment": "demo", "connected": True}]})

    monkeypatch.setattr(plugins, "_http_json", fake_http)
    result = plugins._probe_quantower()
    assert result.status == "local_bridge_healthy"
    assert calls == ["http://127.0.0.1:17855/ttl/v1/health", "http://127.0.0.1:17855/ttl/v1/snapshot"]
    assert result.accounts[0].account_label == "Account ••••6789"


def test_loopback_http_helper_rejects_remote_hosts_before_request(monkeypatch):
    opener = Mock()
    monkeypatch.setattr(plugins.urllib.request, "build_opener", lambda *_args: opener)
    result = plugins._http_json("http://example.com/health")
    assert result.error == "non_loopback_endpoint_rejected"
    opener.open.assert_not_called()


def test_sierra_dtc_logon_and_account_discovery_are_read_only(monkeypatch):
    account = {"Type": 401, "TradeAccount": "112233445566"}
    logon_response = {"Type": 2, "Result": 1, "ResultText": "Connected"}

    class FakeSocket:
        def __init__(self):
            self.sent: list[dict] = []
            self.reads = [json.dumps(logon_response).encode() + b"\x00", json.dumps(account).encode() + b"\x00"]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def settimeout(self, _timeout):
            return None

        def sendall(self, payload):
            message = json.loads(payload.rstrip(b"\x00").decode())
            self.sent.append(message)
            if message.get("Type") == 1:
                self.reads = [json.dumps(logon_response).encode() + b"\x00"]
            elif message.get("Type") == 400:
                self.reads = [json.dumps(account).encode() + b"\x00"]

        def recv(self, _size):
            if self.reads:
                return self.reads.pop(0)
            raise socket.timeout()

    fake = FakeSocket()
    monkeypatch.setattr(plugins.socket, "create_connection", lambda *_args, **_kwargs: fake)
    result = plugins._probe_sierra_chart()
    assert result.status == "local_bridge_healthy"
    assert result.accounts[0].account_label == "Account ••••5566"
    assert [item["Type"] for item in fake.sent] == [1, 400, 5]
    assert not any("Order" in json.dumps(item) for item in fake.sent)


def test_sierra_dtc_auth_failure_never_reports_connected(monkeypatch):
    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def settimeout(self, _timeout):
            return None

        def sendall(self, _payload):
            return None

        def recv(self, _size):
            return json.dumps({"Type": 2, "Result": 0, "ResultText": "Username or password required"}).encode() + b"\x00"

    monkeypatch.setattr(plugins.socket, "create_connection", lambda *_args, **_kwargs: FakeSocket())
    result = plugins._probe_sierra_chart()
    assert result.status == "local_bridge_auth_required"
    assert result.accounts == ()



def test_ninjatrader_plugin_routes_to_exact_installation_endpoint(tmp_path, monkeypatch):
    from ttl_windows_agent.ninjatrader_bridge import bridge_port_for_installation

    install = tmp_path / "NinjaTrader 8"
    (install / "bin").mkdir(parents=True)
    process = RunningProcess(404, "NinjaTrader.exe", str(install / "bin" / "NinjaTrader.exe"))
    port = bridge_port_for_installation(str(install))
    calls = []

    def fake_http(url: str, **kwargs):
        calls.append(url)
        if url.endswith("/health"):
            return plugins._HttpResult(200, {
                "ok": True,
                "runtime_ready": True,
                "installation_path": str(install),
            })
        return plugins._HttpResult(200, [{
            "account_id": "987654321",
            "account_name": "Primary",
            "connection_status": "connected",
            "environment": "demo",
            "installation_path": str(install),
        }])

    monkeypatch.setattr(plugins, "_http_json", fake_http)
    result = plugins.DESKTOP_PROVIDER_PLUGINS["ninjatrader"].probe(
        installed=True,
        running=(process,),
    )

    assert result.status == "local_bridge_healthy"
    assert result.accounts[0].installation_identity == str(install)
    assert calls == [
        f"http://127.0.0.1:{port}/health",
        f"http://127.0.0.1:{port}/accounts",
    ]


def test_ninjatrader_plugin_rejects_bridge_from_another_installation(tmp_path, monkeypatch):
    install = tmp_path / "NinjaTrader 8"
    other = tmp_path / "Other NinjaTrader"
    (install / "bin").mkdir(parents=True)
    other.mkdir()
    process = RunningProcess(405, "NinjaTrader.exe", str(install / "bin" / "NinjaTrader.exe"))

    def fake_http(url: str, **kwargs):
        return plugins._HttpResult(200, {
            "ok": True,
            "runtime_ready": True,
            "installation_path": str(other),
        })

    monkeypatch.setattr(plugins, "_http_json", fake_http)
    result = plugins.DESKTOP_PROVIDER_PLUGINS["ninjatrader"].probe(
        installed=True,
        running=(process,),
    )

    assert result.status == "local_bridge_unavailable"
    assert result.accounts == ()
