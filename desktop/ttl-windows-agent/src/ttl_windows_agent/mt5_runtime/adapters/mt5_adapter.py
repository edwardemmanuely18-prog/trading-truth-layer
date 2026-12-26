"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

MetaTrader 5 Desktop Adapter
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from importlib import import_module
from typing import Any, Dict, Optional

# MT5 is a Windows desktop integration, not a required dependency of the
# hosted Linux API. Load it when available without preventing application
# startup when the native package is absent.
mt5: Any = None
try:
    mt5 = import_module("MetaTrader5")
except ModuleNotFoundError as exc:
    if exc.name != "MetaTrader5":
        raise

class MT5RuntimeUnavailableError(RuntimeError):
    """The native Windows MetaTrader 5 runtime is unavailable on this host."""


_MT5_UNAVAILABLE_MESSAGE = (
    "MetaTrader 5 desktop integration is unavailable in this runtime. "
    "The official MetaTrader5 Python package requires Windows and a local "
    "MT5 terminal. Run MT5 acquisition on the Windows desktop runtime."
)

from .base_adapter import BaseDesktopAdapter

from ..normalizer import desktop_evidence_normalizer

from ..verification import VerificationSnapshot


MT5_EVIDENCE_CATEGORIES = frozenset({
    "trades", "orders", "deals", "positions", "account", "balance", "equity",
    "margin", "buying_power", "broker", "server", "terminal",
    "symbols", "prices", "history",
})

class MT5Adapter(BaseDesktopAdapter):
    """
    Thin adapter over the official MetaTrader 5 Python API.

    This adapter performs only native evidence acquisition.

    It does not perform:

        • Translation
        • Validation
        • Verification
        • Business Logic
    """

    @staticmethod
    def _require_runtime() -> None:
        if mt5 is None:
            raise MT5RuntimeUnavailableError(_MT5_UNAVAILABLE_MESSAGE)

    def __init__(
        self,
        *,
        login: Optional[int] = None,
        password: Optional[str] = None,
        server: Optional[str] = None,
        path: Optional[str] = None,
        history_days: int = 30,
        evidence_categories: set[str] | None = None,
        history_since: datetime | None = None,
    ) -> None:
        self.login_id = login
        self.password = password
        self.server = server
        self.path = path
        self.history_days = max(1, min(90, int(history_days)))
        if history_since is not None:
            if (
                not isinstance(history_since, datetime)
                or history_since.tzinfo is None
                or history_since.utcoffset() is None
            ):
                raise ValueError("The MT5 incremental checkpoint must be timezone-aware.")
            normalized_history_since = history_since.astimezone(UTC)
            if normalized_history_since >= datetime.now(UTC):
                raise ValueError("The MT5 incremental checkpoint must be in the past.")
            self.history_since = normalized_history_since
        else:
            self.history_since = None
        selected_categories = (
            set(MT5_EVIDENCE_CATEGORIES)
            if evidence_categories is None
            else set(evidence_categories)
        )
        if not selected_categories or not selected_categories.issubset(MT5_EVIDENCE_CATEGORIES):
            raise ValueError("The requested MT5 evidence scope contains unsupported or empty categories.")
        self.evidence_categories = selected_categories

        # Do not print account identifiers, servers or filesystem paths.
        # Adapter diagnostics should be emitted through the application's
        # structured logger with sensitive fields redacted.

    # ------------------------------------------------------------------
    # Provider Information
    # ------------------------------------------------------------------

    @property
    def provider_name(self) -> str:
        return "MetaTrader 5"

    @property
    def provider_version(self) -> str:
        if mt5 is None:
            return "unavailable"

        version = mt5.version()

        if version:
            return ".".join(map(str, version))

        return "unknown"

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """
        Initialize the MT5 terminal.
        """

        self._require_runtime()

        if not mt5.initialize(path=self.path):
            raise RuntimeError(
                f"MT5 initialization failed: {mt5.last_error()}"
            )

        if self.login_id is not None:

            if not mt5.login(
                login=self.login_id,
                password=self.password,
                server=self.server,
            ):
                raise RuntimeError(
                    f"MT5 login failed: {mt5.last_error()}"
                )

    def disconnect(self) -> None:
        """
        Shutdown MT5.
        """

        if mt5 is not None:
            mt5.shutdown()

    def is_connected(self) -> bool:
        """
        Determine whether MT5 is connected.
        """

        return mt5 is not None and mt5.terminal_info() is not None

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------

    def get_verification_snapshot(
        self,
    ) -> VerificationSnapshot:
        """
        Return provider-neutral verification facts from MT5.

        This method performs provider-native observation only.
        Verification decisions remain in the shared
        Desktop Verification Engine.
        """

        self._require_runtime()

        terminal = mt5.terminal_info()
        account = mt5.account_info()

        connected = terminal is not None

        account_id = None
        broker = None
        server = self.server

        if account is not None:
            account_login = getattr(
                account,
                "login",
                None,
            )

            if account_login is not None:
                account_id = str(account_login)

            broker = getattr(
                account,
                "company",
                None,
            )

            account_server = getattr(
                account,
                "server",
                None,
            )

            if account_server:
                server = account_server

        terminal_version = None

        version = mt5.version()

        if version:
            terminal_version = ".".join(
                map(str, version)
            )

        return VerificationSnapshot(
            provider=self.provider_name,
            provider_version=self.provider_version,
            connected=connected,
            account_id=account_id,
            broker=broker,
            server=server,
            terminal="MetaTrader 5",
            terminal_version=terminal_version,
            metadata={
                "terminal_available": terminal is not None,
                "account_available": account is not None,
            },
        )

    # ------------------------------------------------------------------
    # Evidence Acquisition
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Infrastructure Builders
    # ------------------------------------------------------------------

    def _build_terminal(self):

        return mt5.terminal_info()


    def _build_account(self):

        return mt5.account_info()


    # ------------------------------------------------------------------
    # Market Builders
    # ------------------------------------------------------------------

    def _build_symbols(self):
        """
        Explicit full-terminal symbol acquisition.

        Normal synchronization must use _build_relevant_symbols() instead.
        """
        symbols = mt5.symbols_get()

        if symbols is None:
            return []

        normalized = []

        for symbol in symbols:
            normalized.append(
                {
                    "name": getattr(
                        symbol,
                        "name",
                        None,
                    ),

                    "description": getattr(
                        symbol,
                        "description",
                        None,
                    ),

                    "path": getattr(
                        symbol,
                        "path",
                        None,
                    ),

                    "currency_base": getattr(
                        symbol,
                        "currency_base",
                        None,
                    ),

                    "currency_profit": getattr(
                        symbol,
                        "currency_profit",
                        None,
                    ),

                    "currency_margin": getattr(
                        symbol,
                        "currency_margin",
                        None,
                    ),

                    "trade_mode": getattr(
                        symbol,
                        "trade_mode",
                        None,
                    ),

                    "digits": getattr(
                        symbol,
                        "digits",
                        None,
                    ),

                    "point": getattr(
                        symbol,
                        "point",
                        None,
                    ),

                    "trade_contract_size": getattr(
                        symbol,
                        "trade_contract_size",
                        None,
                    ),

                    "trade_tick_size": getattr(
                        symbol,
                        "trade_tick_size",
                        None,
                    ),

                    "trade_tick_value": getattr(
                        symbol,
                        "trade_tick_value",
                        None,
                    ),

                    "volume_min": getattr(
                        symbol,
                        "volume_min",
                        None,
                    ),

                    "volume_max": getattr(
                        symbol,
                        "volume_max",
                        None,
                    ),

                    "volume_step": getattr(
                        symbol,
                        "volume_step",
                        None,
                    ),
                }
            )

        return normalized

    def _build_prices(
        self,
        symbols,
    ):
        prices = []

        for symbol in symbols or []:

            if isinstance(symbol, dict):
                symbol_name = (
                    symbol.get("name")
                    or symbol.get("symbol")
                    or symbol.get("symbol_name")
                )
            else:
                symbol_name = getattr(
                    symbol,
                    "name",
                    None,
                )

            if not symbol_name:
                continue

            tick = mt5.symbol_info_tick(
                symbol_name,
            )

            if tick is None:
                continue

            prices.append(
                {
                    "name": symbol_name,
                    "time": self._map_mt5_time(
                        getattr(
                            tick,
                            "time",
                            None,
                        )
                    ),
                    "bid": getattr(
                        tick,
                        "bid",
                        None,
                    ),
                    "ask": getattr(
                        tick,
                        "ask",
                        None,
                    ),
                    "last": getattr(
                        tick,
                        "last",
                        None,
                    ),
                    "volume": getattr(
                        tick,
                        "volume",
                        None,
                    ),
                    "volume_real": getattr(
                        tick,
                        "volume_real",
                        None,
                    ),
                }
            )

        return prices

    # ------------------------------------------------------------------
    # Canonical Trading Mappers
    # ------------------------------------------------------------------

    @staticmethod
    def _map_mt5_side(
        value: Any,
    ) -> str | None:
        """
        Convert the MT5 position/deal direction enum into the
        provider-neutral canonical side.

        MT5:
            0 -> BUY
            1 -> SELL
        """

        if value is None:
            return None

        if value == getattr(mt5, "ORDER_TYPE_BUY", 0):
            return "BUY"

        if value == getattr(mt5, "ORDER_TYPE_SELL", 1):
            return "SELL"

        return None

    @staticmethod
    def _map_mt5_position_side(
        value: Any,
    ) -> str | None:
        """
        Convert MT5 position direction into canonical side.
        """

        if value is None:
            return None

        if value == getattr(
            mt5,
            "POSITION_TYPE_BUY",
            0,
        ):
            return "BUY"

        if value == getattr(
            mt5,
            "POSITION_TYPE_SELL",
            1,
        ):
            return "SELL"

        return None

    @staticmethod
    def _map_mt5_deal_side(
        value: Any,
    ) -> str | None:
        """
        Convert MT5 deal direction into canonical side.

        Non-directional deal types such as BALANCE are intentionally
        returned as None.
        """

        if value is None:
            return None

        if value == getattr(
            mt5,
            "DEAL_TYPE_BUY",
            0,
        ):
            return "BUY"

        if value == getattr(
            mt5,
            "DEAL_TYPE_SELL",
            1,
        ):
            return "SELL"

        return None

    @staticmethod
    def _map_mt5_deal_type(
        value: Any,
    ) -> str | None:
        """Map native MT5 DEAL_TYPE values without applying ORDER_TYPE labels."""
        if value is None:
            return None

        mapping = {
            getattr(mt5, "DEAL_TYPE_BUY", 0): "BUY",
            getattr(mt5, "DEAL_TYPE_SELL", 1): "SELL",
            getattr(mt5, "DEAL_TYPE_BALANCE", 2): "BALANCE",
            getattr(mt5, "DEAL_TYPE_CREDIT", 3): "CREDIT",
            getattr(mt5, "DEAL_TYPE_CHARGE", 4): "CHARGE",
            getattr(mt5, "DEAL_TYPE_CORRECTION", 5): "CORRECTION",
            getattr(mt5, "DEAL_TYPE_BONUS", 6): "BONUS",
            getattr(mt5, "DEAL_TYPE_COMMISSION", 7): "COMMISSION",
            getattr(mt5, "DEAL_TYPE_COMMISSION_DAILY", 8): "COMMISSION_DAILY",
            getattr(mt5, "DEAL_TYPE_COMMISSION_MONTHLY", 9): "COMMISSION_MONTHLY",
            getattr(mt5, "DEAL_TYPE_COMMISSION_AGENT_DAILY", 10): "COMMISSION_AGENT_DAILY",
            getattr(mt5, "DEAL_TYPE_COMMISSION_AGENT_MONTHLY", 11): "COMMISSION_AGENT_MONTHLY",
            getattr(mt5, "DEAL_TYPE_INTEREST", 12): "INTEREST",
            getattr(mt5, "DEAL_TYPE_BUY_CANCELED", 13): "BUY_CANCELED",
            getattr(mt5, "DEAL_TYPE_SELL_CANCELED", 14): "SELL_CANCELED",
            getattr(mt5, "DEAL_TYPE_DIVIDEND", 15): "DIVIDEND",
            getattr(mt5, "DEAL_TYPE_DIVIDEND_FRANKED", 16): "DIVIDEND_FRANKED",
            getattr(mt5, "DEAL_TYPE_TAX", 17): "TAX",
        }
        return mapping.get(value, str(value))


    @staticmethod
    def _map_mt5_order_type(
        value: Any,
    ) -> str | None:
        """
        Preserve MT5 order/deal type information without exposing
        provider-specific enum values downstream.
        """

        if value is None:
            return None

        mapping = {
            getattr(mt5, "ORDER_TYPE_BUY", 0): "BUY",
            getattr(mt5, "ORDER_TYPE_SELL", 1): "SELL",
            getattr(mt5, "ORDER_TYPE_BUY_LIMIT", 2): "BUY_LIMIT",
            getattr(mt5, "ORDER_TYPE_SELL_LIMIT", 3): "SELL_LIMIT",
            getattr(mt5, "ORDER_TYPE_BUY_STOP", 4): "BUY_STOP",
            getattr(mt5, "ORDER_TYPE_SELL_STOP", 5): "SELL_STOP",
            getattr(mt5, "ORDER_TYPE_BUY_STOP_LIMIT", 6): "BUY_STOP_LIMIT",
            getattr(mt5, "ORDER_TYPE_SELL_STOP_LIMIT", 7): "SELL_STOP_LIMIT",
        }

        return mapping.get(
            value,
            str(value),
        )

    @staticmethod
    def _map_mt5_time(
        value: Any,
    ) -> datetime | None:
        """
        Convert an MT5 unix timestamp into an explicit UTC datetime.
        """

        if value is None:
            return None

        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(
                    tzinfo=UTC
                )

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

    def _build_orders(self):

        orders = mt5.orders_get()

        if orders is None:
            return []

        normalized = []

        for order in orders:

            order_id = getattr(
                order,
                "ticket",
                None,
            )

            normalized.append(
                {
                    "order_id": (
                        str(order_id)
                        if order_id is not None
                        else None
                    ),

                    "symbol": getattr(
                        order,
                        "symbol",
                        None,
                    ),

                    "volume_initial": getattr(
                        order,
                        "volume_initial",
                        None,
                    ),

                    "volume_current": getattr(
                        order,
                        "volume_current",
                        None,
                    ),

                    "order_type": self._map_mt5_order_type(
                        getattr(
                            order,
                            "type",
                            None,
                        )
                    ),

                    "side": self._map_mt5_side(
                        getattr(
                            order,
                            "type",
                            None,
                        )
                    ),

                    "price_open": getattr(
                        order,
                        "price_open",
                        None,
                    ),

                    "price_current": getattr(
                        order,
                        "price_current",
                        None,
                    ),

                    "price_stoplimit": getattr(
                        order,
                        "price_stoplimit",
                        None,
                    ),

                    "stop_loss": getattr(
                        order,
                        "sl",
                        None,
                    ),

                    "take_profit": getattr(
                        order,
                        "tp",
                        None,
                    ),

                    "comment": getattr(
                        order,
                        "comment",
                        None,
                    ),

                    "time": self._map_mt5_time(
                        getattr(
                            order,
                            "time_setup",
                            None,
                        )
                    ),

                    "time_done": self._map_mt5_time(
                        getattr(
                            order,
                            "time_done",
                            None,
                        )
                    ),
                }
            )

        return normalized


    def _build_positions(self):

        positions = mt5.positions_get()

        if positions is None:
            return []

        normalized = []

        for position in positions:

            position_id = getattr(
                position,
                "ticket",
                None,
            )

            normalized.append(
                {
                    "position_id": (
                        str(position_id)
                        if position_id is not None
                        else None
                    ),

                    "broker_position_id": (
                        str(
                            getattr(
                                position,
                                "identifier",
                                ""
                            )
                        )
                        if getattr(
                            position,
                            "identifier",
                            None,
                        ) is not None
                        else None
                    ),

                    "side": self._map_mt5_position_side(
                        getattr(
                            position,
                            "type",
                            None,
                        )
                    ),

                    "position_status": "OPEN",

                    "symbol": getattr(
                        position,
                        "symbol",
                        None,
                    ),

                    "volume": getattr(
                        position,
                        "volume",
                        None,
                    ),

                    "open_price": getattr(
                        position,
                        "price_open",
                        None,
                    ),

                    "current_price": getattr(
                        position,
                        "price_current",
                        None,
                    ),

                    "stop_loss": getattr(
                        position,
                        "sl",
                        None,
                    ),

                    "take_profit": getattr(
                        position,
                        "tp",
                        None,
                    ),

                    "unrealized_pnl": getattr(
                        position,
                        "profit",
                        None,
                    ),

                    "overnight_swap": getattr(
                        position,
                        "swap",
                        None,
                    ),

                    "comment": getattr(
                        position,
                        "comment",
                        None,
                    ),

                    "external_reference": getattr(
                        position,
                        "external_id",
                        None,
                    ),

                    "time": self._map_mt5_time(
                        getattr(
                            position,
                            "time",
                            None,
                        )
                    ),

                    "time_update": self._map_mt5_time(
                        getattr(
                            position,
                            "time_update",
                            None,
                        )
                    ),
                }
            )

        return normalized


    # ------------------------------------------------------------------
    # History Builders
    # ------------------------------------------------------------------

    def _build_deals(
        self,
        start_time,
        end_time,
    ):

        deals = mt5.history_deals_get(
            start_time,
            end_time,
        )

        if deals is None:
            raise RuntimeError(
                f"history_deals_get failed: {mt5.last_error()}"
            )

        normalized = []

        for deal in deals:

            deal_id = getattr(
                deal,
                "ticket",
                None,
            )

            order_id = getattr(
                deal,
                "order",
                None,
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

                    "execution_id": None,

                    "deal_type": self._map_mt5_deal_type(
                        getattr(
                            deal,
                            "type",
                            None,
                        )
                    ),

                    "side": self._map_mt5_deal_side(
                        getattr(
                            deal,
                            "type",
                            None,
                        )
                    ),

                    "symbol": getattr(
                        deal,
                        "symbol",
                        None,
                    ),

                    "volume": getattr(
                        deal,
                        "volume",
                        None,
                    ),

                    "price": getattr(
                        deal,
                        "price",
                        None,
                    ),

                    "profit": getattr(
                        deal,
                        "profit",
                        None,
                    ),

                    "realized_pnl": getattr(
                        deal,
                        "profit",
                        None,
                    ),

                    "commission": getattr(
                        deal,
                        "commission",
                        None,
                    ),

                    "swap": getattr(
                        deal,
                        "swap",
                        None,
                    ),

                    "fee": getattr(
                        deal,
                        "fee",
                        None,
                    ),

                    "deal_time": self._map_mt5_time(
                        getattr(
                            deal,
                            "time",
                            None,
                        )
                    ),

                    "comment": getattr(
                        deal,
                        "comment",
                        None,
                    ),

                    "external_reference": getattr(
                        deal,
                        "external_id",
                        None,
                    ),
                }
            )

        return normalized


    def _build_history(
        self,
        start_time,
        end_time,
    ):

        history = mt5.history_orders_get(
            start_time,
            end_time,
        )

        if history is None:

            raise RuntimeError(

                f"history_orders_get failed: {mt5.last_error()}"

            )

        return history

    def acquire_scoped_deals(
        self,
        *,
        account_id: str,
        start_time: datetime,
        end_time: datetime,
    ) -> Dict[str, Any]:
        """Acquire only bounded historical DEAL records for one verified account.

        This narrow entry point exists for claim-scoped IEC execution. It does
        not call the wide ``acquire()`` method, and it does not retrieve current
        orders/positions, account balance/equity snapshots, market prices,
        symbols, or other evidence families. MT5's history API returns native
        deal rows, so downstream IEC must project authorized fields before UEA.
        """
        self._require_runtime()

        if not isinstance(account_id, str) or not account_id.strip():
            raise ValueError("account_id must be explicitly supplied")
        if not isinstance(start_time, datetime) or not isinstance(end_time, datetime):
            raise ValueError("start_time and end_time must be datetimes")
        for field_name, value in (("start_time", start_time), ("end_time", end_time)):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{field_name} must be timezone-aware")
        start_time = start_time.astimezone(UTC)
        end_time = end_time.astimezone(UTC)
        if start_time > end_time:
            raise ValueError("start_time cannot be after end_time")
        if end_time > datetime.now(UTC):
            raise ValueError("end_time cannot be in the future")

        # MT5 account history is scoped to the currently authenticated terminal
        # account. Verify that native account before requesting any history.
        account = self._build_account()
        current_login = getattr(account, "login", None)
        if current_login is None or str(current_login) != account_id.strip():
            raise PermissionError("connected MT5 account does not match the authorized account scope")

        deals = self._build_deals(start_time, end_time)
        payload = {
            "connector_name": self.provider_name,
            "connector_version": self.provider_version,
            "schema_version": "1.0",
            # Keep only the minimum account identity required to attach the
            # records to their source. Do not include live financial state.
            "terminal": {},
            "user": None,
            "broker": None,
            "server": None,
            "account": {"login": current_login},
            "financial": {},
            "symbols": [],
            "prices": [],
            "orders": [],
            "executions": [],
            "deals": deals,
            "trades": [],
            "positions": [],
            "history": [],
            "activity": [],
        }
        return desktop_evidence_normalizer.normalize(payload)


    @staticmethod
    def _extract_symbol_name(value: Any) -> str | None:
        """
        Extract a symbol name from either a normalized provider record
        (dict-like) or a native MT5 object.
        """

        if value is None:
            return None

        if isinstance(value, dict):
            name = (
                value.get("symbol")
                or value.get("instrument")
                or value.get("name")
            )
        else:
            name = getattr(value, "symbol", None)

            if not name:
                name = getattr(value, "instrument", None)

            if not name:
                name = getattr(value, "name", None)

        if not name:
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
        history: Any,
    ) -> list[dict[str, Any]]:
        """
        Build SYMBOL evidence only for instruments referenced by the
        synchronization payload.

        Normal synchronization must not expand the entire terminal symbol
        universe. We therefore derive the symbol set from current positions,
        active orders, acquired deals, and historical orders, then fetch the
        authoritative symbol metadata only for those names.
        """

        symbol_names: dict[str, str] = {}

        for collection in (
            positions,
            orders,
            deals,
            history,
        ):
            for item in collection or []:
                name = cls._extract_symbol_name(item)

                if not name:
                    continue

                key = name.upper()

                if key not in symbol_names:
                    symbol_names[key] = name

        normalized_symbols: list[dict[str, Any]] = []

        for key in sorted(symbol_names):
            name = symbol_names[key]
            symbol = mt5.symbol_info(name)

            if symbol is None:
                continue

            normalized_symbols.append(
                {
                    "name": getattr(symbol, "name", name),
                    "description": getattr(
                        symbol,
                        "description",
                        None,
                    ),
                    "path": getattr(
                        symbol,
                        "path",
                        None,
                    ),
                    "currency_base": getattr(
                        symbol,
                        "currency_base",
                        None,
                    ),
                    "currency_profit": getattr(
                        symbol,
                        "currency_profit",
                        None,
                    ),
                    "currency_margin": getattr(
                        symbol,
                        "currency_margin",
                        None,
                    ),
                    "trade_mode": getattr(
                        symbol,
                        "trade_mode",
                        None,
                    ),
                    "digits": getattr(
                        symbol,
                        "digits",
                        None,
                    ),
                    "point": getattr(
                        symbol,
                        "point",
                        None,
                    ),
                    "trade_contract_size": getattr(
                        symbol,
                        "trade_contract_size",
                        None,
                    ),
                    "trade_tick_size": getattr(
                        symbol,
                        "trade_tick_size",
                        None,
                    ),
                    "trade_tick_value": getattr(
                        symbol,
                        "trade_tick_value",
                        None,
                    ),
                    "volume_min": getattr(
                        symbol,
                        "volume_min",
                        None,
                    ),
                    "volume_max": getattr(
                        symbol,
                        "volume_max",
                        None,
                    ),
                    "volume_step": getattr(
                        symbol,
                        "volume_step",
                        None,
                    ),
                }
            )

        return normalized_symbols


    def acquire(self) -> Dict[str, Any]:
        """
        Acquire the MT5 native evidence surface.

        Normal synchronization is scoped to symbols referenced by the
        account's acquired positions, orders, deals, and history. The adapter
        retains _build_symbols() for explicit full-terminal symbol inspection.
        The returned payload remains broker-independent and follows the
        canonical Desktop Trading Engine acquisition contract.
        """

        self._require_runtime()

        end_time = datetime.now(UTC)

        start_time = self.history_since or (end_time - timedelta(days=self.history_days))
        if start_time >= end_time:
            raise ValueError("The MT5 synchronization start must precede its end.")

        categories = self.evidence_categories
        terminal = self._build_terminal() if "terminal" in categories else None

        # Read account state when Account or any dependent financial category
        # is selected. The backend evidence-scope projection still removes
        # Account evidence when "account" itself was not selected.
        account_state_categories = {
            "account", "balance", "equity", "margin",
            "buying_power", "broker", "server",
        }
        account = (
            self._build_account()
            if categories.intersection(account_state_categories)
            else None
        )

        # MT5 account_info() provides the current account state but no native
        # snapshot timestamp. Capture the exact UTC instant at which TTL
        # observes that state and propagate it through the canonical contract.
        financial_snapshot_time = datetime.now(UTC)

        financial = {
            "balance": getattr(account, "balance", None),
            "equity": getattr(account, "equity", None),
            "margin": getattr(account, "margin", None),
            "buying_power": getattr(
                account,
                "margin_free",
                None,
            ),
            "snapshot_time": financial_snapshot_time,
        }

        # Acquire only the categories selected by the canonical TTL profile.
        # Trades are derived from native deal history, so deals are read when
        # either Deals or Trades are selected. All calls are read-only MT5 APIs.
        orders = self._build_orders() if "orders" in categories else []
        positions = self._build_positions() if "positions" in categories else []
        deals = (
            self._build_deals(start_time, end_time)
            if categories.intersection({"deals", "trades"}) else []
        )
        history = (
            self._build_history(start_time, end_time)
            if "history" in categories else []
        )
        if history is None:
            raise RuntimeError("history_orders_get_failed")

        # IMPORTANT:
        # Do not call mt5.symbols_get() for normal synchronization.
        # It can expose thousands of terminal instruments that are unrelated
        # to the account's actual synchronized evidence.
        symbols = (
            self._build_relevant_symbols(
                positions=positions,
                orders=orders,
                deals=deals,
                history=history,
            ) if categories.intersection({"symbols", "prices"}) else []
        )
        prices = self._build_prices(symbols) if "prices" in categories else []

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

            "orders": orders,

            "executions": None,

            "deals": deals,

            "trades": None,

            "positions": positions,

            "history": history,

            "activity": None,
        }

        normalized = desktop_evidence_normalizer.normalize(payload)
        if "terminal" not in categories:
            normalized["terminal"] = None
        if "account" not in categories:
            normalized.pop("account", None)
        if "user" not in categories:
            normalized["user"] = None
        if "broker" not in categories:
            normalized["broker"] = None
        if "server" not in categories:
            normalized["server"] = None
        # Keep a minimal account anchor so the server can bind all evidence to
        # the selected opaque Agent account reference. The Agent replaces the
        # raw login before this payload ever leaves the customer's computer.
        if "symbols" not in categories:
            normalized["symbols"] = []
        if "prices" not in categories:
            normalized["prices"] = []
        if "orders" not in categories:
            normalized["orders"] = []
        if not categories.intersection({"deals", "trades"}):
            normalized["deals"] = []
            normalized["trades"] = []
        if "positions" not in categories:
            normalized["positions"] = []
        if "history" not in categories:
            normalized["history"] = []
        if "activity" not in categories:
            normalized["activity"] = []
        financial = normalized.get("financial")
        if isinstance(financial, dict):
            for field, category in (("balance", "balance"), ("equity", "equity"),
                                    ("margin", "margin"), ("buying_power", "buying_power")):
                if category not in categories:
                    financial.pop(field, None)
        # Transport metadata is stripped by the Agent before evidence records
        # are constructed, so this exact window never enters UEA raw evidence.
        normalized["_ttl_sync_window"] = {
            "start_at": start_time.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "end_at": end_time.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        }
        return normalized
