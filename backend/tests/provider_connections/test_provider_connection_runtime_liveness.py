from __future__ import annotations

from types import SimpleNamespace

from app.services.provider_connections.service import ProviderConnectionsService


def _service_with_runtime(*, connected: bool):
    service = object.__new__(ProviderConnectionsService)
    events = []
    connection = SimpleNamespace(
        id="41:MetaTrader 5:Demo",
        workspace_id=41,
        provider="MetaTrader 5",
    )

    class FakeProvider:
        def is_connected(self):
            events.append("probe")
            return connected

        def connect(self):
            events.append("connect")

    runtime = SimpleNamespace(provider=FakeProvider(), connection=connection)

    class FakeRegistry:
        def exists(self, connection_id):
            return connection_id == connection.id

        def get(self, connection_id):
            assert connection_id == connection.id
            return runtime

    class FakePersistence:
        def workspace_connections(self, workspace_id):
            assert workspace_id == 41
            return [connection]

    service.registry = FakeRegistry()
    service.persistence = FakePersistence()
    service._repair_provider_source_context_if_missing = lambda *_args, **_kwargs: True
    service._is_ctrader_provider = lambda _provider: False
    return service, runtime, events, connection


def test_desktop_connection_reload_invokes_callable_liveness_probe_before_reconnect():
    service, runtime, events, connection = _service_with_runtime(connected=False)

    resolved = service._load_connection(
        workspace_id=41,
        connection_id=connection.id,
        connect=True,
    )

    assert resolved is runtime
    assert events == ["probe", "connect"]


def test_desktop_connection_reload_does_not_reconnect_when_callable_probe_is_live():
    service, runtime, events, connection = _service_with_runtime(connected=True)

    resolved = service._load_connection(
        workspace_id=41,
        connection_id=connection.id,
        connect=True,
    )

    assert resolved is runtime
    assert events == ["probe"]


class _SyncFakeAdapter:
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


def _sync_connector(adapter):
    from app.services.evidence_acquisition.desktop_trading_engine.desktop_connector import (
        DesktopConnector,
    )

    connector = DesktopConnector(
        adapter=adapter,
        translator=object(),
        configuration=object(),
    )
    connector.pipeline.run = lambda payload: {"package": payload}
    return connector


def test_mt5_synchronize_reconnects_once_after_stale_liveness_probe():
    adapter = _SyncFakeAdapter(connected=False)
    connector = _sync_connector(adapter)

    result = connector.synchronize()

    assert adapter.connect_calls == 1
    assert adapter.acquire_calls == 1
    assert result == {"package": {"account": "fixture"}}


def test_mt5_synchronize_does_not_reconnect_when_session_is_live():
    adapter = _SyncFakeAdapter(connected=True)
    connector = _sync_connector(adapter)

    result = connector.synchronize()

    assert adapter.connect_calls == 0
    assert adapter.acquire_calls == 1
    assert result == {"package": {"account": "fixture"}}


def test_mt5_synchronize_attempts_at_most_one_reconnect():
    from app.services.evidence_acquisition.desktop_trading_engine.exceptions import (
        ConnectionError as UEAConnectionError,
    )
    import pytest

    adapter = _SyncFakeAdapter(connected=False, reconnect_succeeds=False)
    connector = _sync_connector(adapter)

    with pytest.raises(UEAConnectionError):
        connector.synchronize()

    assert adapter.connect_calls == 1
    assert adapter.acquire_calls == 0


def test_non_mt5_synchronize_keeps_base_connection_failure_behavior():
    from app.services.evidence_acquisition.desktop_trading_engine.exceptions import (
        ConnectionError as UEAConnectionError,
    )
    import pytest

    adapter = _SyncFakeAdapter(connected=False)
    adapter.provider_name = "MetaTrader 4"
    connector = _sync_connector(adapter)

    with pytest.raises(UEAConnectionError):
        connector.synchronize()

    assert adapter.connect_calls == 0
    assert adapter.acquire_calls == 0
