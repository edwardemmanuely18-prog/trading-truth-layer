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
