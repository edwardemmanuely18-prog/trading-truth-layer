"""Trading Truth Layer (TTL) Gateway Engine TradeStation adapter.

Provider-native acquisition only.

The adapter stops at the canonical GatewayEvidencePackage boundary owned by
GatewaySynchronizer. It never writes directly to Evidence Registry V2.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import threading
from typing import Any, Iterable, List, Optional

import requests

from ..models import GatewayType
from ..registry import ProviderDescriptor
from .base_adapter import BaseGatewayAdapter

TRADESTATION_TOKEN_URL = "https://signin.tradestation.com/oauth/token"
TRADESTATION_LIVE_API = "https://api.tradestation.com/v3"
TRADESTATION_SIM_API = "https://sim-api.tradestation.com/v3"
MAX_ACCOUNT_BATCH = 25
DEFAULT_PAGE_SIZE = 600
DEFAULT_HISTORICAL_DAYS = 90
DEFAULT_TIMEOUT_SECONDS = 30
TOKEN_REFRESH_SKEW_SECONDS = 60


@dataclass(slots=True)
class TradeStationSnapshot:
    gateways: List[dict[str, Any]] = field(default_factory=list)
    sessions: List[dict[str, Any]] = field(default_factory=list)
    authentications: List[dict[str, Any]] = field(default_factory=list)
    endpoints: List[dict[str, Any]] = field(default_factory=list)
    connections: List[dict[str, Any]] = field(default_factory=list)
    accounts: List[dict[str, Any]] = field(default_factory=list)
    balances: List[dict[str, Any]] = field(default_factory=list)
    equities: List[dict[str, Any]] = field(default_factory=list)
    margins: List[dict[str, Any]] = field(default_factory=list)
    instruments: List[dict[str, Any]] = field(default_factory=list)
    market_data: List[dict[str, Any]] = field(default_factory=list)
    quotes: List[dict[str, Any]] = field(default_factory=list)
    orders: List[dict[str, Any]] = field(default_factory=list)
    executions: List[dict[str, Any]] = field(default_factory=list)
    positions: List[dict[str, Any]] = field(default_factory=list)
    trades: List[dict[str, Any]] = field(default_factory=list)
    errors: List[dict[str, Any]] = field(default_factory=list)
    warnings: List[dict[str, Any]] = field(default_factory=list)
    status_messages: List[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class TradeStationConfiguration:
    client_id: str
    client_secret: str
    refresh_token: str
    api_base: str = TRADESTATION_LIVE_API
    environment: str = "live"
    token_url: str = TRADESTATION_TOKEN_URL
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    historical_days: int = DEFAULT_HISTORICAL_DAYS
    market_symbols: List[str] = field(default_factory=list)


class TradeStationState(str, Enum):
    DISCONNECTED = "disconnected"
    AUTHENTICATING = "authenticating"
    ACTIVE = "active"
    CLOSED = "closed"


class TradeStationAdapter(BaseGatewayAdapter):
    ADAPTER_VERSION = "2.1"
    API_VERSION = "v3"

    def __init__(self, configuration: TradeStationConfiguration) -> None:
        super().__init__(
            provider_name="tradestation",
            gateway_type=GatewayType.TRADESTATION,
        )
        self.provider = ProviderDescriptor(
            provider_name="tradestation",
            gateway_type=GatewayType.TRADESTATION,
            display_name="TradeStation",
            vendor="TradeStation",
            version=self.ADAPTER_VERSION,
        )
        self.configuration = configuration
        # Provider/application identity exposed for Gateway diagnostics.
        self.client_id = configuration.client_id
        self.state = TradeStationState.DISCONNECTED
        self.session = requests.Session()
        self.access_token: Optional[str] = None
        self.refresh_token = configuration.refresh_token
        self.access_token_expires_at: Optional[datetime] = None
        self.connected_at: Optional[datetime] = None
        self.last_snapshot_at: Optional[datetime] = None
        self.gateways: List[dict[str, Any]] = []
        self.sessions: List[dict[str, Any]] = []
        self.authentications: List[dict[str, Any]] = []
        self.endpoints: List[dict[str, Any]] = []
        self.connections: List[dict[str, Any]] = []
        self.accounts: List[dict[str, Any]] = []
        self.managed_accounts: List[str] = []
        self.balances: List[dict[str, Any]] = []
        self.equities: List[dict[str, Any]] = []
        self.margins: List[dict[str, Any]] = []
        self.instruments: List[dict[str, Any]] = []
        self.market_data: List[dict[str, Any]] = []
        self.quotes: List[dict[str, Any]] = []
        self.orders: List[dict[str, Any]] = []
        self.executions: List[dict[str, Any]] = []
        self.positions: List[dict[str, Any]] = []
        self.trades: List[dict[str, Any]] = []
        self.errors: List[dict[str, Any]] = []
        self.warnings: List[dict[str, Any]] = []
        self.status_messages: List[dict[str, Any]] = []
        self._token_lock = threading.RLock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def initialize(self) -> None:
        self.mark_initialized()

    def connect(self) -> None:
        try:
            self.state = TradeStationState.AUTHENTICATING
            self._refresh_access_token()
            self.state = TradeStationState.ACTIVE
            self.connected_at = datetime.now(timezone.utc)
            self.mark_connected()
        except Exception as exc:
            self.state = TradeStationState.DISCONNECTED
            self.record_failure(exc)
            raise

    def disconnect(self) -> None:
        self.access_token = None
        self.access_token_expires_at = None
        try:
            self.session.close()
        finally:
            self.state = TradeStationState.DISCONNECTED
            self.mark_disconnected()

    # ------------------------------------------------------------------
    # OAuth2
    # ------------------------------------------------------------------

    @staticmethod
    def _response_error(response: requests.Response) -> str:
        """Return a safe provider error without logging credentials."""
        try:
            payload = response.json()
        except ValueError:
            payload = response.text

        if isinstance(payload, dict):
            parts = []
            for key in ("error", "error_description", "message", "description"):
                value = payload.get(key)
                if value:
                    parts.append(str(value))
            if parts:
                return "; ".join(dict.fromkeys(parts))

        text = str(payload).strip()
        return text[:500] if text else f"HTTP {response.status_code}"

    def _refresh_access_token(self) -> None:
        """Exchange the durable refresh token for a short-lived access token."""
        with self._token_lock:
            response = self.session.post(
                self.configuration.token_url,
                data={
                    "grant_type": "refresh_token",
                    "client_id": self.configuration.client_id,
                    "client_secret": self.configuration.client_secret,
                    "refresh_token": self.refresh_token,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=self.configuration.timeout_seconds,
            )
            if not response.ok:
                raise RuntimeError(
                    "TradeStation OAuth token refresh failed: "
                    f"{self._response_error(response)}"
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise RuntimeError(
                    "TradeStation OAuth token endpoint returned invalid JSON."
                ) from exc

            token = payload.get("access_token")
            if not token:
                raise RuntimeError(
                    "TradeStation OAuth token response missing access_token."
                )

            self.access_token = str(token)

            try:
                expires_in = int(payload.get("expires_in", 1200))
            except (TypeError, ValueError):
                expires_in = 1200
            expires_in = max(60, expires_in)
            self.access_token_expires_at = (
                datetime.now(timezone.utc) + timedelta(seconds=expires_in)
            )

            # TradeStation can rotate refresh tokens. Keep the latest provider
            # supplied token in the adapter so the application service can
            # persist it after connect/synchronize.
            rotated_refresh_token = payload.get("refresh_token")
            if rotated_refresh_token:
                self.refresh_token = str(rotated_refresh_token).strip()
                self.configuration.refresh_token = self.refresh_token

    def _ensure_access_token(self) -> None:
        if not self.access_token or not self.access_token_expires_at:
            self._refresh_access_token()
            return

        refresh_at = datetime.now(timezone.utc) + timedelta(
            seconds=TOKEN_REFRESH_SKEW_SECONDS
        )
        if refresh_at >= self.access_token_expires_at:
            self._refresh_access_token()

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------

    @property
    def headers(self) -> dict[str, str]:
        self._ensure_access_token()
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }

    def _get(
        self,
        endpoint: str,
        *,
        params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        url = self.configuration.api_base.rstrip("/") + endpoint
        response = self.session.get(
            url,
            headers=self.headers,
            params=params,
            timeout=self.configuration.timeout_seconds,
        )

        if response.status_code == 401:
            with self._token_lock:
                self._refresh_access_token()
            response = self.session.get(
                url,
                headers=self.headers,
                params=params,
                timeout=self.configuration.timeout_seconds,
            )

        if not response.ok:
            raise RuntimeError(
                f"TradeStation GET {endpoint} failed "
                f"(HTTP {response.status_code}): {self._response_error(response)}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError(
                f"TradeStation GET {endpoint} returned invalid JSON."
            ) from exc

        if not isinstance(payload, dict):
            raise RuntimeError(
                f"TradeStation GET {endpoint} returned "
                f"{type(payload).__name__}; expected JSON object."
            )
        return payload

    # ------------------------------------------------------------------
    # Generic provider payload helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _chunks(values: list[str], size: int) -> Iterable[list[str]]:
        for index in range(0, len(values), size):
            yield values[index : index + size]

    @staticmethod
    def _first_value(source: dict[str, Any], *names: str) -> Any:
        for name in names:
            value = source.get(name)
            if value not in (None, ""):
                return value
        return None

    @staticmethod
    def _first_number(
        source: dict[str, Any],
        *names: str,
    ) -> Optional[float]:
        value = TradeStationAdapter._first_value(source, *names)
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _as_string(value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _normalized_symbols(symbols: Iterable[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for symbol in symbols:
            value = str(symbol).strip().upper()
            if value and value not in seen:
                seen.add(value)
                result.append(value)
        return result

    @staticmethod
    def _account_ids(accounts: Iterable[dict[str, Any]]) -> list[str]:
        return TradeStationAdapter._normalized_symbols(
            str(account.get("AccountID"))
            for account in accounts
            if account.get("AccountID") not in (None, "")
        )

    @staticmethod
    def _orders_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
        rows = payload.get("Orders")
        if rows is None:
            rows = payload.get("orders")
        return [dict(row) for row in rows or [] if isinstance(row, dict)]

    @staticmethod
    def _legs(order: dict[str, Any]) -> list[dict[str, Any]]:
        legs = order.get("Legs") or order.get("legs") or []
        return [dict(leg) for leg in legs if isinstance(leg, dict)]

    @classmethod
    def _order_symbol(cls, order: dict[str, Any]) -> Optional[str]:
        symbol = cls._first_value(order, "Symbol", "symbol")
        if symbol:
            return cls._as_string(symbol)
        for leg in cls._legs(order):
            symbol = cls._first_value(leg, "Symbol", "symbol")
            if symbol:
                return cls._as_string(symbol)
        return None

    @classmethod
    def _order_filled_quantity(cls, order: dict[str, Any]) -> Optional[float]:
        direct = cls._first_number(order, "FilledQuantity", "filled_quantity")
        if direct is not None:
            return direct
        quantities = [
            cls._first_number(leg, "ExecQuantity", "exec_quantity")
            for leg in cls._legs(order)
        ]
        values = [quantity for quantity in quantities if quantity is not None]
        return sum(values) if values else None

    # ------------------------------------------------------------------
    # Provider-native acquisition
    # ------------------------------------------------------------------

    def _acquire_accounts(self) -> list[dict[str, Any]]:
        payload = self._get("/brokerage/accounts")
        rows = payload.get("Accounts") or payload.get("accounts") or []
        return [dict(row) for row in rows if isinstance(row, dict)]

    def _acquire_balances(self, account_ids: list[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for batch in self._chunks(account_ids, MAX_ACCOUNT_BATCH):
            payload = self._get(
                f"/brokerage/accounts/{','.join(batch)}/balances"
            )
            rows = payload.get("Balances") or payload.get("balances") or []
            result.extend(dict(row) for row in rows if isinstance(row, dict))
            for provider_error in payload.get("Errors") or []:
                if isinstance(provider_error, dict):
                    self.warnings.append(
                        {
                            "warning_type": "balance_account_error",
                            "provider_error": provider_error,
                        }
                    )
        return result

    def _acquire_positions(self, account_ids: list[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for batch in self._chunks(account_ids, MAX_ACCOUNT_BATCH):
            payload = self._get(
                f"/brokerage/accounts/{','.join(batch)}/positions"
            )
            rows = payload.get("Positions") or payload.get("positions") or []
            result.extend(dict(row) for row in rows if isinstance(row, dict))
            for provider_error in payload.get("Errors") or []:
                if isinstance(provider_error, dict):
                    self.warnings.append(
                        {
                            "warning_type": "position_account_error",
                            "provider_error": provider_error,
                        }
                    )
        return result

    def _acquire_orders(self, account_ids: list[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for batch in self._chunks(account_ids, MAX_ACCOUNT_BATCH):
            payload = self._get(
                f"/brokerage/accounts/{','.join(batch)}/orders",
                params={"pageSize": DEFAULT_PAGE_SIZE},
            )
            result.extend(self._orders_from_payload(payload))
        return result

    def _acquire_historical_orders(
        self,
        account_ids: list[str],
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        days = max(
            1,
            min(int(self.configuration.historical_days), DEFAULT_HISTORICAL_DAYS),
        )
        since = (
            datetime.now(timezone.utc) - timedelta(days=days)
        ).date().isoformat()

        for batch in self._chunks(account_ids, MAX_ACCOUNT_BATCH):
            params: dict[str, Any] = {
                "since": since,
                "pageSize": DEFAULT_PAGE_SIZE,
            }
            while True:
                payload = self._get(
                    f"/brokerage/accounts/{','.join(batch)}/historicalorders",
                    params=params,
                )
                result.extend(self._orders_from_payload(payload))
                next_token = payload.get("NextToken") or payload.get("nextToken")
                if not next_token:
                    break
                params = {
                    "since": since,
                    "pageSize": DEFAULT_PAGE_SIZE,
                    "nextToken": next_token,
                }
        return result

    def _acquire_symbol_details(self, symbols: list[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        symbols = self._normalized_symbols(symbols)
        for batch in self._chunks(symbols, 50):
            try:
                payload = self._get(
                    f"/marketdata/symbols/{','.join(batch)}"
                )
                rows = payload.get("Symbols") or payload.get("symbols") or []
                result.extend(
                    dict(row)
                    for row in rows
                    if isinstance(row, dict)
                )
            except Exception as exc:
                self.warnings.append(
                    {
                        "warning_type": "symbol_metadata_error",
                        "symbols": batch,
                        "message": str(exc),
                    }
                )
        return result

    def _acquire_quotes(self, symbols: list[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for symbol in self._normalized_symbols(symbols):
            try:
                payload = self._get(f"/marketdata/quotes/{symbol}")
                rows = payload.get("Quotes") or payload.get("quotes")
                if isinstance(rows, list):
                    result.extend(dict(row) for row in rows if isinstance(row, dict))
                elif any(
                    key in payload
                    for key in ("Symbol", "Last", "Bid", "Ask", "symbol", "last", "bid", "ask")
                ):
                    result.append(dict(payload))
            except Exception as exc:
                # Market data is evidence-relevant but optional for account/order
                # integrity. One unavailable symbol must not destroy the entire
                # synchronization package.
                self.warnings.append(
                    {
                        "warning_type": "market_data_symbol_error",
                        "symbol": symbol,
                        "message": str(exc),
                    }
                )
        return result

    # ------------------------------------------------------------------
    # Canonical-provider normalization helpers
    # ------------------------------------------------------------------

    @classmethod
    def _normalize_account(cls, account: dict[str, Any], environment: str) -> dict[str, Any]:
        account_id = cls._as_string(
            cls._first_value(account, "AccountID", "account_id")
        )
        currency = cls._as_string(
            cls._first_value(account, "Currency", "currency")
        )
        item = dict(account)
        item.update(
            {
                "account_id": account_id,
                "gateway_account_id": account_id,
                "account_name": account_id,
                "account_type": cls._as_string(
                    cls._first_value(account, "Type", "AccountType", "account_type")
                ),
                "currency": currency,
                "account_currency": currency,
                "broker": "TradeStation",
                "broker_name": "TradeStation",
                "environment": environment,
                "active": True,
                "connected": True,
                "provider_reference": account_id,
                "provider_reference_type": "account_id" if account_id else None,
            }
        )
        return item

    @classmethod
    def _normalize_balance(
        cls,
        balance: dict[str, Any],
        environment: str,
        observed_at: str,
    ) -> dict[str, Any]:
        account_id = cls._as_string(
            cls._first_value(balance, "AccountID", "account_id")
        )
        currency = cls._as_string(
            cls._first_value(balance, "Currency", "currency")
        )
        balance_value = cls._first_number(
            balance,
            "CashBalance",
            "CashBalanceNet",
            "NetCash",
            "Balance",
            "balance",
        )
        equity_value = cls._first_number(
            balance,
            "Equity",
            "equity",
            "AccountValue",
            "account_value",
        )
        item = dict(balance)
        item.update(
            {
                "account_id": account_id,
                "currency": currency,
                "balance": balance_value,
                "equity": equity_value,
                "cash": cls._first_number(balance, "CashBalance", "CashBalanceNet"),
                "available_funds": cls._first_number(
                    balance,
                    "AvailableFunds",
                    "available_funds",
                ),
                "buying_power": cls._first_number(
                    balance,
                    "BuyingPower",
                    "buying_power",
                ),
                "floating_profit": cls._first_number(
                    balance,
                    "OpenTradeEquity",
                    "floating_profit",
                ),
                "realized_profit": cls._first_number(
                    balance,
                    "RealizedProfitLoss",
                    "realized_profit",
                ),
                "unrealized_profit": cls._first_number(
                    balance,
                    "UnrealizedProfitLoss",
                    "unrealized_profit",
                ),
                "account_value": equity_value,
                "snapshot_time": observed_at,
                "observed_at": observed_at,
                "environment": environment,
                "provider_reference": account_id,
                "provider_reference_type": "account_id" if account_id else None,
            }
        )
        return item

    @classmethod
    def _normalize_position(
        cls,
        position: dict[str, Any],
        environment: str,
        observed_at: str,
    ) -> dict[str, Any]:
        account_id = cls._as_string(
            cls._first_value(position, "AccountID", "account_id")
        )
        position_id = cls._as_string(
            cls._first_value(position, "PositionID", "position_id")
        )
        symbol = cls._as_string(
            cls._first_value(position, "Symbol", "symbol")
        )
        average_price = cls._first_number(
            position,
            "AveragePrice",
            "average_price",
        )
        current_price = cls._first_number(
            position,
            "Last",
            "CurrentPrice",
            "current_price",
        )
        quantity = cls._first_number(position, "Quantity", "quantity")
        market_value = cls._first_number(
            position,
            "MarketValue",
            "market_value",
        )
        unrealized = cls._first_number(
            position,
            "UnrealizedProfitLoss",
            "unrealized_pnl",
        )

        item = dict(position)
        item.update(
            {
                "account_id": account_id,
                "position_id": position_id,
                "provider_reference": position_id,
                "provider_reference_type": "position_id" if position_id else None,
                "symbol": symbol,
                "direction": cls._as_string(
                    cls._first_value(position, "LongShort", "direction", "side")
                ),
                "position_status": "OPEN" if quantity not in (None, 0) else "FLAT",
                "quantity": quantity,
                "average_price": average_price,
                "open_price": average_price,
                "current_price": current_price,
                "market_value": market_value,
                "exposure": market_value,
                "unrealized_pnl": unrealized,
                "realized_pnl": cls._first_number(
                    position,
                    "RealizedProfitLoss",
                    "realized_pnl",
                ),
                "currency": cls._as_string(
                    cls._first_value(position, "Currency", "currency")
                ),
                "environment": environment,
                # TradeStation Timestamp is an observation timestamp. It is not
                # treated as canonical opened_at because it does not establish
                # the original position-opening event.
                "observed_at": cls._first_value(
                    position,
                    "Timestamp",
                    "observed_at",
                ) or observed_at,
                "modified_at": observed_at,
            }
        )
        item.pop("opened_at", None)
        return item

    @classmethod
    def _normalize_order(
        cls,
        order: dict[str, Any],
        environment: str,
    ) -> dict[str, Any]:
        order_id = cls._as_string(
            cls._first_value(order, "OrderID", "order_id", "broker_order_id")
        )
        account_id = cls._as_string(
            cls._first_value(order, "AccountID", "account_id")
        )
        symbol = cls._order_symbol(order)
        legs = cls._legs(order)
        side = cls._as_string(
            cls._first_value(order, "TradeAction", "Side", "side", "action")
        )
        if not side and legs:
            side = cls._as_string(
                cls._first_value(legs[0], "BuyOrSell", "buy_or_sell", "side")
            )

        quantity = cls._first_number(
            order,
            "Quantity",
            "TotalQuantity",
            "quantity",
        )
        filled_quantity = cls._order_filled_quantity(order)
        filled_price = cls._first_number(
            order,
            "FilledPrice",
            "AverageFillPrice",
            "average_fill_price",
        )
        item = dict(order)
        item.update(
            {
                "order_id": order_id,
                "broker_order_id": order_id,
                "account_id": account_id,
                "symbol": symbol,
                "side": side,
                "order_type": cls._as_string(
                    cls._first_value(order, "OrderType", "order_type")
                ),
                "quantity": quantity,
                "price": cls._first_number(order, "LimitPrice", "price", "StopPrice"),
                "limit_price": cls._first_number(order, "LimitPrice", "limit_price"),
                "stop_price": cls._first_number(order, "StopPrice", "stop_price"),
                "filled_quantity": filled_quantity,
                "remaining_quantity": (
                    quantity - filled_quantity
                    if quantity is not None and filled_quantity is not None
                    else None
                ),
                "average_fill_price": filled_price,
                "status": cls._as_string(
                    cls._first_value(order, "Status", "status")
                ),
                "time_in_force": cls._as_string(
                    cls._first_value(order, "TimeInForce", "time_in_force", "TIF")
                ),
                "routing_destination": cls._as_string(
                    cls._first_value(order, "Route", "Exchange", "routing_destination")
                ),
                "currency": cls._as_string(
                    cls._first_value(order, "Currency", "currency")
                ),
                "environment": environment,
                "created_at": cls._first_value(
                    order,
                    "OpenedDateTime",
                    "CreatedDateTime",
                    "created_at",
                ),
                "updated_at": cls._first_value(
                    order,
                    "ClosedDateTime",
                    "UpdatedDateTime",
                    "updated_at",
                ),
                "provider_reference": order_id,
                "provider_reference_type": "order_id" if order_id else None,
            }
        )
        return item

    @classmethod
    def _normalize_execution(
        cls,
        order: dict[str, Any],
        leg: dict[str, Any],
        environment: str,
    ) -> Optional[dict[str, Any]]:
        quantity = cls._first_number(leg, "ExecQuantity", "exec_quantity")
        if quantity in (None, 0):
            return None
        order_id = cls._as_string(
            cls._first_value(order, "OrderID", "order_id")
        )
        account_id = cls._as_string(
            cls._first_value(order, "AccountID", "account_id")
        )
        execution_id = cls._as_string(
            cls._first_value(
                leg,
                "ExecutionID",
                "ExecutionId",
                "ExecID",
                "ExecId",
                "execution_id",
            )
        )
        symbol = cls._as_string(
            cls._first_value(leg, "Symbol", "symbol")
        ) or cls._order_symbol(order)
        side = cls._as_string(
            cls._first_value(leg, "BuyOrSell", "buy_or_sell", "side")
        ) or cls._as_string(
            cls._first_value(order, "TradeAction", "Side", "side")
        )
        execution_time = cls._first_value(
            leg,
            "ExecutionDateTime",
            "ExecutedDateTime",
            "Timestamp",
            "execution_time",
        ) or cls._first_value(
            order,
            "ClosedDateTime",
            "OpenedDateTime",
        )
        provider_reference = execution_id or order_id
        if provider_reference is None:
            return None

        return {
            "execution_id": execution_id,
            "broker_execution_id": execution_id,
            "order_id": order_id,
            "account_id": account_id,
            "symbol": symbol,
            "side": side,
            "price": cls._first_number(
                leg,
                "ExecutionPrice",
                "execution_price",
            ) or cls._first_number(order, "FilledPrice"),
            "quantity": quantity,
            "shares": quantity,
            "execution_time": execution_time,
            "exchange": cls._as_string(
                cls._first_value(leg, "Exchange", "exchange")
            ),
            "currency": cls._as_string(
                cls._first_value(order, "Currency", "currency")
            ),
            "environment": environment,
            "commission": cls._first_number(
                order,
                "CommissionFee",
                "commission",
            ),
            "provider_reference": provider_reference,
            "provider_reference_type": (
                "execution_id" if execution_id else "order_id"
            ),
            "execution_source": "provider_order_fill",
        }

    @classmethod
    def _normalize_quote(
        cls,
        quote: dict[str, Any],
        environment: str,
        observed_at: str,
    ) -> Optional[dict[str, Any]]:
        symbol = cls._as_string(
            cls._first_value(quote, "Symbol", "symbol")
        )
        if not symbol:
            return None
        bid = cls._first_number(quote, "Bid", "BidPrice", "bid", "bid_price")
        ask = cls._first_number(quote, "Ask", "AskPrice", "ask", "ask_price")
        last = cls._first_number(quote, "Last", "LastPrice", "last")
        volume = cls._first_number(quote, "Volume", "volume")
        timestamp = cls._first_value(
            quote,
            "QuoteTime",
            "TradeTime",
            "Timestamp",
            "timestamp",
        ) or observed_at

        return {
            "symbol": symbol,
            "bid": bid,
            "ask": ask,
            "last": last,
            "volume": volume,
            "timestamp": timestamp,
            "bid_price": bid,
            "ask_price": ask,
            "spread": ask - bid if bid is not None and ask is not None else None,
            "quote_timestamp": timestamp,
            "environment": environment,
            "provider_reference": symbol,
            "provider_reference_type": "symbol",
        }

    # ------------------------------------------------------------------
    # Snapshot acquisition
    # ------------------------------------------------------------------

    def _collect_snapshot(self) -> TradeStationSnapshot:
        if not self.is_connected:
            raise RuntimeError("TradeStation Gateway adapter is not connected.")

        for collection in (
            self.gateways,
            self.sessions,
            self.authentications,
            self.endpoints,
            self.connections,
            self.accounts,
            self.balances,
            self.equities,
            self.margins,
            self.instruments,
            self.market_data,
            self.quotes,
            self.orders,
            self.executions,
            self.positions,
            self.trades,
            self.errors,
            self.warnings,
            self.status_messages,
        ):
            collection.clear()

        now = datetime.now(timezone.utc)
        observed_at = now.isoformat()
        environment = str(self.configuration.environment or "live").strip().lower()

        raw_accounts = self._acquire_accounts()
        self.accounts.extend(
            self._normalize_account(account, environment)
            for account in raw_accounts
        )
        account_ids = self._account_ids(raw_accounts)
        self.managed_accounts = list(account_ids)

        # Balances are first-class canonical financial evidence.
        raw_balances = self._acquire_balances(account_ids)
        for raw_balance in raw_balances:
            normalized_balance = self._normalize_balance(
                raw_balance,
                environment,
                observed_at,
            )
            self.balances.append(normalized_balance)
            self.equities.append(
                {
                    "account_id": normalized_balance.get("account_id"),
                    "currency": normalized_balance.get("currency"),
                    "equity": normalized_balance.get("equity"),
                    "account_value": normalized_balance.get("account_value"),
                    "balance": normalized_balance.get("balance"),
                    "observed_at": normalized_balance.get("observed_at"),
                    "environment": environment,
                    "provider_reference": normalized_balance.get("provider_reference"),
                    "provider_reference_type": normalized_balance.get(
                        "provider_reference_type"
                    ),
                }
            )

            balance_detail = raw_balance.get("BalanceDetail")
            if isinstance(balance_detail, dict):
                account_id = normalized_balance.get("account_id")
                initial_margin = self._first_number(
                    balance_detail,
                    "InitialMargin",
                )
                maintenance_margin = self._first_number(
                    balance_detail,
                    "MaintenanceMargin",
                )
                required_margin = self._first_number(
                    balance_detail,
                    "RequiredMargin",
                )
                if any(
                    value is not None
                    for value in (
                        initial_margin,
                        maintenance_margin,
                        required_margin,
                    )
                ):
                    self.margins.append(
                        {
                            "account_id": account_id,
                            "currency": normalized_balance.get("currency"),
                            "initial_margin": initial_margin,
                            "maintenance_margin": maintenance_margin,
                            "required_margin": required_margin,
                            "margin_used": None,
                            "snapshot_time": observed_at,
                            "environment": environment,
                            "provider_reference": account_id,
                            "provider_reference_type": (
                                "account_id" if account_id else None
                            ),
                        }
                    )

        # Positions are observations. Do not invent a position-open event from
        # TradeStation's observation Timestamp.
        raw_positions = self._acquire_positions(account_ids)
        self.positions.extend(
            self._normalize_position(position, environment, observed_at)
            for position in raw_positions
        )

        # Current and bounded historical order evidence.
        raw_orders = self._acquire_orders(account_ids)
        historical_orders = self._acquire_historical_orders(account_ids)
        self.orders.extend(
            self._normalize_order(order, environment)
            for order in raw_orders + historical_orders
        )

        # Execution evidence is emitted only from provider-supplied fills.
        for order in raw_orders + historical_orders:
            for leg in self._legs(order):
                execution = self._normalize_execution(
                    order,
                    leg,
                    environment,
                )
                if execution is not None:
                    self.executions.append(execution)

        # TradeStation order/fill payloads do not constitute a canonical
        # round-trip Trade record. Do not synthesize TRADE evidence.
        self.trades.clear()

        # Instrument + market-data evidence is limited to symbols actually
        # referenced by provider observations or explicitly configured by TTL.
        symbols: list[str] = list(self.configuration.market_symbols)
        symbols.extend(
            str(position["symbol"])
            for position in self.positions
            if position.get("symbol")
        )
        symbols.extend(
            str(order["symbol"])
            for order in self.orders
            if order.get("symbol")
        )
        symbols = self._normalized_symbols(symbols)

        raw_quotes = self._acquire_quotes(symbols)
        for raw_quote in raw_quotes:
            normalized_quote = self._normalize_quote(
                raw_quote,
                environment,
                observed_at,
            )
            if normalized_quote is not None:
                self.quotes.append(normalized_quote)
                self.market_data.append(dict(normalized_quote))

        symbol_details = self._acquire_symbol_details(symbols)
        symbol_metadata = {
            self._as_string(row.get("Symbol")): row
            for row in symbol_details
            if self._as_string(row.get("Symbol"))
        }
        quote_metadata_by_symbol = {
            quote.get("symbol"): quote
            for quote in self.quotes
            if quote.get("symbol")
        }
        for symbol in symbols:
            position = next(
                (
                    row
                    for row in self.positions
                    if row.get("symbol") == symbol
                ),
                None,
            )
            metadata = symbol_metadata.get(symbol, {})
            quote = quote_metadata_by_symbol.get(symbol, {})
            self.instruments.append(
                {
                    "symbol": symbol,
                    "description": self._first_value(
                        metadata,
                        "Description",
                        "description",
                    ),
                    "asset_class": self._first_value(
                        metadata,
                        "AssetType",
                        "Category",
                    ) or (position.get("AssetType") if position else None),
                    "exchange": self._first_value(
                        metadata,
                        "Exchange",
                        "exchange",
                    ) or quote.get("Exchange"),
                    "currency": self._first_value(
                        metadata,
                        "Currency",
                        "currency",
                    ) or (position.get("currency") if position else None),
                    "environment": environment,
                    "provider_reference": symbol,
                    "provider_reference_type": "symbol",
                    "observed_at": observed_at,
                }
            )

        # First-class infrastructure observations.
        authentication_id = f"tradestation:{self.configuration.client_id}:oauth2"
        session_id = f"tradestation:{self.configuration.client_id}:session"
        connection_id = (
            f"tradestation:{self.configuration.client_id}:"
            f"{environment}:{self.configuration.api_base}"
        )

        self.gateways.append(
            {
                "gateway_name": "TradeStation REST API",
                "gateway_type": self.gateway_type.value,
                "provider": self.provider_name,
                "version": self.API_VERSION,
                "environment": environment,
                "connected": self.is_connected,
                "transport": "HTTPS",
                "protocol": "REST",
                "provider_reference": self.provider_name,
                "provider_reference_type": "provider_name",
                "observed_at": observed_at,
            }
        )
        self.sessions.append(
            {
                "session_id": session_id,
                "provider_reference": session_id,
                "provider_reference_type": "session_id",
                "state": self.state.value,
                "status": self.state.value,
                "connected": self.is_connected,
                "authenticated": self.is_connected,
                "environment": environment,
                "established_at": self.connected_at,
                "observed_at": observed_at,
            }
        )
        self.authentications.append(
            {
                "authentication_id": authentication_id,
                "provider_reference": authentication_id,
                "native_identifier": authentication_id,
                "provider_reference_type": "authentication_id",
                "authenticated": self.is_connected,
                "authentication_method": "OAuth2 refresh_token",
                "environment": environment,
                "account_id": account_ids[0] if len(account_ids) == 1 else None,
                "observed_at": observed_at,
            }
        )
        self.endpoints.append(
            {
                "endpoint_id": self.configuration.api_base,
                "endpoint_name": "TradeStation REST API v3",
                "environment": environment,
                "host": self.configuration.api_base,
                "base_url": self.configuration.api_base,
                "protocol": "HTTPS",
                "transport": "REST",
                "secure": self.configuration.api_base.lower().startswith("https://"),
                "available": self.is_connected,
                "provider_reference": self.configuration.api_base,
                "provider_reference_type": "endpoint_url",
                "observed_at": observed_at,
            }
        )
        self.connections.append(
            {
                "connection_id": connection_id,
                "provider_connection_id": f"tradestation:{self.configuration.client_id}",
                "connection_status": "connected" if self.is_connected else "disconnected",
                "status": "connected" if self.is_connected else "disconnected",
                "healthy": self.is_connected,
                "environment": environment,
                "established_at": self.connected_at,
                "provider_reference": connection_id,
                "provider_reference_type": "connection_id",
                "observed_at": observed_at,
            }
        )

        self.last_snapshot_at = now
        return TradeStationSnapshot(
            gateways=self.gateways,
            sessions=self.sessions,
            authentications=self.authentications,
            endpoints=self.endpoints,
            connections=self.connections,
            accounts=self.accounts,
            balances=self.balances,
            equities=self.equities,
            margins=self.margins,
            instruments=self.instruments,
            market_data=self.market_data,
            quotes=self.quotes,
            orders=self.orders,
            executions=self.executions,
            positions=self.positions,
            trades=self.trades,
            errors=self.errors,
            warnings=self.warnings,
            status_messages=self.status_messages,
        )

    def acquire(self) -> TradeStationSnapshot:
        try:
            snapshot = self._collect_snapshot()
            self.record_acquisition()
            return snapshot
        except Exception as exc:
            self.record_failure(exc)
            raise

    # ------------------------------------------------------------------
    # Capabilities / diagnostics
    # ------------------------------------------------------------------

    def capabilities(self) -> dict[str, Any]:
        capabilities = super().capabilities()
        capabilities.update(
            {
                "provider_name": self.provider_name,
                "gateway_type": self.gateway_type.value,
                "oauth2": True,
                "refresh_tokens": True,
                "rest": True,
                "http_streaming_supported": True,
                # This adapter currently uses REST acquisition. Do not claim
                # that the adapter itself is consuming streaming sessions.
                "streaming": False,
                # Historical order evidence is supported and bounded to the
                # provider's documented historical-order lookback.
                "historical_data": True,
                "historical_orders": True,
                "market_data": True,
                "quotes": True,
                "orders": True,
                "positions": True,
                "balances": True,
                "equities": True,
                "executions": True,
                "trades": False,
                "trade_evidence_from_orders": False,
                "portfolio": True,
                "gateway": True,
                "accounts": True,
                "symbols": True,
                "bars": False,
                "ticks": False,
                "evidence_categories": [
                    "gateways",
                    "sessions",
                    "authentications",
                    "endpoints",
                    "connections",
                    "accounts",
                    "instruments",
                    "market_data",
                    "quotes",
                    "orders",
                    "executions",
                    "positions",
                    "trades",
                ],
            }
        )
        return capabilities

    def diagnostics(self) -> dict[str, Any]:
        diagnostics = super().diagnostics()
        diagnostics["tradestation"] = {
            "adapter_version": self.ADAPTER_VERSION,
            "api_version": self.API_VERSION,
            "environment": self.configuration.environment,
            "api_base": self.configuration.api_base,
            "token_url": self.configuration.token_url,
            "connection_state": self.state.value,
            "connected": self.is_connected,
            "authenticated": self.state == TradeStationState.ACTIVE,
            "connected_at": self.connected_at,
            "last_snapshot_at": self.last_snapshot_at,
            "gateway_records": len(self.gateways),
            "session_records": len(self.sessions),
            "authentication_records": len(self.authentications),
            "endpoint_records": len(self.endpoints),
            "connection_records": len(self.connections),
            "accounts": len(self.accounts),
            "balances": len(self.balances),
            "equities": len(self.equities),
            "margins": len(self.margins),
            "instruments": len(self.instruments),
            "market_data": len(self.market_data),
            "quotes": len(self.quotes),
            "orders": len(self.orders),
            "executions": len(self.executions),
            "positions": len(self.positions),
            "trades": len(self.trades),
            "errors": len(self.errors),
            "warnings": len(self.warnings),
        }
        return diagnostics

    def close(self) -> None:
        if self.is_connected:
            self.disconnect()
        else:
            try:
                self.session.close()
            finally:
                self.state = TradeStationState.CLOSED
                self.mark_closed()
                return
        self.state = TradeStationState.CLOSED
        self.mark_closed()


__all__ = [
    "TRADESTATION_TOKEN_URL",
    "TRADESTATION_LIVE_API",
    "TRADESTATION_SIM_API",
    "TradeStationSnapshot",
    "TradeStationConfiguration",
    "TradeStationState",
    "TradeStationAdapter",
]
