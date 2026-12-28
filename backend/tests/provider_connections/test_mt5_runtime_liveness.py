from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt5_bridge import (
    MT5Bridge,
    MT5BridgeProtocolError,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt5_adapter import MT5Adapter


def _bridge() -> MT5Bridge:
    bridge = MT5Bridge(
        endpoint="https://example.invalid/api/evidence-acquisition/mt5-bridge",
        environment="development",
        pairing_token="t" * 48,
        workspace_id=41,
        connection_id="41:MetaTrader 5:Demo",
    )
    bridge.session_id = "session-current"
    bridge._connected = True
    bridge._terminal_identity = {"session_id": "session-current"}
    bridge._last_heartbeat = datetime.now(timezone.utc)
    return bridge


def test_mt5_liveness_probe_refreshes_remote_session_heartbeat(monkeypatch):
    bridge = _bridge()
    calls = []

    def request(operation, payload=None):
        calls.append((operation, payload))
        return {"session_id": "session-current", "account": "12345678"}

    monkeypatch.setattr(bridge, "request", request)

    assert bridge.is_connected() is True
    assert calls == [("heartbeat", {
        "account": None,
        "server": None,
        "environment": "development",
    })]
    assert bridge.last_heartbeat is not None


def test_mt5_liveness_probe_clears_expired_session_identity(monkeypatch):
    bridge = _bridge()

    def request(_operation, _payload=None):
        raise MT5BridgeProtocolError(
            "MT5_TERMINAL_NOT_CONNECTED: No active MT5 terminal matches this Provider Connection."
        )

    monkeypatch.setattr(bridge, "request", request)

    assert bridge.is_connected() is False
    assert bridge.connected is False
    assert bridge.session_id is None
    assert bridge._terminal_identity == {}
    assert bridge.last_heartbeat is None


def test_mt5_liveness_probe_requires_matching_server_session(monkeypatch):
    bridge = _bridge()

    monkeypatch.setattr(
        bridge,
        "request",
        lambda *_args, **_kwargs: {"session_id": "a-different-session"},
    )

    assert bridge.is_connected() is False
    assert bridge.session_id is None


def test_mt5_adapter_connection_state_uses_remote_bridge_liveness():
    class FakeBridge:
        def __init__(self):
            self.calls = 0

        def is_connected(self):
            self.calls += 1
            return False

    fake = FakeBridge()
    adapter = MT5Adapter(environment="development", bridge=fake)

    assert adapter.is_connected() is False
    assert fake.calls == 1
