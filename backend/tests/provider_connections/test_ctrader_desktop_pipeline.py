from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
    CTraderAdapter,
    _CTraderOpenApiClient,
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
from app.services.universal_evidence_adapter.synchronization.provenance_builder import (
    ProvenanceBuilder,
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
    EvidenceSynchronizer,
)
from app.services.evidence_registry_v2.persistence.database import (
    DatabaseEvidenceRegistryPersistence,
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
    assert package.account.account_name == "Primary Demo"
    assert package.account.currency == "USD"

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

    # cTrader DEAL is the provider-native fill surface. It contributes the
    # approved EXECUTION semantic without creating a duplicate EXECUTION row.
    # Its raw entry_price/executed_at and native position relationship must
    # satisfy the shared desktop completeness contract.
    deal_raw = next(item for item in raw_evidence if item.evidence_type.value == "DEAL")
    assert deal_raw.provider_ids.position_id == "position-1"
    deal_completeness = ProvenanceBuilder.assess_completeness(deal_raw)
    assert deal_completeness.missing_required_fields == ()
    assert deal_completeness.required_missing == 0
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
    account_canonical = next(
        item for item in consumer.records
        if item.evidence_type.value == "ACCOUNT"
    )
    assert account_canonical.provider.account_currency == "USD"
    assert account_canonical.provider.broker_account_name == "Primary Demo"
    assert account_canonical.metadata.get("account_currency") == "USD"

    connector.disconnect()
    assert client.disconnected is True
    assert client.connected is False






def test_ctrader_asset_catalog_resolves_deposit_currency_once_per_client():
    class AssetListRequest:
        ctidTraderAccountId = None

    native = _CTraderOpenApiClient.__new__(_CTraderOpenApiClient)
    native.ProtoOAAssetListReq = AssetListRequest
    native._selected_account = {"account_id": "48298956"}
    native._asset_catalog_account_id = None
    native._asset_catalog_loaded = False
    native._asset_names_by_id = {}
    sent_requests = []

    def send(request):
        sent_requests.append(request)
        return SimpleNamespace(
            asset=[
                SimpleNamespace(assetId=1, name="USD"),
                SimpleNamespace(assetId=2, name="EUR"),
            ]
        )

    native._send = send

    assert native._resolve_deposit_currency(2) == "EUR"
    assert native._resolve_deposit_currency("2") == "EUR"
    assert native._resolve_deposit_currency(None) is None
    assert len(sent_requests) == 1
    assert sent_requests[0].ctidTraderAccountId == 48298956

    # Rebinding the same client to another account must refresh the
    # account-scoped asset catalogue rather than reusing the prior map.
    native._selected_account = {"account_id": "5882506"}
    assert native._resolve_deposit_currency(2) == "EUR"
    assert len(sent_requests) == 2
    assert sent_requests[1].ctidTraderAccountId == 5882506


def test_ctrader_account_name_is_not_fabricated_from_trader_login():
    class TraderRequest:
        ctidTraderAccountId = None

    native = _CTraderOpenApiClient.__new__(_CTraderOpenApiClient)
    native.ProtoOATraderReq = TraderRequest
    native._selected_account = {
        "account_id": "48298956",
        "trader_login": "48298956",
        "account_name": None,
    }
    native._send = lambda _request: SimpleNamespace(
        trader=SimpleNamespace(
            ctidTraderAccountId=48298956,
            moneyDigits=2,
            balance=12345,
            depositAssetId=2,
            accountType="HEDGED",
        )
    )
    native._resolve_deposit_currency = lambda asset_id: (
        "EUR" if asset_id == 2 else None
    )

    account = native.account()

    assert account["currency"] == "EUR"
    assert account["balance"] == 123.45
    assert account["account_name"] is None

    # When the provider explicitly supplies a name, retain it. The numeric
    # login remains a separate identity field and is never the display name.
    native._selected_account["account_name"] = "Provider supplied account name"
    account_with_name = native.account()
    assert account_with_name["account_name"] == "Provider supplied account name"
    assert account_with_name["trader_login"] == "48298956"


def test_registry_account_metadata_enrichment_updates_only_missing_values():
    unchanged_hash = "preserved-evidence-fingerprint"
    unchanged_registered_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    missing_fields = SimpleNamespace(
        workspace_id=41,
        provider_name="cTrader",
        broker_account_id="5882506",
        account_currency=None,
        broker_account_name=None,
        metadata_payload={"origin": "ACQUISITION"},
        canonical_payload={"provider": {"provider_name": "cTrader"}},
        provenance_payload={"evidence_hash": unchanged_hash},
        evidence_hash=unchanged_hash,
        registered_at=unchanged_registered_at,
    )
    existing_values = SimpleNamespace(
        workspace_id=41,
        provider_name="cTrader",
        broker_account_id="5882506",
        account_currency="GBP",
        broker_account_name="Existing Name",
        metadata_payload={},
        canonical_payload={"provider": {"account_currency": "GBP"}},
        provenance_payload={},
        evidence_hash="second-fingerprint",
        registered_at=unchanged_registered_at,
    )

    class FakeQuery:
        def filter(self, *_conditions):
            return self

        def all(self):
            return [missing_fields, existing_values]

    class FakeSession:
        committed = False

        def query(self, _model):
            return FakeQuery()

        def commit(self):
            self.committed = True

        def rollback(self):
            raise AssertionError("unexpected rollback")

        def close(self):
            pass

    fake_session = FakeSession()
    persistence = DatabaseEvidenceRegistryPersistence(
        session_factory=lambda: fake_session
    )

    updated_count = persistence.enrich_provider_account_metadata(
        workspace_id=41,
        provider_name="cTrader",
        broker_account_id="5882506",
        account_currency="USD",
        broker_account_name=None,
    )

    assert updated_count == 1
    assert fake_session.committed is True
    assert missing_fields.account_currency == "USD"
    assert missing_fields.metadata_payload["currency"] == "USD"
    assert missing_fields.canonical_payload["provider"]["account_currency"] == "USD"
    assert missing_fields.provenance_payload["account_currency"] == "USD"
    assert missing_fields.evidence_hash == unchanged_hash
    assert missing_fields.registered_at == unchanged_registered_at

    # Existing values are authoritative and are never overwritten by a later
    # provider snapshot that differs.
    assert existing_values.account_currency == "GBP"
    assert existing_values.broker_account_name == "Existing Name"


def test_sync_enriches_existing_registry_rows_even_when_batch_is_duplicate(monkeypatch):
    from app.services.evidence_registry_v2 import persistence as persistence_package

    import app.services.evidence_registry_v2.persistence.database as registry_database

    calls = []

    def enrich(**kwargs):
        calls.append(kwargs)
        return 2

    monkeypatch.setattr(
        registry_database.database_evidence_registry_persistence,
        "enrich_provider_account_metadata",
        enrich,
        raising=False,
    )

    evidence = SimpleNamespace(
        metadata=SimpleNamespace(
            workspace=SimpleNamespace(workspace_id=41),
            provider=SimpleNamespace(provider_name="cTrader"),
            account=SimpleNamespace(
                broker_account_id="5882506",
                account_currency="USD",
                broker_account_name=None,
            ),
        )
    )
    duplicate_evidence = SimpleNamespace(
        metadata=SimpleNamespace(
            workspace=SimpleNamespace(workspace_id=41),
            provider=SimpleNamespace(provider_name="cTrader"),
            account=SimpleNamespace(
                broker_account_id="5882506",
                account_currency="USD",
                broker_account_name=None,
            ),
        )
    )

    synchronizer = EvidenceSynchronizer.__new__(EvidenceSynchronizer)
    count = synchronizer._enrich_existing_provider_account_metadata(
        [evidence, duplicate_evidence]
    )

    assert count == 2
    assert calls == [{
        "workspace_id": 41,
        "provider_name": "cTrader",
        "broker_account_id": "5882506",
        "account_currency": "USD",
        "broker_account_name": None,
    }]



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

def test_ctrader_native_order_surface_merges_historical_and_reconcile_rows_once_per_sync():
    class ReconcileRequest:
        ctidTraderAccountId = None

    class OrderListRequest:
        ctidTraderAccountId = None
        fromTimestamp = None
        toTimestamp = None

    class DealListRequest:
        ctidTraderAccountId = None
        fromTimestamp = None
        toTimestamp = None
        maxRows = None

    def provider_order(order_id, *, status, executed_native):
        return SimpleNamespace(
            orderId=order_id,
            clientOrderId=f"client-{order_id}",
            orderType="MARKET",
            orderStatus=status,
            timeInForce="GOOD_TILL_CANCEL",
            executedVolume=executed_native,
            limitPrice=None,
            stopPrice=None,
            utcLastUpdateTimestamp=1_798_000_000_000,
            tradeData=SimpleNamespace(
                symbolId=1,
                symbol=None,
                tradeSide=1,
                volume=10_000_000,
                openTimestamp=1_798_000_000_000,
                stopLoss=None,
                takeProfit=None,
                comment=None,
            ),
        )

    historical_order_1 = provider_order(
        101, status="FILLED", executed_native=10_000_000
    )
    historical_order_2 = provider_order(
        202, status="CANCELLED", executed_native=0
    )
    current_order_1 = provider_order(
        101, status="PARTIALLY_FILLED", executed_native=4_000_000
    )

    native = _CTraderOpenApiClient.__new__(_CTraderOpenApiClient)
    native.ProtoOAReconcileReq = ReconcileRequest
    native.ProtoOAOrderListReq = OrderListRequest
    native.ProtoOADealListReq = DealListRequest
    native._selected_account = {"account_id": "48298956"}
    native._history_orders_cache = None
    native._history_query_bounds_cache = None
    native._history_deals_cache = None
    native._history_deal_query_bounds_cache = None
    native._historical_query_max_windows = 256
    native._historical_request_min_interval_seconds = 0
    native._symbol_name = lambda symbol_id: "EURUSD" if symbol_id == 1 else None

    history_calls = []
    reconcile_calls = []

    def send(request):
        if isinstance(request, ReconcileRequest):
            reconcile_calls.append(request)
            return SimpleNamespace(position=[], order=[current_order_1])
        if isinstance(request, OrderListRequest):
            history_calls.append(request)
            return SimpleNamespace(order=[historical_order_1, historical_order_2], hasMore=False)
        if isinstance(request, DealListRequest):
            return SimpleNamespace(deal=[], hasMore=False)
        raise AssertionError(f"Unexpected cTrader request: {type(request).__name__}")

    native._send = send

    orders = native.orders()
    by_id = {item["order_id"]: item for item in orders}

    assert set(by_id) == {"101", "202"}
    assert by_id["101"]["status"] == "PARTIALLY_FILLED"
    assert by_id["101"]["order_observation_source"] == "CURRENT_RECONCILE"
    assert by_id["101"]["volume_initial"] == 100_000.0
    assert by_id["101"]["volume_executed"] == 40_000.0
    assert by_id["101"]["volume_current"] == 60_000.0
    assert by_id["202"]["status"] == "CANCELLED"
    assert by_id["202"]["order_observation_source"] == "HISTORICAL_ORDER_LIST"
    assert len(history_calls) == 1

    history = native.history()
    assert history["records"] == [historical_order_1, historical_order_2]
    assert history["query_interval_basis"] == "PROVIDER_QUERY_INTERVAL"
    assert history["source_collection_completeness"]["ORDER"]["query_complete"] is True
    assert history["source_collection_completeness"]["DEAL"]["query_complete"] is True
    assert len(history_calls) == 1
    assert len(reconcile_calls) == 1

    # A new synchronization cycle must retrieve a fresh provider archive.
    native.begin_acquisition()
    native.orders()
    assert len(history_calls) == 2
    assert len(reconcile_calls) == 2


def test_ctrader_native_order_history_cache_does_not_duplicate_current_order_ids():
    class ReconcileRequest:
        ctidTraderAccountId = None

    class OrderListRequest:
        ctidTraderAccountId = None
        fromTimestamp = None
        toTimestamp = None

    historical = SimpleNamespace(orderId=1)
    current = SimpleNamespace(orderId=1)
    native = _CTraderOpenApiClient.__new__(_CTraderOpenApiClient)
    native.ProtoOAReconcileReq = ReconcileRequest
    native.ProtoOAOrderListReq = OrderListRequest
    native._selected_account = {"account_id": "48298956"}
    native._history_orders_cache = None
    native._history_query_bounds_cache = None
    native._symbol_name = lambda _symbol_id: None

    def send(request):
        if isinstance(request, ReconcileRequest):
            return SimpleNamespace(position=[], order=[current])
        if isinstance(request, OrderListRequest):
            return SimpleNamespace(order=[historical])
        raise AssertionError(f"Unexpected cTrader request: {type(request).__name__}")

    native._send = send
    native._order_record = lambda order, *, observation_source: {
        "order_id": str(order.orderId),
        "observation_source": observation_source,
    }

    orders = native.orders()
    assert orders == [{"order_id": "1", "observation_source": "CURRENT_RECONCILE"}]


def test_ctrader_historical_records_split_has_more_windows_and_deduplicate_native_ids():
    class HistoricalRequest:
        ctidTraderAccountId = None
        fromTimestamp = None
        toTimestamp = None
        maxRows = None

    native = _CTraderOpenApiClient.__new__(_CTraderOpenApiClient)
    native._selected_account = {"account_id": "48298956"}
    native._historical_query_max_windows = 32
    native._historical_request_min_interval_seconds = 0
    native._historical_request_lock = __import__("threading").RLock()
    native._last_historical_request_monotonic = None

    calls = []

    def send_historical(request):
        calls.append((request.fromTimestamp, request.toTimestamp))
        if request.fromTimestamp == 0 and request.toTimestamp == 3:
            return SimpleNamespace(
                deal=[SimpleNamespace(dealId=999, marker="truncated-parent")],
                hasMore=True,
            )
        if request.fromTimestamp == 0 and request.toTimestamp == 1:
            return SimpleNamespace(
                deal=[SimpleNamespace(dealId=1, marker="left-1")],
                hasMore=False,
            )
        if request.fromTimestamp == 2 and request.toTimestamp == 3:
            return SimpleNamespace(
                deal=[
                    SimpleNamespace(dealId=1, marker="duplicate-latest"),
                    SimpleNamespace(dealId=2, marker="right-2"),
                ],
                hasMore=False,
            )
        raise AssertionError(f"Unexpected range {(request.fromTimestamp, request.toTimestamp)}")

    native._send_historical_request = send_historical
    records, bounds = native._fetch_partitioned_historical_records(
        request_type=HistoricalRequest,
        response_field="deal",
        identifier_field="dealId",
        from_timestamp=0,
        to_timestamp=3,
        max_rows=1000,
    )

    assert calls == [(0, 3), (0, 1), (2, 3)]
    assert {record.dealId for record in records} == {1, 2}
    assert next(record for record in records if record.dealId == 1).marker == "duplicate-latest"
    assert bounds["query_complete"] is True
    assert bounds["query_window_count"] == 3
    assert bounds["query_chunk_limit"] == 1000


def test_ctrader_historical_records_fail_closed_when_one_millisecond_is_still_truncated():
    class HistoricalRequest:
        ctidTraderAccountId = None
        fromTimestamp = None
        toTimestamp = None

    native = _CTraderOpenApiClient.__new__(_CTraderOpenApiClient)
    native._selected_account = {"account_id": "48298956"}
    native._historical_query_max_windows = 8
    native._historical_request_min_interval_seconds = 0
    native._send_historical_request = lambda _request: SimpleNamespace(
        deal=[SimpleNamespace(dealId=1)],
        hasMore=True,
    )

    import pytest

    with pytest.raises(RuntimeError, match="No partial historical collection was returned"):
        native._fetch_partitioned_historical_records(
            request_type=HistoricalRequest,
            response_field="deal",
            identifier_field="dealId",
            from_timestamp=10,
            to_timestamp=10,
        )


def test_ctrader_historical_records_fail_closed_when_query_window_budget_is_exhausted():
    class HistoricalRequest:
        ctidTraderAccountId = None
        fromTimestamp = None
        toTimestamp = None

    native = _CTraderOpenApiClient.__new__(_CTraderOpenApiClient)
    native._selected_account = {"account_id": "48298956"}
    native._historical_query_max_windows = 1
    native._send_historical_request = lambda _request: SimpleNamespace(
        deal=[SimpleNamespace(dealId=1)],
        hasMore=True,
    )

    import pytest

    with pytest.raises(RuntimeError, match="after 1 query windows"):
        native._fetch_partitioned_historical_records(
            request_type=HistoricalRequest,
            response_field="deal",
            identifier_field="dealId",
            from_timestamp=0,
            to_timestamp=3,
        )

def test_ctrader_empty_history_retains_collection_completeness_as_diagnostic():
    diagnostics = {
        "ORDER": {
            "query_complete": True,
            "query_window_count": 3,
            "query_interval_basis": "PROVIDER_QUERY_INTERVAL",
        },
        "DEAL": {
            "query_complete": True,
            "query_window_count": 5,
            "query_chunk_limit": 1000,
            "query_interval_basis": "PROVIDER_QUERY_INTERVAL",
        },
    }
    translated = DesktopTranslator()._translate_history(
        {
            "records": [],
            "query_from_time": datetime(2026, 1, 1, tzinfo=timezone.utc),
            "query_to_time": datetime(2027, 1, 2, tzinfo=timezone.utc),
            "query_interval_basis": "PROVIDER_QUERY_INTERVAL",
            "source_collection_completeness": diagnostics,
        }
    )

    assert translated is not None
    assert translated.history_status == "synchronized"
    assert translated.from_time is None
    assert translated.to_time is None
    assert translated.period_basis is None
    assert translated.summary["source_collection_completeness"] == diagnostics
    assert translated.query_interval_basis == "PROVIDER_QUERY_INTERVAL"
