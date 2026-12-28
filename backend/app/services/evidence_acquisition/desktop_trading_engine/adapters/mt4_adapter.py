"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

MetaTrader 4 Desktop Adapter
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Dict

from .base_adapter import BaseDesktopAdapter
from .bridges.mt4_bridge import MT4Bridge
from ..normalizer import desktop_evidence_normalizer
from ..verification import VerificationSnapshot


class MT4Adapter(BaseDesktopAdapter):
    """
    Thin adapter for MetaTrader 4.

    MT4 has no official Python API equivalent to MT5.

    Therefore this adapter communicates with an external
    bridge (EA / ZeroMQ / TCP / Named Pipe / etc.).

    The bridge implementation is intentionally outside TTL.

    This adapter performs only native evidence acquisition.

    It does not perform:

        • Translation
        • Validation
        • Verification
        • Business Logic
    """

    @staticmethod
    def _read_value(
        source: Any,
        *keys: str,
        default: Any = None,
    ) -> Any:
        """
        Read a value from either a mapping or an object without
        exposing provider-native objects downstream.
        """

        if source is None:
            return default

        if isinstance(source, dict):
            for key in keys:
                value = source.get(key)
                if value is not None:
                    return value
            return default

        for key in keys:
            value = getattr(source, key, None)
            if value is not None:
                return value

        return default

    @staticmethod
    def _to_utc(value: Any) -> datetime | None:
        """
        Convert supported MT4/bridge timestamps into explicit UTC.
        """

        if value is None:
            return None

        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=UTC)
            return value.astimezone(UTC)

        try:
            return datetime.fromtimestamp(
                float(value),
                tz=UTC,
            )
        except (
            TypeError,
            ValueError,
            OSError,
            OverflowError,
        ):
            return None

    @staticmethod
    def _to_record(
        value: Any,
    ) -> Dict[str, Any]:
        """
        Convert a bridge object into a plain dictionary.

        Provider-native objects must not escape the adapter boundary.
        Existing dictionaries are copied so downstream code cannot
        accidentally mutate bridge-owned structures.
        """

        if value is None:
            return {}

        if isinstance(value, dict):
            return dict(value)

        try:
            return dict(vars(value))
        except TypeError:
            return {"value": value}

    @classmethod
    def _to_records(
        cls,
        values: Any,
    ) -> list[Dict[str, Any]]:
        """
        Convert an iterable of bridge records into plain dictionaries.
        """

        if values is None:
            return []

        if isinstance(values, dict):
            return [dict(values)]

        if isinstance(values, (str, bytes)):
            return [{"value": values}]

        try:
            return [
                cls._to_record(value)
                for value in values
            ]
        except TypeError:
            return [cls._to_record(values)]

    def __init__(
        self,
        *,
        login: int | str | None = None,
        password: str | None = None,
        server: str | None = None,
        path: str | None = None,
        endpoint: str | None = None,
        environment: str = "development",
        pairing_token: str | None = None,
        workspace_id: int | str | None = None,
        connection_id: str | None = None,
        bridge: Any = None,
    ) -> None:
        """
        Construct the MT4 adapter using the canonical Desktop Engine
        connection boundary.

        The Provider Connections layer supplies the canonical MT4
        connection parameters.

        The MT4 bridge is provider-specific and is constructed here.
        """

        self.login_id = (
            int(login)
            if login not in (None, "")
            else None
        )

        self.password = password
        self.server = server
        self.path = path

        self.bridge = bridge or MT4Bridge(
            login=self.login_id,
            password=self.password,
            server=self.server,
            path=self.path,
            endpoint=endpoint,
            environment=environment,
            pairing_token=pairing_token,
            workspace_id=workspace_id,
            connection_id=connection_id,
        )

    @classmethod
    def from_connection_config(cls, *, credentials: dict[str, Any], environment: str) -> "MT4Adapter":
        values = dict(credentials or {})
        account = values.get("account") or values.get("login") or values.get("account_number") or values.get("user")
        return cls(
            login=account,
            password=values.get("password") or values.get("passwd"),
            server=values.get("server") or values.get("broker_server"),
            path=values.get("terminal_path") or values.get("path") or values.get("terminal"),
            endpoint=values.get("bridge_endpoint"),
            environment=environment,
            pairing_token=values.get("pairing_token"),
            workspace_id=values.get("mt4_workspace_id"),
            connection_id=values.get("mt4_connection_id"),
        )

    # ------------------------------------------------------------------
    # Provider Information
    # ------------------------------------------------------------------

    @property
    def provider_name(self) -> str:
        return "MetaTrader 4"

    @property
    def provider_version(self) -> str:
        if self.bridge is None:
            return "unknown"

        version = getattr(
            self.bridge,
            "version",
            None,
        )

        if callable(version):
            version = version()

        return str(version) if version is not None else "unknown"

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """
        Connect to the provider-specific MT4 bridge.
        """

        self.bridge.connect()

    def disconnect(self) -> None:
        """
        Disconnect from the provider-specific MT4 bridge.
        """

        self.bridge.disconnect()

    def is_connected(self) -> bool:
        """
        Determine whether the MT4 bridge is connected.
        """

        return bool(self.bridge.is_connected())

    # ------------------------------------------------------------------
    # Infrastructure Builders
    # ------------------------------------------------------------------

    def _build_terminal(self):

        terminal = self._to_record(
            self.bridge.terminal()
        )

        return {
            "terminal_id": self._read_value(
                terminal,
                "terminal_id",
                "id",
            ),
            "terminal_name": self._read_value(
                terminal,
                "terminal_name",
                "name",
            ),
            "platform_build": self._read_value(
                terminal,
                "platform_build",
                "build",
                "version",
            ),
            "executable_path": self._read_value(
                terminal,
                "executable_path",
                "path",
            ),
            "operating_system": self._read_value(
                terminal,
                "operating_system",
                "os",
            ),
            "architecture": self._read_value(
                terminal,
                "architecture",
            ),
            "language": self._read_value(
                terminal,
                "language",
            ),
            "timezone": self._read_value(
                terminal,
                "timezone",
            ),
        }

    def _build_user(self):

        user = getattr(
            self.bridge,
            "user",
            lambda: None,
        )()

        user = self._to_record(user)

        return {
            "user_id": self._read_value(
                user,
                "user_id",
                "id",
            ),
            "login": self._read_value(
                user,
                "login",
                "username",
                "account_id",
            ),
            "display_name": self._read_value(
                user,
                "display_name",
                "name",
            ),
            "email": self._read_value(
                user,
                "email",
            ),
            "company": self._read_value(
                user,
                "company",
            ),
            "authenticated": self.is_connected(),
        }

    def _build_broker(self):

        broker = getattr(
            self.bridge,
            "broker",
            lambda: None,
        )()

        broker = self._to_record(broker)

        return {
            "broker_id": self._read_value(
                broker,
                "broker_id",
                "id",
            ),
            "broker_name": self._read_value(
                broker,
                "broker_name",
                "name",
                "company",
            ),
        }

    def _build_server(self):
        server = {}

        try:
            server = self._to_record(
                self.bridge.server()
            )
        except Exception:
            # Server identity is already part of the authenticated
            # adapter configuration. Preserve it even if the bridge
            # metadata request is temporarily unavailable.
            server = {}

        server_name = self._read_value(
            server,
            "server_name",
            "name",
            "server",
        )

        if not server_name:
            server_name = self.server

        return {
            "server_id": self._read_value(
                server,
                "server_id",
                "id",
            ),
            "server_name": server_name,
            "server_address": self._read_value(
                server,
                "server_address",
                "address",
                "host",
            ),
            "server_region": self._read_value(
                server,
                "server_region",
                "region",
            ),
            "server_timezone": self._read_value(
                server,
                "server_timezone",
                "timezone",
            ),
            "server_location": self._read_value(
                server,
                "server_location",
                "location",
            ),
        }

    def _build_account(self):

        account = self._to_record(
            self.bridge.account()
        )

        return {
            "broker_account_id": self._read_value(
                account,
                "broker_account_id",
                "account_id",
                "account_number",
                "login",
                "id",
            ),
            "account_name": self._read_value(
                account,
                "account_name",
                "name",
            ),
            "account_alias": self._read_value(
                account,
                "account_alias",
                "alias",
            ),
            "account_type": self._read_value(
                account,
                "account_type",
                "type",
            ),
            "currency": self._read_value(
                account,
                "currency",
            ),
            "leverage": self._read_value(
                account,
                "leverage",
            ),
            "owner_name": self._read_value(
                account,
                "owner_name",
                "owner",
                "name",
            ),
            "trading_enabled": self._read_value(
                account,
                "trading_enabled",
                default=True,
            ),
            "read_only": self._read_value(
                account,
                "read_only",
                default=False,
            ),
            "hedging_enabled": self._read_value(
                account,
                "hedging_enabled",
            ),
            "netting_enabled": self._read_value(
                account,
                "netting_enabled",
            ),
            "margin_mode": self._read_value(
                account,
                "margin_mode",
            ),
            "account_state": self._read_value(
                account,
                "account_state",
            ),
        }

    # ------------------------------------------------------------------
    # Financial Builders
    # ------------------------------------------------------------------

    def _build_financial(self):

        financial = self._to_record(
            self.bridge.financial()
        )

        return {
            "balance": self._read_value(
                financial,
                "balance",
            ),
            "equity": self._read_value(
                financial,
                "equity",
            ),
            "margin": self._read_value(
                financial,
                "margin",
                "margin_used",
            ),
            "buying_power": self._read_value(
                financial,
                "buying_power",
                "margin_free",
                "available_funds",
                "free_margin",
            ),
        }

    # ------------------------------------------------------------------
    # Market Builders
    # ------------------------------------------------------------------

    @classmethod
    def _extract_symbol_name(cls, value: Any) -> str | None:
        """Extract a canonical instrument name from a provider record."""

        if value is None:
            return None

        name = cls._read_value(
            value,
            "symbol",
            "name",
            "symbol_name",
            "instrument",
        )

        if name is None:
            return None

        name = str(name).strip()
        return name or None

    @classmethod
    def _build_relevant_symbols(
        cls,
        *,
        positions: Any,
        orders: Any,
        deals: Any,
        trades: Any,
        history: Any,
        prices: Any,
        available_symbols: Any,
    ) -> list[dict[str, Any]]:
        """
        Build SYMBOL evidence only for instruments actually referenced by
        synchronized MT4 evidence.

        The bridge may expose a much larger terminal symbol universe than
        the account evidence uses. Normal synchronization must therefore be
        evidence-scoped, not terminal-universe-scoped.

        The provider's complete symbol response remains the authoritative
        source for symbol economics; this method only narrows which symbols
        are allowed into the synchronized package.
        """

        relevant: dict[str, str] = {}

        # Symbol synchronization is driven by evidence that directly
        # references an instrument. Completed history is evidence too, so
        # a historical trade on an instrument must make that instrument
        # eligible for synchronized SYMBOL evidence. Price snapshots never
        # expand the universe.
        history_records = (
            history.get("records", history.get("items", ()))
            if isinstance(history, dict) and ("records" in history or "items" in history)
            else history
        )
        for collection in (
            positions,
            orders,
            deals,
            trades,
            history_records,
        ):
            for item in collection or []:
                name = cls._extract_symbol_name(item)
                if not name:
                    continue

                relevant.setdefault(name.upper(), name)

        if not relevant:
            return []

        normalized: list[dict[str, Any]] = []

        for symbol in cls._to_records(available_symbols):
            name = cls._extract_symbol_name(symbol)
            if not name:
                continue

            if name.upper() not in relevant:
                continue

            normalized.append(
                {
                    "name": name,
                    "description": cls._read_value(
                        symbol,
                        "description",
                        "symbol_description",
                    ),
                    "path": cls._read_value(
                        symbol,
                        "path",
                    ),
                    "currency_base": cls._read_value(
                        symbol,
                        "currency_base",
                        "base_currency",
                    ),
                    "currency_profit": cls._read_value(
                        symbol,
                        "currency_profit",
                        "quote_currency",
                        "profit_currency",
                    ),
                    "currency_margin": cls._read_value(
                        symbol,
                        "currency_margin",
                        "margin_currency",
                    ),
                    "trade_mode": cls._read_value(
                        symbol,
                        "trade_mode",
                    ),
                    "digits": cls._read_value(
                        symbol,
                        "digits",
                    ),
                    "point": cls._read_value(
                        symbol,
                        "point",
                        "point_size",
                    ),
                    "trade_contract_size": cls._read_value(
                        symbol,
                        "trade_contract_size",
                        "contract_size",
                    ),
                    "trade_tick_size": cls._read_value(
                        symbol,
                        "trade_tick_size",
                        "tick_size",
                    ),
                    "trade_tick_value": cls._read_value(
                        symbol,
                        "trade_tick_value",
                        "tick_value",
                    ),
                    "volume_min": cls._read_value(
                        symbol,
                        "volume_min",
                        "minimum_volume",
                        "min_volume",
                    ),
                    "volume_max": cls._read_value(
                        symbol,
                        "volume_max",
                        "maximum_volume",
                        "max_volume",
                    ),
                    "volume_step": cls._read_value(
                        symbol,
                        "volume_step",
                        "volume_increment",
                    ),
                }
            )

        return sorted(
            normalized,
            key=lambda item: str(item.get("name") or "").upper(),
        )

    def _build_prices(self, *, relevant_symbol_names: set[str] | None = None):
        """Acquire price evidence, optionally scoped to synchronized symbols."""

        prices = self.bridge.prices()
        normalized = []

        for price in self._to_records(prices):
            name = self._extract_symbol_name(price)
            if not name:
                continue

            if relevant_symbol_names is not None and name.upper() not in relevant_symbol_names:
                continue

            normalized.append(
                {
                    "name": name,
                    "time": self._to_utc(
                        self._read_value(
                            price,
                            "time",
                            "timestamp",
                            "price_time",
                        )
                    ),
                    "bid": self._read_value(
                        price,
                        "bid",
                        "bid_price",
                    ),
                    "ask": self._read_value(
                        price,
                        "ask",
                        "ask_price",
                    ),
                    "last": self._read_value(
                        price,
                        "last",
                        "last_price",
                    ),
                    "volume": self._read_value(
                        price,
                        "volume",
                    ),
                    "volume_real": self._read_value(
                        price,
                        "volume_real",
                    ),
                }
            )

        return normalized

    # ------------------------------------------------------------------
    # Trading Builders
    # ------------------------------------------------------------------

    def _build_orders(self):

        orders = self.bridge.orders()

        normalized = []

        for order in self._to_records(orders):
            order_id = self._read_value(
                order,
                "order_id",
                "ticket",
                "id",
            )

            normalized.append(
                {
                    "order_id": (
                        str(order_id)
                        if order_id is not None
                        else None
                    ),
                    "symbol": self._read_value(
                        order,
                        "symbol",
                        "name",
                    ),
                    "volume_initial": self._read_value(
                        order,
                        "volume_initial",
                        "initial_volume",
                        "volume",
                    ),
                    "volume_current": self._read_value(
                        order,
                        "volume_current",
                        "remaining_volume",
                    ),
                    "order_type": self._read_value(
                        order,
                        "order_type",
                        "type",
                    ),
                    "side": self._read_value(
                        order,
                        "side",
                        "direction",
                    ),
                    "price_open": self._read_value(
                        order,
                        "price_open",
                        "open_price",
                        "price",
                    ),
                    "price_current": self._read_value(
                        order,
                        "price_current",
                        "current_price",
                    ),
                    "price_stoplimit": self._read_value(
                        order,
                        "price_stoplimit",
                        "stop_limit_price",
                    ),
                    "stop_loss": self._read_value(
                        order,
                        "stop_loss",
                        "sl",
                    ),
                    "take_profit": self._read_value(
                        order,
                        "take_profit",
                        "tp",
                    ),
                    "comment": self._read_value(
                        order,
                        "comment",
                    ),
                    "time": self._to_utc(
                        self._read_value(
                            order,
                            "time",
                            "time_setup",
                            "created_at",
                            "created_time",
                        )
                    ),
                    "time_done": self._to_utc(
                        self._read_value(
                            order,
                            "time_done",
                            "closed_at",
                            "completed_at",
                        )
                    ),
                }
            )

        return normalized

    def _build_executions(self):

        executions = self.bridge.executions()

        return self._to_records(executions)

    def _build_deals(self):

        deals = self.bridge.deals()

        normalized = []

        for deal in self._to_records(deals):
            deal_id = self._read_value(
                deal,
                "deal_id",
                "ticket",
                "id",
            )

            order_id = self._read_value(
                deal,
                "order_id",
                "order",
                "order_ticket",
            )

            normalized.append(
                {
                    "deal_id": (
                        str(deal_id)
                        if deal_id is not None
                        else None
                    ),
                    "order_id": (
                        str(order_id)
                        if order_id is not None
                        else None
                    ),
                    "execution_id": self._read_value(
                        deal,
                        "execution_id",
                        "execution",
                    ),
                    "deal_type": self._read_value(
                        deal,
                        "deal_type",
                        "type",
                    ),
                    "side": self._read_value(
                        deal,
                        "side",
                        "direction",
                    ),
                    "symbol": self._read_value(
                        deal,
                        "symbol",
                        "name",
                    ),
                    "volume": self._read_value(
                        deal,
                        "volume",
                        "quantity",
                    ),
                    "price": self._read_value(
                        deal,
                        "price",
                        "execution_price",
                    ),
                    "profit": self._read_value(
                        deal,
                        "profit",
                        "pnl",
                    ),
                    "realized_pnl": self._read_value(
                        deal,
                        "realized_pnl",
                        "realized_profit",
                        "profit",
                    ),
                    "commission": self._read_value(
                        deal,
                        "commission",
                    ),
                    "swap": self._read_value(
                        deal,
                        "swap",
                    ),
                    "fee": self._read_value(
                        deal,
                        "fee",
                        "fees",
                    ),
                    "deal_time": self._to_utc(
                        self._read_value(
                            deal,
                            "deal_time",
                            "time",
                            "timestamp",
                        )
                    ),
                    "comment": self._read_value(
                        deal,
                        "comment",
                    ),
                    "external_reference": self._read_value(
                        deal,
                        "external_reference",
                        "external_id",
                    ),
                }
            )

        return normalized

    @staticmethod
    def _mt4_order_side(order_type: Any) -> str | None:
        """Map MT4 market order types to canonical trade sides."""

        try:
            value = int(order_type)
        except (TypeError, ValueError):
            return None

        if value == 0:
            return "BUY"
        if value == 1:
            return "SELL"
        return None

    @classmethod
    def _build_history_derived_trades(
        cls,
        history: Any,
        symbols: Any,
    ) -> list[Dict[str, Any]]:
        """
        Convert completed MT4 history rows into canonical trade-shaped
        records when the bridge does not expose a native trade collection.

        Non-market records such as deposits (MT4 order type 6) are excluded.
        No exit/entry relationship is invented: each history row already
        contains its own open/close prices, times and realized profit.
        """

        symbol_metadata = {
            str(cls._extract_symbol_name(item)).upper(): item
            for item in cls._to_records(symbols)
            if cls._extract_symbol_name(item)
        }

        derived: list[Dict[str, Any]] = []
        history_records = (
            history.get("records", history.get("items", ()))
            if isinstance(history, dict) and ("records" in history or "items" in history)
            else history
        )

        for row in cls._to_records(history_records):
            symbol = cls._extract_symbol_name(row)
            if not symbol:
                # Deposit/balance or other non-market history records.
                continue

            side = cls._mt4_order_side(
                cls._read_value(row, "order_type", "type")
            )
            if side is None:
                # Pending/non-market types are not completed market trades.
                continue

            order_id = cls._read_value(
                row,
                "order_id",
                "ticket",
                "id",
            )
            if order_id is None:
                continue

            open_time = cls._to_utc(
                cls._read_value(
                    row,
                    "open_time",
                    "time",
                    "created_at",
                )
            )
            close_time = cls._to_utc(
                cls._read_value(
                    row,
                    "close_time",
                    "time_done",
                    "closed_at",
                )
            )

            # A completed trade requires both lifecycle endpoints.
            if open_time is None or close_time is None:
                continue

            metadata = symbol_metadata.get(symbol.upper(), {})
            trade_id = f"DERIVED-TRADE-{str(order_id)}"

            realized_pnl = cls._read_value(
                row,
                "profit",
                "realized_pnl",
                "pnl",
            )
            commission = cls._read_value(row, "commission")
            swap = cls._read_value(row, "swap")
            fees = cls._read_value(row, "fees", "fee")

            if fees is None:
                fees = 0.0

            derived.append(
                {
                    "trade_id": trade_id,
                    "broker_trade_id": str(order_id),
                    "order_id": str(order_id),
                    "execution_id": None,
                    "deal_id": None,
                    "entry_order_id": str(order_id),
                    "exit_order_id": str(order_id),
                    "entry_execution_id": None,
                    "exit_execution_id": None,
                    "entry_deal_id": None,
                    "exit_deal_id": None,
                    "broker_ticket": str(order_id),
                    "symbol": symbol,
                    "side": side,
                    "position_id": None,
                    "parent_trade_id": None,
                    "trade_status": "COMPLETED_DERIVED",
                    "volume": cls._read_value(
                        row,
                        "volume",
                        "quantity",
                    ),
                    "quantity": cls._read_value(
                        row,
                        "volume",
                        "quantity",
                    ),
                    "entry_price": cls._read_value(
                        row,
                        "open_price",
                        "entry_price",
                    ),
                    "exit_price": cls._read_value(
                        row,
                        "close_price",
                        "exit_price",
                    ),
                    "average_entry_price": cls._read_value(
                        row,
                        "open_price",
                        "entry_price",
                    ),
                    "average_exit_price": cls._read_value(
                        row,
                        "close_price",
                        "exit_price",
                    ),
                    "contract_size": cls._read_value(
                        metadata,
                        "trade_contract_size",
                        "contract_size",
                    ),
                    "point_size": cls._read_value(
                        metadata,
                        "point",
                        "point_size",
                    ),
                    "stop_loss": None,
                    "take_profit": None,
                    "realized_pnl": realized_pnl,
                    "unrealized_pnl": None,
                    "gross_pnl": realized_pnl,
                    "net_pnl": (
                        (realized_pnl or 0.0)
                        + (commission or 0.0)
                        + (swap or 0.0)
                        + (fees or 0.0)
                    ),
                    "net_profit": (
                        (realized_pnl or 0.0)
                        + (commission or 0.0)
                        + (swap or 0.0)
                        + (fees or 0.0)
                    ),
                    "commission": commission,
                    "swap": swap,
                    "fees": fees,
                    "slippage": None,
                    "strategy_id": None,
                    "strategy_name": None,
                    "opened_at": open_time,
                    "closed_at": close_time,
                    "comment": cls._read_value(row, "comment"),
                    "trade_reference": trade_id,
                }
            )

        return derived

    def _build_trades(
        self,
        *,
        history: Any = None,
        symbols: Any = None,
    ):
        """Acquire native trades; derive completed trades from MT4 history when absent."""

        native_trades = self._to_records(self.bridge.trades())
        if native_trades:
            return native_trades

        if history is None:
            return []

        return self._build_history_derived_trades(
            history=history,
            symbols=symbols,
        )

    def _build_positions(self):

        positions = self.bridge.positions()

        normalized = []

        for position in self._to_records(positions):
            position_id = self._read_value(
                position,
                "position_id",
                "ticket",
                "id",
            )

            broker_position_id = self._read_value(
                position,
                "broker_position_id",
                "identifier",
                "broker_id",
            )

            normalized.append(
                {
                    "position_id": (
                        str(position_id)
                        if position_id is not None
                        else None
                    ),
                    "broker_position_id": (
                        str(broker_position_id)
                        if broker_position_id is not None
                        else None
                    ),
                    "side": self._read_value(
                        position,
                        "side",
                        "direction",
                    ),
                    "symbol": self._read_value(
                        position,
                        "symbol",
                        "name",
                    ),
                    "volume": self._read_value(
                        position,
                        "volume",
                        "quantity",
                    ),
                    "open_price": self._read_value(
                        position,
                        "open_price",
                        "price_open",
                    ),
                    "current_price": self._read_value(
                        position,
                        "current_price",
                        "price_current",
                    ),
                    "stop_loss": self._read_value(
                        position,
                        "stop_loss",
                        "sl",
                    ),
                    "take_profit": self._read_value(
                        position,
                        "take_profit",
                        "tp",
                    ),
                    "unrealized_pnl": self._read_value(
                        position,
                        "unrealized_pnl",
                        "floating_profit",
                        "profit",
                    ),
                    "overnight_swap": self._read_value(
                        position,
                        "overnight_swap",
                        "swap",
                    ),
                    "comment": self._read_value(
                        position,
                        "comment",
                    ),
                    "external_reference": self._read_value(
                        position,
                        "external_reference",
                        "external_id",
                    ),

                    "position_status": (
                        self._read_value(
                            position,
                            "position_status",
                            "status",
                        )
                        or "OPEN"
                    ),

                    "time": self._to_utc(
                        self._read_value(
                            position,
                            "time",
                            "open_time",
                            "created_at",
                        )
                    ),

                    "time_update": self._to_utc(
                        self._read_value(
                            position,
                            "time_update",
                            "updated_at",
                        )
                    ),
                }
            )

        return normalized

    # ------------------------------------------------------------------
    # History Builders
    # ------------------------------------------------------------------

    def _build_history(self):
        history = self.bridge.history()
        if isinstance(history, dict) and ("records" in history or "items" in history):
            records = history.get("records", history.get("items", ()))
            coverage_start = self._read_value(
                history, "evidence_period_start", "coverage_period_start", "period_start"
            )
            coverage_end = self._read_value(
                history, "evidence_period_end", "coverage_period_end", "period_end"
            )
            query_start = self._read_value(history, "query_from_time", "from_time")
            query_end = self._read_value(history, "query_to_time", "to_time")
            coverage_is_explicit = coverage_start is not None and coverage_end is not None
            return {
                "records": self._to_records(records),
                "evidence_period_start": coverage_start,
                "evidence_period_end": coverage_end,
                "period_basis": (
                    self._read_value(history, "period_basis")
                    if coverage_is_explicit else None
                ),
                "query_from_time": query_start,
                "query_to_time": query_end,
                "query_interval_basis": (
                    self._read_value(history, "query_interval_basis")
                    or ("PROVIDER_QUERY_INTERVAL" if query_start is not None or query_end is not None else None)
                ),
            }
        return self._to_records(history)

    def _build_activity(self):

        return self._to_records(
            self.bridge.activity()
        )

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------

    def get_verification_snapshot(
        self,
    ) -> VerificationSnapshot:
        """
        Return provider-neutral verification facts.

        This method performs provider-native observation only.
        Verification decisions remain in the shared
        Desktop Verification Engine.
        """

        terminal = self._build_terminal()
        user = self._build_user()
        broker = self._build_broker()
        server = self._build_server()
        account = self._build_account()

        connected = self.is_connected()

        def read_value(source, *keys):
            if source is None:
                return None

            if isinstance(source, dict):
                for key in keys:
                    value = source.get(key)
                    if value is not None:
                        return value

            for key in keys:
                value = getattr(source, key, None)
                if value is not None:
                    return value

            if isinstance(source, (str, int)):
                return source

            return None

        account_id = read_value(
            account,
            "account_id",
            "broker_account_id",
            "account_number",
            "login",
            "id",
            "number",
        )

        if account_id is None:
            account_id = read_value(
                user,
                "account_id",
                "account_number",
                "login",
                "id",
                "number",
            )

        broker_value = read_value(
            broker,
            "name",
            "company",
            "broker",
            "broker_name",
        )

        if broker_value is None and isinstance(
            broker,
            (str, int),
        ):
            broker_value = str(broker)

        server_value = read_value(
            server,
            "name",
            "server",
            "server_name",
        )

        if server_value is None and isinstance(
            server,
            (str, int),
        ):
            server_value = str(server)

        terminal_version = read_value(
            terminal,
            "version",
            "version_string",
            "terminal_version",
            "build",
        )

        if terminal_version is None:
            terminal_version = self.provider_version

        return VerificationSnapshot(
            provider=self.provider_name,
            provider_version=self.provider_version,
            connected=connected,
            account_id=(
                str(account_id)
                if account_id is not None
                else None
            ),
            broker=(
                str(broker_value)
                if broker_value is not None
                else None
            ),
            server=(
                str(server_value)
                if server_value is not None
                else None
            ),
            terminal=self.provider_name,
            terminal_version=(
                str(terminal_version)
                if terminal_version is not None
                else None
            ),
            metadata={
                "terminal_available": terminal is not None,
                "user_available": user is not None,
                "broker_available": broker is not None,
                "server_available": server is not None,
                "account_available": account is not None,
            },
        )

    # ------------------------------------------------------------------
    # Evidence Acquisition
    # ------------------------------------------------------------------

    def acquire(self) -> Dict[str, Any]:
        """
        Acquire the complete MT4 native evidence surface.

        The returned payload is broker-independent and follows
        the canonical Desktop Trading Engine acquisition contract.
        """

        terminal = self._build_terminal()

        user = self._build_user()

        broker = self._build_broker()

        server = self._build_server()

        account = self._build_account()

        financial = self._build_financial()

        available_symbols = self.bridge.symbols()

        # Acquire trading/history evidence first so normal synchronization
        # can derive the minimal relevant symbol universe.
        orders = self._build_orders()

        executions = self._build_executions()

        deals = self._build_deals()

        positions = self._build_positions()

        history = self._build_history()

        native_trades = self._to_records(self.bridge.trades())

        symbols = self._build_relevant_symbols(
            positions=positions,
            orders=orders,
            deals=deals,
            trades=native_trades,
            history=history,
            prices=None,
            available_symbols=available_symbols,
        )

        trades = (
            native_trades
            if native_trades
            else self._build_history_derived_trades(
                history=history,
                symbols=symbols,
            )
        )

        relevant_symbol_names = {
            str(item.get("name")).upper()
            for item in symbols
            if item.get("name")
        }

        prices = self._build_prices(
            relevant_symbol_names=relevant_symbol_names,
        )

        activity = self._build_activity()

        payload = {

            # ----------------------------------------------------------
            # Connector Metadata
            # ----------------------------------------------------------

            "connector_name": self.provider_name,

            "connector_version": self.provider_version,

            "schema_version": "1.0",

            # ----------------------------------------------------------
            # Infrastructure
            # ----------------------------------------------------------

            "terminal": terminal,

            "user": user,

            "broker": broker,

            "server": server,

            "account": account,

            # ----------------------------------------------------------
            # Financial
            # ----------------------------------------------------------

            "financial": financial,

            # ----------------------------------------------------------
            # Market
            # ----------------------------------------------------------

            "symbols": symbols,

            "prices": prices,

            # ----------------------------------------------------------
            # Trading
            # ----------------------------------------------------------

            "orders": orders,

            "executions": executions,

            "deals": deals,

            "trades": trades,

            "positions": positions,

            # ----------------------------------------------------------
            # History
            # ----------------------------------------------------------

            "history": history,

            "activity": activity,
        }

        return desktop_evidence_normalizer.normalize(
            payload,
        )
        