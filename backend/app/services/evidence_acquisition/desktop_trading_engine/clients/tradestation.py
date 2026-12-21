"""TradeStation Desktop Engine client backed by TTL's existing OAuth/API adapter.

This module is an orchestration bridge, not a second TradeStation API client.
OAuth refresh, HTTP transport, account endpoints and provider normalization
remain owned by the Gateway Engine adapter.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping

from app.services.evidence_acquisition.gateway_engine.adapters.tradestation_adapter import (
    TRADESTATION_LIVE_API,
    TRADESTATION_SIM_API,
    TRADESTATION_TOKEN_URL,
    TradeStationAdapter as GatewayTradeStationAdapter,
    TradeStationConfiguration,
)


class TradeStationDesktopError(RuntimeError):
    """Base error for the TradeStation Desktop Engine client."""


class TradeStationAccountDiscoveryError(TradeStationDesktopError):
    """OAuth identity did not return any permitted brokerage accounts."""


class TradeStationAccountUnavailable(TradeStationDesktopError):
    """Requested account is not permitted to the authenticated OAuth identity."""


class TradeStationAccountSelectionRequired(TradeStationDesktopError):
    """Evidence acquisition requires an explicitly selected account."""


def _clean_string(value: Any) -> str | None:
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _account_id(account: Mapping[str, Any]) -> str | None:
    for key in ("AccountID", "account_id", "accountId", "id"):
        value = _clean_string(account.get(key))
        if value:
            return value
    return None


def _row_symbol(row: Mapping[str, Any]) -> str | None:
    for key in ("Symbol", "symbol", "UnderlyingSymbol", "underlying_symbol"):
        value = _clean_string(row.get(key))
        if value:
            return value.upper()
    return None


def _normalize_symbols(values: Iterable[Any]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        symbol = _clean_string(value)
        if symbol:
            symbol = symbol.upper()
            if symbol not in seen:
                seen.add(symbol)
                result.append(symbol)
    return result


class TradeStationDesktopClient:
    """Expose a selected TradeStation account through the Desktop client contract.

    Authentication may discover the OAuth identity's permitted accounts before
    one is selected. The client never chooses the first account automatically.
    All evidence endpoints are scoped to the exact customer-selected account.
    """

    def __init__(
        self,
        configuration: TradeStationConfiguration,
        *,
        selected_account_id: str | None = None,
        gateway_adapter: Any | None = None,
    ) -> None:
        self.configuration = configuration
        self.selected_account_id = _clean_string(selected_account_id)
        self._gateway = gateway_adapter or GatewayTradeStationAdapter(configuration)
        self._accounts: tuple[dict[str, Any], ...] = ()
        self._selected_account: dict[str, Any] | None = None
        self._observations: dict[str, Any] | None = None

    @classmethod
    def from_connection_config(
        cls,
        *,
        credentials: Mapping[str, Any],
        environment: str,
        gateway_adapter_factory: Callable[[TradeStationConfiguration], Any] | None = None,
    ) -> "TradeStationDesktopClient":
        """Build from server-resolved credentials; do not persist secrets here."""
        values = dict(credentials or {})

        def required(*names: str) -> str:
            for name in names:
                value = _clean_string(values.get(name))
                if value:
                    return value
            raise TradeStationDesktopError(
                f"TradeStation credential '{names[0]}' is not configured in the server-side credential bundle."
            )

        client_id = required("client_id", "tradestation_client_id")
        client_secret = required("client_secret", "tradestation_client_secret")
        refresh_token = _clean_string(values.get("refresh_token") or values.get("tradestation_refresh_token"))
        oauth_pending = bool(values.get("_ttl_tradestation_oauth_pending"))
        if not refresh_token and not oauth_pending:
            raise TradeStationDesktopError(
                "TradeStation refresh token is not available. Complete customer OAuth authorization first."
            )
        refresh_token = refresh_token or ""

        normalized_environment = str(environment or "live").strip().lower()
        if normalized_environment not in {"live", "production", "demo", "paper", "sandbox"}:
            raise TradeStationDesktopError("TradeStation environment must be live or demo.")
        is_demo = normalized_environment in {"demo", "paper", "sandbox"}

        requested_api_base = _clean_string(
            values.get("api_base") or values.get("tradestation_api_base")
        )
        if requested_api_base:
            api_base = requested_api_base.rstrip("/")
            if api_base not in {TRADESTATION_LIVE_API, TRADESTATION_SIM_API}:
                raise TradeStationDesktopError(
                    "TradeStation API base must be the official Live or Simulation endpoint."
                )
            if is_demo and api_base == TRADESTATION_LIVE_API:
                api_base = TRADESTATION_SIM_API
            elif not is_demo and api_base == TRADESTATION_SIM_API:
                raise TradeStationDesktopError(
                    "A Simulation API endpoint cannot be used for a Live connection."
                )
        else:
            api_base = TRADESTATION_SIM_API if is_demo else TRADESTATION_LIVE_API

        token_url = _clean_string(values.get("token_url") or values.get("tradestation_token_url")) or TRADESTATION_TOKEN_URL
        if token_url != TRADESTATION_TOKEN_URL:
            raise TradeStationDesktopError(
                "TradeStation OAuth token URL must use the official TTL-managed endpoint."
            )

        try:
            timeout_seconds = int(values.get("timeout_seconds", 30))
            historical_days = int(values.get("historical_days", values.get("history_days", 90)))
        except (TypeError, ValueError) as exc:
            raise TradeStationDesktopError(
                "TradeStation timeout and history settings must be integers."
            ) from exc
        timeout_seconds = max(5, min(timeout_seconds, 120))
        historical_days = max(1, min(historical_days, 90))

        raw_symbols = values.get("market_symbols") or values.get("tradestation_market_symbols") or ()
        if isinstance(raw_symbols, str):
            raw_symbols = raw_symbols.split(",")
        if not isinstance(raw_symbols, (list, tuple, set)):
            raise TradeStationDesktopError(
                "TradeStation market_symbols must be a list or comma-separated string."
            )
        market_symbols = _normalize_symbols(raw_symbols)[:200]

        configuration = TradeStationConfiguration(
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh_token,
            api_base=api_base,
            environment="demo" if is_demo else "live",
            token_url=token_url,
            timeout_seconds=timeout_seconds,
            historical_days=historical_days,
            market_symbols=market_symbols,
        )
        factory = gateway_adapter_factory or GatewayTradeStationAdapter
        return cls(
            configuration,
            selected_account_id=values.get("account_id"),
            gateway_adapter=factory(configuration),
        )

    @property
    def version(self) -> str:
        return str(getattr(self._gateway, "ADAPTER_VERSION", "unknown"))

    @property
    def refresh_token(self) -> str | None:
        """Current provider-issued token; TTL must encrypt before durable write."""
        return _clean_string(getattr(self._gateway, "refresh_token", None))

    @property
    def available_accounts(self) -> tuple[dict[str, Any], ...]:
        """Backend-only account list returned by the authenticated provider API."""
        return tuple(deepcopy(account) for account in self._accounts)

    def is_connected(self) -> bool:
        state = getattr(self._gateway, "is_connected", False)
        return bool(state() if callable(state) else state)

    def connect(self) -> None:
        if not bool(getattr(self._gateway, "is_initialized", False)):
            self._gateway.initialize()
        self._gateway.connect()
        try:
            accounts = self._gateway._acquire_accounts()
            self._accounts = tuple(
                deepcopy(account)
                for account in accounts
                if isinstance(account, dict) and _account_id(account)
            )
            if not self._accounts:
                raise TradeStationAccountDiscoveryError(
                    "TradeStation OAuth succeeded, but no permitted brokerage accounts were returned."
                )
            if self.selected_account_id is not None:
                selected = next(
                    (
                        account for account in self._accounts
                        if _account_id(account) == self.selected_account_id
                    ),
                    None,
                )
                if selected is None:
                    raise TradeStationAccountUnavailable(
                        "The selected TradeStation account is not available to this OAuth identity."
                    )
                self._selected_account = deepcopy(selected)
            else:
                # Discovery does not imply selection, even for one account.
                self._selected_account = None
            self._observations = None
        except Exception:
            try:
                self._gateway.disconnect()
            finally:
                self._accounts = ()
                self._selected_account = None
            raise

    def disconnect(self) -> None:
        try:
            self._gateway.disconnect()
        finally:
            self._accounts = ()
            self._selected_account = None
            self._observations = None

    def terminal(self) -> dict[str, Any]:
        return {
            "terminal_name": "TradeStation",
            "version": self.version,
            "connected": self.is_connected(),
        }

    def user(self) -> None:
        # Brokerage account metadata is not promoted into distinct USER evidence.
        return None

    def broker(self) -> dict[str, str]:
        return {"name": "TradeStation", "company": "TradeStation"}

    def server(self) -> dict[str, Any] | None:
        if self._selected_account is None:
            return None
        name = (
            self._selected_account.get("Server")
            or self._selected_account.get("server")
            or self._selected_account.get("server_name")
        )
        return {"server_name": str(name)} if name else None

    def account(self) -> dict[str, Any] | None:
        if self._selected_account is None:
            return None
        raw = deepcopy(self._selected_account)
        selected_id = _account_id(raw)
        raw.update(
            {
                "account_id": selected_id,
                "broker_account_id": selected_id,
                "currency": raw.get("Currency") or raw.get("currency"),
                "account_name": raw.get("AccountName") or raw.get("account_name") or raw.get("Name"),
                "company": raw.get("Company") or raw.get("company") or "TradeStation",
                "environment": self.configuration.environment,
            }
        )
        return raw

    def _require_selected_account_id(self) -> str:
        if not self.is_connected():
            raise TradeStationDesktopError("TradeStation is not connected.")
        if self._selected_account is None or self.selected_account_id is None:
            raise TradeStationAccountSelectionRequired(
                "Select an explicitly authorized TradeStation account before evidence acquisition."
            )
        return self.selected_account_id

    def _load_observations(self) -> dict[str, Any]:
        if self._observations is not None:
            return self._observations

        account_id = self._require_selected_account_id()
        environment = self.configuration.environment
        observed_at = datetime.now(timezone.utc).isoformat()

        # Every data request is scoped to the exact customer-selected account.
        raw_balances = self._gateway._acquire_balances([account_id])
        raw_positions = self._gateway._acquire_positions([account_id])
        raw_orders = self._gateway._acquire_orders([account_id])
        raw_history = self._gateway._acquire_historical_orders([account_id])

        symbols = list(self.configuration.market_symbols)
        symbols.extend(
            _row_symbol(row)
            for row in raw_positions + raw_orders + raw_history
            if isinstance(row, dict)
        )
        symbols = _normalize_symbols(symbols)

        raw_quotes = self._gateway._acquire_quotes(symbols) if symbols else []
        raw_instruments = self._gateway._acquire_symbol_details(symbols) if symbols else []

        balances = [
            self._gateway._normalize_balance(row, environment, observed_at)
            for row in raw_balances if isinstance(row, dict)
        ]
        positions = [
            self._gateway._normalize_position(row, environment, observed_at)
            for row in raw_positions if isinstance(row, dict)
        ]
        orders = [
            self._gateway._normalize_order(row, environment)
            for row in raw_orders if isinstance(row, dict)
        ]
        history = [
            self._gateway._normalize_order(row, environment)
            for row in raw_history if isinstance(row, dict)
        ]

        executions: list[dict[str, Any]] = []
        for order in raw_orders + raw_history:
            if not isinstance(order, dict):
                continue
            for leg in self._gateway._legs(order):
                execution = self._gateway._normalize_execution(order, leg, environment)
                if execution is not None:
                    executions.append(execution)

        quotes = [
            normalized
            for row in raw_quotes if isinstance(row, dict)
            for normalized in [self._gateway._normalize_quote(row, environment, observed_at)]
            if normalized is not None
        ]
        normalized_symbols: list[dict[str, Any]] = []
        for row in raw_instruments:
            if isinstance(row, dict) and (symbol := _row_symbol(row)):
                normalized_symbols.append({**row, "symbol": symbol})
        known_symbols = {row["symbol"] for row in normalized_symbols}
        normalized_symbols.extend(
            {"symbol": symbol}
            for symbol in symbols
            if symbol not in known_symbols
        )

        financial: dict[str, Any] = {"account_id": account_id, "balances": balances}
        if len(balances) == 1:
            for key in (
                "currency", "balance", "equity", "cash_balance",
                "margin", "buying_power", "account_value",
            ):
                if key in balances[0]:
                    financial[key] = balances[0][key]

        self._observations = {
            "financial": financial,
            "symbols": normalized_symbols,
            "prices": quotes,
            "orders": orders,
            "executions": executions,
            "positions": positions,
            "history": history,
        }
        return self._observations

    def financial(self) -> dict[str, Any]:
        return deepcopy(self._load_observations()["financial"])

    def symbols(self) -> list[dict[str, Any]]:
        return deepcopy(self._load_observations()["symbols"])

    def prices(self) -> list[dict[str, Any]]:
        return deepcopy(self._load_observations()["prices"])

    def orders(self) -> list[dict[str, Any]]:
        return deepcopy(self._load_observations()["orders"])

    def executions(self) -> list[dict[str, Any]]:
        return deepcopy(self._load_observations()["executions"])

    def deals(self) -> list[dict[str, Any]]:
        # Provider orders/fills are not a separate DEAL contract.
        return []

    def trades(self) -> list[dict[str, Any]]:
        # Never synthesize round-trip trades from orders or executions.
        return []

    def positions(self) -> list[dict[str, Any]]:
        return deepcopy(self._load_observations()["positions"])

    def history(self) -> list[dict[str, Any]]:
        return deepcopy(self._load_observations()["history"])

    def activity(self) -> list[dict[str, Any]]:
        # No separate activity endpoint is claimed by the current API adapter.
        return []


__all__ = [
    "TradeStationDesktopClient",
    "TradeStationDesktopError",
    "TradeStationAccountDiscoveryError",
    "TradeStationAccountUnavailable",
    "TradeStationAccountSelectionRequired",
]
