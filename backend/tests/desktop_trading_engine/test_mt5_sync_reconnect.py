from __future__ import annotations

import pytest

from app.services.evidence_acquisition.desktop_trading_engine.desktop_connector import (
    DesktopConnector,
)
from app.services.evidence_acquisition.desktop_trading_engine.exceptions import (
    ConnectionError as UEAConnectionError,
)


class FakeAdapter:
    provider_name = "MetaTrader 5"
    provider_version = "test"

    def __init__(self, *, connected: bool, reconnect_succeeds: bool = True):
        self.connected = connected
        self.reconnect_succeeds = reconnect_succeeds
        self.connect_calls = 0
        self.acquire_calls = 0

    def connect(self):
        self.connect_calls += 1
        self.connected = self.reconnect_succeeds

    def disconnect(self):
        self.connected = False

    def is_connected(self):
        return self.connected

    def acquire(self):
        self.acquire_calls += 1
        return {"account": "fixture"}


def _connector(adapter: FakeAdapter) -> DesktopConnector:
    connector = DesktopConnector(
        adapter=adapter,
        translator=object(),
        configuration=object(),
    )
    connector.pipeline.run = lambda payload: {"package": payload}
    return connector


def test_mt5_synchronize_reconnects_once_after_stale_liveness_probe():
    adapter = FakeAdapter(connected=False)
    connector = _connector(adapter)

    result = connector.synchronize()

    assert adapter.connect_calls == 1
    assert adapter.acquire_calls == 1
    assert result == {"package": {"account": "fixture"}}


def test_mt5_synchronize_does_not_reconnect_when_session_is_live():
    adapter = FakeAdapter(connected=True)
    connector = _connector(adapter)

    result = connector.synchronize()

    assert adapter.connect_calls == 0
    assert adapter.acquire_calls == 1
    assert result == {"package": {"account": "fixture"}}


def test_mt5_synchronize_attempts_at_most_one_reconnect():
    adapter = FakeAdapter(connected=False, reconnect_succeeds=False)
    connector = _connector(adapter)

    with pytest.raises(UEAConnectionError):
        connector.synchronize()

    assert adapter.connect_calls == 1
    assert adapter.acquire_calls == 0


def test_non_mt5_synchronize_keeps_base_connection_failure_behavior():
    adapter = FakeAdapter(connected=False)
    adapter.provider_name = "MetaTrader 4"
    connector = _connector(adapter)

    with pytest.raises(UEAConnectionError):
        connector.synchronize()

    assert adapter.connect_calls == 0
    assert adapter.acquire_calls == 0
