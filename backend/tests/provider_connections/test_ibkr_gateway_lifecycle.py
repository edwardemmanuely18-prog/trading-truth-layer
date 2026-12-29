from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.evidence_acquisition.gateway_engine.models import GatewayType
from app.services.provider_connections import service as provider_service_module
from app.services.provider_connections.service import ProviderConnectionsService


def _service() -> ProviderConnectionsService:
    return object.__new__(ProviderConnectionsService)


class FakeIBKRAdapter:
    provider_name = "interactive_brokers"
    gateway_type = GatewayType.IBKR_GATEWAY
    provider_version = "test"

    def __init__(self, accounts=None, error=None):
        self.is_connected = True
        self.accounts = list(accounts or [])
        self.error = error
        self.discovery_calls = 0

    def discover_accounts(self):
        self.discovery_calls += 1
        if self.error:
            raise self.error
        return list(self.accounts)

    def diagnostics(self):
        return {"health": {"connected": self.is_connected}}

    def health(self):
        return {"connected": self.is_connected}


class FakeGatewayConnector:
    def __init__(self, adapter):
        self.adapter = adapter
        self.disconnected = False

    def initialize(self):
        return None

    def connect(self):
        return None

    def disconnect(self):
        self.disconnected = True
        self.adapter.is_connected = False


def test_ibkr_gateway_test_requires_managed_account_discovery(monkeypatch):
    service = _service()
    adapter = FakeIBKRAdapter(["DU123456"])
    connector = FakeGatewayConnector(adapter)
    monkeypatch.setattr(service, "_build_gateway_connector", lambda **_kwargs: connector)

    result = service.test_gateway_connection(
        workspace_id=7,
        provider="interactive_brokers",
        connection_name="IBKR Paper",
        environment="demo",
        synchronization_profile="institutional",
        evidence_categories=["accounts", "balances", "positions", "orders", "executions"],
        credentials={"host": "192.0.2.10", "port": 4002, "client_id": 12},
    )

    assert result["success"] is True
    assert result["discovery"]["verified"] is True
    assert result["discovery"]["verification_scope"] == "provider_account_discovery"
    assert result["discovery"]["account_ids"] == ["DU123456"]
    assert result["discovery"]["account_count"] == 1
    assert result["synchronization"]["not_attempted"] is True
    assert adapter.discovery_calls == 1
    assert connector.disconnected is True


@pytest.mark.parametrize(
    "adapter",
    [
        FakeIBKRAdapter([]),
        FakeIBKRAdapter(error=TimeoutError("managed-account callback timed out")),
    ],
)
def test_ibkr_gateway_test_fails_closed_without_discovered_accounts(monkeypatch, adapter):
    service = _service()
    connector = FakeGatewayConnector(adapter)
    monkeypatch.setattr(service, "_build_gateway_connector", lambda **_kwargs: connector)

    result = service.test_gateway_connection(
        workspace_id=7,
        provider="IBKR",
        connection_name="IBKR Paper",
        environment="demo",
        synchronization_profile="institutional",
        evidence_categories=["accounts", "positions"],
        credentials={"host": "192.0.2.10", "port": 4002, "client_id": 12},
    )

    assert result["success"] is False
    assert result["discovery"]["verified"] is False
    assert result["discovery"]["account_count"] == 0
    assert result["synchronization"]["not_attempted"] is True
    assert connector.disconnected is True


def _verification_runtime(adapter):
    connection = SimpleNamespace(
        provider="interactive_brokers",
        connected=True,
        verified=False,
        status=provider_service_module.ConnectionStatus.CONNECTING,
        health=provider_service_module.ConnectionHealth.UNKNOWN,
        updated_at=None,
        id="7:interactive_brokers:IBKR Paper",
        workspace_id=7,
    )
    provider = SimpleNamespace(
        connector=SimpleNamespace(adapter=adapter),
        provider_name="interactive_brokers",
        gateway_type=GatewayType.IBKR_GATEWAY,
        health=lambda: {"connected": True},
        diagnostics=lambda: {"ibkr": {"connected": True}},
    )
    return SimpleNamespace(connection=connection, provider=provider), connection


def test_persisted_ibkr_gateway_verify_requires_managed_accounts(monkeypatch):
    service = _service()
    adapter = FakeIBKRAdapter(["DU123456", "DU987654"])
    runtime, connection = _verification_runtime(adapter)

    service._load_connection = lambda **_kwargs: runtime
    service._gateway_connection_state = lambda _runtime: (True, "connected")
    service._persist_gateway_runtime_credentials = lambda *_args: None
    service.persistence = SimpleNamespace(update=lambda _connection: None)

    result = service.verify_gateway_connection(
        workspace_id=7,
        connection_id=connection.id,
    )

    assert result["successful"] is True
    assert result["verified"] is True
    assert result["verification_scope"] == "provider_account_discovery"
    assert result["account_ids"] == ["DU123456", "DU987654"]
    assert result["account_count"] == 2
    assert connection.status == provider_service_module.ConnectionStatus.CONNECTED
    assert connection.health == provider_service_module.ConnectionHealth.HEALTHY
    assert connection.verified is True


def test_persisted_ibkr_gateway_verify_marks_callback_timeout_unverified(monkeypatch):
    service = _service()
    adapter = FakeIBKRAdapter(error=TimeoutError("managed-account callback timed out"))
    runtime, connection = _verification_runtime(adapter)

    service._load_connection = lambda **_kwargs: runtime
    service._gateway_connection_state = lambda _runtime: (True, "connected")
    service._persist_gateway_runtime_credentials = lambda *_args: None
    service.persistence = SimpleNamespace(update=lambda _connection: None)

    result = service.verify_gateway_connection(
        workspace_id=7,
        connection_id=connection.id,
    )

    assert result["successful"] is False
    assert result["verified"] is False
    assert result["connected"] is False
    assert result["account_count"] == 0
    assert "timed out" in result["verification_error"]
    assert connection.status == provider_service_module.ConnectionStatus.DISCONNECTED
    assert connection.health == provider_service_module.ConnectionHealth.ERROR
    assert connection.verified is False
