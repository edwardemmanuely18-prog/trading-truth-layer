from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.services.evidence_acquisition.desktop_trading_engine.adapters import mt5_adapter
from app.services.provider_connections.models import (
    ConnectionEnvironment,
    ConnectionHealth,
    ConnectionStatus,
    ProviderConnection,
)
from app.services.provider_connections.persistence.memory import MemoryConnectionPersistence
from app.services.provider_connections.registry import ConnectionRegistry
from app.services.provider_connections.service import ProviderConnectionsService


def _mt5_connection() -> ProviderConnection:
    return ProviderConnection(
        id="mt5-hosted-runtime-test",
        workspace_id=41,
        connection_name="MT5 desktop account",
        provider="MetaTrader 5",
        engine="desktop_trading_engine",
        environment=ConnectionEnvironment.LIVE,
        configuration={"provider_source_context_id": "psc-existing"},
        status=ConnectionStatus.DISCONNECTED,
        health=ConnectionHealth.UNKNOWN,
        verified=False,
        connected=False,
    )


def test_provider_connection_read_paths_hydrate_without_native_mt5(monkeypatch):
    monkeypatch.setattr(mt5_adapter, "mt5", None)

    persistence = MemoryConnectionPersistence()
    persistence.save(_mt5_connection())
    registry = ConnectionRegistry()
    service = ProviderConnectionsService(
        registry=registry,
        persistence=persistence,
    )

    rows = service.connections(41)
    assert len(rows) == 1
    assert rows[0]["provider"] == "MetaTrader 5"
    assert rows[0]["connected"] is False

    assert service.activity(41) == {
        "total": 1,
        "connected": 0,
        "disconnected": 1,
        "failed": 0,
        "synchronizing": 0,
    }

    overview = service.overview(41)
    assert overview.summary["configured_connections"] == 1
    assert overview.summary["healthy_connections"] == 0
    assert overview.engines["desktop"].configured_connections == 1

    runtime = registry.get("mt5-hosted-runtime-test")
    assert runtime.provider.connected is False

    # Explicit operational use still fails closed with the supported-platform
    # message. The read-only list/overview hydration must not initialize MT5.
    with pytest.raises(RuntimeError, match="MetaTrader 5 desktop integration is unavailable"):
        service._load_workspace_connections(41, connect=True)


def test_mt5_adapter_defers_unavailable_runtime_error_until_operation(monkeypatch):
    monkeypatch.setattr(mt5_adapter, "mt5", None)

    adapter = mt5_adapter.MT5Adapter(
        login=123456,
        password="not-used-in-this-test",
        server="test-server",
    )

    assert adapter.provider_name == "MetaTrader 5"
    assert adapter.provider_version == "unavailable"
    assert adapter.is_connected() is False
    adapter.disconnect()  # Cleanup is harmless when the native runtime is absent.

    with pytest.raises(RuntimeError, match="MetaTrader 5 desktop integration is unavailable"):
        adapter.connect()

    with pytest.raises(RuntimeError, match="MetaTrader 5 desktop integration is unavailable"):
        adapter.get_verification_snapshot()

    with pytest.raises(RuntimeError, match="MetaTrader 5 desktop integration is unavailable"):
        adapter.acquire()

    with pytest.raises(RuntimeError, match="MetaTrader 5 desktop integration is unavailable"):
        adapter.acquire_scoped_deals(
            account_id="123456",
            start_time=datetime(2025, 1, 1, tzinfo=UTC),
            end_time=datetime(2025, 1, 2, tzinfo=UTC),
        )