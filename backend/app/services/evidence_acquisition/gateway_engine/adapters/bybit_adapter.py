"""Trading Truth Layer (TTL) Gateway Engine Bybit V5 adapter.

Provider-native acquisition only.

The adapter stops at the canonical Gateway snapshot boundary consumed by
GatewaySynchronizer. It never writes directly to Evidence Registry V2.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import hashlib
import hmac
import time
from typing import Any, Iterable, List, Optional
from urllib.parse import urlencode, urlparse

import requests

from ..models import GatewayType
from ..registry import ProviderDescriptor
from .base_adapter import BaseGatewayAdapter


BYBIT_MAINNET_API = "https://api.bybit.com"
BYBIT_TESTNET_API = "https://api-testnet.bybit.com"
BYBIT_DEMO_API = "https://api-demo.bybit.com"
BYBIT_MAINNET_WS = "wss://stream.bybit.com/v5/private"
BYBIT_TESTNET_WS = "wss://stream-testnet.bybit.com/v5/private"
BYBIT_DEMO_WS = "wss://stream-demo.bybit.com/v5/private"

DEFAULT_RECV_WINDOW = 5000
DEFAULT_TIMEOUT_SECONDS = 30
DEFAULT_HISTORY_DAYS = 7
DEFAULT_LIMIT = 50
MAX_HISTORY_DAYS = 7
SUPPORTED_CATEGORIES = ("linear", "spot", "inverse", "option")


@dataclass(slots=True)
class BybitSnapshot:
    gateways: List[dict[str, Any]] = field(default_factory=list)
    sessions: List[dict[str, Any]] = field(default_factory=list)
    authentications: List[dict[str, Any]] = field(default_factory=list)
    endpoints: List[dict[str, Any]] = field(default_factory=list)
    connections: List[dict[str, Any]] = field(default_factory=list)
    accounts: List[dict[str, Any]] = field(default_factory=list)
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
class BybitConfiguration:
    api_key: str
    api_secret: str
    base_url: str = BYBIT_MAINNET_API
    websocket_url: str = BYBIT_MAINNET_WS
    environment: str = "mainnet"
    recv_window: int = DEFAULT_RECV_WINDOW
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    history_days: int = DEFAULT_HISTORY_DAYS
    categories: List[str] = field(default_factory=lambda: ["linear", "spot"])
    market_symbols: List[str] = field(default_factory=list)
    linear_settle_coins: List[str] = field(default_factory=lambda: ["USDT", "USDC"])


class BybitState(str, Enum):
    DISCONNECTED = "disconnected"
    AUTHENTICATING = "authenticating"
    ACTIVE = "active"
    CLOSED = "closed"


class BybitAPIError(RuntimeError):
    """Safe provider API error carrying only code/message."""

    def __init__(self, endpoint: str, ret_code: Any, message: str) -> None:
        self.endpoint = endpoint
        self.ret_code = ret_code
        self.message = str(message)
        super().__init__(
            f"Bybit {endpoint} failed (retCode={ret_code}): {self.message}"
        )


class BybitAdapter(BaseGatewayAdapter):
    ADAPTER_VERSION = "2.0"
    API_VERSION = "V5"

    def __init__(self, configuration: BybitConfiguration) -> None:
        super().__init__(
            provider_name="bybit",
            gateway_type=GatewayType.BYBIT,
        )

        self.provider = ProviderDescriptor(
            provider_name="bybit",
            gateway_type=GatewayType.BYBIT,
            display_name="Bybit V5",
            vendor="Bybit",
            version=self.ADAPTER_VERSION,
        )
        self.provider_version = self.ADAPTER_VERSION
        self.configuration = configuration
        self.client_id = configuration.api_key
        self.state = BybitState.DISCONNECTED
        self.session = requests.Session()
        self.server_time_offset_ms = 0
        self.connected_at: Optional[datetime] = None
        self.last_snapshot_at: Optional[datetime] = None
        self.api_permissions: dict[str, Any] = {}
        self.api_key_read_only = False
        self.api_note: Optional[str] = None

        self.gateways: List[dict[str, Any]] = []
        self.sessions: List[dict[str, Any]] = []
        self.authentications: List[dict[str, Any]] = []
        self.endpoints: List[dict[str, Any]] = []
        self.connections: List[dict[str, Any]] = []
        self.accounts: List[dict[str, Any]] = []
        self.managed_accounts: List[str] = []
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

    # ------------------------------------------------------------------
    # Lifecycle / authentication
    # ------------------------------------------------------------------

    def initialize(self) -> None:
        self.mark_initialized()

    def connect(self) -> None:
        """Validate the API key/secret against the selected Bybit domain."""
        self.state = BybitState.AUTHENTICATING
        try:
            self._sync_server_time()
            api_info = self._get("/v5/user/query-api")
            result = api_info.get("result") or {}
            self.api_permissions = result.get("permissions") or {}
            self.api_key_read_only = self._as_int(result.get("readOnly")) == 1
            self.api_note = self._as_string(result.get("note"))

            reported_key = self._as_string(result.get("apiKey"))
            if reported_key and reported_key != self.configuration.api_key:
                raise RuntimeError(
                    "Bybit API response did not match the configured API key."
                )

            self.state = BybitState.ACTIVE
            self.connected_at = datetime.now(timezone.utc)
            self.mark_connected()
            self.status_messages.append(
                {
                    "status_type": "authentication",
                    "message": "Bybit API authentication succeeded.",
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        except Exception as exc:
            self.state = BybitState.DISCONNECTED
            self.record_failure(exc)
            raise

    def disconnect(self) -> None:
        self.state = BybitState.DISCONNECTED
        self.mark_disconnected()

    def close(self) -> None:
        try:
            self.disconnect()
        finally:
            self.session.close()
            self.mark_closed()

    # ------------------------------------------------------------------
    # Signing / transport
    # ------------------------------------------------------------------

    @property
    def api_key_fingerprint(self) -> str:
        return hashlib.sha256(
            self.configuration.api_key.encode("utf-8")
        ).hexdigest()[:16]

    def _timestamp(self) -> str:
        now_ms = int(time.time() * 1000)
        return str(now_ms + self.server_time_offset_ms)

    def _signed_query_string(
        self,
        params: dict[str, Any],
    ) -> str:
        clean = {
            str(key): value
            for key, value in params.items()
            if value is not None
        }
        return urlencode(
            sorted(clean.items()),
            doseq=True,
        )

    def _signature(
        self,
        timestamp: str,
        query_string: str,
    ) -> str:
        payload = (
            timestamp
            + self.configuration.api_key
            + str(self.configuration.recv_window)
            + query_string
        )
        return hmac.new(
            self.configuration.api_secret.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    @staticmethod
    def _safe_response_message(response: requests.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            payload = response.text

        if isinstance(payload, dict):
            for key in ("retMsg", "message", "msg", "error"):
                value = payload.get(key)
                if value:
                    return str(value)[:500]

        text = str(payload).strip()
        return text[:500] if text else f"HTTP {response.status_code}"

    def _request(
        self,
        endpoint: str,
        *,
        params: Optional[dict[str, Any]] = None,
        authenticated: bool = True,
    ) -> dict[str, Any]:
        clean_params = {
            str(key): value
            for key, value in dict(params or {}).items()
            if value is not None
        }

        url = self.configuration.base_url.rstrip("/") + endpoint
        last_error: Optional[Exception] = None

        for attempt in range(2):
            headers = {"Accept": "application/json"}
            if authenticated:
                timestamp = self._timestamp()
                query_string = self._signed_query_string(clean_params)
                headers.update(
                    {
                        "X-BAPI-API-KEY": self.configuration.api_key,
                        "X-BAPI-TIMESTAMP": timestamp,
                        "X-BAPI-RECV-WINDOW": str(
                            self.configuration.recv_window
                        ),
                        "X-BAPI-SIGN": self._signature(
                            timestamp,
                            query_string,
                        ),
                    }
                )

            try:
                response = self.session.get(
                    url,
                    params=clean_params,
                    headers=headers,
                    timeout=self.configuration.timeout_seconds,
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(0.5)
                    continue
                raise RuntimeError(
                    f"Bybit request to {endpoint} failed: {exc}"
                ) from exc

            if response.status_code in {429, 500, 502, 503, 504} and attempt == 0:
                time.sleep(0.75)
                continue

            if not response.ok:
                raise RuntimeError(
                    f"Bybit {endpoint} failed (HTTP {response.status_code}): "
                    f"{self._safe_response_message(response)}"
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise RuntimeError(
                    f"Bybit {endpoint} returned invalid JSON."
                ) from exc

            if not isinstance(payload, dict):
                raise RuntimeError(
                    f"Bybit {endpoint} returned {type(payload).__name__}; "
                    "expected a JSON object."
                )

            ret_code = payload.get("retCode", 0)
            if ret_code not in (0, "0", None):
                # Timestamp failures can be retried once after re-synchronising
                # against the provider clock.
                if str(ret_code) in {"10002", "-1"} and attempt == 0:
                    self._sync_server_time()
                    continue

                raise BybitAPIError(
                    endpoint,
                    ret_code,
                    payload.get("retMsg") or "Provider returned an error.",
                )

            return payload

        if last_error is not None:
            raise last_error
        raise RuntimeError(f"Bybit {endpoint} request failed.")

    def _get(
        self,
        endpoint: str,
        params: Optional[dict[str, Any]] = None,
        authenticated: bool = True,
    ) -> dict[str, Any]:
        return self._request(
            endpoint,
            params=params,
            authenticated=authenticated,
        )

    def _sync_server_time(self) -> None:
        local_before = int(time.time() * 1000)
        payload = self._request(
            "/v5/market/time",
            authenticated=False,
        )
        local_after = int(time.time() * 1000)
        result = payload.get("result") or {}
        server_ms = self._as_int(
            result.get("timeNano")
        )
        if server_ms is not None:
            server_ms //= 1_000_000
        else:
            server_ms = self._as_int(result.get("timeSecond"))
            if server_ms is not None:
                server_ms *= 1000
        if server_ms is None:
            return

        local_mid = (local_before + local_after) // 2
        self.server_time_offset_ms = server_ms - local_mid

    # ------------------------------------------------------------------
    # Provider helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _as_string(value: Any) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _as_float(value: Any) -> Optional[float]:
        if value in (None, ""):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _as_int(value: Any) -> Optional[int]:
        if value in (None, ""):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _chunks(values: Iterable[str], size: int) -> Iterable[list[str]]:
        batch: list[str] = []
        for value in values:
            batch.append(value)
            if len(batch) >= size:
                yield batch
                batch = []
        if batch:
            yield batch

    @classmethod
    def _normalize_categories(cls, values: Iterable[str]) -> list[str]:
        output: list[str] = []
        for value in values:
            category = str(value).strip().lower()
            if category not in SUPPORTED_CATEGORIES:
                continue
            if category not in output:
                output.append(category)
        return output or ["linear", "spot"]

    def _normalized_symbols(self, values: Iterable[str]) -> list[str]:
        output: list[str] = []
        for value in values:
            symbol = str(value).strip().upper()
            if symbol and symbol not in output:
                output.append(symbol)
        return output

    @staticmethod
    def _result_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
        result = payload.get("result") or {}
        rows = result.get("list") or []
        return [dict(row) for row in rows if isinstance(row, dict)]

    # ------------------------------------------------------------------
    # Provider acquisition
    # ------------------------------------------------------------------

    def _acquire_wallet(self) -> dict[str, Any]:
        return self._get(
            "/v5/account/wallet-balance",
            {"accountType": "UNIFIED"},
        )

    def _acquire_account_info(self) -> dict[str, Any]:
        return self._get("/v5/account/info")

    def _acquire_orders_for_category(self, category: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        filters: list[dict[str, Any]] = []

        if category == "linear":
            settles = self._normalized_symbols(self.configuration.linear_settle_coins)
            if not settles:
                settles = ["USDT"]
            filters = [{"settleCoin": coin} for coin in settles]
        elif category == "option":
            symbols = self._normalized_symbols(self.configuration.market_symbols)
            filters = [{"symbol": symbol} for symbol in symbols]
        else:
            filters = [{}]

        for filter_params in filters:
            params = {"category": category, "limit": DEFAULT_LIMIT, **filter_params}
            cursor: Optional[str] = None
            while True:
                if cursor:
                    params["cursor"] = cursor
                payload = self._get("/v5/order/realtime", params)
                rows.extend(self._result_list(payload))
                cursor = self._as_string(
                    (payload.get("result") or {}).get("nextPageCursor")
                )
                if not cursor:
                    break
        return rows

    def _acquire_order_history_for_category(self, category: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        now_ms = int(time.time() * 1000)
        days = max(1, min(int(self.configuration.history_days), MAX_HISTORY_DAYS))
        start_ms = now_ms - days * 86_400_000

        # Bybit limits these history windows to seven days, so keep every
        # request explicitly inside that provider boundary.
        params_base: dict[str, Any] = {
            "category": category,
            "startTime": start_ms,
            "endTime": now_ms,
            "limit": DEFAULT_LIMIT,
        }

        cursor: Optional[str] = None
        while True:
            params = dict(params_base)
            if cursor:
                params["cursor"] = cursor
            payload = self._get("/v5/order/history", params)
            rows.extend(self._result_list(payload))
            cursor = self._as_string(
                (payload.get("result") or {}).get("nextPageCursor")
            )
            if not cursor:
                break
        return rows

    def _acquire_executions_for_category(self, category: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        now_ms = int(time.time() * 1000)
        days = max(1, min(int(self.configuration.history_days), MAX_HISTORY_DAYS))
        start_ms = now_ms - days * 86_400_000
        params_base: dict[str, Any] = {
            "category": category,
            "startTime": start_ms,
            "endTime": now_ms,
            "limit": 100,
        }

        cursor: Optional[str] = None
        while True:
            params = dict(params_base)
            if cursor:
                params["cursor"] = cursor
            payload = self._get("/v5/execution/list", params)
            rows.extend(self._result_list(payload))
            cursor = self._as_string(
                (payload.get("result") or {}).get("nextPageCursor")
            )
            if not cursor:
                break
        return rows

    def _acquire_positions_for_category(self, category: str) -> list[dict[str, Any]]:
        if category == "spot":
            # Spot asset ownership is represented by the wallet snapshot. The
            # position endpoint is not required for spot balances.
            return []

        params: dict[str, Any] = {
            "category": category,
        }
        if category == "option":
            symbols = self._normalized_symbols(self.configuration.market_symbols)
            if symbols:
                params["baseCoin"] = symbols[0].rstrip("0123456789") or symbols[0]

        return self._result_list(
            self._get("/v5/position/list", params)
        )

    def _acquire_tickers(
        self,
        category: str,
        symbols: list[str],
    ) -> list[dict[str, Any]]:
        output: list[dict[str, Any]] = []
        for symbol in symbols:
            try:
                payload = self._get(
                    "/v5/market/tickers",
                    {"category": category, "symbol": symbol},
                    authenticated=False,
                )
                output.extend(self._result_list(payload))
            except Exception as exc:
                self.warnings.append(
                    {
                        "warning_type": "ticker_error",
                        "category": category,
                        "symbol": symbol,
                        "message": str(exc),
                    }
                )
        return output

    def _acquire_instruments_for_symbol(
        self,
        category: str,
        symbol: str,
    ) -> list[dict[str, Any]]:
        try:
            payload = self._get(
                "/v5/market/instruments-info",
                {"category": category, "symbol": symbol},
                authenticated=False,
            )
            return self._result_list(payload)
        except Exception as exc:
            self.warnings.append(
                {
                    "warning_type": "instrument_error",
                    "category": category,
                    "symbol": symbol,
                    "message": str(exc),
                }
            )
            return []

    # ------------------------------------------------------------------
    # Canonical evidence helpers
    # ------------------------------------------------------------------

    def _build_account_evidence(
        self,
        wallet_payload: dict[str, Any],
        account_info_payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        wallet_result = wallet_payload.get("result") or {}
        wallet_rows = wallet_result.get("list") or []
        account_info = account_info_payload.get("result") or {}
        account_type = self._as_string(
            wallet_rows[0].get("accountType") if wallet_rows else None
        ) or "UNIFIED"
        account_id = account_type

        financial_snapshot = {
            key: wallet_result.get(key)
            for key in (
                "totalEquity",
                "totalWalletBalance",
                "totalMarginBalance",
                "totalAvailableBalance",
                "totalPerpUPL",
                "totalInitialMargin",
                "totalMaintenanceMargin",
                "accountIMRate",
                "accountMMRate",
            )
            if key in wallet_result
        }

        coin_balances: list[dict[str, Any]] = []
        if wallet_rows:
            for coin in wallet_rows[0].get("coin") or []:
                if not isinstance(coin, dict):
                    continue
                coin_name = self._as_string(coin.get("coin"))
                if not coin_name:
                    continue
                coin_balances.append(
                    {
                        "coin": coin_name,
                        "equity": self._as_float(coin.get("equity")),
                        "wallet_balance": self._as_float(coin.get("walletBalance")),
                        "usd_value": self._as_float(coin.get("usdValue")),
                        "locked": self._as_float(coin.get("locked")),
                        "spot_borrow": self._as_float(coin.get("spotBorrow")),
                        "unrealised_pnl": self._as_float(
                            coin.get("unrealisedPnl")
                        ),
                        "cum_realised_pnl": self._as_float(
                            coin.get("cumRealisedPnl")
                        ),
                    }
                )

        account = {
            "gateway_account_id": account_id,
            "account_id": account_id,
            "account_name": "Bybit Unified Account",
            "account_alias": self.api_note or "Bybit Unified Account",
            "broker_name": "Bybit",
            "environment": self.configuration.environment,
            "currency": "USD",
            "account_currency": "USD",
            "active": True,
            "read_only": self.api_key_read_only,
            "permissions": self._permission_names(self.api_permissions),
            "account_summary": {
                "account_type": account_type,
                "margin_mode": account_info.get("marginMode"),
                "unified_margin_status": account_info.get("unifiedMarginStatus"),
                "spot_hedging_status": account_info.get("spotHedgingStatus"),
                "updated_time": account_info.get("updatedTime"),
                "financial_snapshot": financial_snapshot,
                "coin_balances": coin_balances,
            },
            "provider_reference": account_id,
            "provider_reference_type": "account_type",
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }

        return [account]

    @staticmethod
    def _permission_names(permissions: dict[str, Any]) -> list[str]:
        names: list[str] = []
        for group, values in permissions.items():
            if isinstance(values, list):
                for value in values:
                    text = str(value).strip()
                    if text:
                        names.append(f"{group}:{text}")
        return names

    @staticmethod
    def _order_symbol(order: dict[str, Any]) -> Optional[str]:
        symbol = order.get("symbol")
        if symbol:
            return str(symbol).strip().upper()
        legs = order.get("orderFilter")
        if isinstance(legs, list) and legs:
            return BybitAdapter._as_string(legs[0])
        return None

    def _normalize_order(
        self,
        order: dict[str, Any],
    ) -> dict[str, Any]:
        order_id = self._as_string(order.get("orderId"))
        symbol = self._order_symbol(order)
        qty = self._as_float(order.get("qty"))
        filled_qty = self._as_float(order.get("cumExecQty"))
        avg_fill = self._as_float(order.get("avgPrice"))
        price = self._as_float(order.get("price"))
        side = self._as_string(order.get("side"))
        created_at = self._as_datetime_ms(order.get("createdTime"))
        updated_at = self._as_datetime_ms(order.get("updatedTime"))

        return {
            **order,
            "order_id": order_id,
            "broker_order_id": order_id,
            "client_order_id": self._as_string(order.get("orderLinkId")),
            "account_id": self._as_string(order.get("accountId")) or "UNIFIED",
            "symbol": symbol,
            "side": side,
            "order_type": self._as_string(order.get("orderType")),
            "quantity": qty,
            "price": price,
            "limit_price": price if self._as_string(order.get("orderType")) == "Limit" else None,
            "stop_price": self._as_float(order.get("triggerPrice")),
            "filled_quantity": filled_qty,
            "remaining_quantity": (
                qty - filled_qty
                if qty is not None and filled_qty is not None
                else None
            ),
            "average_fill_price": avg_fill,
            "status": self._as_string(order.get("orderStatus")),
            "time_in_force": self._as_string(order.get("timeInForce")),
            "routing_destination": "Bybit",
            "currency": self._as_string(order.get("settleCoin")),
            "created_at": created_at,
            "updated_at": updated_at,
            "environment": self.configuration.environment,
            "provider_reference": order_id,
            "provider_reference_type": "order_id" if order_id else None,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }

    def _normalize_execution(
        self,
        execution: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        execution_id = self._as_string(execution.get("execId"))
        symbol = self._as_string(execution.get("symbol"))
        order_id = self._as_string(execution.get("orderId"))
        if not execution_id or not symbol:
            return None

        exec_price = self._as_float(execution.get("execPrice"))
        exec_qty = self._as_float(execution.get("execQty"))
        exec_time = self._as_datetime_ms(execution.get("execTime"))

        return {
            **execution,
            "execution_id": execution_id,
            "broker_execution_id": execution_id,
            "order_id": order_id,
            "account_id": self._as_string(execution.get("accountId")) or "UNIFIED",
            "symbol": symbol,
            "side": self._as_string(execution.get("side")),
            "price": exec_price,
            "quantity": exec_qty,
            "shares": exec_qty,
            "execution_time": exec_time,
            "execution_type": self._as_string(execution.get("execType")),
            "execution_status": "filled",
            "commission": self._as_float(execution.get("execFee")),
            "fees": self._as_float(execution.get("execFee")),
            "exchange": "Bybit",
            "venue": "Bybit",
            "currency": self._as_string(execution.get("feeCurrency"))
            or self._as_string(execution.get("feeType")),
            "environment": self.configuration.environment,
            "provider_reference": execution_id,
            "provider_reference_type": "execution_id",
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }

    def _normalize_position(
        self,
        position: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        symbol = self._as_string(position.get("symbol"))
        if not symbol:
            return None
        position_index = self._as_string(position.get("positionIdx")) or "0"
        category = self._as_string(position.get("category")) or "linear"
        position_id = f"{category}:{symbol}:{position_index}"
        side = self._as_string(position.get("side"))

        return {
            **position,
            "position_id": position_id,
            "account_id": self._as_string(position.get("accountId")) or "UNIFIED",
            "symbol": symbol,
            "direction": (
                "long" if side == "Buy" else "short" if side == "Sell" else "flat"
            ),
            "position_status": "open",
            "quantity": self._as_float(position.get("size")),
            "average_price": self._as_float(position.get("avgPrice")),
            "open_price": None,
            "current_price": self._as_float(position.get("markPrice")),
            "market_value": self._as_float(position.get("positionValue")),
            "exposure": self._as_float(position.get("positionValue")),
            "unrealized_pnl": self._as_float(position.get("unrealisedPnl")),
            "realized_pnl": self._as_float(position.get("curRealisedPnl")),
            "margin_used": None,
            "currency": self._as_string(position.get("settleCoin")),
            "environment": self.configuration.environment,
            "observed_at": self._as_datetime_ms(position.get("updatedTime"))
            or datetime.now(timezone.utc),
            "opened_at": None,
            "modified_at": self._as_datetime_ms(position.get("updatedTime")),
            "provider_reference": position_id,
            "provider_reference_type": "category_symbol_position_index",
            "_provider_fields": {
                "position_idx": position.get("positionIdx"),
                "position_im": position.get("positionIM"),
                "position_mm": position.get("positionMM"),
                "leverage": position.get("leverage"),
                "liq_price": position.get("liqPrice"),
            },
        }

    def _normalize_ticker(
        self,
        ticker: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        symbol = self._as_string(ticker.get("symbol"))
        if not symbol:
            return None
        bid = self._as_float(ticker.get("bid1Price"))
        ask = self._as_float(ticker.get("ask1Price"))
        spread = ask - bid if bid is not None and ask is not None else None
        observed_at = self._as_datetime_ms(ticker.get("time")) or datetime.now(timezone.utc)
        provider_ref = symbol
        return {
            **ticker,
            "quote_id": f"{self.configuration.environment}:{symbol}",
            "instrument_id": symbol,
            "security_id": symbol,
            "symbol": symbol,
            "security_type": "crypto",
            "asset_class": "crypto",
            "market": "Bybit",
            "currency": self._as_string(ticker.get("quoteCoin")),
            "environment": self.configuration.environment,
            "bid_price": bid,
            "ask_price": ask,
            "bid": bid,
            "ask": ask,
            "bid_size": self._as_float(ticker.get("bid1Size")),
            "ask_size": self._as_float(ticker.get("ask1Size")),
            "spread": spread,
            "last": self._as_float(ticker.get("lastPrice")),
            "volume": self._as_float(ticker.get("volume24h")),
            "open_price": self._as_float(ticker.get("prevPrice24h")),
            "high_price": self._as_float(ticker.get("highPrice24h")),
            "low_price": self._as_float(ticker.get("lowPrice24h")),
            "close_price": self._as_float(ticker.get("lastPrice")),
            "quote_timestamp": observed_at,
            "market_timestamp": observed_at,
            "timestamp": observed_at,
            "executable": True,
            "provider_reference": provider_ref,
            "provider_reference_type": "symbol",
            "observed_at": observed_at,
        }

    def _normalize_instrument(
        self,
        instrument: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        symbol = self._as_string(instrument.get("symbol"))
        if not symbol:
            return None
        return {
            **instrument,
            "instrument_id": self._as_string(instrument.get("symbol")) or symbol,
            "security_id": self._as_string(instrument.get("symbol")) or symbol,
            "symbol": symbol,
            "symbol_description": (
                self._as_string(instrument.get("fullName"))
                or self._as_string(instrument.get("baseCoin"))
            ),
            "security_type": self._as_string(instrument.get("contractType")) or "crypto",
            "asset_class": "crypto",
            "exchange": "Bybit",
            "market": self._as_string(instrument.get("category")) or "Bybit",
            "base_currency": self._as_string(instrument.get("baseCoin")),
            "quote_currency": self._as_string(instrument.get("quoteCoin")),
            "currency": self._as_string(instrument.get("quoteCoin"))
            or self._as_string(instrument.get("settleCoin")),
            "trading_enabled": self._as_string(instrument.get("status"))
            in {"Trading", "PreLaunch", None},
            "environment": self.configuration.environment,
            "provider_reference": symbol,
            "provider_reference_type": "symbol",
            "observed_at": datetime.now(timezone.utc),
        }

    @classmethod
    def _as_datetime_ms(cls, value: Any) -> Optional[datetime]:
        number = cls._as_int(value)
        if number is None:
            return None
        try:
            return datetime.fromtimestamp(
                number / 1000,
                tz=timezone.utc,
            )
        except (OverflowError, OSError, ValueError):
            return None

    # ------------------------------------------------------------------
    # Canonical snapshot
    # ------------------------------------------------------------------

    def _collect_snapshot(self) -> BybitSnapshot:
        if not self.is_connected:
            raise RuntimeError("Bybit Gateway adapter is not connected.")

        for collection in (
            self.gateways,
            self.sessions,
            self.authentications,
            self.endpoints,
            self.connections,
            self.accounts,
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
        categories = self._normalize_categories(
            self.configuration.categories
        )

        wallet_payload = self._acquire_wallet()
        account_info_payload = self._acquire_account_info()
        self.accounts = self._build_account_evidence(
            wallet_payload,
            account_info_payload,
        )
        self.managed_accounts = [
            str(self.accounts[0]["account_id"])
        ] if self.accounts else []

        symbol_candidates = self._normalized_symbols(
            self.configuration.market_symbols
        )

        raw_orders_by_category: list[dict[str, Any]] = []
        raw_historical_orders_by_category: list[dict[str, Any]] = []
        raw_executions: list[dict[str, Any]] = []
        raw_positions: list[dict[str, Any]] = []

        for category in categories:
            try:
                raw_orders_by_category.extend(
                    {**row, "category": category}
                    for row in self._acquire_orders_for_category(category)
                )
            except Exception as exc:
                self.warnings.append(
                    {
                        "warning_type": "current_orders_category_error",
                        "category": category,
                        "message": str(exc),
                    }
                )

            try:
                raw_historical_orders_by_category.extend(
                    {**row, "category": category}
                    for row in self._acquire_order_history_for_category(category)
                )
            except Exception as exc:
                self.warnings.append(
                    {
                        "warning_type": "historical_orders_category_error",
                        "category": category,
                        "message": str(exc),
                    }
                )

            try:
                raw_executions.extend(
                    {**row, "category": category}
                    for row in self._acquire_executions_for_category(category)
                )
            except Exception as exc:
                self.warnings.append(
                    {
                        "warning_type": "executions_category_error",
                        "category": category,
                        "message": str(exc),
                    }
                )

            try:
                raw_positions.extend(
                    {**row, "category": category}
                    for row in self._acquire_positions_for_category(category)
                )
            except Exception as exc:
                self.warnings.append(
                    {
                        "warning_type": "positions_category_error",
                        "category": category,
                        "message": str(exc),
                    }
                )

        dedup_orders: dict[str, dict[str, Any]] = {}
        for order in raw_orders_by_category + raw_historical_orders_by_category:
            order_id = self._as_string(order.get("orderId"))
            if order_id:
                dedup_orders[order_id] = order

        self.orders = [
            self._normalize_order(order)
            for order in dedup_orders.values()
        ]
        self.orders = [
            order
            for order in self.orders
            if order.get("symbol")
        ]

        dedup_executions: dict[str, dict[str, Any]] = {}
        for execution in raw_executions:
            execution_id = self._as_string(execution.get("execId"))
            if execution_id:
                dedup_executions[execution_id] = execution

        for execution in dedup_executions.values():
            normalized = self._normalize_execution(execution)
            if normalized:
                self.executions.append(normalized)

        for position in raw_positions:
            normalized_position = self._normalize_position(position)
            if normalized_position:
                # Bybit can return zero-size positions; a zero-size record is
                # still a provider observation and is useful for auditability.
                self.positions.append(normalized_position)

        symbol_candidates.extend(
            str(row["symbol"])
            for row in self.orders
            if row.get("symbol")
        )
        symbol_candidates.extend(
            str(row["symbol"])
            for row in self.executions
            if row.get("symbol")
        )
        symbol_candidates.extend(
            str(row["symbol"])
            for row in self.positions
            if row.get("symbol")
        )
        symbols = self._normalized_symbols(symbol_candidates)

        # Market observations are deliberately limited to symbols actually
        # referenced by configured or trading evidence.
        all_tickers: list[dict[str, Any]] = []
        for category in categories:
            all_tickers.extend(
                {**row, "category": category}
                for row in self._acquire_tickers(category, symbols)
            )

        for ticker in all_tickers:
            normalized = self._normalize_ticker(ticker)
            if normalized:
                self.quotes.append(normalized)
                self.market_data.append(dict(normalized))

        seen_instruments: set[str] = set()
        for category in categories:
            for symbol in symbols:
                for instrument in self._acquire_instruments_for_symbol(
                    category,
                    symbol,
                ):
                    normalized = self._normalize_instrument(instrument)
                    if not normalized:
                        continue
                    key = f"{category}:{normalized['symbol']}"
                    if key in seen_instruments:
                        continue
                    seen_instruments.add(key)
                    self.instruments.append(normalized)

        endpoint_host = urlparse(self.configuration.base_url).hostname or self.configuration.base_url
        endpoint_id = f"bybit:{endpoint_host}"
        session_id = f"bybit:{self.api_key_fingerprint}:session"
        authentication_id = f"bybit:{self.api_key_fingerprint}:auth"
        connection_id = f"bybit:{self.api_key_fingerprint}:{self.configuration.environment}"

        self.gateways.append(
            {
                "gateway_id": endpoint_id,
                "gateway_name": "Bybit V5 REST API",
                "gateway_type": self.gateway_type.value,
                "provider": self.provider_name,
                "gateway_version": self.API_VERSION,
                "vendor": "Bybit",
                "environment": self.configuration.environment,
                "protocol": "Bybit V5 REST",
                "transport": "HTTPS",
                "host": endpoint_host,
                "secure_connection": self.configuration.base_url.startswith("https://"),
                "connection_status": "connected",
                "connected_at": self.connected_at,
                "last_heartbeat": now,
                "provider_reference": endpoint_id,
                "provider_reference_type": "endpoint_id",
                "observed_at": observed_at,
            }
        )
        self.sessions.append(
            {
                "session_id": session_id,
                "state": self.state.value,
                "status": self.state.value,
                "connected": self.is_connected,
                "authenticated": self.is_connected,
                "environment": self.configuration.environment,
                "login_time": self.connected_at,
                "last_heartbeat": now,
                "provider_reference": session_id,
                "provider_reference_type": "session_id",
                "observed_at": observed_at,
            }
        )
        self.authentications.append(
            {
                "authentication_id": authentication_id,
                "provider_reference": authentication_id,
                "native_identifier": authentication_id,
                "provider_reference_type": "authentication_id",
                "authentication_method": "Bybit V5 HMAC API key",
                "authenticated": self.is_connected,
                "api_key_present": bool(self.configuration.api_key),
                "token_present": False,
                "environment": self.configuration.environment,
                "permissions": self._permission_names(self.api_permissions),
                "observed_at": observed_at,
            }
        )
        self.endpoints.append(
            {
                "endpoint_id": endpoint_id,
                "endpoint_name": "Bybit V5 REST API",
                "endpoint_url": self.configuration.base_url,
                "environment": self.configuration.environment,
                "host": endpoint_host,
                "port": 443,
                "protocol": "HTTPS",
                "transport": "REST",
                "secure": True,
                "available": self.is_connected,
                "timeout_seconds": self.configuration.timeout_seconds,
                "provider_reference": self.configuration.base_url,
                "provider_reference_type": "endpoint_url",
                "observed_at": observed_at,
            }
        )
        self.connections.append(
            {
                "connection_id": connection_id,
                "provider_connection_id": f"bybit:{self.api_key_fingerprint}",
                "connection_status": "connected" if self.is_connected else "disconnected",
                "status": "connected" if self.is_connected else "disconnected",
                "healthy": self.is_connected,
                "environment": self.configuration.environment,
                "established_at": self.connected_at,
                "provider_reference": connection_id,
                "provider_reference_type": "connection_id",
                "observed_at": observed_at,
            }
        )

        # Bybit V5 provides execution/fill records but does not expose a
        # universal broker-native round-trip trade object here. Never fabricate
        # TRADE evidence by treating an order or execution as a completed trade.
        self.trades.clear()

        self.last_snapshot_at = now
        return BybitSnapshot(
            gateways=self.gateways,
            sessions=self.sessions,
            authentications=self.authentications,
            endpoints=self.endpoints,
            connections=self.connections,
            accounts=self.accounts,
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

    # ------------------------------------------------------------------
    # Public acquisition / capabilities
    # ------------------------------------------------------------------

    def acquire(self) -> BybitSnapshot:
        try:
            snapshot = self._collect_snapshot()
            self.record_acquisition()
            return snapshot
        except Exception as exc:
            self.record_failure(exc)
            raise

    def capabilities(self) -> dict[str, Any]:
        capabilities = super().capabilities()
        capabilities.update(
            {
                "provider_name": self.provider_name,
                "gateway_type": self.gateway_type.value,
                "provider_version": self.provider_version,
                "api_version": self.API_VERSION,
                "crypto_exchange": True,
                "rest": True,
                "websocket": True,
                "http_streaming_supported": True,
                # This adapter currently performs REST acquisition. It does not
                # claim to consume a live websocket stream.
                "streaming": False,
                "historical_data": True,
                "historical_orders": True,
                "market_data": True,
                "quotes": True,
                "orders": True,
                "positions": True,
                "accounts": True,
                "balances": True,
                "equities": True,
                "margins": True,
                "executions": True,
                "trades": False,
                "trade_evidence_from_orders": False,
                "portfolio": True,
                "gateway": True,
                "symbols": True,
                "bars": False,
                "ticks": False,
                "mainnet": True,
                "testnet": True,
                "demo": True,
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
        diagnostics["bybit"] = {
            "adapter_version": self.ADAPTER_VERSION,
            "api_version": self.API_VERSION,
            "base_url": self.configuration.base_url,
            "websocket_url": self.configuration.websocket_url,
            "environment": self.configuration.environment,
            "categories": list(self.configuration.categories),
            "history_days": min(
                int(self.configuration.history_days),
                MAX_HISTORY_DAYS,
            ),
            "connection_state": self.state.value,
            "connected": self.is_connected,
            "authenticated": self.state == BybitState.ACTIVE,
            "connected_at": self.connected_at,
            "last_snapshot_at": self.last_snapshot_at,
            "api_key_fingerprint": self.api_key_fingerprint,
            "managed_accounts": list(self.managed_accounts),
            "accounts": len(self.accounts),
            "instruments": len(self.instruments),
            "market_data": len(self.market_data),
            "quotes": len(self.quotes),
            "orders": len(self.orders),
            "executions": len(self.executions),
            "positions": len(self.positions),
            "trades": len(self.trades),
            "warnings": len(self.warnings),
            "errors": len(self.errors),
        }
        return diagnostics


__all__ = [
    "BYBIT_MAINNET_API",
    "BYBIT_TESTNET_API",
    "BYBIT_DEMO_API",
    "BYBIT_MAINNET_WS",
    "BYBIT_TESTNET_WS",
    "BYBIT_DEMO_WS",
    "BybitSnapshot",
    "BybitConfiguration",
    "BybitState",
    "BybitAPIError",
    "BybitAdapter",
]
