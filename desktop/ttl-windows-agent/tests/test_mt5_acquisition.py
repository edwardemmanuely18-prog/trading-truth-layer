from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from ttl_windows_agent import mt5_acquisition
from ttl_windows_agent.transport import AgentTransportClient


class FakeStateStore:
    def __init__(self, value):
        self.value = value

    def read(self):
        return dict(self.value)

    def update(self, **values):
        self.value.update(values)


def _opaque(salt: bytes, *parts: str) -> str:
    return hmac.new(salt, "\0".join(parts).encode("utf-8"), hashlib.sha256).hexdigest()


def test_selection_payload_is_strict_and_bounded():
    payload = {
        "provider_key": "mt5",
        "installation_id": "a" * 64,
        "account_ref": "b" * 64,
        "inventory_sha256": "c" * 64,
        "environment": "demo",
        "evidence_categories": ["trades", "deals"],
        "history_days": 30,
    }
    selected = mt5_acquisition._selection_payload({"command_type": "mt5.verify", "payload": payload})
    assert selected["installation_id"] == "a" * 64
    assert selected["evidence_categories"] == ["trades", "deals"]

    for invalid in (
        {**payload, "provider_key": "ctrader"},
        {**payload, "installation_id": "../terminal64.exe"},
        {**payload, "environment": "contest"},
        {**payload, "evidence_categories": ["trades", "password"]},
        {**payload, "evidence_categories": ["user"]},
        {**payload, "evidence_categories": ["activity"]},
        {**payload, "evidence_categories": []},
        {**payload, "evidence_categories": None},
        {**payload, "evidence_categories": ["trades", 7]},
        {**payload, "history_days": 365},
    ):
        with pytest.raises(mt5_acquisition.MT5AcquisitionError):
            mt5_acquisition._selection_payload({"payload": invalid})


def test_json_projection_removes_secrets_paths_and_raw_account_identity():
    projected = mt5_acquisition._json_safe(
        {
            "account": {"login": "12345678", "currency": "USD", "password": "never"},
            "terminal": {"path": r"C:\\Broker\\terminal64.exe", "terminal_name": "MetaTrader 5"},
            "trade": {"user_id": "12345678", "volume": 0.1},
        },
        account_ref="f" * 64,
    )
    assert projected["account"]["login"] == "f" * 64
    assert projected["trade"]["user_id"] == "f" * 64
    assert "password" not in projected["account"]
    assert "path" not in projected["terminal"]
    assert projected["account"]["currency"] == "USD"


def test_agent_requires_explicit_local_mt5_consent_before_discovery():
    state = FakeStateStore({"mt5_read_only_session_discovery_enabled": False, "inventory_id_salt": "a" * 64})
    with patch.object(mt5_acquisition, "collect_host_inventory") as collect:
        with pytest.raises(mt5_acquisition.MT5AcquisitionError, match="Enable MT5 read-only session discovery"):
            mt5_acquisition._discover_selected_terminal(
                selection={"installation_id": "a" * 64, "account_ref": "b" * 64},
                state_store=state,
            )
        collect.assert_not_called()


def test_selected_account_must_belong_to_selected_installation(monkeypatch):
    salt = bytes(range(32))
    salt_hex = salt.hex()
    install_a = SimpleNamespace(
        display_name="MetaTrader 5 A",
        publisher="MetaQuotes",
        install_location="/opt/mt5-a",
    )
    install_b = SimpleNamespace(
        display_name="MetaTrader 5 B",
        publisher="MetaQuotes",
        install_location="/opt/mt5-b",
    )
    exe_a = "/opt/mt5-a/terminal64.exe"
    exe_b = "/opt/mt5-b/terminal64.exe"
    install_a_ref = _opaque(salt, "mt5", "metatrader 5 a", "metaquotes", "\\opt\\mt5-a")
    install_b_ref = _opaque(salt, "mt5", "metatrader 5 b", "metaquotes", "\\opt\\mt5-b")
    account_a = SimpleNamespace(
        account_id="111111", installation_identity=exe_a, connection_state="connected",
        account_label="Account ••••1111", environment="demo", broker_name="Broker A",
        server_name="Demo-A", currency="USD",
    )
    account_b = SimpleNamespace(
        account_id="222222", installation_identity=exe_b, connection_state="connected",
        account_label="Account ••••2222", environment="live", broker_name="Broker B",
        server_name="Live-B", currency="EUR",
    )
    account_b_ref = _opaque(salt, "mt5", install_b_ref, "222222")
    provider = SimpleNamespace(
        provider_key="mt5",
        installed_applications=[install_a, install_b],
        readiness={"status": "native_session_attached", "reason_code": "mt5_terminal_attached_read_only"},
        provider_accounts=(account_a, account_b),
        running_instances=(
            SimpleNamespace(process_id=11, executable_path=exe_a),
            SimpleNamespace(process_id=22, executable_path=exe_b),
        ),
    )
    report = SimpleNamespace(providers=[provider])
    projection = {
        "providers": [{
            "provider_key": "mt5",
            "installations": [{"installation_id": install_b_ref}],
            "accounts": [{"account_ref": account_b_ref, "installation_ref": install_b_ref}],
        }]
    }
    state = FakeStateStore({
        "mt5_read_only_session_discovery_enabled": True,
        "inventory_id_salt": salt_hex,
    })
    selection = {"installation_id": install_b_ref, "account_ref": account_b_ref, "environment": "live"}
    monkeypatch.setattr(mt5_acquisition, "configure_mt5_local_session_discovery", lambda enabled: None)
    monkeypatch.setattr(mt5_acquisition, "collect_host_inventory", lambda: SimpleNamespace(
        platform_supported=True, platform_name="Windows", running_processes=()
    ))
    monkeypatch.setattr(mt5_acquisition, "discover_local_providers", lambda host: report)
    monkeypatch.setattr(mt5_acquisition, "build_inventory_projection", lambda report, store: projection)
    fake_process = SimpleNamespace(exe=lambda: exe_b)
    monkeypatch.setattr(mt5_acquisition.psutil, "Process", lambda process_id: fake_process)
    monkeypatch.setattr(Path, "is_file", lambda self: True)

    executable, raw_account_id, metadata = mt5_acquisition._discover_selected_terminal(
        selection=selection,
        state_store=state,
    )
    assert executable == exe_b
    assert raw_account_id == "222222"
    assert metadata["account_ref"] == account_b_ref
    assert metadata["broker_name"] == "Broker B"


def test_selected_account_is_rejected_if_bound_to_another_installation(monkeypatch):
    salt = bytes(range(32))
    install_a = SimpleNamespace(display_name="MT5 A", publisher="MetaQuotes", install_location="/opt/mt5-a")
    install_b = SimpleNamespace(display_name="MT5 B", publisher="MetaQuotes", install_location="/opt/mt5-b")
    exe_a = "/opt/mt5-a/terminal64.exe"
    account_a = SimpleNamespace(
        account_id="111111", installation_identity=exe_a, connection_state="connected",
        account_label="Account ••••1111", environment="demo", broker_name="Broker A",
        server_name="Demo-A", currency="USD",
    )
    install_a_ref = _opaque(salt, "mt5", "mt5 a", "metaquotes", "\\opt\\mt5-a")
    install_b_ref = _opaque(salt, "mt5", "mt5 b", "metaquotes", "\\opt\\mt5-b")
    account_a_ref = _opaque(salt, "mt5", install_a_ref, "111111")
    provider = SimpleNamespace(
        provider_key="mt5", installed_applications=[install_a, install_b],
        readiness={"status": "native_session_attached"}, provider_accounts=(account_a,),
        running_instances=(SimpleNamespace(process_id=11, executable_path=exe_a),),
    )
    state = FakeStateStore({"mt5_read_only_session_discovery_enabled": True, "inventory_id_salt": salt.hex()})
    monkeypatch.setattr(mt5_acquisition, "configure_mt5_local_session_discovery", lambda enabled: None)
    monkeypatch.setattr(mt5_acquisition, "collect_host_inventory", lambda: SimpleNamespace(platform_supported=True, platform_name="Windows"))
    monkeypatch.setattr(mt5_acquisition, "discover_local_providers", lambda host: SimpleNamespace(providers=[provider]))
    monkeypatch.setattr(mt5_acquisition, "build_inventory_projection", lambda report, store: {
        "providers": [{"provider_key": "mt5", "installations": [{"installation_id": install_b_ref}], "accounts": []}]
    })
    selection = {"installation_id": install_b_ref, "account_ref": account_a_ref, "environment": "demo"}
    with pytest.raises(mt5_acquisition.MT5AcquisitionError, match="no longer associated"):
        mt5_acquisition._discover_selected_terminal(selection=selection, state_store=state)


def test_transport_rejects_unknown_agent_commands_without_running_provider_code():
    result = AgentTransportClient._execute_agent_command(
        {"command_type": "terminal.shell", "payload": {"account_ref": "d" * 64}},
        FakeStateStore({}),
    )
    assert result["success"] is False
    assert result["operation"] == "acquire"
    assert result["account_ref"] == "d" * 64
    assert result["error_code"] == "agent_command_unsupported"


def test_payload_pseudonymizes_normalized_broker_account_id_and_strips_install_paths():
    projected = mt5_acquisition._json_safe(
        {
            "account": {
                "broker_account_id": "12345678",
                "account_name": "Private Account Owner",
                "currency": "USD",
            },
            "terminal": {
                "installation_directory": r"C:\\Users\\Trader\\AppData\\Roaming\\MetaQuotes\\Terminal",
                "executable_path": r"C:\\Program Files\\Broker\\terminal64.exe",
                "terminal_name": "MetaTrader 5",
            },
        },
        account_ref="f" * 64,
    )
    assert projected["account"]["broker_account_id"] == "f" * 64
    assert "installation_directory" not in projected["terminal"]
    assert "executable_path" not in projected["terminal"]


def test_mt5_adapter_defaults_and_explicit_scopes_are_limited_to_supported_categories():
    from ttl_windows_agent.mt5_runtime.adapters import mt5_adapter

    adapter = mt5_adapter.MT5Adapter(path=r"C:\\Broker\\terminal64.exe")
    assert len(adapter.evidence_categories) == 15
    assert "user" not in adapter.evidence_categories
    assert "activity" not in adapter.evidence_categories

    with pytest.raises(ValueError, match="unsupported or empty"):
        mt5_adapter.MT5Adapter(path=r"C:\\Broker\\terminal64.exe", evidence_categories=set())
    for unsupported in ("user", "activity"):
        with pytest.raises(ValueError, match="unsupported or empty"):
            mt5_adapter.MT5Adapter(
                path=r"C:\\Broker\\terminal64.exe",
                evidence_categories={unsupported},
            )


def test_agent_native_mt5_adapter_initializes_existing_session_without_login(monkeypatch):
    from ttl_windows_agent.mt5_runtime.adapters import mt5_adapter

    class FakeMT5:
        def __init__(self):
            self.initialized_path = None
            self.login_calls = []

        def initialize(self, *, path):
            self.initialized_path = path
            return True

        def login(self, **kwargs):
            self.login_calls.append(kwargs)
            return True

    fake = FakeMT5()
    monkeypatch.setattr(mt5_adapter, "mt5", fake)
    adapter = mt5_adapter.MT5Adapter(path=r"C:\\Broker\\terminal64.exe")
    adapter.connect()

    assert fake.initialized_path == r"C:\\Broker\\terminal64.exe"
    assert fake.login_calls == []

def test_mt5_deal_type_mapping_does_not_reuse_order_type_enum(monkeypatch):
    from ttl_windows_agent.mt5_runtime.adapters import mt5_adapter

    fake_mt5 = SimpleNamespace(
        DEAL_TYPE_BUY=0,
        DEAL_TYPE_SELL=1,
        DEAL_TYPE_BALANCE=2,
        DEAL_TYPE_CREDIT=3,
        ORDER_TYPE_BUY_LIMIT=2,
    )
    monkeypatch.setattr(mt5_adapter, "mt5", fake_mt5)

    assert mt5_adapter.MT5Adapter._map_mt5_deal_type(2) == "BALANCE"
    assert mt5_adapter.MT5Adapter._map_mt5_deal_type(3) == "CREDIT"
    assert mt5_adapter.MT5Adapter._map_mt5_order_type(2) == "BUY_LIMIT"


def test_mt5_price_scope_resolves_relevant_symbols_without_emitting_symbols(monkeypatch):
    from ttl_windows_agent.mt5_runtime.adapters import mt5_adapter

    adapter = mt5_adapter.MT5Adapter(
        path=r"C:\\Broker\\terminal64.exe",
        evidence_categories={"trades", "prices"},
    )
    monkeypatch.setattr(adapter, "_require_runtime", lambda: None)
    monkeypatch.setattr(adapter, "_build_deals", lambda *_args: [{"symbol": "EURUSD"}])
    monkeypatch.setattr(
        adapter,
        "_build_relevant_symbols",
        lambda **_kwargs: [{"name": "EURUSD"}],
    )
    monkeypatch.setattr(
        adapter,
        "_build_prices",
        lambda symbols: [{"name": symbols[0]["name"], "bid": 1.1}],
    )
    monkeypatch.setattr(
        mt5_adapter.desktop_evidence_normalizer,
        "normalize",
        lambda payload: dict(payload),
    )

    result = adapter.acquire()

    assert result["prices"] == [{"name": "EURUSD", "bid": 1.1}]
    assert result["symbols"] == []


def test_selected_account_evidence_uses_masked_label_and_opaque_reference():
    payload = {
        "account": {
            "login": "12345678",
            "broker_account_id": "12345678",
            "account_name": "Private Account Owner",
            "account_number": "12345678",
            "account_id": "12345678",
            "currency": "USD",
        }
    }

    mt5_acquisition._apply_selected_account_identity(
        payload,
        account_ref="b" * 64,
        account_label="Account ••••0167",
        account_selected=True,
    )

    assert payload["account"] == {
        "login": "b" * 64,
        "broker_account_id": "b" * 64,
        "account_name": "Account ••••0167",
        "currency": "USD",
    }


def test_selected_account_evidence_rejects_missing_or_unmasked_identity():
    import pytest

    with pytest.raises(mt5_acquisition.MT5AcquisitionError) as missing:
        mt5_acquisition._apply_selected_account_identity(
            {},
            account_ref="b" * 64,
            account_label="Account ••••0167",
            account_selected=True,
        )
    assert missing.value.code == "mt5_account_evidence_missing"

    with pytest.raises(mt5_acquisition.MT5AcquisitionError) as unmasked:
        mt5_acquisition._apply_selected_account_identity(
            {"account": {"account_name": "Private Account Owner"}},
            account_ref="b" * 64,
            account_label="Private Account Owner",
            account_selected=True,
        )
    assert unmasked.value.code == "mt5_account_label_invalid"


def test_unselected_account_evidence_is_removed():
    payload = {"account": {"account_name": "Private Account Owner"}}
    mt5_acquisition._apply_selected_account_identity(
        payload,
        account_ref="b" * 64,
        account_label="Account ••••0167",
        account_selected=False,
    )
    assert "account" not in payload
