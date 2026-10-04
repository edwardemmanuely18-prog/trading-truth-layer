"""
Trading Truth Layer (TTL)
Sierra Chart DTC Evidence Bridge

STANDALONE PROVIDER BRIDGE
--------------------------
All Sierra/DTC transport and provider-specific logic intentionally lives
inside this single file.

Architecture:

    Sierra Chart DTC Server
            |
            | TCP / JSON / null terminated DTC messages
            v
    SierraChartBridge
            |
            v
    SierraChartAdapter
            |
            v
    TTL Desktop Evidence Normalizer

This bridge is READ-ONLY.

It intentionally contains no:
- SUBMIT_NEW_SINGLE_ORDER
- SUBMIT_NEW_OCO_ORDER
- CANCEL_ORDER
- CANCEL_REPLACE_ORDER
- FLATTEN_POSITION_ORDER

Those DTC messages are deliberately excluded from TTL evidence acquisition.
"""

from __future__ import annotations

import json
import os
import queue
import socket
import threading
import time
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Dict, Iterable, List, Optional

import requests


# ======================================================================
# DTC MESSAGE TYPES
# ======================================================================

class _DTCType(IntEnum):
    LOGON_REQUEST = 1
    LOGON_RESPONSE = 2
    HEARTBEAT = 3
    LOGOFF = 5

    OPEN_ORDERS_REQUEST = 300
    ORDER_UPDATE = 301
    OPEN_ORDERS_REJECT = 302

    HISTORICAL_ORDER_FILLS_REQUEST = 303
    HISTORICAL_ORDER_FILL_RESPONSE = 304
    HISTORICAL_ORDER_FILLS_REJECT = 308

    CURRENT_POSITIONS_REQUEST = 305
    POSITION_UPDATE = 306
    CURRENT_POSITIONS_REJECT = 307

    TRADE_ACCOUNTS_REQUEST = 400
    TRADE_ACCOUNT_RESPONSE = 401

    SECURITY_DEFINITION_FOR_SYMBOL_REQUEST = 506
    SECURITY_DEFINITION_RESPONSE = 507
    SECURITY_DEFINITION_REJECT = 508

    ACCOUNT_BALANCE_UPDATE = 600
    ACCOUNT_BALANCE_REQUEST = 601
    ACCOUNT_BALANCE_REJECT = 602


class SierraChartBridgeError(RuntimeError):
    """Raised when Sierra Chart DTC evidence acquisition fails."""


# ======================================================================
# STANDALONE SIERRA DTC BRIDGE
# ======================================================================

@dataclass
class SierraChartBridge:
    """
    Complete Sierra Chart DTC provider bridge.

    One object owns:
    - TCP connection
    - DTC JSON encoding
    - null-terminated framing
    - logon
    - heartbeat
    - request/response collection
    - account discovery
    - financial evidence
    - order evidence
    - fill/execution evidence
    - position evidence
    - symbol/security-definition evidence
    - live-domain outbound publishing

    The adapter above this class remains thin.
    """

    host: str = "127.0.0.1"
    port: int = 11099

    username: str = ""
    password: str = ""

    account_id: Optional[str] = None
    account_name: Optional[str] = None

    timeout: float = 10.0
    heartbeat_interval: int = 20

    protocol_version: int = 8
    client_name: str = "TTL-SierraChart"

    live_ingest_url: Optional[str] = None
    live_ingest_token: Optional[str] = None

    # DTC JSON is the first implementation target.
    encoding: str = "JSON"

    _socket: Optional[socket.socket] = field(
        default=None,
        init=False,
        repr=False,
    )
    _reader_thread: Optional[threading.Thread] = field(
        default=None,
        init=False,
        repr=False,
    )
    _heartbeat_thread: Optional[threading.Thread] = field(
        default=None,
        init=False,
        repr=False,
    )
    _stop_event: threading.Event = field(
        default_factory=threading.Event,
        init=False,
        repr=False,
    )
    _messages: "queue.Queue[Dict[str, Any]]" = field(
        default_factory=queue.Queue,
        init=False,
        repr=False,
    )
    _send_lock: threading.Lock = field(
        default_factory=threading.Lock,
        init=False,
        repr=False,
    )
    _request_lock: threading.Lock = field(
        default_factory=threading.Lock,
        init=False,
        repr=False,
    )

    _connected: bool = field(
        default=False,
        init=False,
    )
    _last_error: Optional[str] = field(
        default=None,
        init=False,
    )
    _last_message_at: Optional[float] = field(
        default=None,
        init=False,
    )
    _logon_response: Dict[str, Any] = field(
        default_factory=dict,
        init=False,
    )

    _accounts_cache: List[Dict[str, Any]] = field(
        default_factory=list,
        init=False,
    )
    _balance_cache: List[Dict[str, Any]] = field(
        default_factory=list,
        init=False,
    )
    _orders_cache: List[Dict[str, Any]] = field(
        default_factory=list,
        init=False,
    )
    _fills_cache: List[Dict[str, Any]] = field(
        default_factory=list,
        init=False,
    )
    _positions_cache: List[Dict[str, Any]] = field(
        default_factory=list,
        init=False,
    )
    _symbols_cache: List[Dict[str, Any]] = field(
        default_factory=list,
        init=False,
    )

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    @classmethod
    def from_environment(cls) -> "SierraChartBridge":
        """
        Build from environment variables.

        Local defaults intentionally point to Sierra's loopback DTC
        server. The hosted TTL backend must never connect to a user's
        localhost.

        Environment variables:
            SIERRACHART_DTC_HOST
            SIERRACHART_DTC_PORT
            SIERRACHART_DTC_TIMEOUT
            SIERRACHART_DTC_HEARTBEAT
            SIERRACHART_USERNAME
            SIERRACHART_PASSWORD
            SIERRACHART_ACCOUNT_ID
            SIERRACHART_ACCOUNT_NAME
            TTL_LIVE_INGEST_URL
            TTL_LIVE_INGEST_TOKEN
        """

        return cls(
            host=os.getenv(
                "SIERRACHART_DTC_HOST",
                "127.0.0.1",
            ),
            port=_as_int(
                os.getenv(
                    "SIERRACHART_DTC_PORT",
                    "11099",
                ),
                11099,
            ),
            username=os.getenv(
                "SIERRACHART_USERNAME",
                "",
            ),
            password=os.getenv(
                "SIERRACHART_PASSWORD",
                "",
            ),
            account_id=(
                os.getenv(
                    "SIERRACHART_ACCOUNT_ID"
                )
                or None
            ),
            account_name=(
                os.getenv(
                    "SIERRACHART_ACCOUNT_NAME"
                )
                or None
            ),
            timeout=_as_float(
                os.getenv(
                    "SIERRACHART_DTC_TIMEOUT",
                    "10",
                ),
                10.0,
            ),
            heartbeat_interval=_as_int(
                os.getenv(
                    "SIERRACHART_DTC_HEARTBEAT",
                    "20",
                ),
                20,
            ),
            live_ingest_url=(
                os.getenv(
                    "TTL_LIVE_INGEST_URL"
                )
                or None
            ),
            live_ingest_token=(
                os.getenv(
                    "TTL_LIVE_INGEST_TOKEN"
                )
                or None
            ),
        )

    @property
    def base_url(self) -> str:
        """
        Compatibility property for the adapter/provider framework.

        Sierra's native transport is DTC/TCP, not HTTP.
        """

        return f"dtc://{self.host}:{self.port}"

    @property
    def version(self) -> str:
        return str(
            self._logon_response.get(
                "ServerName",
                "unknown",
            )
        )

    @property
    def protocol_version_string(self) -> str:
        return str(self.protocol_version)

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        if self._connected:
            return

        self._stop_event.clear()
        self._last_error = None

        try:
            sock = socket.create_connection(
                (self.host, self.port),
                timeout=self.timeout,
            )
            sock.settimeout(1.0)
            self._socket = sock

            self._reader_thread = threading.Thread(
                target=self._reader_loop,
                name="TTL-SierraChart-DTC-Reader",
                daemon=True,
            )
            self._reader_thread.start()

            self._send(
                {
                    "Type": int(
                        _DTCType.LOGON_REQUEST
                    ),
                    "ProtocolVersion": self.protocol_version,
                    "HeartbeatIntervalInSeconds": (
                        self.heartbeat_interval
                    ),
                    "ClientName": self.client_name,
                    # Sierra's current DTC server documentation
                    # identifies these as optional logon fields.
                    # Authentication remains blank unless enabled
                    # in Sierra's DTC server settings.
                    "Username": self.username,
                    "Password": self.password,
                    # Request modern market-data capability flags.
                    # They do not grant access where Sierra restricts
                    # market data through the DTC server.
                    "Integer_1": (
                        0x4
                        | 0x80
                        | 0x800
                        | 0x80000
                        | 0x100000
                    ),
                }
            )

            response = self._wait_for_type(
                _DTCType.LOGON_RESPONSE,
                timeout=self.timeout,
            )

            if int(
                response.get("Result", 0)
            ) != 1:
                raise SierraChartBridgeError(
                    "Sierra Chart DTC logon failed: "
                    f"{response}"
                )

            self._logon_response = response
            self._connected = True

            self._heartbeat_thread = threading.Thread(
                target=self._heartbeat_loop,
                name="TTL-SierraChart-DTC-Heartbeat",
                daemon=True,
            )
            self._heartbeat_thread.start()

        except (
            OSError,
            SierraChartBridgeError,
        ):
            self.disconnect()
            raise

    def disconnect(self) -> None:
        self._stop_event.set()
        self._connected = False

        sock = self._socket
        self._socket = None

        if sock is None:
            return

        try:
            self._send(
                {
                    "Type": int(
                        _DTCType.LOGOFF
                    ),
                    "Reason": (
                        "TTL Sierra Chart bridge disconnect"
                    ),
                    "DoNotReconnect": 1,
                },
                sock=sock,
            )
        except Exception:
            pass

        try:
            sock.shutdown(
                socket.SHUT_RDWR
            )
        except Exception:
            pass

        try:
            sock.close()
        except Exception:
            pass

    def is_connected(self) -> bool:
        return bool(
            self._connected
            and self._socket is not None
        )

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------

    def health(self) -> Dict[str, Any]:
        return {
            "ok": self.is_connected(),
            "runtime_ready": self.is_connected(),
            "provider": "Sierra Chart",
            "transport": "DTC/TCP/JSON",
            "host": self.host,
            "port": self.port,
            "protocol_version": self.protocol_version,
            "provider_version": self.version,
            "last_error": self._last_error,
        }

    def diagnostics(self) -> Dict[str, Any]:
        return {
            "runtime_ready": self.is_connected(),
            "bridge_version": "1.0",
            "protocol_version": self.protocol_version,
            "transport": "DTC/TCP/JSON",
            "host": self.host,
            "port": self.port,
            "provider_version": self.version,
            "trading_supported": bool(
                self._logon_response.get(
                    "TradingIsSupported",
                    0,
                )
            ),
            "security_definitions_supported": bool(
                self._logon_response.get(
                    "SecurityDefinitionsSupported",
                    0,
                )
            ),
            # Important: current Sierra documentation states that
            # streaming market data is restricted through DTC.
            "market_data_acquisition": "restricted",
            "activity_acquisition": (
                "not_exposed_as_separate_dtc_surface"
            ),
            "accounts": list(
                self._accounts_cache
            ),
            "last_message_at": self._last_message_at,
            "last_error": self._last_error,
        }

    # ------------------------------------------------------------------
    # Native infrastructure
    # ------------------------------------------------------------------

    def terminal(self) -> Dict[str, Any]:
        return {
            "name": "Sierra Chart",
            "provider": "Sierra Chart",
            "version": self.version,
            "protocol": "DTC",
            "protocol_version": self._logon_response.get(
                "ProtocolVersion",
                self.protocol_version,
            ),
        }

    def user(self) -> Dict[str, Any]:
        return {
            "id": self.username or None,
            "name": self.username or None,
            "source": "DTC LOGON configuration",
        }

    def broker(self) -> Dict[str, Any]:
        result_text = str(
            self._logon_response.get(
                "ResultText",
                "",
            )
        )

        service = _extract_service(
            result_text
        )

        return {
            "name": service,
            "service": service,
            "source": (
                "DTC.LOGON_RESPONSE.ResultText"
            ),
            # Do not relabel Sierra's service string as a broker
            # unless a native broker identity is actually provided.
            "authoritative_broker_identity": False,
        }

    def server(self) -> Dict[str, Any]:
        return {
            "name": self._logon_response.get(
                "ServerName"
            ),
            "connection_status": (
                "connected"
                if self.is_connected()
                else "disconnected"
            ),
            "source": "DTC.LOGON_RESPONSE",
        }

    # ------------------------------------------------------------------
    # Accounts
    # ------------------------------------------------------------------

    def accounts(self) -> List[Dict[str, Any]]:
        client_request = {
            "Type": int(
                _DTCType.TRADE_ACCOUNTS_REQUEST
            )
        }

        responses = self._request(
            client_request,
            expected={
                _DTCType.TRADE_ACCOUNT_RESPONSE
            },
            timeout=self.timeout,
            collect_window=1.0,
        )

        result: List[Dict[str, Any]] = []

        for message in responses:
            account = str(
                message.get(
                    "TradeAccount",
                    "",
                )
            ).strip()

            # Sierra specifies an empty account response when there
            # are no accounts.
            if not account:
                continue

            result.append(
                {
                    "account_id": account,
                    "account_name": account,
                    "connection_status": "connected",
                    "provider": "Sierra Chart",
                    "source": (
                        "DTC.TRADE_ACCOUNT_RESPONSE"
                    ),
                }
            )

        self._accounts_cache = _deduplicate(
            result,
            key="account_id",
        )

        return list(
            self._accounts_cache
        )

    def account(self) -> Optional[Dict[str, Any]]:
        accounts = self.accounts()

        if self.account_id:
            for item in accounts:
                if str(
                    item.get("account_id")
                ) == str(self.account_id):
                    return dict(item)

        if self.account_name:
            wanted = self.account_name.strip().lower()

            for item in accounts:
                if (
                    str(
                        item.get(
                            "account_name",
                            "",
                        )
                    ).strip().lower()
                    == wanted
                ):
                    return dict(item)

        # Do not silently choose an account when multiple accounts
        # exist.
        if len(accounts) == 1:
            return dict(accounts[0])

        return None

    # ------------------------------------------------------------------
    # Financial
    # ------------------------------------------------------------------

    def financial(self) -> Dict[str, Any]:
        request: Dict[str, Any] = {
            "Type": int(
                _DTCType.ACCOUNT_BALANCE_REQUEST
            )
        }

        if self.account_id:
            request["TradeAccount"] = self.account_id
        elif self.account_name:
            request["TradeAccount"] = self.account_name

        responses = self._request(
            request,
            expected={
                _DTCType.ACCOUNT_BALANCE_UPDATE
            },
            timeout=self.timeout,
            collect_window=1.0,
        )

        balances = [
            item
            for item in responses
            if not item.get(
                "NoAccountBalances"
            )
        ]

        self._balance_cache = balances

        selected = self._select_account_record(
            balances,
            "TradeAccount",
        )

        if selected is None:
            return {
                "supported": True,
                "source": (
                    "DTC.ACCOUNT_BALANCE_UPDATE"
                ),
                "accounts": balances,
                "balance": None,
                "account_value": None,
                "equity": None,
                "buying_power": None,
                "margin": None,
            }

        # DTC names the value SecuritiesValue and defines it as the
        # value of all cash and securities. We preserve the native
        # field and expose it as account_value. The canonical
        # translator can decide whether it is semantically equivalent
        # to equity for the target evidence schema.
        account_value = selected.get(
            "SecuritiesValue"
        )

        return {
            "supported": True,
            "source": (
                "DTC.ACCOUNT_BALANCE_UPDATE"
            ),
            "account_id": selected.get(
                "TradeAccount"
            ),
            "currency": selected.get(
                "AccountCurrency"
            ),
            "balance": selected.get(
                "CashBalance"
            ),
            "account_value": account_value,
            "equity": account_value,
            "buying_power": selected.get(
                "BalanceAvailableForNewPositions"
            ),
            "margin": selected.get(
                "MarginRequirement"
            ),
            "native_fields": {
                "CashBalance": selected.get(
                    "CashBalance"
                ),
                "SecuritiesValue": account_value,
                "BalanceAvailableForNewPositions": (
                    selected.get(
                        "BalanceAvailableForNewPositions"
                    )
                ),
                "MarginRequirement": selected.get(
                    "MarginRequirement"
                ),
            },
        }

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------

    def orders(self) -> List[Dict[str, Any]]:
        request: Dict[str, Any] = {
            "Type": int(
                _DTCType.OPEN_ORDERS_REQUEST
            ),
            "RequestAllOrders": 1,
            "ServerOrderID": "",
        }

        if self.account_id:
            request["TradeAccount"] = (
                self.account_id
            )
        elif self.account_name:
            request["TradeAccount"] = (
                self.account_name
            )

        responses = self._request(
            request,
            expected={
                _DTCType.ORDER_UPDATE,
            },
            timeout=self.timeout,
            collect_window=1.0,
        )

        result: List[Dict[str, Any]] = []

        for message in responses:
            if message.get("NoOrders") == 1:
                continue

            result.append(
                self._normalize_order(
                    message
                )
            )

        self._orders_cache = result

        return list(result)

    # ------------------------------------------------------------------
    # Executions / history
    # ------------------------------------------------------------------

    def executions(self) -> List[Dict[str, Any]]:
        return self.history()

    def history(self) -> List[Dict[str, Any]]:
        # Sierra Chart requires either NumberOfDays or StartDateTime
        # to be non-zero. An omitted/zero request is explicitly rejected
        # with HISTORICAL_ORDER_FILLS_REJECT (Type=308).
        history_days = _as_int(
            os.getenv(
                "SIERRACHART_HISTORY_DAYS",
                "30",
            ),
            30,
        )

        if history_days < 1:
            history_days = 1

        request: Dict[str, Any] = {
            "Type": int(
                _DTCType.HISTORICAL_ORDER_FILLS_REQUEST
            ),
            "NumberOfDays": history_days,
        }

        if self.account_id:
            request["TradeAccount"] = (
                self.account_id
            )
        elif self.account_name:
            request["TradeAccount"] = (
                self.account_name
            )

        responses = self._request(
            request,
            expected={
                _DTCType.HISTORICAL_ORDER_FILL_RESPONSE
            },
            timeout=self.timeout,
            collect_window=1.0,
        )

        result = [
            self._normalize_fill(
                message
            )
            for message in responses
            if not message.get(
                "NoOrderFills"
            )
        ]

        self._fills_cache = result

        return list(result)

    # ------------------------------------------------------------------
    # Positions
    # ------------------------------------------------------------------

    def positions(self) -> List[Dict[str, Any]]:
        request: Dict[str, Any] = {
            "Type": int(
                _DTCType.CURRENT_POSITIONS_REQUEST
            ),
        }

        if self.account_id:
            request["TradeAccount"] = (
                self.account_id
            )
        elif self.account_name:
            request["TradeAccount"] = (
                self.account_name
            )

        responses = self._request(
            request,
            expected={
                _DTCType.POSITION_UPDATE
            },
            timeout=self.timeout,
            collect_window=1.0,
        )

        result = [
            self._normalize_position(
                message
            )
            for message in responses
            if not message.get(
                "NoPositions"
            )
        ]

        self._positions_cache = result

        return list(result)

    # ------------------------------------------------------------------
    # Deals / trades
    # ------------------------------------------------------------------

    def deals(self) -> Dict[str, Any]:
        return {
            "supported": False,
            "source": "Sierra Chart DTC",
            "reason": (
                "Sierra DTC exposes orders, order updates and "
                "historical order fills. No separate canonical "
                "Deal message is used by this evidence bridge."
            ),
        }

    def trades(self) -> Dict[str, Any]:
        return {
            "supported": False,
            "source": "Sierra Chart DTC",
            "reason": (
                "No separate canonical Trade message is acquired "
                "by the DTC evidence surface. Trades must not be "
                "fabricated from fills."
            ),
        }

    # ------------------------------------------------------------------
    # Activity
    # ------------------------------------------------------------------

    def activity(self) -> List[Dict[str, Any]]:
        """
        Return the provider-native activity surface when Sierra/DTC
        explicitly provides one.

        The DTC trading evidence messages used by this bridge do not
        expose a separate historical Activity/Trade Activity Log
        message stream. Therefore this method returns an explicit
        empty activity surface rather than synthesizing activity from
        orders, fills, or positions.

        This preserves the TTL evidence rule:
            unavailable provider-native evidence must not be fabricated.

        The capability state is exposed through diagnostics().
        """

        return []

    # ------------------------------------------------------------------
    # Symbols
    # ------------------------------------------------------------------

    def symbols(self) -> List[Dict[str, Any]]:
        configured = [
            item.strip()
            for item in os.getenv(
                "SIERRACHART_SYMBOLS",
                "",
            ).split(",")
            if item.strip()
        ]

        if not configured:
            return list(
                self._symbols_cache
            )

        result: List[Dict[str, Any]] = []

        for symbol in configured:
            request_id = _request_id()

            responses = self._request(
                {
                    "Type": int(
                        _DTCType
                        .SECURITY_DEFINITION_FOR_SYMBOL_REQUEST
                    ),
                    "RequestID": request_id,
                    "Symbol": symbol,
                },
                expected={
                    _DTCType.SECURITY_DEFINITION_RESPONSE
                },
                timeout=self.timeout,
                request_id=request_id,
                collect_window=0.5,
            )

            for message in responses:
                result.append(
                    {
                        "symbol": message.get(
                            "Symbol",
                            symbol,
                        ),
                        "description": message.get(
                            "Description"
                        ),
                        "exchange": message.get(
                            "Exchange"
                        ),
                        "currency": message.get(
                            "Currency"
                        ),
                        "min_price_increment": message.get(
                            "MinPriceIncrement"
                        ),
                        "source": (
                            "DTC.SECURITY_DEFINITION_RESPONSE"
                        ),
                    }
                )

        self._symbols_cache = _deduplicate(
            result,
            key="symbol",
        )

        return list(
            self._symbols_cache
        )

    # ------------------------------------------------------------------
    # Prices / market data
    # ------------------------------------------------------------------

    def prices(self) -> Dict[str, Any]:
        """
        DTC market-data restrictions are provider-native constraints.

        Current Sierra documentation states that streaming market data
        and historical market data cannot generally be requested
        remotely through the DTC server and specifically restricts
        several exchange datasets.

        Therefore TTL does not fabricate a price surface here.
        """

        return {
            "supported": False,
            "source": "Sierra Chart DTC",
            "reason": (
                "Market data is restricted by Sierra Chart's DTC "
                "server. Price acquisition must use an explicitly "
                "supported provider-native surface rather than "
                "fabricating values."
            ),
        }

    # ------------------------------------------------------------------
    # Live-domain forwarding
    # ------------------------------------------------------------------

    def publish_snapshot(
        self,
        payload: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """
        Optional outbound publishing from desktop to hosted TTL.

        The hosted TTL backend never connects to the user's localhost.
        """

        if not self.live_ingest_url:
            return None

        headers = {
            "Content-Type": "application/json",
        }

        if self.live_ingest_token:
            headers["Authorization"] = (
                f"Bearer {self.live_ingest_token}"
            )

        response = requests.post(
            self.live_ingest_url,
            json=payload,
            headers=headers,
            timeout=self.timeout,
        )

        response.raise_for_status()

        if not response.content:
            return {
                "status_code": response.status_code
            }

        try:
            return response.json()
        except ValueError:
            return {
                "status_code": response.status_code,
                "text": response.text,
            }

    # ------------------------------------------------------------------
    # Internal DTC transport
    # ------------------------------------------------------------------

    def _request(
        self,
        message: Dict[str, Any],
        *,
        expected: Iterable[int],
        timeout: float,
        request_id: Optional[int] = None,
        collect_window: float = 1.0,
    ) -> List[Dict[str, Any]]:
        if not self.is_connected():
            self.connect()

        if request_id is None:
            request_id = _request_id()

        outbound = dict(message)
        outbound.setdefault(
            "RequestID",
            request_id,
        )

        expected_types = {
            int(item)
            for item in expected
        }

        deadline = (
            time.monotonic()
            + timeout
        )

        collected: List[Dict[str, Any]] = []

        with self._request_lock:
            self._send(outbound)

            while time.monotonic() < deadline:
                remaining = max(
                    0.1,
                    deadline
                    - time.monotonic(),
                )

                try:
                    item = self._messages.get(
                        timeout=remaining
                    )
                except queue.Empty:
                    break

                message_type = int(
                    item.get(
                        "Type",
                        -1,
                    )
                )

                # Heartbeats are connection traffic, not evidence.
                if message_type == int(
                    _DTCType.HEARTBEAT
                ):
                    continue

                if message_type not in expected_types:
                    # Rejects/errors are surfaced rather than silently
                    # interpreted as an empty evidence result.
                    if (
                        message_type
                        in {
                            int(
                                _DTCType.OPEN_ORDERS_REJECT
                            ),
                            int(
                                _DTCType
                                .HISTORICAL_ORDER_FILLS_REJECT
                            ),
                            int(
                                _DTCType
                                .CURRENT_POSITIONS_REJECT
                            ),
                            int(
                                _DTCType
                                .ACCOUNT_BALANCE_REJECT
                            ),
                            int(
                                _DTCType
                                .SECURITY_DEFINITION_REJECT
                            ),
                        }
                    ):
                        raise SierraChartBridgeError(
                            "Sierra DTC request rejected: "
                            f"{item}"
                        )

                    continue

                incoming_request_id = item.get(
                    "RequestID"
                )

                # Unsolicited updates have RequestID=0.
                # During an explicit request, ignore unrelated
                # unsolicited traffic so it cannot contaminate the
                # evidence snapshot.
                if incoming_request_id not in (
                    None,
                    0,
                    request_id,
                ):
                    continue

                collected.append(item)

                # Explicit no-data markers are terminal.
                if any(
                    item.get(flag) == 1
                    for flag in (
                        "NoOrders",
                        "NoPositions",
                        "NoOrderFills",
                        "NoAccountBalances",
                    )
                ):
                    break

                total = item.get(
                    "TotalNumberMessages"
                )
                number = item.get(
                    "MessageNumber"
                )

                if (
                    total is not None
                    and number is not None
                    and int(total) > 0
                    and int(number)
                    >= int(total)
                ):
                    break

                # Account-list and security-definition responses do
                # not reliably use TotalNumberMessages. Give Sierra
                # a short quiet period to send remaining responses.
                quiet_deadline = (
                    time.monotonic()
                    + collect_window
                )

                while (
                    time.monotonic()
                    < quiet_deadline
                ):
                    try:
                        extra = self._messages.get(
                            timeout=max(
                                0.05,
                                quiet_deadline
                                - time.monotonic(),
                            )
                        )
                    except queue.Empty:
                        break

                    extra_type = int(
                        extra.get(
                            "Type",
                            -1,
                        )
                    )

                    if (
                        extra_type
                        in expected_types
                    ):
                        extra_request_id = (
                            extra.get(
                                "RequestID"
                            )
                        )

                        if extra_request_id in (
                            None,
                            0,
                            request_id,
                        ):
                            collected.append(
                                extra
                            )

                            total = extra.get(
                                "TotalNumberMessages"
                            )
                            number = extra.get(
                                "MessageNumber"
                            )

                            if (
                                total is not None
                                and number is not None
                                and int(total) > 0
                                and int(number)
                                >= int(total)
                            ):
                                return collected

                # The first complete batch may be all that the server
                # has available. Continue until the request timeout.
                if time.monotonic() >= deadline:
                    break

        return collected

    def _wait_for_type(
        self,
        message_type: int,
        *,
        timeout: float,
    ) -> Dict[str, Any]:
        deadline = (
            time.monotonic()
            + timeout
        )

        while time.monotonic() < deadline:
            try:
                item = self._messages.get(
                    timeout=max(
                        0.1,
                        deadline
                        - time.monotonic(),
                    )
                )
            except queue.Empty:
                continue

            if int(
                item.get(
                    "Type",
                    -1,
                )
            ) == int(message_type):
                return item

        raise SierraChartBridgeError(
            "Timed out waiting for Sierra DTC "
            f"message type {int(message_type)}."
        )

    def _send(
        self,
        message: Dict[str, Any],
        *,
        sock: Optional[socket.socket] = None,
    ) -> None:
        target = sock or self._socket

        if target is None:
            raise SierraChartBridgeError(
                "Sierra DTC socket is not connected."
            )

        # Sierra requires every JSON DTC message to be null terminated.
        payload = (
            json.dumps(
                message,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
            + b"\x00"
        )

        with self._send_lock:
            target.sendall(payload)

    def _reader_loop(self) -> None:
        buffer = b""

        while not self._stop_event.is_set():
            sock = self._socket

            if sock is None:
                break

            try:
                chunk = sock.recv(
                    65536
                )

                if not chunk:
                    if not self._stop_event.is_set():
                        self._last_error = (
                            "Sierra DTC socket closed."
                        )
                        self._connected = False
                    break

                self._last_message_at = (
                    time.time()
                )
                buffer += chunk

            except socket.timeout:
                continue

            except OSError as exc:
                if not self._stop_event.is_set():
                    self._last_error = str(exc)
                    self._connected = False
                break

            while b"\x00" in buffer:
                raw, buffer = buffer.split(
                    b"\x00",
                    1,
                )

                if not raw.strip():
                    continue

                try:
                    message = json.loads(
                        raw.decode("utf-8")
                    )

                except (
                    UnicodeDecodeError,
                    json.JSONDecodeError,
                ) as exc:
                    self._last_error = (
                        "Invalid JSON received from "
                        f"Sierra DTC: {exc}"
                    )
                    continue

                if isinstance(
                    message,
                    dict,
                ):
                    self._messages.put(
                        message
                    )

    def _heartbeat_loop(self) -> None:
        while not self._stop_event.wait(
            max(
                5,
                min(
                    60,
                    self.heartbeat_interval,
                ),
            )
        ):
            if not self.is_connected():
                return

            try:
                self._send(
                    {
                        "Type": int(
                            _DTCType.HEARTBEAT
                        )
                    }
                )
            except Exception as exc:
                self._last_error = str(exc)
                self._connected = False
                return

    # ------------------------------------------------------------------
    # Provider-specific helpers
    # ------------------------------------------------------------------

    def _select_account_record(
        self,
        records: List[Dict[str, Any]],
        field: str,
    ) -> Optional[Dict[str, Any]]:
        if self.account_id:
            for item in records:
                if str(
                    item.get(field)
                ) == str(
                    self.account_id
                ):
                    return item

        if self.account_name:
            target = (
                self.account_name
                .strip()
                .lower()
            )

            for item in records:
                if (
                    str(
                        item.get(
                            field,
                            "",
                        )
                    )
                    .strip()
                    .lower()
                    == target
                ):
                    return item

        if len(records) == 1:
            return records[0]

        return None

    @staticmethod
    def _normalize_order(
        item: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            **item,
            "provider": "Sierra Chart",
            "source_surface": (
                "DTC.ORDER_UPDATE"
            ),
            "order_id": (
                item.get(
                    "ServerOrderID"
                )
                or item.get(
                    "ClientOrderID"
                )
            ),
            "account_id": item.get(
                "TradeAccount"
            ),
            "symbol": item.get(
                "Symbol"
            ),
            "side": item.get(
                "BuySell"
            ),
            "quantity": item.get(
                "OrderQuantity"
            ),
            "price": item.get(
                "Price1"
            ),
        }

    @staticmethod
    def _normalize_fill(
        item: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            **item,
            "provider": "Sierra Chart",
            "source_surface": (
                "DTC.HISTORICAL_ORDER_FILL_RESPONSE"
            ),
            "execution_id": item.get(
                "UniqueExecutionID"
            ),
            "order_id": item.get(
                "ServerOrderID"
            ),
            "account_id": item.get(
                "TradeAccount"
            ),
            "symbol": item.get(
                "Symbol"
            ),
            "side": item.get(
                "BuySell"
            ),
            "side_text": (
                "BUY"
                if item.get("BuySell") == 1
                else "SELL"
                if item.get("BuySell") == 2
                else None
            ),
            "quantity": item.get(
                "Quantity"
            ),
            "price": item.get(
                "Price"
            ),
            # DTC historical fill responses in the tested Sierra
            # environment provide DateTime. Do not read the absent
            # DateTimeWithSeconds field.
            "timestamp": item.get(
                "DateTime"
            ),
            "timestamp_source": (
                "DTC.HISTORICAL_ORDER_FILL_RESPONSE.DateTime"
            ),
        }

    @staticmethod
    def _normalize_position(
        item: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Normalize Sierra DTC POSITION_UPDATE into the canonical
        provider-facing position surface.

        Important:
        - AveragePrice is the authoritative native entry/average price
          exposed by Sierra for the current position.
        - OpenProfitLoss is the authoritative current unrealized P/L.
        - Sierra's tested POSITION_UPDATE does not expose a native
          PositionIdentifier, so it remains unavailable when empty.
        - We do not fabricate current_price or exit_price because the
          DTC position surface used by this bridge does not provide a
          reliable native market-price or exit-price field.
        """
        average_price = item.get(
            "AveragePrice",
        )

        open_profit_loss = item.get(
            "OpenProfitLoss",
        )

        position_identifier = item.get(
            "PositionIdentifier",
        )

        quantity = item.get(
            "Quantity",
        )

        # Sierra DTC POSITION_UPDATE supplies signed Quantity. Preserve the
        # native signed value and derive only deterministic position semantics.
        side = (
            "Buy"
            if isinstance(quantity, (int, float)) and quantity > 0
            else "Sell"
            if isinstance(quantity, (int, float)) and quantity < 0
            else "Flat"
            if isinstance(quantity, (int, float))
            else None
        )
        direction = (
            "Long"
            if isinstance(quantity, (int, float)) and quantity > 0
            else "Short"
            if isinstance(quantity, (int, float)) and quantity < 0
            else "Flat"
            if isinstance(quantity, (int, float))
            else None
        )
        position_status = (
            "Open"
            if isinstance(quantity, (int, float)) and quantity != 0
            else "Flat"
            if isinstance(quantity, (int, float))
            else None
        )

        normalized = {
            **item,

            "provider": "Sierra Chart",

            "source_surface": (
                "DTC.POSITION_UPDATE"
            ),

            # ----------------------------------------------------------
            # Account / instrument identity
            # ----------------------------------------------------------

            "account_id": item.get(
                "TradeAccount",
            ),

            "symbol": item.get(
                "Symbol",
            ),

            # ----------------------------------------------------------
            # Canonical position quantity
            # ----------------------------------------------------------

            "quantity": (
                abs(quantity)
                if isinstance(quantity, (int, float))
                else quantity
            ),

            "volume": (
                abs(quantity)
                if isinstance(quantity, (int, float))
                else quantity
            ),

            "position_quantity_signed": quantity,
            "market_position": quantity,
            "side": side,
            "buy_sell": side,
            "direction": direction,
            "position_status": position_status,
            "status": position_status,

            # ----------------------------------------------------------
            # Canonical entry / average price
            # ----------------------------------------------------------

            "average_price": average_price,

            "open_price": average_price,

            # ----------------------------------------------------------
            # Canonical current unrealized P/L
            # ----------------------------------------------------------

            "open_profit_loss": open_profit_loss,

            "unrealized_pnl": open_profit_loss,

            "profit": open_profit_loss,

            # ----------------------------------------------------------
            # Provider-native position identity
            # ----------------------------------------------------------

            "position_id": position_identifier,

            "broker_position_id": (
                position_identifier
                if position_identifier
                else None
            ),

            "native_position_identity_available": bool(
                position_identifier,
            ),

            "position_reference_source": (
                "DTC.POSITION_UPDATE.PositionIdentifier"
            ),

            # ----------------------------------------------------------
            # Native margin
            # ----------------------------------------------------------

            "margin_requirement": item.get(
                "MarginRequirement",
            ),

            "margin_used": item.get(
                "MarginRequirement",
            ),

            # ----------------------------------------------------------
            # Explicit capability/provenance markers
            # ----------------------------------------------------------

            "current_price_available": False,

            "exit_price_available": False,

            "position_price_source": (
                "DTC.POSITION_UPDATE.AveragePrice"
            ),

            "profit_source": (
                "DTC.POSITION_UPDATE.OpenProfitLoss"
            ),
        }

        return normalized


# ======================================================================
# FACTORIES
# ======================================================================

def build_default_bridge() -> SierraChartBridge:
    return SierraChartBridge.from_environment()


def build_bridge_from_connection_config(
    *,
    credentials: Optional[Dict[str, Any]] = None,
    environment: str = "development",
) -> SierraChartBridge:
    """
    Build a Sierra bridge from the canonical ProviderConnection
    credentials.

    Environment affects only the outbound TTL live-ingest destination.
    Sierra's native DTC server remains local to the desktop installation.

    Supported credentials:
        dtc_host
        dtc_port
        username
        password
        account_id
        account_name
        timeout
        heartbeat_interval
        live_ingest_url
        live_ingest_token
    """

    cfg = credentials or {}

    host = str(
        cfg.get(
            "dtc_host"
        )
        or os.getenv(
            "SIERRACHART_DTC_HOST",
            "127.0.0.1",
        )
    )

    port = _as_int(
        cfg.get(
            "dtc_port"
        )
        or os.getenv(
            "SIERRACHART_DTC_PORT",
            "11099",
        ),
        11099,
    )

    username = str(
        cfg.get(
            "username"
        )
        or os.getenv(
            "SIERRACHART_USERNAME",
            "",
        )
    )

    password = str(
        cfg.get(
            "password"
        )
        or os.getenv(
            "SIERRACHART_PASSWORD",
            "",
        )
    )

    account_id = (
        cfg.get(
            "account_id"
        )
        or os.getenv(
            "SIERRACHART_ACCOUNT_ID"
        )
        or None
    )

    account_name = (
        cfg.get(
            "account_name"
        )
        or os.getenv(
            "SIERRACHART_ACCOUNT_NAME"
        )
        or None
    )

    timeout = _as_float(
        cfg.get(
            "timeout"
        )
        or os.getenv(
            "SIERRACHART_DTC_TIMEOUT",
            "10",
        ),
        10.0,
    )

    heartbeat_interval = _as_int(
        cfg.get(
            "heartbeat_interval"
        )
        or os.getenv(
            "SIERRACHART_DTC_HEARTBEAT",
            "20",
        ),
        20,
    )

    live_ingest_url = (
        cfg.get(
            "live_ingest_url"
        )
        or os.getenv(
            "TTL_LIVE_INGEST_URL"
        )
        or None
    )

    live_ingest_token = (
        cfg.get(
            "live_ingest_token"
        )
        or os.getenv(
            "TTL_LIVE_INGEST_TOKEN"
        )
        or None
    )

    return SierraChartBridge(
        host=host,
        port=port,
        username=username,
        password=password,
        account_id=(
            str(account_id)
            if account_id
            else None
        ),
        account_name=(
            str(account_name)
            if account_name
            else None
        ),
        timeout=timeout,
        heartbeat_interval=heartbeat_interval,
        live_ingest_url=live_ingest_url,
        live_ingest_token=live_ingest_token,
    )


# ======================================================================
# UTILITIES
# ======================================================================

def _request_id() -> int:
    return int(
        time.time_ns()
        % 2_000_000_000
    )


def _as_int(
    value: Any,
    default: int,
) -> int:
    try:
        return int(value)
    except (
        TypeError,
        ValueError,
    ):
        return default


def _as_float(
    value: Any,
    default: float,
) -> float:
    try:
        return float(value)
    except (
        TypeError,
        ValueError,
    ):
        return default


def _extract_service(
    result_text: str,
) -> Optional[str]:
    marker = "Service="

    if marker not in result_text:
        return None

    value = result_text.split(
        marker,
        1,
    )[1]

    return (
        value.split(
            "|",
            1,
        )[0]
        .strip()
        or None
    )


def _deduplicate(
    items: List[Dict[str, Any]],
    *,
    key: str,
) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    seen = set()

    for item in items:
        value = item.get(key)

        if value in seen:
            continue

        seen.add(value)
        result.append(item)

    return result


__all__ = [
    "SierraChartBridge",
    "SierraChartBridgeError",
    "build_default_bridge",
    "build_bridge_from_connection_config",
]
