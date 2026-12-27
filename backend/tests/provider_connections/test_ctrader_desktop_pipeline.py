from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
    CTraderAdapter,
)
from app.services.evidence_acquisition.desktop_trading_engine.connectors import (
    ConnectorConfiguration,
)
from app.services.evidence_acquisition.desktop_trading_engine.desktop_connector import (
    DesktopConnector,
)
from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import (
    DesktopPackageRawEvidenceAdapter,
)
from app.services.evidence_acquisition.desktop_trading_engine.synchronizer import (
    DesktopSynchronizer,
)
from app.services.evidence_acquisition.desktop_trading_engine.translators import (
    DesktopTranslator,
)
from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    SynchronizationStatus,
    UniversalEvidenceSynchronizer,
)
from app.services.provider_connections.models import (
    ConnectionEnvironment,
    ConnectionHealth,
    ConnectionStatus,
    ProviderConnection,
    RuntimeConnection,
)
from app.services.provider_connections.service import ProviderConnectionsService
import app.services.provider_connections.service as provider_connections_service_module
from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    SynchronizationMetrics,
)


class FakeCTraderClient:
    """Deterministic provider boundary for the real cTrader desktop adapter."""

    version = "fake-ctrader-open-api/1"

    def __init__(self) -> None:
        self.connected = False
        self.disconnected = False
        self.observed_symbol_ids: list[int] | None = None

    def connect(self) -> None:
        self.connected = True

    def disconnect(self) -> None:
        self.disconnected = True
        self.connected = False

    def is_connected(self) -> bool:
        return self.connected

    def terminal(self) -> dict:
        return {
            "name": "cTrader Open API",
            "version": self.version,
            "environment": "demo",
            "connected": self.connected,
            "host": "demo.ctraderapi.com",
        }

    def user(self) -> dict:
        return {"user_id": "ctid-user-1", "account_id": "5882506"}

    def broker(self) -> dict:
        return {"name": "Example Demo Broker", "broker_title_short": "Example"}

    def server(self) -> dict:
        return {"name": "demo.ctraderapi.com", "environment": "demo"}

    def account(self) -> dict:
        return {
            "broker_account_id": "5882506",
            "account_id": "5882506",
            "ctid_trader_account_id": "5882506",
            "account_name": "Primary Demo",
            "currency": "USD",
            "leverage": 100,
            "balance": 1000.0,
        }

    def financial(self) -> dict:
        return {
            "balance": 1000.0,
            "equity": 1010.0,
            "margin": 50.0,
            "buying_power": 950.0,
            "unrealized_pnl": 10.0,
            "currency": "USD",
        }

    def symbols(self, symbol_ids: list[int] | None = None) -> list[dict]:
        self.observed_symbol_ids = list(symbol_ids or [])
        return [
            {
                "symbol_id": 1,
                "name": "EURUSD",
                "description": "Euro / US Dollar",
                "currency_base": "EUR",
                "currency_profit": "USD",
                "digits": 5,
                "point": 0.00001,
                "trade_contract_size": 100000.0,
            }
        ]

    def prices(self, symbol_ids: list[int] | None = None) -> list[dict]:
        return [
            {
                "symbol_id": 1,
                "name": "EURUSD",
                "bid": 1.1000,
                "ask": 1.1002,
                "time": datetime(2026, 12, 26, 19, 0, tzinfo=timezone.utc),
            }
        ]

    def orders(self) -> list[dict]:
        return [
            {
                "order_id": "order-1",
                "client_order_id": "client-order-1",
                "order_type": "MARKET",
                "side": "BUY",
                "status": "FILLED",
                "symbol_id": 1,
                "symbol": "EURUSD",
                "volume_initial": 100000.0,
                "volume_current": 100000.0,
                "price_open": 1.1,
                "time": datetime(2026, 12, 26, 18, 50, tzinfo=timezone.utc),
            },
            {
                "order_id": "order-2",
                "client_order_id": "client-order-2",
                "order_type": "MARKET",
                "side": "SELL",
                "status": "FILLED",
                "symbol_id": 1,
                "symbol": "EURUSD",
                "volume_initial": 100000.0,
                "volume_current": 100000.0,
                "price_open": 1.1002,
                "time": datetime(2026, 12, 26, 19, 10, tzinfo=timezone.utc),
            },
        ]

    def executions(self) -> list[dict]:
        return [
            {
                "execution_id": "execution-1",
                "order_id": "order-1",
                "position_id": "position-1",
                "execution_type": "FILL",
                "side": "BUY",
                "symbol_id": 1,
                "symbol": "EURUSD",
                "volume": 100000.0,
                "price": 1.1,
                "time": datetime(2026, 12, 26, 18, 50, tzinfo=timezone.utc),
            },
            {
                "execution_id": "execution-2",
                "order_id": "order-2",
                "position_id": "position-1",
                "execution_type": "FILL",
                "side": "SELL",
                "symbol_id": 1,
                "symbol": "EURUSD",
                "volume": 100000.0,
                "price": 1.1002,
                "time": datetime(2026, 12, 26, 19, 10, tzinfo=timezone.utc),
            },
        ]

    def deals(self) -> list[dict]:
        return [
            {
                "deal_id": "deal-1",
                "execution_id": "execution-1",
                "order_id": "order-1",
                "position_id": "position-1",
                "deal_type": "TRADE",
                "side": "BUY",
                "symbol_id": 1,
                "symbol": "EURUSD",
                "volume": 100000.0,
                "price": 1.1,
                "realized_pnl": 0.0,
                "time": datetime(2026, 12, 26, 18, 50, tzinfo=timezone.utc),
            },
            {
                "deal_id": "deal-2",
                "execution_id": "execution-2",
                "order_id": "order-2",
                "position_id": "position-1",
                "deal_type": "TRADE",
                "side": "SELL",
                "symbol_id": 1,
                "symbol": "EURUSD",
                "volume": 100000.0,
                "price": 1.1002,
                "realized_pnl": 20.0,
                "time": datetime(2026, 12, 26, 19, 10, tzinfo=timezone.utc),
            },
        ]

    def trades(self) -> list[dict]:
        # cTrader does not expose a distinct completed-trade collection;
        # the shared translator derives trades from the order/deal lifecycle.
        return []

    def positions(self) -> list[dict]:
        return [
            {
                "position_id": "position-1",
                "broker_position_id": "broker-position-1",
                "side": "BUY",
                "position_status": "OPEN",
                "symbol_id": 1,
                "symbol": "EURUSD",
                "volume": 100000.0,
                "open_price": 1.1,
                "current_price": 1.1001,
                "unrealized_pnl": 10.0,
                "time": datetime(2026, 12, 26, 18, 50, tzinfo=timezone.utc),
            }
        ]

    def history(self) -> list:
        return []

    def activity(self) -> list:
        return []


class CapturingConsumer:
    def __init__(self) -> None:
        self.records = []

    def consume(self, evidence) -> None:
        self.records.append(evidence)


def test_ctrader_adapter_completes_desktop_to_uea_pipeline_without_persisting():
    client = FakeCTraderClient()
    adapter = CTraderAdapter(
        client=client,
        client_id="test-client",
        client_secret="test-secret",
        access_token="test-access-token",
        refresh_token="test-refresh-token",
        account_id="5882506",
        environment="demo",
    )
    connector = DesktopConnector(
        adapter=adapter,
        translator=DesktopTranslator(),
        configuration=ConnectorConfiguration(
            provider="ctrader",
            settings={"environment": "demo"},
        ),
    )

    connector.connect()
    session = DesktopSynchronizer(connector).synchronize()

    assert session.successful is True
    assert session.package is not None
    package = session.package

    # Provider-native broker/server facts and the selected endpoint environment
    # must survive the normalizer and become canonical identity context.
    assert package.broker is not None
    assert package.broker.broker_name == "Example Demo Broker"
    assert package.server is not None
    assert package.server.server_name == "demo.ctraderapi.com"
    assert package.account is not None
    assert package.account.identity.account_state.value == "demo"

    # The adapter scopes market requests to the instruments actually observed
    # in orders, deals and positions rather than downloading a full catalog.
    assert client.observed_symbol_ids == [1]
    assert package.positions
    assert package.orders
    assert package.executions
    assert package.deals
    assert package.trades

    raw_evidence = DesktopPackageRawEvidenceAdapter().adapt(
        package,
        workspace_id=41,
        provider_source_context_id="psc-ctrader-certification",
    )
    assert raw_evidence
    assert all(item.metadata.workspace.workspace_id == 41 for item in raw_evidence)
    assert all(
        item.custom_fields.get("source_engine") == "DESKTOP_TRADING_ENGINE"
        for item in raw_evidence
    )
    assert all(
        item.custom_fields.get("provider_source_context_id")
        == "psc-ctrader-certification"
        for item in raw_evidence
    )

    # Exercise the real UEA registry -> provenance -> canonicalization ->
    # validation -> publication path. Persistence is deliberately disabled in
    # this deterministic certification test; live UI synchronization remains
    # the production acceptance step.
    uea = UniversalEvidenceSynchronizer()
    uea._is_duplicate = lambda *_args, **_kwargs: False
    consumer = CapturingConsumer()
    uea.publisher.register("ctrader-certification-test", consumer)

    results = [
        uea.synchronize_one(item, persist=False)
        for item in raw_evidence
    ]

    assert len(results) == len(raw_evidence)
    assert all(result.status == SynchronizationStatus.SUCCESS for result in results)
    assert all(not result.errors for result in results)
    assert all(len(result.registry_records) == 1 for result in results)
    assert all(len(result.provenance_records) == 1 for result in results)
    assert all(len(result.published) == 1 for result in results)
    assert len(consumer.records) == len(raw_evidence)

    connector.disconnect()
    assert client.disconnected is True
    assert client.connected is False



class FakeProviderConnectionPersistence:
    def __init__(self) -> None:
        self.updated = []

    def update(self, connection) -> None:
        self.updated.append(connection)


class FakeConnectedDesktopProvider:
    def is_connected(self) -> bool:
        return True


def _desktop_connection_runtime():
    connection = ProviderConnection(
        id="connection-ctrader-1",
        workspace_id=41,
        connection_name="cTrader Primary",
        provider="cTrader",
        engine="desktop_trading_engine",
        environment=ConnectionEnvironment.DEMO,
        configuration={
            "synchronization_profile": "complete_verification",
            "evidence_categories": ["account", "deals", "trades"],
        },
        status=ConnectionStatus.CONNECTED,
        health=ConnectionHealth.HEALTHY,
        verified=True,
        connected=True,
    )
    return RuntimeConnection(
        connection=connection,
        provider=FakeConnectedDesktopProvider(),
    )


def test_desktop_synchronization_persists_connection_statistics_after_uea_commit(monkeypatch):
    service = ProviderConnectionsService.__new__(ProviderConnectionsService)
    runtime = _desktop_connection_runtime()
    persistence = FakeProviderConnectionPersistence()
    service.persistence = persistence
    service._synchronization_sessions = {}
    service._provider_create_in_progress = set()
    service._load_connection = lambda **_kwargs: runtime
    service._ensure_provider_source_context = lambda _connection: "psc-ctrader-test"
    service._persist_gateway_runtime_credentials = lambda *_args: None

    metrics = SynchronizationMetrics(
        received=32,
        processed=32,
        registered=32,
        duplicates=0,
        failed=0,
    )
    expected_result = SimpleNamespace(
        metrics=metrics,
        succeeded=True,
        synchronization_id="uea-ctrader-sync-1",
    )

    class FakeOrchestrator:
        def synchronize_connection(self, **_kwargs):
            return expected_result

    monkeypatch.setattr(
        provider_connections_service_module,
        "provider_synchronization_orchestrator",
        FakeOrchestrator(),
    )

    result = service.synchronize_connection(
        workspace_id=41,
        connection_id=runtime.connection.id,
    )

    assert result is expected_result
    assert runtime.connection.statistics.synchronization_count == 1
    assert runtime.connection.statistics.successful_synchronizations == 1
    assert runtime.connection.statistics.failed_synchronizations == 0
    assert runtime.connection.statistics.evidence_packages == 1
    assert runtime.connection.statistics.last_synchronization is not None
    assert runtime.connection.status == ConnectionStatus.CONNECTED
    assert runtime.connection.health == ConnectionHealth.HEALTHY
    assert runtime.connection.connected is True
    assert len(persistence.updated) == 2  # running, then completed
    session = service._get_synchronization_session(runtime.connection.id, workspace_id=41)
    assert session is not None
    assert session["status"] == "completed"
    assert session.get("completed_at")


def test_desktop_synchronization_records_partial_uea_failure_as_warning(monkeypatch):
    service = ProviderConnectionsService.__new__(ProviderConnectionsService)
    runtime = _desktop_connection_runtime()
    persistence = FakeProviderConnectionPersistence()
    service.persistence = persistence
    service._synchronization_sessions = {}
    service._provider_create_in_progress = set()
    service._load_connection = lambda **_kwargs: runtime
    service._ensure_provider_source_context = lambda _connection: "psc-ctrader-test"
    service._persist_gateway_runtime_credentials = lambda *_args: None

    partial_result = SimpleNamespace(
        metrics=SynchronizationMetrics(
            received=32,
            processed=32,
            registered=31,
            duplicates=0,
            failed=1,
        ),
        succeeded=False,
    )

    class FakeOrchestrator:
        def synchronize_connection(self, **_kwargs):
            return partial_result

    monkeypatch.setattr(
        provider_connections_service_module,
        "provider_synchronization_orchestrator",
        FakeOrchestrator(),
    )

    service.synchronize_connection(
        workspace_id=41,
        connection_id=runtime.connection.id,
    )

    assert runtime.connection.statistics.synchronization_count == 1
    assert runtime.connection.statistics.successful_synchronizations == 0
    assert runtime.connection.statistics.failed_synchronizations == 1
    assert runtime.connection.statistics.evidence_packages == 1
    assert runtime.connection.status == ConnectionStatus.CONNECTED
    assert runtime.connection.health == ConnectionHealth.WARNING
    session = service._get_synchronization_session(runtime.connection.id, workspace_id=41)
    assert session is not None
    assert session["status"] == "completed_with_warnings"


def test_desktop_synchronization_records_provider_exception_as_failed_attempt(monkeypatch):
    service = ProviderConnectionsService.__new__(ProviderConnectionsService)
    runtime = _desktop_connection_runtime()
    persistence = FakeProviderConnectionPersistence()
    service.persistence = persistence
    service._synchronization_sessions = {}
    service._provider_create_in_progress = set()
    service._load_connection = lambda **_kwargs: runtime
    service._ensure_provider_source_context = lambda _connection: "psc-ctrader-test"
    service._persist_gateway_runtime_credentials = lambda *_args: None

    class FakeOrchestrator:
        def synchronize_connection(self, **_kwargs):
            raise RuntimeError("native provider acquisition failed")

    monkeypatch.setattr(
        provider_connections_service_module,
        "provider_synchronization_orchestrator",
        FakeOrchestrator(),
    )

    import pytest
    with pytest.raises(RuntimeError, match="native provider acquisition failed"):
        service.synchronize_connection(
            workspace_id=41,
            connection_id=runtime.connection.id,
        )

    assert runtime.connection.statistics.synchronization_count == 1
    assert runtime.connection.statistics.successful_synchronizations == 0
    assert runtime.connection.statistics.failed_synchronizations == 1
    assert runtime.connection.statistics.evidence_packages == 0
    assert runtime.connection.status == ConnectionStatus.CONNECTED
    assert runtime.connection.health == ConnectionHealth.WARNING
    session = service._get_synchronization_session(runtime.connection.id, workspace_id=41)
    assert session is not None
    assert session["status"] == "failed"
