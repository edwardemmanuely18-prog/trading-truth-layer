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
