from __future__ import annotations

import pytest

from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt5_adapter import MT5Adapter


def test_mt5_adapter_builds_connection_scoped_https_bridge_without_broker_credentials():
    adapter = MT5Adapter.from_connection_config(
        credentials={
            "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge",
            "pairing_token": "x" * 48,
            "mt5_workspace_id": "41",
            "mt5_connection_id": "41:MetaTrader 5:Demo",
        },
        environment="demo",
    )
    assert adapter.provider_name == "MetaTrader 5"
    assert adapter.bridge.endpoint.endswith("/mt5-bridge")
    assert adapter.bridge.workspace_id == 41
    assert adapter.bridge.connection_id == "41:MetaTrader 5:Demo"
    assert adapter.bridge.pairing_token == "x" * 48
    assert adapter.login_id is None
    assert adapter.password is None


@pytest.mark.parametrize(
    "forbidden",
    [
        {"login": "12345678"},
        {"password": "broker-secret"},
        {"account": "12345678"},
        {"account_id": "12345678"},
        {"server": "Broker-Live"},
        {"terminal_path": "C:/Program Files/MetaTrader 5/terminal64.exe"},
    ],
)
def test_mt5_adapter_rejects_broker_credentials_and_terminal_paths(forbidden):
    with pytest.raises(ValueError, match="must remain inside the authenticated terminal"):
        MT5Adapter.from_connection_config(
            credentials={
                "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge",
                "pairing_token": "x" * 48,
                "mt5_workspace_id": "41",
                "mt5_connection_id": "41:MetaTrader 5:Demo",
                **forbidden,
            },
            environment="demo",
        )


def test_mt5_adapter_does_not_connect_until_explicit_lifecycle_call():
    adapter = MT5Adapter.from_connection_config(
        credentials={
            "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge",
            "pairing_token": "x" * 48,
            "mt5_workspace_id": "41",
            "mt5_connection_id": "41:MetaTrader 5:Demo",
        },
        environment="demo",
    )
    assert adapter.is_connected() is False
    adapter.disconnect()
    assert adapter.is_connected() is False


def test_mt5_bridge_endpoint_normalizes_apex_domain_to_canonical_www_origin(monkeypatch):
    from app.services.provider_connections.service import _mt5_connection_bridge_endpoint

    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    monkeypatch.setenv("MT5_BRIDGE_PUBLIC_BASE_URL", "https://tradingtruthlayer.com")
    monkeypatch.delenv("MT4_BRIDGE_PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("PUBLIC_BACKEND_URL", raising=False)
    monkeypatch.delenv("TTL_PUBLIC_API_BASE_URL", raising=False)
    monkeypatch.delenv("TTL_BASE_URL", raising=False)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)

    assert _mt5_connection_bridge_endpoint(
        workspace_id=41,
        connection_id="41:MetaTrader 5:Demo",
    ) == "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge"


def test_mt5_bridge_endpoint_uses_existing_mt4_branded_override_when_mt5_override_is_unset(monkeypatch):
    from app.services.provider_connections.service import _mt5_connection_bridge_endpoint

    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    monkeypatch.delenv("MT5_BRIDGE_PUBLIC_BASE_URL", raising=False)
    monkeypatch.setenv("MT4_BRIDGE_PUBLIC_BASE_URL", "https://tradingtruthlayer.com")
    monkeypatch.setenv("PUBLIC_BACKEND_URL", "https://trading-truth-layer.onrender.com")
    monkeypatch.delenv("TTL_PUBLIC_API_BASE_URL", raising=False)
    monkeypatch.delenv("TTL_BASE_URL", raising=False)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)

    assert _mt5_connection_bridge_endpoint(
        workspace_id=41,
        connection_id="41:MetaTrader 5:Demo",
    ) == "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge"


def test_mt4_bridge_endpoint_also_normalizes_apex_domain_to_avoid_post_redirects(monkeypatch):
    from app.services.provider_connections.service import _mt4_connection_bridge_endpoint

    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    monkeypatch.setenv("MT4_BRIDGE_PUBLIC_BASE_URL", "https://tradingtruthlayer.com")
    monkeypatch.delenv("PUBLIC_BACKEND_URL", raising=False)
    monkeypatch.delenv("TTL_PUBLIC_API_BASE_URL", raising=False)
    monkeypatch.delenv("TTL_BASE_URL", raising=False)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)

    assert _mt4_connection_bridge_endpoint(
        workspace_id=41,
        connection_id="41:MetaTrader 4:Demo",
    ) == "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt4-bridge"
