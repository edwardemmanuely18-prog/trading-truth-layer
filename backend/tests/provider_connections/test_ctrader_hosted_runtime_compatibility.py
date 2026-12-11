from __future__ import annotations

import builtins

import pytest

from app.services.evidence_acquisition.desktop_trading_engine.adapters import ctrader_adapter
from app.services.provider_connections import service as service_module
from app.services.provider_connections.models import (
    ConnectionEnvironment,
    ConnectionHealth,
    ConnectionStatus,
    ProviderConnection,
)
from app.services.provider_connections.persistence.memory import MemoryConnectionPersistence
from app.services.provider_connections.registry import ConnectionRegistry
from app.services.provider_connections.service import ProviderConnectionsService


def _block_ctrader_sdk_import(monkeypatch: pytest.MonkeyPatch) -> None:
    original_import = builtins.__import__

    def import_without_ctrader(name, globalns=None, localns=None, fromlist=(), level=0):
        if name == "ctrader_open_api" or name.startswith("ctrader_open_api."):
            raise ModuleNotFoundError(
                "No module named 'ctrader_open_api'",
                name="ctrader_open_api",
            )
        return original_import(name, globalns, localns, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", import_without_ctrader)


def _active_ctrader_connection() -> ProviderConnection:
    return ProviderConnection(
        id="ctrader-hosted-runtime-test",
        workspace_id=41,
        connection_name="cTrader demo account",
        provider="cTrader",
        engine="desktop_trading_engine",
        environment=ConnectionEnvironment.DEMO,
        configuration={
            "provider_source_context_id": "psc-existing",
            "ctrader_account": {"ctid_trader_account_id": "12345678"},
            "ctrader_oauth_authorization": {"status": "ACTIVE"},
            service_module.CTRADER_OAUTH_VAULT_KEY: {
                "status": "ACTIVE",
                "expires_at": "2099-12-31T00:00:00+00:00",
                "ciphertext": "test-envelope-only",
            },
        },
        status=ConnectionStatus.DISCONNECTED,
        health=ConnectionHealth.UNKNOWN,
        verified=False,
        connected=False,
    )


def test_ctrader_adapter_preserves_read_state_without_sdk_and_fails_closed(monkeypatch):
    _block_ctrader_sdk_import(monkeypatch)

    adapter = ctrader_adapter.CTraderAdapter.from_connection_config(
        credentials={
            "client_id": "test-client-id",
            "client_secret": "test-client-secret",
            "access_token": "test-access-token",
            "refresh_token": "test-refresh-token",
            "account_id": "12345678",
        },
        environment="demo",
    )

    assert adapter.provider_name == "cTrader"
    assert adapter.provider_version == "unavailable"
    assert adapter.is_connected() is False
    adapter.disconnect()

    with pytest.raises(ctrader_adapter.CTraderSdkUnavailableError, match="ctrader-open-api"):
        adapter.connect()
    with pytest.raises(ctrader_adapter.CTraderSdkUnavailableError, match="ctrader-open-api"):
        adapter.get_verification_snapshot()
    with pytest.raises(ctrader_adapter.CTraderSdkUnavailableError, match="ctrader-open-api"):
        adapter.acquire()


def test_provider_connection_read_paths_hydrate_active_ctrader_without_sdk(monkeypatch):
    _block_ctrader_sdk_import(monkeypatch)
    monkeypatch.setattr(
        service_module,
        "open_ctrader_token_bundle",
        lambda **_kwargs: {
            "access_token": "test-access-token",
            "refresh_token": "test-refresh-token",
        },
    )

    persistence = MemoryConnectionPersistence()
    connection = _active_ctrader_connection()
    persistence.save(connection)
    registry = ConnectionRegistry()
    service = ProviderConnectionsService(registry=registry, persistence=persistence)

    def encryption_key() -> str:
        return "test-encryption-key"

    def application_credentials() -> tuple[str, str]:
        return "test-client-id", "test-client-secret"

    service._ctrader_token_encryption_key = encryption_key
    service._ctrader_application_credentials = application_credentials

    rows = service.connections(41)
    assert len(rows) == 1
    assert rows[0]["provider"] == "cTrader"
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

    runtime = registry.get(connection.id)
    assert runtime.provider.connected is False

    with pytest.raises(ctrader_adapter.CTraderSdkUnavailableError, match="ctrader-open-api"):
        service._load_workspace_connections(41, connect=True)