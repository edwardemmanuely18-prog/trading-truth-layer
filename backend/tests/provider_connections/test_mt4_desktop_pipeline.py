from __future__ import annotations

from datetime import datetime, timezone

from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt4_adapter import MT4Adapter
from app.services.evidence_acquisition.desktop_trading_engine.connectors import ConnectorConfiguration
from app.services.evidence_acquisition.desktop_trading_engine.desktop_connector import DesktopConnector
from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import DesktopPackageRawEvidenceAdapter
from app.services.evidence_acquisition.desktop_trading_engine.synchronizer import DesktopSynchronizer
from app.services.evidence_acquisition.desktop_trading_engine.translators import DesktopTranslator
from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    SynchronizationStatus,
    UniversalEvidenceSynchronizer,
)


class FakeMT4Bridge:
    """Deterministic terminal boundary for the production MT4 adapter."""

    version = "fake-mt4-bridge/1"

    def __init__(self) -> None:
        self.connected = False
        self.disconnected = False

    def connect(self) -> None:
        self.connected = True

    def disconnect(self) -> None:
        self.disconnected = True
        self.connected = False

    def is_connected(self) -> bool:
        return self.connected

    def terminal(self) -> dict:
        return {"terminal_name": "MetaTrader 4", "platform_build": 1420, "timezone": "UTC"}

    def user(self) -> dict:
        return {"user_id": "mt4-user-1", "login": "177361979", "display_name": "Demo Trader"}

    def broker(self) -> dict:
        return {"broker_name": "MetaQuotes"}

    def server(self) -> dict:
        return {"server_name": "MetaQuotes-Demo", "server_timezone": "UTC"}

    def account(self) -> dict:
        return {
            "broker_account_id": "177361979",
            "account_name": "MT4 Demo Account",
            "account_type": "demo",
            "account_state": "demo",
            "currency": "USD",
            "leverage": 100,
            "trading_enabled": True,
            "read_only": False,
            "hedging_enabled": True,
        }

    def financial(self) -> dict:
        return {"balance": 500.0, "equity": 502.4, "margin": 25.0, "buying_power": 477.4}

    def symbols(self) -> list[dict]:
        return [
            {"name": "EURUSD", "description": "Euro / US Dollar", "currency_base": "EUR",
             "currency_profit": "USD", "digits": 5, "point": 0.00001,
             "trade_contract_size": 100000.0},
            {"name": "GBPUSD", "description": "Pound / US Dollar", "currency_base": "GBP",
             "currency_profit": "USD", "digits": 5, "point": 0.00001,
             "trade_contract_size": 100000.0},
        ]

    def prices(self) -> list[dict]:
        now = datetime(2026, 12, 28, 7, 0, tzinfo=timezone.utc)
        return [
            {"symbol": "EURUSD", "time": now, "bid": 1.0675, "ask": 1.0676},
            {"symbol": "GBPUSD", "time": now, "bid": 1.2757, "ask": 1.2758},
        ]

    def orders(self) -> list[dict]:
        return [{"ticket": 880001, "symbol": "EURUSD", "volume": 0.10, "type": 0,
                 "side": "BUY", "open_price": 1.0670,
                 "time": datetime(2026, 12, 28, 6, 45, tzinfo=timezone.utc)}]

    def executions(self) -> list[dict]:
        return [{"execution_id": "mt4-exec-880001", "order_id": "880001",
                 "position_id": "880001", "execution_type": "FILL", "side": "BUY",
                 "symbol": "EURUSD", "volume": 0.10, "price": 1.0670,
                 "time": datetime(2026, 12, 28, 6, 45, tzinfo=timezone.utc)}]

    def deals(self) -> list[dict]:
        return [{"ticket": 990001, "order": 880001, "execution_id": "mt4-exec-880001",
                 "type": "TRADE", "side": "BUY", "symbol": "EURUSD", "volume": 0.10,
                 "price": 1.0670, "profit": 0.0, "commission": -0.07, "swap": 0.0,
                 "time": datetime(2026, 12, 28, 6, 45, tzinfo=timezone.utc)}]

    def trades(self) -> list[dict]:
        # MT4 history is the source for completed trades in this fixture.
        return []

    def positions(self) -> list[dict]:
        return [{"ticket": 880001, "identifier": "mt4-position-880001", "symbol": "EURUSD",
                 "type": "BUY", "volume": 0.10, "price_open": 1.0670,
                 "price_current": 1.0676, "profit": 2.40, "swap": 0.0,
                 "status": "OPEN",
                 "time": datetime(2026, 12, 28, 6, 45, tzinfo=timezone.utc)}]

    def history(self) -> list[dict]:
        return [
            {"ticket": 770001, "symbol": "EURUSD", "type": 0, "volume": 0.10,
             "open_price": 1.0650, "close_price": 1.0670,
             "open_time": datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc),
             "close_time": datetime(2026, 12, 27, 9, 0, tzinfo=timezone.utc),
             "profit": 20.0, "commission": -0.14, "swap": -0.01},
            # A balance/deposit is not a market trade.
            {"ticket": 770002, "type": 6, "profit": 100.0, "comment": "demo deposit"},
            # A pending order is not a completed market trade.
            {"ticket": 770003, "symbol": "EURUSD", "type": 4, "volume": 0.10,
             "open_price": 1.0600, "close_price": 1.0600,
             "open_time": datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc),
             "close_time": datetime(2026, 12, 27, 10, 1, tzinfo=timezone.utc)},
        ]

    def activity(self) -> list:
        return []


class CapturingConsumer:
    def __init__(self) -> None:
        self.records = []

    def consume(self, evidence) -> None:
        self.records.append(evidence)


def test_mt4_adapter_completes_desktop_to_uea_pipeline_without_persisting():
    bridge = FakeMT4Bridge()
    adapter = MT4Adapter(
        environment="development",
        workspace_id=2,
        connection_id="2:MetaTrader 4:MT4 Demo",
        bridge=bridge,
    )
    connector = DesktopConnector(
        adapter=adapter,
        translator=DesktopTranslator(),
        configuration=ConnectorConfiguration(
            provider="mt4",
            settings={"workspace_id": 2, "environment": "demo",
                      "connection_id": "2:MetaTrader 4:MT4 Demo"},
        ),
    )

    connector.connect()
    session = DesktopSynchronizer(connector).synchronize()

    assert session.successful is True
    assert session.package is not None
    package = session.package

    assert package.server is not None
    assert package.server.server_name == "MetaQuotes-Demo"
    assert package.account is not None
    assert package.account.identity.account_state.value == "demo"
    assert package.account.account_name == "MT4 Demo Account"
    assert package.account.currency == "USD"
    assert package.positions
    assert package.orders
    assert package.executions
    assert package.deals
    assert len(package.trades) == 1
    assert package.trades[0].trade_id == "DERIVED-TRADE-770001"

    raw_evidence = DesktopPackageRawEvidenceAdapter().adapt(
        package,
        workspace_id=2,
        provider_source_context_id="psc-mt4-certification-fixture",
    )
    assert raw_evidence
    assert all(item.metadata.workspace.workspace_id == 2 for item in raw_evidence)
    assert all(item.custom_fields.get("source_engine") == "DESKTOP_TRADING_ENGINE"
               for item in raw_evidence)
    assert all(item.custom_fields.get("provider_source_context_id")
               == "psc-mt4-certification-fixture" for item in raw_evidence)

    # Real UEA registry -> provenance -> canonicalization -> validation ->
    # publication path; database persistence remains deliberately disabled.
    uea = UniversalEvidenceSynchronizer()
    uea._is_duplicate = lambda *_args, **_kwargs: False
    consumer = CapturingConsumer()
    uea.publisher.register("mt4-certification-test", consumer)
    results = [uea.synchronize_one(item, persist=False) for item in raw_evidence]

    assert len(results) == len(raw_evidence)
    assert all(result.status == SynchronizationStatus.SUCCESS for result in results)
    assert all(not result.errors for result in results)
    assert all(len(result.registry_records) == 1 for result in results)
    assert all(len(result.provenance_records) == 1 for result in results)
    assert all(len(result.published) == 1 for result in results)
    assert len(consumer.records) == len(raw_evidence)

    connector.disconnect()
    assert bridge.disconnected is True
    assert bridge.connected is False
