from __future__ import annotations

from datetime import datetime, timezone

from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt5_adapter import MT5Adapter
from app.services.evidence_acquisition.desktop_trading_engine.connectors import ConnectorConfiguration
from app.services.evidence_acquisition.desktop_trading_engine.desktop_connector import DesktopConnector
from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import DesktopPackageRawEvidenceAdapter
from app.services.evidence_acquisition.desktop_trading_engine.synchronizer import DesktopSynchronizer
from app.services.evidence_acquisition.desktop_trading_engine.translators import DesktopTranslator
from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    SynchronizationStatus,
    UniversalEvidenceSynchronizer,
)


class FakeMT5Bridge:
    version = "fake-mt5-bridge/1"

    def __init__(self):
        self.connected = False
        self.disconnected = False

    def connect(self): self.connected = True
    def disconnect(self): self.disconnected = True; self.connected = False
    def is_connected(self): return self.connected

    def terminal(self):
        return {"terminal_name": "MetaTrader 5", "platform_build": 5000, "timezone": "UTC"}

    def user(self):
        return {"user_id": "mt5-user-1", "login": "12345678", "display_name": "Demo Trader"}

    def broker(self): return {"broker_name": "Example Broker"}
    def server(self): return {"server_name": "Example-Demo", "server_timezone": "UTC"}

    def account(self):
        return {
            "broker_account_id": "12345678", "account_name": "MT5 Demo Account",
            "account_type": "demo", "account_state": "demo", "currency": "USD",
            "leverage": 100, "trading_enabled": True, "read_only": False,
            "margin_mode": "retail_hedging",
        }

    def financial(self):
        return {"balance": 500.0, "equity": 502.4, "margin": 25.0, "buying_power": 477.4}

    def symbols(self):
        return [{
            "name": "EURUSD", "description": "Euro / US Dollar", "currency_base": "EUR",
            "currency_profit": "USD", "digits": 5, "point": 0.00001,
            "trade_contract_size": 100000.0, "trade_tick_size": 0.00001,
            "trade_tick_value": 1.0, "volume_min": 0.01, "volume_max": 100.0,
            "volume_step": 0.01,
        }]

    def prices(self):
        return [{
            "symbol": "EURUSD", "time": datetime(2026, 12, 28, 7, 0, tzinfo=timezone.utc),
            "bid": 1.0675, "ask": 1.0676, "last": 1.06755,
        }]

    def orders(self):
        return [{
            "order_id": "880001", "symbol": "EURUSD", "order_type": 2,
            "volume_initial": 0.1, "volume_current": 0.1, "price_open": 1.0680,
            "stop_loss": 1.06, "take_profit": 1.08,
            "time": 1798449900,
        }]

    def executions(self): return []

    def deals(self):
        return [{
            "deal_id": "990001", "order_id": "880001", "deal_type": "TRADE",
            "side": "BUY", "symbol": "EURUSD", "volume": 0.1, "price": 1.0670,
            "profit": 0.0, "realized_pnl": 0.0, "commission": -0.07,
            "swap": 0.0, "deal_time": 1798449900,
        }]

    def trades(self): return []

    def positions(self):
        return [{
            "position_id": "880001", "broker_position_id": "990001",
            "side": "BUY", "symbol": "EURUSD", "volume": 0.1,
            "open_price": 1.0670, "current_price": 1.0676,
            "stop_loss": 1.06, "take_profit": 1.08, "unrealized_pnl": 2.4,
            "overnight_swap": 0.0, "time": 1798449900,
        }]

    def history(self):
        return [{
            "order_id": "770001", "symbol": "EURUSD", "order_type": 0,
            "volume": 0.1, "open_price": 1.0650, "close_price": 1.0670,
            "open_time": 1798358400, "close_time": 1798362000,
            "profit": 20.0, "commission": -0.14, "swap": -0.01,
        }]

    def activity(self): return []


class CapturingConsumer:
    def __init__(self): self.records = []
    def consume(self, evidence): self.records.append(evidence)


def test_mt5_adapter_completes_desktop_to_uea_pipeline_without_database_persistence():
    bridge = FakeMT5Bridge()
    adapter = MT5Adapter(environment="development", bridge=bridge)
    connector = DesktopConnector(
        adapter=adapter,
        translator=DesktopTranslator(),
        configuration=ConnectorConfiguration(
            provider="mt5",
            settings={"workspace_id": 41, "environment": "demo", "connection_id": "mt5-test"},
        ),
    )
    connector.connect()
    session = DesktopSynchronizer(connector).synchronize()

    assert session.successful is True
    package = session.package
    assert package is not None
    assert package.account is not None
    assert package.account.identity.account_state.value == "demo"
    assert package.account.account_name == "MT5 Demo Account"
    assert package.server is not None and package.server.server_name == "Example-Demo"
    assert package.positions
    assert package.orders
    assert package.deals
    assert len(package.trades) == 1
    assert package.trades[0].trade_id == "DERIVED-TRADE-770001"

    raw = DesktopPackageRawEvidenceAdapter().adapt(
        package, workspace_id=41, provider_source_context_id="psc-mt5-fixture"
    )
    assert raw
    assert all(item.metadata.workspace.workspace_id == 41 for item in raw)
    assert all(item.custom_fields.get("source_engine") == "DESKTOP_TRADING_ENGINE" for item in raw)
    assert all(item.custom_fields.get("provider_source_context_id") == "psc-mt5-fixture" for item in raw)

    uea = UniversalEvidenceSynchronizer()
    uea._is_duplicate = lambda *_args, **_kwargs: False
    consumer = CapturingConsumer()
    uea.publisher.register("mt5-certification-test", consumer)
    results = [uea.synchronize_one(item, persist=False) for item in raw]

    assert len(results) == len(raw)
    assert all(result.status == SynchronizationStatus.SUCCESS for result in results)
    assert all(not result.errors for result in results)
    assert all(len(result.registry_records) == 1 for result in results)
    assert all(len(result.provenance_records) == 1 for result in results)
    assert all(len(result.published) == 1 for result in results)
    assert len(consumer.records) == len(raw)

    connector.disconnect()
    assert bridge.disconnected is True
    assert bridge.connected is False
