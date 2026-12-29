"""
Trading Truth Layer (TTL)

Gateway Engine

Interactive Brokers Gateway Adapter

Official Interactive Brokers TWS / IB Gateway adapter.
"""

from __future__ import annotations

import logging
import os
import threading
import time

from dataclasses import dataclass
from dataclasses import field

from datetime import datetime, timezone
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from ibapi.client import EClient
from ibapi.contract import Contract
from ibapi.wrapper import EWrapper

from ..models import GatewayType
from .base_adapter import BaseGatewayAdapter

from ..registry import ProviderDescriptor


_LOGGER = logging.getLogger(__name__)


# ============================================================================
# Provider Snapshot Models
# ============================================================================


@dataclass(slots=True)
class IBKRGatewaySnapshot:
    """
    Provider-native acquisition snapshot from an IBKR Gateway session.

    These structures are intentionally provider-native.

    Gateway normalization and translation remain downstream.
    """

    gateways: list[dict[str, Any]] = field(
        default_factory=list,
    )

    sessions: list[dict[str, Any]] = field(
        default_factory=list,
    )

    authentications: list[dict[str, Any]] = field(
        default_factory=list,
    )

    endpoints: list[dict[str, Any]] = field(
        default_factory=list,
    )

    connections: list[dict[str, Any]] = field(
        default_factory=list,
    )

    accounts: list[dict[str, Any]] = field(
        default_factory=list,
    )

    balances: list[dict[str, Any]] = field(
        default_factory=list,
    )

    equities: list[dict[str, Any]] = field(
        default_factory=list,
    )

    margins: list[dict[str, Any]] = field(
        default_factory=list,
    )

    instruments: list[dict[str, Any]] = field(
        default_factory=list,
    )

    market_data: list[dict[str, Any]] = field(
        default_factory=list,
    )

    quotes: list[dict[str, Any]] = field(
        default_factory=list,
    )

    orders: list[dict[str, Any]] = field(
        default_factory=list,
    )

    executions: list[dict[str, Any]] = field(
        default_factory=list,
    )

    positions: list[dict[str, Any]] = field(
        default_factory=list,
    )

    trades: list[dict[str, Any]] = field(
        default_factory=list,
    )

    status_messages: list[dict[str, Any]] = field(
        default_factory=list,
    )

    warnings: list[dict[str, Any]] = field(
        default_factory=list,
    )

    errors: list[dict[str, Any]] = field(
        default_factory=list,
    )


# ============================================================================
# Internal IBKR Session
# ============================================================================


class IBKRGatewaySession(
    EWrapper,
    EClient,
):
    """
    Internal IBKR session.

    Owns the IBKR socket connection, callback thread and provider-native
    callback state.
    """

    # IBKR callback codes observed during the real paper-account
    # integration test that represent provider/farm status rather than
    # acquisition failures.
    INFORMATIONAL_ERROR_CODES = frozenset(
        {
            2100,  # Account update subscription cancelled normally
            2104,  # Market data farm connection is OK
            2106,  # Historical market data farm connection is OK
            2107,  # HMDS data farm inactive but available on demand
            2108,  # Historical market data farm inactive
            2158,  # Sec-def data farm connection is OK
        }
    )

    def __init__(
        self,
        *,
        environment: str | None = None,
        market_data_requests: Optional[Dict[int, Dict[str, Any]]] = None,
    ) -> None:

        EWrapper.__init__(
            self
        )

        EClient.__init__(
            self,
            self,
        )

        self.environment = environment

        # Shared request context populated by the adapter before IBKR
        # callbacks arrive. This keeps asynchronous market-data callbacks
        # provider-traceable without coupling the session to the adapter.
        self.market_data_requests = (
            market_data_requests
            if market_data_requests is not None
            else {}
        )

        self.market_data_type_by_request: Dict[int, int] = {}

        self.connected = False

        self.connection_event = (
            threading.Event()
        )

        self.managed_accounts_event = threading.Event()

        self.next_order_id: Optional[
            int
        ] = None

        self.managed_accounts: List[
            str
        ] = []

        self.account_summary: Dict[
            str,
            Dict[str, Dict[str, Any]],
        ] = {}

        self.positions: List[
            Dict[str, Any]
        ] = []

        self.orders: List[
            Dict[str, Any]
        ] = []

        self.executions: List[
            Dict[str, Any]
        ] = []

        self.market_data: Dict[
            int,
            Dict[str, Any],
        ] = {}

        self.quotes: Dict[
            int,
            Dict[str, Any],
        ] = {}

        self.status_messages: List[
            Dict[str, Any]
        ] = []

        self.warnings: List[
            Dict[str, Any]
        ] = []

        self.errors: List[
            Dict[str, Any]
        ] = []

        self.instruments: Dict[
            str,
            Dict[str, Any],
        ] = {}

        self._thread: Optional[
            threading.Thread
        ] = None

        self.position_event = (
            threading.Event()
        )

        self.order_event = (
            threading.Event()
        )

        self.account_summary_event = (
            threading.Event()
        )

        self.execution_event = (
            threading.Event()
        )

        self.account_update_event = (
            threading.Event()
        )

    # ------------------------------------------------------------------
    # Thread
    # ------------------------------------------------------------------

    def start(
        self,
    ) -> None:
        """
        Start the IB message loop.
        """

        if (
            self._thread is not None
            and self._thread.is_alive()
        ):
            return

        self._thread = threading.Thread(
            target=self.run,
            daemon=True,
            name="ttl-ibkr-gateway",
        )

        self._thread.start()

    # ------------------------------------------------------------------
    # Core callbacks
    # ------------------------------------------------------------------

    def nextValidId(
        self,
        orderId,
    ):

        self.connected = True

        self.next_order_id = orderId

        self.connection_event.set()

    def connectionClosed(
        self,
    ):
        self.connected = False

        self.connection_event.clear()

    def managedAccounts(
        self,
        accountsList,
    ):

        self.managed_accounts = [
            account.strip()
            for account in (
                accountsList or ""
            ).split(",")
            if account.strip()
        ]
        self.managed_accounts_event.set()

    def error(
        self,
        reqId,
        errorCode,
        errorString,
        advancedOrderReject="",
    ):
        """
        Classify IBKR callback messages.

        Informational farm/status messages are retained separately from
        warnings and actual provider/API errors so normal IBKR connection
        status notifications cannot falsely turn a successful acquisition
        into a failed synchronization.
        """

        message = {
            "request_id": reqId,
            "code": errorCode,
            "message": errorString,
            "advanced_reject": (
                advancedOrderReject
            ),
            "timestamp": datetime.utcnow(),
        }

        # Market-data request failures are scoped to the optional market-data
        # acquisition stage. They must not invalidate an otherwise successful
        # Gateway synchronization, but they remain visible as warnings.
        market_data_request = (
            isinstance(reqId, int)
            and reqId >= 10000
        )

        non_fatal_market_data_codes = {
            354,    # Requested market data is not subscribed.
            10089,  # Requested market data is not subscribed; delayed may apply.
            10186,  # Delayed market data is not enabled.
            10197,  # No market data during competing session.
        }

        if (
            errorCode in self.INFORMATIONAL_ERROR_CODES
            or market_data_request
            or errorCode in non_fatal_market_data_codes
        ):
            self.status_messages.append(
                message
            )
            self.warnings.append(
                {
                    **message,
                    "warning_type": (
                        "market_data"
                        if market_data_request
                        or errorCode in non_fatal_market_data_codes
                        else "provider_status"
                    ),
                }
            )
            return

        self.errors.append(
            message
        )

    # ------------------------------------------------------------------
    # Account summary
    # ------------------------------------------------------------------

    def accountSummary(
        self,
        reqId,
        account,
        tag,
        value,
        currency,
    ):

        account_id = (
            str(account).strip()
            if account
            else "unknown"
        )

        self.account_summary.setdefault(
            account_id,
            {},
        )[tag] = {
            "account": account_id,
            "value": value,
            "currency": currency,
            "tag": tag,
            "observed_at": datetime.utcnow(),
        }

    def accountSummaryEnd(
        self,
        reqId,
    ):
        self.account_summary_event.set()

    # ------------------------------------------------------------------
    # Rich account / portfolio callbacks
    # ------------------------------------------------------------------

    def updateAccountValue(
        self,
        key,
        value,
        currency,
        accountName,
    ):
        """Capture values emitted by IBKR's account-update stream."""
        account_id = (
            str(accountName).strip()
            if accountName
            else "unknown"
        )

        self.account_summary.setdefault(
            account_id,
            {},
        )[key] = {
            "account": account_id,
            "value": value,
            "currency": currency,
            "tag": key,
        }

    def accountDownloadEnd(
        self,
        accountName,
    ):
        self.account_update_event.set()

    def updatePortfolio(
        self,
        contract,
        position,
        marketPrice,
        marketValue,
        averageCost,
        unrealizedPNL,
        realizedPNL,
        accountName,
    ):
        """Capture IBKR's richer portfolio snapshot for position evidence."""
        account_id = (
            str(accountName).strip()
            if accountName
            else "unknown"
        )
        quantity = (
            float(position)
            if position is not None
            else 0.0
        )
        con_id = getattr(
            contract,
            "conId",
            None,
        )
        instrument_key = str(
            con_id
            or getattr(contract, "symbol", "unknown")
        )
        position_key = (
            account_id,
            instrument_key,
        )

        snapshot = {
            "position_id": (
                f"{account_id}:{instrument_key}"
            ),
            "account_id": account_id,
            "symbol": getattr(contract, "symbol", None),
            "security_type": getattr(contract, "secType", None),
            "exchange": getattr(contract, "exchange", None),
            "currency": getattr(contract, "currency", None),
            "quantity": quantity,
            "average_price": averageCost,
            "open_price": averageCost,
            "current_price": marketPrice,
            "market_value": marketValue,
            "unrealized_pnl": unrealizedPNL,
            "realized_pnl": realizedPNL,
            "direction": (
                "LONG"
                if quantity > 0
                else "SHORT"
                if quantity < 0
                else "FLAT"
            ),
            "position_status": (
                "OPEN"
                if quantity != 0
                else "FLAT"
            ),
            "environment": self.environment,
            "observed_at": datetime.utcnow(),
            "modified_at": datetime.utcnow(),
        }

        for index, existing in enumerate(
            self.positions
        ):
            existing_key = (
                str(
                    existing.get(
                        "account_id",
                    )
                    or existing.get(
                        "account",
                    )
                    or "unknown"
                ),
                str(
                    existing.get(
                        "con_id",
                    )
                    or existing.get(
                        "instrument_id",
                    )
                    or existing.get(
                        "symbol",
                    )
                ),
            )
            if existing_key == position_key:
                self.positions[index] = {
                    **existing,
                    **snapshot,
                }
                break
        else:
            self.positions.append(
                snapshot
            )

        self._record_instrument(
            contract
        )

    # ------------------------------------------------------------------
    # Position evidence
    # ------------------------------------------------------------------

    def position(
        self,
        account,
        contract: Contract,
        position,
        avgCost,
    ):

        quantity = (
            float(position)
            if position is not None
            else 0.0
        )

        direction = (
            "LONG"
            if quantity > 0
            else "SHORT"
            if quantity < 0
            else "FLAT"
        )

        contract_id = (
            str(
                getattr(
                    contract,
                    "conId",
                    "",
                )
            )
            or f"{contract.symbol}:{contract.exchange}"
        )

        self._record_instrument(
            contract
        )

        observed_at = datetime.utcnow()

        callback_snapshot = {
            "position_id": (
                f"{account}:{contract_id}"
            ),

            "con_id": contract_id,

            "account_id": account,

            "symbol": contract.symbol,

            "security_type":
                contract.secType,

            "exchange":
                contract.exchange,

            "currency":
                contract.currency,

            "quantity":
                quantity,

            "average_price":
                avgCost,

            "open_price":
                avgCost,

            "environment":
                self.environment,

            "direction":
                direction,

            # IBKR position callbacks are point-in-time observations and
            # do not expose an opening/modification event timestamp.
            "observed_at": observed_at,
        }

        existing_index = next(
            (
                index
                for index, existing in enumerate(
                    self.positions
                )
                if (
                    str(
                        existing.get(
                            "position_id"
                        )
                        or ""
                    )
                    == str(
                        callback_snapshot[
                            "position_id"
                        ]
                    )
                )
            ),
            None,
        )

        if existing_index is None:
            self.positions.append(
                callback_snapshot
            )
        else:
            # Preserve richer portfolio fields captured by updatePortfolio().
            self.positions[existing_index] = {
                **self.positions[existing_index],
                **{
                    key: value
                    for key, value in callback_snapshot.items()
                    if value is not None
                },
            }

    # ------------------------------------------------------------------
    # Order evidence
    # ------------------------------------------------------------------

    def openOrder(
        self,
        orderId,
        contract,
        order,
        orderState,
    ):

        self._record_instrument(
            contract
        )

        quantity = getattr(
            order,
            "totalQuantity",
            None,
        )

        limit_price = getattr(
            order,
            "lmtPrice",
            None,
        )

        aux_price = getattr(
            order,
            "auxPrice",
            None,
        )

        observed_at = datetime.utcnow()

        self.orders.append(
            {
                "order_id": orderId,

                "symbol":
                    contract.symbol,

                "security_type":
                    contract.secType,

                "exchange":
                    contract.exchange,

                "currency":
                    contract.currency,

                "side":
                    getattr(
                        order,
                        "action",
                        None,
                    ),

                "action":
                    getattr(
                        order,
                        "action",
                        None,
                    ),

                "order_type":
                    getattr(
                        order,
                        "orderType",
                        None,
                    ),

                "quantity":
                    quantity,

                "price":
                    limit_price
                    if limit_price not in (
                        None,
                        0,
                    )
                    else aux_price,

                "limit_price":
                    limit_price,

                "stop_price":
                    aux_price,

                "status":
                    getattr(
                        orderState,
                        "status",
                        None,
                    ),

                # Open-order callback is a snapshot; preserve observation time
                # without inventing an order creation timestamp.
                "observed_at": observed_at,
            }
        )

    def openOrderEnd(
        self,
    ):
        self.order_event.set()

    # ------------------------------------------------------------------
    # Execution evidence
    # ------------------------------------------------------------------

    def execDetails(
        self,
        reqId,
        contract,
        execution,
    ):

        self._record_instrument(
            contract
        )

        observed_at = datetime.utcnow()

        self.executions.append(
            {
                "execution_id":
                    execution.execId,

                "broker_execution_id":
                    execution.execId,

                "order_id":
                    execution.orderId,

                "account_id":
                    execution.acctNumber,

                "symbol":
                    contract.symbol,

                "side":
                    execution.side,

                "quantity":
                    execution.shares,

                "shares":
                    execution.shares,

                "price":
                    execution.price,

                "execution_time":
                    execution.time,

                "time":
                    execution.time,

                "exchange":
                    getattr(
                        execution,
                        "exchange",
                        contract.exchange,
                    ),

                "observed_at": observed_at,
            }
        )

    def execDetailsEnd(
        self,
        reqId,
    ):
        self.execution_event.set()

    # ------------------------------------------------------------------
    # Market data
    # ------------------------------------------------------------------

    # IBKR tick type constants used by the top-of-book/default market-data stream.
    TICK_BID_SIZE = 0
    TICK_BID = 1
    TICK_ASK = 2
    TICK_ASK_SIZE = 3
    TICK_LAST = 4
    TICK_LAST_SIZE = 5
    TICK_HIGH = 6
    TICK_LOW = 7
    TICK_VOLUME = 8
    TICK_CLOSE = 9
    TICK_OPEN = 14

    # Delayed market-data tick ids returned by IBKR when reqMarketDataType(3)
    # or (4) is selected.
    DELAYED_BID = 66
    DELAYED_ASK = 67
    DELAYED_LAST = 68
    DELAYED_BID_SIZE = 69
    DELAYED_ASK_SIZE = 70
    DELAYED_LAST_SIZE = 71
    DELAYED_HIGH = 72
    DELAYED_LOW = 73
    DELAYED_VOLUME = 74
    DELAYED_CLOSE = 75
    DELAYED_OPEN = 76

    def marketDataType(
        self,
        reqId,
        marketDataType,
    ):
        self.market_data_type_by_request[reqId] = marketDataType

        record = self._market_data_record(reqId)
        record["market_data_type"] = marketDataType
        record["market_data_type_label"] = {
            1: "live",
            2: "frozen",
            3: "delayed",
            4: "delayed_frozen",
        }.get(
            marketDataType,
            "unknown",
        )

    def _market_data_record(
        self,
        req_id: int,
    ) -> Dict[str, Any]:
        """
        Return the provider-native market-data observation bucket for one
        IBKR market-data request.

        This helper is executed on the IBKR session callback thread, so it
        must access session-owned state directly.
        """
        record = self.market_data.setdefault(
            req_id,
            {},
        )

        request_context = self.market_data_requests.get(
            req_id,
            {},
        )

        if request_context:
            record.setdefault(
                "market_data_id",
                request_context.get("market_data_id"),
            )

            for field_name in (
                "symbol",
                "instrument_id",
                "security_id",
                "security_type",
                "asset_class",
                "exchange",
                "currency",
                "market",
                "environment",
            ):
                value = request_context.get(
                    field_name
                )

                if value is not None:
                    record.setdefault(
                        field_name,
                        value,
                    )

        return record

    def _quote_record(
        self,
        req_id: int,
    ) -> Dict[str, Any]:
        """
        Return the provider-native quote observation bucket for one
        IBKR market-data request.

        This helper is executed on the IBKR session callback thread, so it
        must access session-owned state directly.
        """
        record = self.quotes.setdefault(
            req_id,
            {},
        )

        request_context = self.market_data_requests.get(
            req_id,
            {},
        )

        if request_context:
            record.setdefault(
                "quote_id",
                request_context.get(
                    "quote_id"
                ),
            )

            for field_name in (
                "symbol",
                "instrument_id",
                "security_id",
                "security_type",
                "asset_class",
                "exchange",
                "currency",
                "market",
                "environment",
            ):
                value = request_context.get(
                    field_name
                )

                if value is not None:
                    record.setdefault(
                        field_name,
                        value,
                    )

        return record

    def tickPrice(
        self,
        reqId,
        tickType,
        price,
        attrib,
    ):
        # IBKR may use sentinel negative prices for unavailable values.
        if price is None or price < 0:
            return

        market = self._market_data_record(reqId)
        quote = self._quote_record(reqId)
        observed_at = datetime.utcnow()

        market["last_tick_type"] = tickType
        market["last_price"] = price
        market["market_timestamp"] = observed_at
        market["observed_at"] = observed_at

        quote["quote_timestamp"] = observed_at
        quote["observed_at"] = observed_at

        if tickType in {self.TICK_BID, self.DELAYED_BID}:
            market["bid"] = price
            quote["bid_price"] = price
        elif tickType in {self.TICK_ASK, self.DELAYED_ASK}:
            market["ask"] = price
            quote["ask_price"] = price
        elif tickType in {self.TICK_LAST, self.DELAYED_LAST}:
            market["last"] = price
        elif tickType in {self.TICK_HIGH, self.DELAYED_HIGH}:
            market["high_price"] = price
        elif tickType in {self.TICK_LOW, self.DELAYED_LOW}:
            market["low_price"] = price
        elif tickType in {self.TICK_CLOSE, self.DELAYED_CLOSE}:
            market["close_price"] = price
        elif tickType in {self.TICK_OPEN, self.DELAYED_OPEN}:
            # IBKR documents delayed-open (76) as not currently available;
            # retain it only when a future Gateway build sends a valid value.
            market["open_price"] = price
        else:
            market[f"tick_price_{tickType}"] = price

        bid = market.get("bid")
        ask = market.get("ask")
        if bid is not None and ask is not None:
            quote["spread"] = ask - bid
            quote["executable"] = True
        else:
            quote["executable"] = False

    def tickString(
        self,
        reqId,
        tickType,
        value,
    ):
        """
        Capture string-based market-data callbacks that are useful for
        delayed market-data timing/exchange traceability.
        """
        if value is None:
            return

        market = self._market_data_record(reqId)
        quote = self._quote_record(reqId)
        observed_at = datetime.utcnow()

        market["observed_at"] = observed_at
        quote["observed_at"] = observed_at

        if tickType == 84:
            market["last_exchange"] = str(value)
        elif tickType == 88:
            market["delayed_last_timestamp"] = str(value)
            market["market_timestamp"] = str(value)
        elif tickType == 77:
            market["rt_trade_volume"] = str(value)
        else:
            market[f"tick_string_{tickType}"] = str(value)

    @staticmethod
    def _normalize_ibkr_volume(
        value: Any,
    ) -> float | None:
        """
        Normalize IBKR's volume representation.

        IBKR can expose volume through a signed 32-bit transport value. A
        legitimate large unsigned volume can therefore arrive in Python as a
        negative integer after signed decoding. Volume is semantically
        non-negative, so reinterpret that signed 32-bit representation as
        unsigned before exposing it as canonical market-data volume.

        No negative value is silently accepted as canonical volume.
        """
        if value is None:
            return None

        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return None

        if numeric < 0:
            # Only reinterpret integer-like signed 32-bit values. Other
            # negative values remain invalid rather than being fabricated.
            if numeric.is_integer() and -2147483648 <= numeric <= -1:
                return numeric + 4294967296.0
            return None

        return numeric

    def tickSize(
        self,
        reqId,
        tickType,
        size,
    ):
        if size is None:
            return

        market = self._market_data_record(reqId)
        quote = self._quote_record(reqId)
        observed_at = datetime.utcnow()

        market[f"size_{tickType}"] = size
        market["market_timestamp"] = (
            market.get("market_timestamp")
            or observed_at
        )
        market["observed_at"] = observed_at
        quote["quote_timestamp"] = observed_at
        quote["observed_at"] = observed_at

        if tickType in {self.TICK_BID_SIZE, self.DELAYED_BID_SIZE}:
            quote["bid_size"] = size
        elif tickType in {self.TICK_ASK_SIZE, self.DELAYED_ASK_SIZE}:
            quote["ask_size"] = size
        elif tickType in {self.TICK_LAST_SIZE, self.DELAYED_LAST_SIZE}:
            market["last_size"] = size
        elif tickType in {self.TICK_VOLUME, self.DELAYED_VOLUME}:
            normalized_volume = self._normalize_ibkr_volume(
                size
            )

            # Preserve the provider-native transport value for auditability.
            market["provider_volume_raw"] = size

            if normalized_volume is not None:
                market["volume"] = normalized_volume

    # ------------------------------------------------------------------
    # Position completion
    # ------------------------------------------------------------------

    def positionEnd(
        self,
    ):
        self.position_event.set()

    # ------------------------------------------------------------------
    # Instrument helper
    # ------------------------------------------------------------------

    def _record_instrument(
        self,
        contract: Contract,
    ) -> None:

        contract_id = getattr(
            contract,
            "conId",
            None,
        )

        key = (
            str(contract_id)
            if contract_id
            else f"{contract.symbol}:{contract.exchange}"
        )

        self.instruments[key] = {
            "instrument_id": key,

            "security_id": (
                str(contract_id)
                if contract_id
                else None
            ),

            "symbol":
                contract.symbol,

            "security_type":
                contract.secType,

            "exchange":
                contract.exchange,

            "currency":
                contract.currency,

            "asset_class":
                contract.secType,

            "environment":
                self.environment,

            "description":
                getattr(
                    contract,
                    "description",
                    None,
                ),
        }


# ============================================================================
# IBKR Gateway Adapter
# ============================================================================


class IBKRGatewayAdapter(
    BaseGatewayAdapter
):
    CALLBACK_TIMEOUT_SECONDS = 15.0
    ACCOUNT_UPDATE_TIMEOUT_SECONDS = 5.0
    """
    Interactive Brokers Gateway adapter.

    Provider-native acquisition only.

    Canonical normalization and translation are performed by Gateway Engine.
    """

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 4002,
        client_id: int = 1,
        environment: str | None = None,
    ) -> None:

        super().__init__(
            provider_name="interactive_brokers",
            gateway_type=GatewayType.IBKR_GATEWAY,
        )

        self.host = host

        self.port = int(
            port
        )

        self.client_id = int(
            client_id
        )

        self.environment = self._normalize_environment(
            environment
            or self._infer_environment_from_port(
                self.port
            )
        )

        # Shared asynchronous market-data request context. The session reads
        # this mapping from IBKR callbacks to enrich provider-native records.
        self._next_market_data_request_id = 10000

        self._market_data_requests: Dict[
            int,
            Dict[str, Any],
        ] = {}

        # Compatibility alias for any existing runtime/helper code that
        # references the historical non-underscored attribute name.
        self.market_data_requests = self._market_data_requests

        self.session = IBKRGatewaySession(
            environment=self.environment,
            market_data_requests=self._market_data_requests,
        )

        # Explicit adapter-level compatibility proxies. The IBKR session remains
        # the single owner of callback state; these properties expose that same
        # state without duplicating it.
        #
        # This also protects the adapter from older helper/test code that reads
        # adapter.market_data or adapter.quotes directly.
        #
        # The properties themselves are defined below the constructor.

        # IBKR market-data mode:
        #   1 = live
        #   2 = frozen
        #   3 = delayed
        #   4 = delayed-frozen
        # Delayed data is the safest default for paper/demo acceptance tests.
        try:
            self.market_data_type = int(
                os.getenv(
                    "IBKR_MARKET_DATA_TYPE",
                    "3",
                )
            )
        except (TypeError, ValueError):
            self.market_data_type = 3

        if self.market_data_type not in {1, 2, 3, 4}:
            self.market_data_type = 3

        self.descriptor = ProviderDescriptor(
            provider_name=self.provider_name,

            gateway_type=self.gateway_type,

            provider_version="1.0",

            vendor="Interactive Brokers",

            description=(
                "Interactive Brokers Gateway"
            ),

            supports_streaming=True,

            supports_historical_data=False,

            supports_order_submission=False,

            supports_positions=True,

            supports_trades=False,

            supports_market_data=True,

            supports_account_information=True,

            supports_multi_account=True,

            supports_reconnection=True,

            supported_protocols=[
                "IB Gateway",
                "TWS API",
            ],

            supported_asset_classes=[
                "Equities",
                "Options",
                "Futures",
                "Forex",
                "Bonds",
            ],
        )

    @property
    def market_data(self) -> Dict[int, Dict[str, Any]]:
        """
        Authoritative provider-native market-data callback state.

        The IBKR session owns the state. This adapter-level property exposes
        the exact same mapping and never creates a second store.
        """
        return self.session.market_data

    @property
    def quotes(self) -> Dict[int, Dict[str, Any]]:
        """
        Authoritative provider-native quote callback state.

        The IBKR session owns the state. This adapter-level property exposes
        the exact same mapping and never creates a second store.
        """
        return self.session.quotes

    @property
    def status_messages(self) -> List[Dict[str, Any]]:
        """
        Provider status messages captured by the IBKR session.
        """
        return self.session.status_messages

    @property
    def warnings(self) -> List[Dict[str, Any]]:
        """
        Provider warnings captured by the IBKR session.
        """
        return self.session.warnings

    @property
    def errors(self) -> List[Dict[str, Any]]:
        """
        Provider errors captured by the IBKR session.
        """
        return self.session.errors

    @property
    def provider_version(self) -> str:
        return (
            self.descriptor.provider_version
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_environment(
        environment: str | None,
    ) -> str | None:
        """Normalize gateway environment into demo/paper/live vocabulary."""
        if environment is None:
            return None

        value = str(environment).strip().lower()
        aliases = {
            "demo": "demo",
            "demo_account": "demo",
            "demonstration": "demo",
            "paper": "paper",
            "paper_trading": "paper",
            "paper_account": "paper",
            "sandbox": "paper",
            "test": "paper",
            "live": "live",
            "production": "live",
            "prod": "live",
            "real": "live",
        }
        return aliases.get(
            value,
            value or None,
        )

    @staticmethod
    def _infer_environment_from_port(
        port: int,
    ) -> str | None:
        """Infer IBKR environment only when the connection does not declare it."""
        if int(port) == 4001:
            return "live"
        if int(port) in {4002, 7497}:
            return "paper"
        if int(port) == 7496:
            return "live"
        return None

    def initialize(
        self,
    ) -> None:

        if self.is_closed:
            raise RuntimeError(
                "Cannot initialize a closed "
                "IBKR Gateway adapter."
            )

        if self.is_initialized:
            return

        self.mark_initialized()

    def connect(
        self,
    ) -> None:

        if self.is_closed:
            raise RuntimeError(
                "Cannot connect a closed "
                "IBKR Gateway adapter."
            )

        if self.is_connected:
            return

        self.session.errors.clear()
        self.session.status_messages.clear()
        self.session.warnings.clear()
        self.session.connection_event.clear()

        try:
            self.session.connect(
                self.host,
                self.port,
                self.client_id,
            )

            self.session.start()

            connected = self.session.connection_event.wait(
                timeout=self.CALLBACK_TIMEOUT_SECONDS
            )

            if not connected or not self.session.isConnected():
                try:
                    self.session.disconnect()
                except Exception:
                    _LOGGER.debug("IBKR socket cleanup after handshake timeout failed", exc_info=True)
                raise TimeoutError(
                    "Timed out waiting for the IBKR TWS API handshake."
                )

            self.mark_connected()

        except Exception as exc:
            self.mark_failed(
                exc
            )
            raise

    def disconnect(
        self,
    ) -> None:

        try:
            if self.session.isConnected():
                self.session.disconnect()

        finally:
            self.session.connected = False

            self.session.connection_event.clear()

            self.mark_disconnected()

    # ------------------------------------------------------------------
    # Requests
    # ------------------------------------------------------------------

    def _request_accounts(
        self,
    ) -> None:
        self.session.managed_accounts_event.clear()
        self.session.account_summary_event.clear()
        self.session.account_summary.clear()
        self.session.managed_accounts.clear()

        self.session.reqManagedAccts()
        self.session.reqAccountSummary(
            1,
            "All",
            (
                "NetLiquidation,"
                "TotalCashValue,"
                "BuyingPower,"
                "CashBalance,"
                "AvailableFunds,"
                "ExcessLiquidity,"
                "EquityWithLoanValue,"
                "InitMarginReq,"
                "MaintMarginReq,"
                "FullInitMarginReq,"
                "FullMaintMarginReq,"
                "Leverage"
            ),
        )

    def discover_accounts(
        self,
        *,
        timeout_seconds: float | None = None,
    ) -> list[str]:
        """
        Perform provider-native managed-account discovery without acquiring or
        publishing trading evidence. Used by the Gateway Verify workflow.
        """
        if not self.is_connected or not self.session.isConnected():
            raise RuntimeError("IBKR Gateway must be connected before account discovery.")

        timeout = (
            self.CALLBACK_TIMEOUT_SECONDS
            if timeout_seconds is None
            else max(0.1, float(timeout_seconds))
        )
        self.session.managed_accounts.clear()
        self.session.managed_accounts_event.clear()
        try:
            self.session.reqManagedAccts()
        except Exception as exc:
            raise RuntimeError(f"IBKR managed-account discovery request failed: {exc}") from exc

        if not self.session.managed_accounts_event.wait(timeout=timeout):
            raise TimeoutError(
                f"IBKR did not return managed accounts within {timeout:g} seconds."
            )

        accounts = sorted(set(self.session.managed_accounts))
        if not accounts:
            raise RuntimeError(
                "IBKR API handshake succeeded, but IBKR returned no managed accounts. "
                "Check TWS/IB Gateway API permissions and the authenticated account session."
            )
        return accounts

    def _request_portfolio_updates(
        self,
    ) -> None:
        """Acquire initial IBKR account/portfolio updates without leaving a stream open."""
        accounts = list(
            self.session.managed_accounts
        )
        if not accounts:
            accounts = list(
                self.session.account_summary.keys()
            )

        for account_id in accounts:
            self.session.account_update_event.clear()
            try:
                self.session.reqAccountUpdates(
                    True,
                    account_id,
                )
                completed = self.session.account_update_event.wait(
                    timeout=self.ACCOUNT_UPDATE_TIMEOUT_SECONDS
                )
                if not completed:
                    self.session.warnings.append({
                        "warning_type": "account_update_timeout",
                        "message": "IBKR account portfolio update did not complete within the configured observation window.",
                        "account_id": account_id,
                    })
                # Give callbacks a short deterministic drain period.
                time.sleep(0.25)
            finally:
                try:
                    self.session.reqAccountUpdates(
                        False,
                        account_id,
                    )
                except Exception as exc:
                    self.session.warnings.append(
                        {
                            "message": (
                                "Unable to stop IBKR account updates: "
                                f"{exc}"
                            ),
                            "account_id": account_id,
                        }
                    )


    def _request_positions(
        self,
    ) -> None:

        self.session.position_event.clear()

        self.session.positions.clear()

        self.session.reqPositions()

    def _request_orders(
        self,
    ) -> None:

        self.session.order_event.clear()

        self.session.orders.clear()

        # Acquire all currently open orders visible to the gateway rather
        # than limiting the snapshot to orders from this client id.
        self.session.reqAllOpenOrders()

    def _request_executions(
        self,
    ) -> None:

        self.session.execution_event.clear()

        self.session.executions.clear()

        from ibapi.execution import (
            ExecutionFilter,
        )

        self.session.reqExecutions(
            2,
            ExecutionFilter(),
        )

    def _next_market_data_id(self) -> int:
        request_id = self._next_market_data_request_id
        self._next_market_data_request_id += 1
        return request_id

    def _market_data_contracts(self) -> list[Contract]:
        """Build deterministic IBKR contracts from discovered instruments."""
        contracts: list[Contract] = []
        seen: set[int] = set()

        for instrument in self.session.instruments.values():
            con_id = instrument.get("security_id") or instrument.get("instrument_id")
            try:
                con_id_int = int(str(con_id))
            except (TypeError, ValueError):
                con_id_int = 0

            contract = Contract()
            if con_id_int > 0:
                if con_id_int in seen:
                    continue
                contract.conId = con_id_int
                seen.add(con_id_int)

            contract.symbol = str(instrument.get("symbol") or "").strip()
            contract.secType = str(
                instrument.get("security_type")
                or instrument.get("asset_class")
                or "STK"
            )
            contract.exchange = str(
                instrument.get("exchange")
                or "SMART"
            )
            contract.primaryExchange = str(
                instrument.get("primary_exchange")
                or instrument.get("primaryExchange")
                or ""
            )
            contract.currency = str(
                instrument.get("currency")
                or "USD"
            )

            if not contract.symbol and con_id_int <= 0:
                continue

            contracts.append(contract)

        return contracts

    def _market_data_record(
        self,
        req_id: int,
    ) -> Dict[str, Any]:
        """
        Return the provider-native market-data observation bucket for
        one IBKR market-data request.

        This method belongs to IBKRGatewaySession because IBKR invokes
        callbacks on the session object.
        """
        record = self.market_data.setdefault(
            req_id,
            {},
        )

        request_context = getattr(
            self,
            "_market_data_requests",
            {},
        ).get(
            req_id,
            {},
        )

        if request_context:
            record.setdefault(
                "market_data_id",
                request_context.get(
                    "market_data_id"
                ),
            )

            for field_name in (
                "instrument_id",
                "security_id",
                "symbol",
                "security_type",
                "asset_class",
                "exchange",
                "currency",
                "market",
                "environment",
            ):
                value = request_context.get(
                    field_name
                )

                if value is not None:
                    record.setdefault(
                        field_name,
                        value,
                    )

        return record

    def _quote_record(
        self,
        req_id: int,
    ) -> Dict[str, Any]:
        """
        Return the provider-native quote observation bucket for one
        IBKR market-data request.
        """
        record = self.quotes.setdefault(
            req_id,
            {},
        )

        request_context = getattr(
            self,
            "_market_data_requests",
            {},
        ).get(
            req_id,
            {},
        )

        if request_context:
            record.setdefault(
                "quote_id",
                request_context.get(
                    "quote_id"
                ),
            )

            for field_name in (
                "instrument_id",
                "security_id",
                "symbol",
                "security_type",
                "asset_class",
                "exchange",
                "currency",
                "market",
                "environment",
            ):
                value = request_context.get(
                    field_name
                )

                if value is not None:
                    record.setdefault(
                        field_name,
                        value,
                    )

        return record

    def _request_market_data(
        self,
    ) -> None:
        """Acquire a short deterministic market-data snapshot from IBKR."""

        self.session.market_data.clear()
        self.session.quotes.clear()
        self._market_data_requests.clear()

        contracts = self._market_data_contracts()
        if not contracts:
            self.session.warnings.append(
                {
                    "message": "No concrete instruments were available for IBKR market-data acquisition."
                }
            )
            return

        try:
            self.session.reqMarketDataType(
                self.market_data_type
            )
        except Exception as exc:
            self.session.warnings.append(
                {
                    "message": (
                        "Unable to select IBKR market-data type "
                        f"{self.market_data_type}: {exc}"
                    )
                }
            )
            return

        request_ids: list[int] = []

        for contract in contracts:
            request_id = self._next_market_data_id()
            market_data_id = (
                f"{self.provider_name}:market-data:{request_id}"
            )
            quote_id = (
                f"{self.provider_name}:quote:{request_id}"
            )

            self._market_data_requests[request_id] = {
                "market_data_id": market_data_id,
                "quote_id": quote_id,
                "instrument_id": (
                    str(contract.conId)
                    if getattr(contract, "conId", 0)
                    else None
                ),
                "security_id": (
                    str(contract.conId)
                    if getattr(contract, "conId", 0)
                    else None
                ),
                "symbol": getattr(contract, "symbol", None),
                "security_type": getattr(contract, "secType", None),
                "asset_class": getattr(contract, "secType", None),
                "exchange": getattr(contract, "exchange", None),
                "currency": getattr(contract, "currency", None),
                "market": getattr(contract, "primaryExchange", None) or None,
                "environment": self.environment,
            }

            # Seed both records so a provider returning only size ticks still
            # remains traceable to the requested instrument.
            self._market_data_record(request_id)
            self._quote_record(request_id)

            try:
                self.session.reqMktData(
                    request_id,
                    contract,
                    "",
                    False,
                    False,
                    [],
                )
                request_ids.append(request_id)
            except Exception as exc:
                self.session.warnings.append(
                    {
                        "message": (
                            "Unable to request IBKR market data for "
                            f"{contract.symbol or contract.conId}: {exc}"
                        ),
                        "request_id": request_id,
                        "symbol": getattr(contract, "symbol", None),
                    }
                )

        # Give the IBKR callback thread enough time to receive delayed ticks.
        if request_ids:
            time.sleep(3.0)

        for request_id in request_ids:
            try:
                self.session.cancelMktData(request_id)
            except Exception as exc:
                self.session.warnings.append(
                    {
                        "message": (
                            f"Unable to cancel IBKR market-data request {request_id}: {exc}"
                        ),
                        "request_id": request_id,
                    }
                )

        # Do not manufacture market/quote evidence for requests that returned
        # no provider observation. Preserve the absence explicitly.
        requested_count = len(request_ids)
        market_observation_count = sum(
            1
            for observation in self.session.market_data.values()
            if any(
                observation.get(field_name) is not None
                for field_name in (
                    "bid",
                    "ask",
                    "last",
                    "open_price",
                    "high_price",
                    "low_price",
                    "close_price",
                    "volume",
                )
            )
        )
        quote_observation_count = sum(
            1
            for observation in self.session.quotes.values()
            if any(
                observation.get(field_name) is not None
                for field_name in (
                    "bid_price",
                    "ask_price",
                    "bid_size",
                    "ask_size",
                )
            )
        )

        if requested_count and not market_observation_count:
            self.session.warnings.append(
                {
                    "warning_type": "market_data_no_observation",
                    "message": (
                        "IBKR accepted market-data requests but returned no "
                        "market-data observation during the capture window."
                    ),
                    "requested": requested_count,
                }
            )

        if requested_count and not quote_observation_count:
            self.session.warnings.append(
                {
                    "warning_type": "quote_no_observation",
                    "message": (
                        "IBKR accepted market-data requests but returned no "
                        "bid/ask quote observation during the capture window."
                    ),
                    "requested": requested_count,
                }
            )

    # ------------------------------------------------------------------
    # Account observation builder
    # ------------------------------------------------------------------

    def _build_account_observations(
        self,
    ) -> list[dict[str, Any]]:

        observations = []
        acquisition_observed_at = datetime.now(timezone.utc)

        accounts = (
            self.session.managed_accounts
            or sorted(
                self.session.account_summary.keys()
            )
        )

        for account_id in accounts:

            summary = (
                self.session.account_summary.get(
                    account_id,
                    {},
                )
            )

            account_currency = None
            provider_observation_times = []
            for summary_item in summary.values():
                if not isinstance(summary_item, dict):
                    continue
                candidate_currency = summary_item.get("currency")
                if candidate_currency and account_currency is None:
                    account_currency = str(candidate_currency)
                observed_value = summary_item.get("observed_at")
                if isinstance(observed_value, datetime):
                    provider_observation_times.append(observed_value)

            # Prefer provider-returned observation timestamps on account-summary
            # values; otherwise record the connector acquisition observation.
            observed_at = (
                max(provider_observation_times)
                if provider_observation_times else acquisition_observed_at
            )
            observations.append(
                {
                    "gateway_account_id":
                        account_id,

                    "account_id":
                        account_id,

                    "account_name":
                        account_id,

                    "broker_name":
                        "Interactive Brokers",

                    "environment":
                        self.environment,

                    "currency":
                        account_currency,

                    "observed_at":
                        observed_at,

                    "active":
                        True,

                    "account_summary":
                        summary,
                }
            )

        return observations

    # ------------------------------------------------------------------
    # Financial observation builder
    # ------------------------------------------------------------------

    @staticmethod
    def _summary_number(
        summary: dict[str, Any],
        *tags: str,
    ) -> tuple[float | None, str | None, str | None, datetime | None]:
        for tag in tags:
            item = summary.get(tag)
            if not isinstance(item, dict):
                continue
            raw_value = item.get("value")
            try:
                value = float(raw_value)
            except (TypeError, ValueError):
                continue
            currency = item.get("currency")
            observed_at = item.get("observed_at")
            if not isinstance(observed_at, datetime):
                observed_at = None
            return (
                value,
                str(currency).strip() if currency else None,
                tag,
                observed_at,
            )
        return None, None, None, None

    def _enrich_positions_from_market_data(self) -> None:
        """Fill missing current marks from already-acquired provider data."""
        if not self.session.positions:
            return

        last_by_symbol: dict[str, float] = {}
        for observation in self.session.market_data.values():
            symbol = observation.get("symbol")
            last = observation.get("last")
            if symbol is None or last is None:
                continue
            try:
                price = float(last)
            except (TypeError, ValueError):
                continue
            if price < 0:
                continue
            last_by_symbol[str(symbol).upper()] = price

        for position in self.session.positions:
            if position.get("current_price") is not None:
                continue
            symbol = position.get("symbol")
            if not symbol:
                continue
            price = last_by_symbol.get(str(symbol).upper())
            if price is not None:
                position["current_price"] = price
                position["modified_at"] = (
                    position.get("modified_at")
                    or position.get("observed_at")
                )

    def _derive_position_open_times_from_executions(self) -> None:
        """Use only observed execution transitions to populate opened_at."""
        if not self.session.positions or not self.session.executions:
            return

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for execution in self.session.executions:
            account_id = str(
                execution.get("account_id")
                or execution.get("account")
                or ""
            ).strip()
            symbol = str(
                execution.get("symbol")
                or ""
            ).strip().upper()
            if account_id and symbol:
                grouped.setdefault(
                    (account_id, symbol),
                    [],
                ).append(execution)

        for position in self.session.positions:
            if position.get("opened_at") is not None:
                continue

            account_id = str(
                position.get("account_id")
                or ""
            ).strip()
            symbol = str(
                position.get("symbol")
                or ""
            ).strip().upper()
            try:
                target = float(position.get("quantity"))
            except (TypeError, ValueError):
                continue

            if not account_id or not symbol or target == 0:
                continue

            rows = grouped.get((account_id, symbol), [])
            if not rows:
                continue

            rows = sorted(
                rows,
                key=lambda row: (
                    row.get("execution_time")
                    or row.get("time")
                    or datetime.max
                ),
            )

            running = 0.0
            target_sign = 1 if target > 0 else -1

            for row in rows:
                side = str(
                    row.get("side")
                    or ""
                ).upper()
                try:
                    qty_value = row.get("quantity")
                    if qty_value is None:
                        qty_value = row.get("shares")
                    qty = abs(float(qty_value))
                except (TypeError, ValueError):
                    continue

                if qty == 0:
                    continue

                if side in {"BUY", "BOT", "BOUGHT"}:
                    delta = qty
                elif side in {"SELL", "SLD", "SOLD"}:
                    delta = -qty
                else:
                    continue

                previous = running
                running += delta

                crossed_into_target = (
                    previous == 0
                    and running * target_sign > 0
                )
                reversed_into_target = (
                    previous * target_sign < 0
                    and running * target_sign > 0
                )

                if crossed_into_target or reversed_into_target:
                    opened_at = row.get("execution_time") or row.get("time")
                    if opened_at is not None:
                        position["opened_at"] = opened_at
                        position["modified_at"] = (
                            position.get("modified_at")
                            or position.get("observed_at")
                        )
                        position.setdefault(
                            "_provider_fields",
                            {},
                        )["opened_at_basis"] = (
                            "observed_execution_transition"
                        )
                    break

    def _build_financial_observations(
        self,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        balances: list[dict[str, Any]] = []
        equities: list[dict[str, Any]] = []
        margins: list[dict[str, Any]] = []

        accounts = (
            self.session.managed_accounts
            or sorted(self.session.account_summary.keys())
        )

        for account_id in accounts:
            summary = self.session.account_summary.get(account_id, {})
            if not summary:
                continue

            balance, balance_currency, balance_tag, balance_time = self._summary_number(
                summary, "CashBalance", "TotalCashValue"
            )
            equity, equity_currency, equity_tag, equity_time = self._summary_number(
                summary, "NetLiquidation"
            )
            cash, cash_currency, _, cash_time = self._summary_number(
                summary, "CashBalance", "TotalCashValue"
            )
            available, available_currency, available_tag, available_time = self._summary_number(
                summary, "AvailableFunds"
            )
            buying_power, buying_currency, buying_tag, buying_time = self._summary_number(
                summary, "BuyingPower"
            )
            initial_margin, initial_currency, initial_tag, initial_time = self._summary_number(
                summary, "InitMarginReq"
            )
            maintenance_margin, maintenance_currency, maintenance_tag, maintenance_time = self._summary_number(
                summary, "MaintMarginReq"
            )
            full_initial_margin, _, full_initial_tag, _ = self._summary_number(
                summary, "FullInitMarginReq"
            )
            full_maintenance_margin, _, full_maintenance_tag, _ = self._summary_number(
                summary, "FullMaintMarginReq"
            )
            leverage, leverage_currency, leverage_tag, leverage_time = self._summary_number(
                summary, "Leverage"
            )

            currency = (
                balance_currency
                or equity_currency
                or cash_currency
                or available_currency
                or buying_currency
                or initial_currency
                or maintenance_currency
                or leverage_currency
            )

            if balance is not None:
                balances.append({
                    "balance_id": f"{account_id}:{balance_tag}",
                    "account_id": account_id,
                    "currency": currency,
                    "balance": balance,
                    "equity": equity,
                    "cash": cash,
                    "available_funds": available,
                    "buying_power": buying_power,
                    "financial_scope": "account_summary",
                    "snapshot_time": balance_time or available_time or buying_time or datetime.utcnow(),
                    "environment": self.environment,
                    "provider_reference": f"{account_id}:{balance_tag}",
                    "provider_reference_type": "account_summary_tag",
                    "account_summary": summary,
                })

            if equity is not None:
                equities.append({
                    "equity_id": f"{account_id}:{equity_tag}",
                    "account_id": account_id,
                    "currency": equity_currency or currency,
                    "opening_balance": balance,
                    "current_balance": cash,
                    "current_equity": equity,
                    "snapshot_time": equity_time or balance_time or datetime.utcnow(),
                    "environment": self.environment,
                    "provider_reference": f"{account_id}:{equity_tag}",
                    "provider_reference_type": "account_summary_tag",
                    "account_summary": summary,
                    "_provider_fields": {
                        "equity_with_loan_value": self._summary_number(summary, "EquityWithLoanValue")[0],
                    },
                })

            margin_used = initial_margin if initial_margin is not None else maintenance_margin
            if margin_used is not None or available is not None or buying_power is not None:
                margins.append({
                    "margin_id": f"{account_id}:{initial_tag or maintenance_tag or 'margin'}",
                    "account_id": account_id,
                    "currency": initial_currency or maintenance_currency or available_currency or buying_currency or currency,
                    "margin_used": margin_used or 0.0,
                    "free_margin": available if available is not None else (buying_power or 0.0),
                    "available_margin": available if available is not None else buying_power,
                    "initial_margin": initial_margin if initial_margin is not None else full_initial_margin,
                    "maintenance_margin": maintenance_margin if maintenance_margin is not None else full_maintenance_margin,
                    "required_margin": initial_margin if initial_margin is not None else maintenance_margin,
                    "leverage": leverage,
                    "snapshot_time": max(
                        [v for v in (initial_time, maintenance_time, available_time, leverage_time) if isinstance(v, datetime)],
                        default=datetime.utcnow(),
                    ),
                    "environment": self.environment,
                    "provider_reference": f"{account_id}:{initial_tag or maintenance_tag or full_initial_tag or full_maintenance_tag or available_tag or buying_tag or 'margin'}",
                    "provider_reference_type": "account_summary_tag",
                    "account_summary": summary,
                })

        return balances, equities, margins

    # ------------------------------------------------------------------
    # Canonical snapshot construction
    # ------------------------------------------------------------------

    def _collect_evidence(
        self,
    ) -> IBKRGatewaySnapshot:

        gateway_connected = (
            self.session.connected
            and self.session.isConnected()
        )

        gateway_observation = {
            "gateway_id": (
                f"ibkr-gateway:"
                f"{self.host}:"
                f"{self.port}"
            ),

            "gateway_name":
                "IBKR Gateway",

            "gateway_type":
                GatewayType.IBKR_GATEWAY.value,

            "provider":
                self.provider_name,

            "environment":
                self.environment,

            "gateway_version":
                self.provider_version,

            "vendor":
                "Interactive Brokers",

            "host":
                self.host,

            "port":
                self.port,

            "protocol":
                "TWS API",

            "transport":
                "TCP",

            "connected":
                gateway_connected,

            "connection_status":
                "connected"
                if gateway_connected
                else "disconnected",

            "connected_at":
                self.statistics.connected_at,
        }

        session_observation = {
            "session_id":
                (
                    f"{self.provider_name}:"
                    f"{self.client_id}"
                ),

            "state":
                "active"
                if gateway_connected
                else "closed",

            "environment":
                self.environment,

            "market_data_type":
                self.market_data_type,

            "connected":
                gateway_connected,

            "active":
                gateway_connected,

            "authenticated":
                gateway_connected,

            "login_time":
                self.statistics.connected_at,
        }

        authentication_id = (
            f"{self.provider_name}:"
            f"{self.client_id}:auth"
        )

        authentication_observation = {
            "authentication_id":
                authentication_id,

            # Gateway authentication is acquired independently from Desktop USER.
            "observed_at":
                datetime.now(timezone.utc),

            # Authentication evidence is an infrastructure identity just like
            # Gateway, Session, Endpoint, and Connection evidence. Preserve
            # the same native identifier in the provider-reference fields so
            # the RawEvidence/UEA pipeline can carry it into the registry
            # without requiring frontend fallbacks.
            "provider_reference":
                authentication_id,

            "native_identifier":
                authentication_id,

            "authentication_method":
                "IBKR TWS API handshake",

            "environment":
                self.environment,

            "authenticated":
                gateway_connected,

            "permissions":
                [],
        }

        endpoint_observation = {
            "endpoint_id":
                (
                    f"{self.host}:{self.port}"
                ),

            "endpoint_name":
                "IBKR Gateway API",

            "environment":
                self.environment,

            "host":
                self.host,

            "port":
                self.port,

            "protocol":
                "TWS API",

            "transport":
                "TCP",

            "secure":
                False,

            "available":
                gateway_connected,
        }

        connection_observation = {
            "connection_id":
                (
                    f"{self.host}:"
                    f"{self.port}:"
                    f"{self.client_id}"
                ),

            "provider_connection_id":
                (
                    f"{self.provider_name}:"
                    f"{self.client_id}"
                ),

            "environment":
                self.environment,

            "status":
                "connected"
                if gateway_connected
                else "disconnected",

            "healthy":
                gateway_connected,

            "established_at":
                self.statistics.connected_at,

        }

        account_observations = (
            self._build_account_observations()
        )

        balances, equities, margins = self._build_financial_observations()

        return IBKRGatewaySnapshot(

            gateways=[
                gateway_observation
            ],

            sessions=[
                session_observation
            ],

            authentications=[
                authentication_observation
            ],

            endpoints=[
                endpoint_observation
            ],

            connections=[
                connection_observation
            ],

            accounts=
                account_observations,

            balances=balances,

            equities=equities,

            margins=margins,

            instruments=list(
                self.session.instruments.values()
            ),

            market_data=[
                observation
                for observation in self.session.market_data.values()
                if any(
                    observation.get(field_name) is not None
                    for field_name in (
                        "bid",
                        "ask",
                        "last",
                        "open_price",
                        "high_price",
                        "low_price",
                        "close_price",
                        "volume",
                    )
                )
            ],

            quotes=[
                observation
                for observation in self.session.quotes.values()
                if any(
                    observation.get(field_name) is not None
                    for field_name in (
                        "bid_price",
                        "ask_price",
                        "bid_size",
                        "ask_size",
                    )
                )
            ],

            orders=list(
                self.session.orders
            ),

            executions=list(
                self.session.executions
            ),

            positions=list(
                self.session.positions
            ),

            trades=[],

            status_messages=list(
                self.session.status_messages
            ),

            warnings=list(
                self.session.warnings
            ),

            errors=list(
                self.session.errors
            ),
        )

    # ------------------------------------------------------------------
    # Canonical acquisition
    # ------------------------------------------------------------------

    def acquire(
        self,
    ) -> Dict[str, Any]:

        if not self.is_connected:
            raise RuntimeError(
                "IBKR Gateway adapter is not connected."
            )

        #
        # Begin a clean acquisition cycle.
        #
        # Preserve only messages generated during this acquisition.
        #

        self.session.status_messages.clear()
        self.session.warnings.clear()
        self.session.errors.clear()


        #
        # Account discovery
        #

        self._request_accounts()

        if not self.session.managed_accounts_event.wait(
            timeout=self.CALLBACK_TIMEOUT_SECONDS
        ):
            raise TimeoutError("IBKR managed-account discovery did not complete.")

        if not self.session.managed_accounts:
            raise RuntimeError(
                "IBKR connected but returned no managed accounts; acquisition cannot establish account scope."
            )

        try:
            if not self.session.account_summary_event.wait(
                timeout=self.CALLBACK_TIMEOUT_SECONDS
            ):
                raise TimeoutError("IBKR account-summary acquisition did not complete.")
        finally:
            try:
                self.session.cancelAccountSummary(1)
            except Exception as exc:
                self.session.warnings.append({
                    "warning_type": "account_summary_cancel",
                    "message": f"Unable to cancel the IBKR account-summary subscription: {exc}",
                })

        # Acquire richer portfolio snapshots so position evidence contains
        # average/open price, current price, market value and P&L.
        self._request_portfolio_updates()

        # Position discovery
        self._request_positions()
        if not self.session.position_event.wait(
            timeout=self.CALLBACK_TIMEOUT_SECONDS
        ):
            raise TimeoutError("IBKR position discovery did not complete.")

        # Open orders
        self._request_orders()
        if not self.session.order_event.wait(
            timeout=self.CALLBACK_TIMEOUT_SECONDS
        ):
            raise TimeoutError("IBKR open-order discovery did not complete.")

        # Executions
        self._request_executions()
        if not self.session.execution_event.wait(
            timeout=self.CALLBACK_TIMEOUT_SECONDS
        ):
            raise TimeoutError("IBKR execution discovery did not complete.")

        # Market data is an optional capability and permission-dependent.
        self._request_market_data()

        self._enrich_positions_from_market_data()
        self._derive_position_open_times_from_executions()

        if self.session.errors:
            error_summary = "; ".join(
                f"[{item.get('code')}] {item.get('message')}"
                for item in self.session.errors[:5]
            )
            raise RuntimeError(
                "IBKR returned provider/API errors during required evidence acquisition: "
                + error_summary
            )

        self.record_acquisition()
        return self._collect_evidence()

    # ------------------------------------------------------------------
    # Capabilities
    # ------------------------------------------------------------------

    def capabilities(
        self,
    ) -> dict:

        capabilities = (
            super().capabilities()
        )

        capabilities.update(
            {
                "streaming":
                    True,

                "historical_data":
                    False,

                "market_data":
                    True,

                "orders":
                    True,

                "positions":
                    True,

                "trades":
                    False,

                "portfolio":
                    True,

                "account_information":
                    True,

                "multi_account":
                    True,

                "gateway":
                    True,

                "reconnection":
                    True,

                "acquisition_categories": [
                    "gateways",
                    "sessions",
                    "authentications",
                    "endpoints",
                    "connections",
                    "accounts",
                    "balances",
                    "equities",
                    "margins",
                    "instruments",
                    "market_data",
                    "quotes",
                    "orders",
                    "executions",
                    "positions",
                ],
            }
        )

        return capabilities

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------

    def diagnostics(
        self,
    ) -> dict:

        diagnostics = (
            super().diagnostics()
        )

        diagnostics[
            "ibkr"
        ] = {
            "host":
                self.host,

            "port":
                self.port,

            "client_id":
                self.client_id,

            "environment":
                self.environment,

            "market_data_type":
                self.market_data_type,

            "connected":
                self.session.connected,

            "socket_connected":
                self.session.isConnected(),

            "managed_accounts":
                len(
                    self.session.managed_accounts
                ),

            "account_summaries":
                sum(
                    len(values)
                    for values in
                    self.session.account_summary.values()
                ),

            "instruments":
                len(
                    self.session.instruments
                ),

            "positions":
                len(
                    self.session.positions
                ),

            "orders":
                len(
                    self.session.orders
                ),

            "executions":
                len(
                    self.session.executions
                ),

            "market_data":
                len(
                    self.session.market_data
                ),

            "quotes":
                len(
                    self.session.quotes
                ),

            "status_messages":
                len(
                    self.session.status_messages
                ),

            "warnings":
                len(
                    self.session.warnings
                ),

            "errors":
                len(
                    self.session.errors
                ),
        }

        return diagnostics

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def close(
        self,
    ) -> None:

        try:
            if self.session.isConnected():
                self.session.disconnect()

        finally:
            self.session.connected = False

            self.session.connection_event.clear()

            self.mark_closed()


__all__ = [
    "IBKRGatewaySnapshot",
    "IBKRGatewaySession",
    "IBKRGatewayAdapter",
]