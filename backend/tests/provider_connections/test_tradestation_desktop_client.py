from __future__ import annotations

import pytest

from app.services.evidence_acquisition.gateway_engine.adapters.tradestation_adapter import (
    TRADESTATION_SIM_API,
    TRADESTATION_TOKEN_URL,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.tradestation_adapter import (
    TradeStationAdapter as DesktopTradeStationAdapter,
)
from app.services.evidence_acquisition.desktop_trading_engine.clients.tradestation import (
    TradeStationAccountSelectionRequired,
    TradeStationAccountUnavailable,
    TradeStationDesktopClient,
    TradeStationDesktopError,
)
from app.services.provider_connections.service import ProviderConnectionsService
from app.services.provider_connections.tradestation_oauth_authorization import TradeStationOAuthError


class FakeGatewayAdapter:
    ADAPTER_VERSION = "test"

    def __init__(self, configuration):
        self.configuration = configuration
        self.refresh_token = configuration.refresh_token
        self.is_initialized = False
        self.is_connected = False
        self.disconnected = False
        self.calls = []

    def initialize(self):
        self.is_initialized = True

    def connect(self):
        self.is_connected = True

    def disconnect(self):
        self.is_connected = False
        self.disconnected = True

    def _acquire_accounts(self):
        self.calls.append(("accounts",))
        return [
            {"AccountID": "TS-001", "Currency": "USD", "AccountName": "Primary"},
            {"AccountID": "TS-002", "Currency": "USD", "AccountName": "Secondary"},
        ]

    def _acquire_balances(self, account_ids):
        self.calls.append(("balances", tuple(account_ids)))
        return [{"AccountID": account_ids[0], "Currency": "USD", "Balance": 1000}]

    def _acquire_positions(self, account_ids):
        self.calls.append(("positions", tuple(account_ids)))
        return [{"AccountID": account_ids[0], "Symbol": "ES", "Quantity": 1}]

    def _acquire_orders(self, account_ids):
        self.calls.append(("orders", tuple(account_ids)))
        return [{"AccountID": account_ids[0], "OrderID": "O-1", "Symbol": "ES", "Legs": []}]

    def _acquire_historical_orders(self, account_ids):
        self.calls.append(("history", tuple(account_ids)))
        return []

    def _acquire_quotes(self, symbols):
        self.calls.append(("quotes", tuple(symbols)))
        return [{"Symbol": symbol, "Last": 5000} for symbol in symbols]

    def _acquire_symbol_details(self, symbols):
        self.calls.append(("symbol_details", tuple(symbols)))
        return [{"Symbol": symbol, "Description": symbol} for symbol in symbols]

    @staticmethod
    def _normalize_balance(row, environment, observed_at):
        return {**row, "account_id": row["AccountID"], "currency": row["Currency"], "balance": row["Balance"]}

    @staticmethod
    def _normalize_position(row, environment, observed_at):
        return {**row, "account_id": row["AccountID"], "symbol": row["Symbol"]}

    @staticmethod
    def _normalize_order(row, environment):
        return {**row, "account_id": row["AccountID"], "symbol": row["Symbol"]}

    @staticmethod
    def _legs(order):
        return order.get("Legs", [])

    @staticmethod
    def _normalize_execution(order, leg, environment):
        return None

    @staticmethod
    def _normalize_quote(row, environment, observed_at):
        return {**row, "symbol": row["Symbol"], "last": row["Last"]}


def _client(*, account_id=None, environment="live", api_base=None):
    credentials = {
        "client_id": "public-client",
        "client_secret": "server-only-secret",
        "refresh_token": "server-only-refresh",
        "account_id": account_id,
    }
    if api_base:
        credentials["api_base"] = api_base
    return TradeStationDesktopClient.from_connection_config(
        credentials=credentials,
        environment=environment,
        gateway_adapter_factory=FakeGatewayAdapter,
    )


def test_connection_discovers_accounts_without_implicitly_selecting_one():
    client = _client()
    client.connect()

    assert client.is_connected() is True
    assert client.selected_account_id is None
    assert [row["AccountID"] for row in client.available_accounts] == ["TS-001", "TS-002"]
    assert client.account() is None


def test_selected_account_must_match_authenticated_permitted_account_list():
    client = _client(account_id="TS-002")
    client.connect()

    assert client.selected_account_id == "TS-002"
    assert client.account()["account_id"] == "TS-002"
    assert client.account()["broker_account_id"] == "TS-002"


def test_unpermitted_selected_account_fails_closed_and_disconnects():
    client = _client(account_id="TS-999")

    with pytest.raises(TradeStationAccountUnavailable):
        client.connect()

    assert client.is_connected() is False
    assert client._gateway.disconnected is True


def test_evidence_acquisition_requires_explicit_account_selection():
    client = _client()
    client.connect()

    with pytest.raises(TradeStationAccountSelectionRequired):
        client.positions()

    assert not any(
        call[0] in {"balances", "positions", "orders", "history"}
        for call in client._gateway.calls
    )


def test_selected_account_is_the_only_account_used_for_evidence_endpoints():
    client = _client(account_id="TS-002")
    client.connect()

    positions = client.positions()
    orders = client.orders()
    history = client.history()
    financial = client.financial()

    assert positions[0]["account_id"] == "TS-002"
    assert orders[0]["account_id"] == "TS-002"
    assert history == []
    assert financial["account_id"] == "TS-002"

    scoped_calls = [
        call for call in client._gateway.calls
        if call[0] in {"balances", "positions", "orders", "history"}
    ]
    assert scoped_calls
    assert all(call[1] == ("TS-002",) for call in scoped_calls)


def test_demo_environment_uses_simulation_api_even_when_form_defaults_to_live():
    client = _client(environment="demo", api_base="https://api.tradestation.com/v3")

    assert client.configuration.api_base == TRADESTATION_SIM_API
    assert client.configuration.token_url == TRADESTATION_TOKEN_URL


def test_live_environment_rejects_simulation_endpoint():
    with pytest.raises(TradeStationDesktopError, match="Simulation API endpoint"):
        _client(environment="live", api_base=TRADESTATION_SIM_API)


def test_custom_api_and_oauth_endpoints_are_rejected():
    with pytest.raises(TradeStationDesktopError, match="official Live or Simulation"):
        _client(api_base="https://attacker.example/v3")

    credentials = {
        "client_id": "public-client",
        "client_secret": "server-only-secret",
        "refresh_token": "server-only-refresh",
        "token_url": "https://attacker.example/oauth/token",
    }
    with pytest.raises(TradeStationDesktopError, match="official TTL-managed endpoint"):
        TradeStationDesktopClient.from_connection_config(
            credentials=credentials,
            environment="live",
            gateway_adapter_factory=FakeGatewayAdapter,
        )


def test_rotated_refresh_token_is_exposed_from_the_existing_gateway_adapter():
    client = _client(account_id="TS-001")
    client.connect()
    client._gateway.refresh_token = "rotated-refresh-token"

    assert client.refresh_token == "rotated-refresh-token"

def test_pending_oauth_connection_is_constructible_without_agent_or_account_selection():
    service = object.__new__(ProviderConnectionsService)

    adapter = service._resolve_desktop_adapter(
        provider="TradeStation",
        environment="live",
        credentials={
            "client_id": "ttl-managed-client",
            "client_secret": "ttl-managed-server-secret",
            "_ttl_tradestation_oauth_pending": True,
        },
        require_runtime=True,
    )

    assert isinstance(adapter, DesktopTradeStationAdapter)
    assert isinstance(adapter.client, TradeStationDesktopClient)
    assert adapter.client.selected_account_id is None
    assert adapter.is_connected() is False


def test_tradestation_runtime_requires_selected_account_after_oauth_pending_marker_is_removed():
    service = object.__new__(ProviderConnectionsService)

    with pytest.raises(TradeStationOAuthError) as error:
        service._resolve_desktop_adapter(
            provider="TradeStation",
            environment="live",
            credentials={
                "client_id": "ttl-managed-client",
                "client_secret": "ttl-managed-server-secret",
            },
            require_runtime=True,
        )

    assert error.value.code == "oauth_account_selection_required"
