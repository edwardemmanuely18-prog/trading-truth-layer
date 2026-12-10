"""
Trading Truth Layer (TTL)

Gateway Engine

Kraken Spot Adapter
===================

Provider-native Kraken Spot REST acquisition.

Architectural boundary
----------------------
This adapter performs provider authentication and provider-native acquisition
only. It does not write directly to Evidence Registry V2.

Acquisition ends at the GatewayEvidencePackage boundary owned by the Gateway
synchronization pipeline.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import threading
import time

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode
from urllib.parse import urlparse

import requests

from ..models import GatewayType
from ..registry import ProviderDescriptor
from .base_adapter import BaseGatewayAdapter


KRAKEN_SPOT_API = "https://api.kraken.com"
DEFAULT_TIMEOUT_SECONDS = 30
DEFAULT_HISTORY_PAGE_SIZE = 50
DEFAULT_MAX_HISTORY_PAGES = 20
# Kraken Spot TradeBalance uses ZUSD as the default asset when no ``asset``
# parameter is supplied. Keep this explicit so the account/equity currency is
# traceable to the provider request rather than being inferred from a balance
# asset such as BTC or ETH.
DEFAULT_TRADE_BALANCE_ASSET = "ZUSD"
DEFAULT_MARKET_SYMBOLS: tuple[str, ...] = ()
NONCE_LOCK = threading.Lock()


@dataclass(slots=True)
class KrakenSnapshot:
    gateways: List[Dict[str, Any]] = field(default_factory=list)
    sessions: List[Dict[str, Any]] = field(default_factory=list)
    authentications: List[Dict[str, Any]] = field(default_factory=list)
    endpoints: List[Dict[str, Any]] = field(default_factory=list)
    connections: List[Dict[str, Any]] = field(default_factory=list)
    accounts: List[Dict[str, Any]] = field(default_factory=list)
    balances: List[Dict[str, Any]] = field(default_factory=list)
    equities: List[Dict[str, Any]] = field(default_factory=list)
    margins: List[Dict[str, Any]] = field(default_factory=list)
    instruments: List[Dict[str, Any]] = field(default_factory=list)
    positions: List[Dict[str, Any]] = field(default_factory=list)
    orders: List[Dict[str, Any]] = field(default_factory=list)
    executions: List[Dict[str, Any]] = field(default_factory=list)
    trades: List[Dict[str, Any]] = field(default_factory=list)
    market_data: List[Dict[str, Any]] = field(default_factory=list)
    quotes: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    status_messages: List[Dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class KrakenConfiguration:
    api_key: str
    api_secret: str
    base_url: str = KRAKEN_SPOT_API
    public_ws: str = "wss://ws.kraken.com"
    private_ws: str = "wss://ws-auth.kraken.com"
    environment: str = "live"
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    historical_days: int = 7
    max_history_pages: int = DEFAULT_MAX_HISTORY_PAGES
    market_symbols: List[str] = field(default_factory=lambda: list(DEFAULT_MARKET_SYMBOLS))
    request_websocket_token: bool = False


class KrakenState(str, Enum):
    DISCONNECTED = "disconnected"
    AUTHENTICATING = "authenticating"
    ACTIVE = "active"
    CLOSED = "closed"


class KrakenAPIError(RuntimeError):
    """Raised when Kraken returns provider-level API errors."""


class KrakenAdapter(BaseGatewayAdapter):
    ADAPTER_VERSION = "2.1"
    API_VERSION = "Spot REST v0"

    def __init__(self, configuration: KrakenConfiguration):
        super().__init__(
            provider_name="kraken",
            gateway_type=GatewayType.KRAKEN,
        )

        self.provider = ProviderDescriptor(
            provider_name="kraken",
            gateway_type=GatewayType.KRAKEN,
            display_name="Kraken Spot",
            vendor="Kraken",
            version=self.ADAPTER_VERSION,
        )

        self.configuration = configuration
        self.state = KrakenState.DISCONNECTED
        self.session = requests.Session()

        self.connected_at: Optional[datetime] = None
        self.last_snapshot_at: Optional[datetime] = None
        self._nonce = 0
        self._nonce_lock = threading.Lock()

        self.websocket_token: Optional[str] = None
        self.accounts: List[Dict[str, Any]] = []
        self.balances: List[Dict[str, Any]] = []
        self.equities: List[Dict[str, Any]] = []
        self.margins: List[Dict[str, Any]] = []
        self.instruments: List[Dict[str, Any]] = []
        self.positions: List[Dict[str, Any]] = []
        self.orders: List[Dict[str, Any]] = []
        self.executions: List[Dict[str, Any]] = []
        self.trades: List[Dict[str, Any]] = []
        self.market_data: List[Dict[str, Any]] = []
        self.quotes: List[Dict[str, Any]] = []
        self.errors: List[Dict[str, Any]] = []
        self.warnings: List[Dict[str, Any]] = []
        self.status_messages: List[Dict[str, Any]] = []

        self.managed_accounts: List[str] = []
        self._canonical_account_id: Optional[str] = None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _utcnow() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _as_float(value: Any) -> Optional[float]:
        if value is None or value == "":
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _string(value: Any) -> Optional[str]:
        if value is None:
            return None
        value = str(value).strip()
        return value or None

    @staticmethod
    def _normalize_environment(value: Any) -> str:
        normalized = str(value or "live").strip().lower()
        if normalized in {"spot", "production"}:
            return "live"
        if normalized in {"demo", "paper", "sandbox", "testnet"}:
            return normalized
        return normalized or "live"

    @staticmethod
    def _parse_timestamp(value: Any) -> Optional[datetime]:
        try:
            if value in (None, ""):
                return None
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (TypeError, ValueError, OSError, OverflowError):
            return None

    def _next_nonce(self) -> str:
        with self._nonce_lock:
            now = int(time.time() * 1000)
            self._nonce = max(self._nonce + 1, now)
            return str(self._nonce)

    def _api_key_fingerprint(self) -> str:
        digest = hashlib.sha256(self.configuration.api_key.encode("utf-8")).hexdigest()
        return digest[:16]

    def _provider_error(self, message: str) -> KrakenAPIError:
        return KrakenAPIError(message)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def initialize(self) -> None:
        self.mark_initialized()

    def connect(self) -> None:
        if self.is_connected:
            return

        environment = self._normalize_environment(self.configuration.environment)

        # Environment is an application-level routing label. The adapter always
        # uses the explicitly configured base_url; it never rewrites a provider
        # endpoint or silently maps Demo/Paper/Sandbox to Live.
        #
        # Kraken's official public API currently provides a Spot production
        # endpoint, while its documented public demo API is a Futures/Derivatives
        # environment. A Kraken Spot Demo connection is therefore accepted only
        # when the caller supplies an explicit Spot-compatible base_url. This
        # keeps the Gateway contract environment-agnostic without fabricating a
        # Spot sandbox endpoint.
        if environment in {"demo", "paper", "sandbox", "testnet"}:
            configured_url = self.configuration.base_url.rstrip("/")
            if configured_url == KRAKEN_SPOT_API:
                raise RuntimeError(
                    "Kraken Spot Demo/Paper/Sandbox requires an explicit "
                    "provider-compatible base_url. The Spot adapter will not "
                    "silently route a non-live environment to "
                    f"{KRAKEN_SPOT_API}."
                )

        self.state = KrakenState.AUTHENTICATING

        try:
            # Balance is deliberately used as the real connection/authentication
            # probe. It validates the API key, secret, signing, and the Query
            # Funds permission required by TTL.
            self._post_private("/0/private/Balance")

            if self.configuration.request_websocket_token:
                token_result = self._post_private(
                    "/0/private/GetWebSocketsToken"
                )
                self.websocket_token = self._extract_result_token(token_result)

            self.state = KrakenState.ACTIVE
            self.connected_at = self._utcnow()
            self.status_messages.append(
                {
                    "status": "authenticated",
                    "observed_at": self.connected_at.isoformat(),
                    "authentication_method": "Kraken API-Key HMAC-SHA512",
                }
            )
            self.mark_connected()

        except Exception as exc:
            self.state = KrakenState.DISCONNECTED
            self.record_failure(exc)
            raise

    def disconnect(self) -> None:
        try:
            self.websocket_token = None
            self.session.close()
        finally:
            self.state = KrakenState.DISCONNECTED
            self.mark_disconnected()

    # ------------------------------------------------------------------
    # Authentication / signing
    # ------------------------------------------------------------------

    def _signed_payload(
        self,
        endpoint: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> tuple[Dict[str, str], Dict[str, str]]:
        payload = {
            str(key): str(value)
            for key, value in (data or {}).items()
            if value is not None
        }

        nonce = self._next_nonce()
        payload["nonce"] = nonce

        encoded = urlencode(payload, doseq=True)

        message = (
            endpoint.encode("utf-8")
            + hashlib.sha256(
                (nonce + encoded).encode("utf-8")
            ).digest()
        )

        try:
            secret = base64.b64decode(
                self.configuration.api_secret,
                validate=True,
            )
        except Exception as exc:
            raise ValueError(
                "Kraken API secret is not valid base64."
            ) from exc

        signature = base64.b64encode(
            hmac.new(
                secret,
                message,
                hashlib.sha512,
            ).digest()
        ).decode("ascii")

        return (
            {
                "API-Key": self.configuration.api_key,
                "API-Sign": signature,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            payload,
        )

    # ------------------------------------------------------------------
    # REST transport
    # ------------------------------------------------------------------

    def _post_private(
        self,
        endpoint: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        headers, body = self._signed_payload(endpoint, payload)

        try:
            response = self.session.post(
                f"{self.configuration.base_url.rstrip('/')}{endpoint}",
                headers=headers,
                data=body,
                timeout=max(5, int(self.configuration.timeout_seconds)),
            )
            response.raise_for_status()
            result = response.json()
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Kraken request failed for {endpoint}: {exc}"
            ) from exc
        except ValueError as exc:
            raise RuntimeError(
                f"Kraken returned non-JSON response for {endpoint}."
            ) from exc

        if not isinstance(result, dict):
            raise RuntimeError(
                f"Kraken returned an unexpected response for {endpoint}."
            )

        provider_errors = result.get("error") or []
        if provider_errors:
            formatted = "; ".join(str(item) for item in provider_errors)
            raise self._provider_error(
                f"Kraken API error on {endpoint}: {formatted}"
            )

        return result

    def _get_public(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        try:
            response = self.session.get(
                f"{self.configuration.base_url.rstrip('/')}{endpoint}",
                params=params or {},
                timeout=max(5, int(self.configuration.timeout_seconds)),
            )
            response.raise_for_status()
            result = response.json()
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Kraken public request failed for {endpoint}: {exc}"
            ) from exc
        except ValueError as exc:
            raise RuntimeError(
                f"Kraken public endpoint returned non-JSON for {endpoint}."
            ) from exc

        if not isinstance(result, dict):
            raise RuntimeError(
                f"Kraken public endpoint returned an unexpected response "
                f"for {endpoint}."
            )

        provider_errors = result.get("error") or []
        if provider_errors:
            formatted = "; ".join(str(item) for item in provider_errors)
            raise self._provider_error(
                f"Kraken public API error on {endpoint}: {formatted}"
            )

        return result

    # ------------------------------------------------------------------
    # Canonical identity / endpoint helpers
    # ------------------------------------------------------------------

    def _canonical_account(self) -> str:
        """
        Resolve a stable, non-secret account identity for Kraken Spot.

        Kraken's Spot API intentionally does not expose the account owner's
        identifying information through API endpoints. The API key is the
        account-level credential. TTL therefore uses a deterministic SHA-256
        fingerprint of the API key as the canonical provider-account surrogate.
        This value is derived, explicitly labeled, and never exposes the key.
        """
        if self._canonical_account_id is None:
            self._canonical_account_id = (
                f"kraken-api:{self._api_key_fingerprint()}"
            )
        return self._canonical_account_id

    def _endpoint_parts(self) -> tuple[str, int]:
        parsed = urlparse(self.configuration.base_url)
        host = parsed.hostname or ""
        if not host:
            raise RuntimeError(
                "Kraken base_url must contain a valid hostname."
            )

        if parsed.port is not None:
            port = int(parsed.port)
        else:
            port = 443 if parsed.scheme.lower() == "https" else 80

        return host, port

    @staticmethod
    def _normalize_symbol(value: Any) -> Optional[str]:
        """Normalize a Kraken pair only for matching/deduplication."""
        value = KrakenAdapter._string(value)
        if not value:
            return None
        return value.strip().upper()

    @classmethod
    def _unique_symbols(cls, values: Any) -> List[str]:
        """Return stable, case-insensitive unique symbols in first-seen order."""
        output: List[str] = []
        seen: set[str] = set()
        if values is None:
            return output
        for value in values:
            symbol = cls._normalize_symbol(value)
            if not symbol or symbol in seen:
                continue
            seen.add(symbol)
            output.append(symbol)
        return output

    @staticmethod
    def _dedupe_records(
        records: List[Dict[str, Any]],
        *,
        identity_fields: tuple[str, ...],
    ) -> List[Dict[str, Any]]:
        """Stable current-cycle deduplication without merging distinct provider records."""
        output: List[Dict[str, Any]] = []
        seen: set[str] = set()

        for record in records:
            if not isinstance(record, dict):
                continue

            identity = None
            for field_name in identity_fields:
                value = record.get(field_name)
                if value is not None and str(value).strip():
                    identity = str(value).strip()
                    break

            # Records without a defensible identity are not duplicated through
            # this helper; they remain observable rather than being fabricated.
            if identity is None:
                output.append(record)
                continue

            if identity in seen:
                continue

            seen.add(identity)
            output.append(record)

        return output

    def _current_evidence_symbols(
        self,
        *,
        open_orders: Dict[str, Any],
        open_positions: Dict[str, Any],
    ) -> List[str]:
        """Resolve symbols from current-cycle evidence only.

        Priority:
        1. explicitly configured symbols;
        2. symbols on currently open orders;
        3. symbols on currently open positions.

        Historical closed orders/trades and the full AssetPairs catalogue are
        intentionally excluded from this scope so they cannot inflate the
        current INSTRUMENT/MARKET_DATA/QUOTE universe.
        """
        candidates: List[str] = []

        candidates.extend(
            self._unique_symbols(self.configuration.market_symbols)
        )

        open_result = (
            open_orders.get("result") or {}
            if isinstance(open_orders, dict)
            else {}
        )
        open_map = (
            open_result.get("open")
            if isinstance(open_result, dict)
            else {}
        )
        if isinstance(open_map, dict):
            for order in open_map.values():
                if isinstance(order, dict):
                    descr = order.get("descr") or {}
                    candidates.append(descr.get("pair"))

        position_result = (
            open_positions.get("result") or {}
            if isinstance(open_positions, dict)
            else {}
        )
        if isinstance(position_result, dict):
            for position in position_result.values():
                if isinstance(position, dict):
                    candidates.append(position.get("pair"))

        return self._unique_symbols(candidates)

    @classmethod
    def _asset_pair_index(
        cls,
        assets: Dict[str, Any],
    ) -> Dict[str, Dict[str, Any]]:
        """Index AssetPairs metadata without exposing the whole catalogue."""
        result = assets.get("result") or {}
        if not isinstance(result, dict):
            return {}

        index: Dict[str, Dict[str, Any]] = {}
        for pair_key, instrument in result.items():
            if not isinstance(instrument, dict):
                continue

            aliases = (
                pair_key,
                instrument.get("altname"),
                instrument.get("wsname"),
            )
            for alias in aliases:
                symbol = cls._normalize_symbol(alias)
                if symbol and symbol not in index:
                    index[symbol] = instrument

        return index

    # ------------------------------------------------------------------
    # Provider acquisition
    # ------------------------------------------------------------------

    def _acquire_balance(self) -> Dict[str, Any]:
        return self._post_private("/0/private/Balance")

    def _acquire_trade_balance(self) -> Dict[str, Any]:
        return self._post_private(
            "/0/private/TradeBalance",
        )

    def _acquire_open_orders(self) -> Dict[str, Any]:
        return self._post_private(
            "/0/private/OpenOrders",
            {"trades": True},
        )

    def _acquire_closed_orders(
        self,
        *,
        start: Optional[int] = None,
        end: Optional[int] = None,
        ofs: int = 0,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "trades": True,
            "ofs": ofs,
        }
        if start is not None:
            payload["start"] = start
        if end is not None:
            payload["end"] = end
        return self._post_private(
            "/0/private/ClosedOrders",
            payload,
        )

    def _acquire_trades_history(
        self,
        *,
        start: Optional[int] = None,
        end: Optional[int] = None,
        ofs: int = 0,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "ofs": ofs,
        }
        if start is not None:
            payload["start"] = start
        if end is not None:
            payload["end"] = end
        return self._post_private(
            "/0/private/TradesHistory",
            payload,
        )

    def _acquire_open_positions(self) -> Dict[str, Any]:
        return self._post_private(
            "/0/private/OpenPositions",
            {"docalcs": True},
        )

    def _acquire_asset_pairs(self) -> Dict[str, Any]:
        return self._get_public("/0/public/AssetPairs")

    def _acquire_ticker(
        self,
        symbols: List[str],
        assets: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not symbols:
            return {"error": [], "result": {}}

        requested = self._unique_symbols(symbols)
        pair_index = self._asset_pair_index(assets or {})
        native_pairs: List[str] = []

        result = (assets or {}).get("result") or {}
        if isinstance(result, dict):
            for native_key, instrument in result.items():
                if not isinstance(instrument, dict):
                    continue
                aliases = {
                    self._normalize_symbol(native_key),
                    self._normalize_symbol(instrument.get("altname")),
                    self._normalize_symbol(instrument.get("wsname")),
                }
                aliases.discard(None)
                for requested_symbol in requested:
                    if requested_symbol in aliases:
                        native_pairs.append(str(native_key))
                        break

        # The index also accepts the normalized wsname/altname when the native
        # key cannot be resolved from the supplied catalogue. This preserves the
        # caller's explicit symbol rather than inventing a different market.
        for symbol in requested:
            if symbol in pair_index:
                instrument = pair_index[symbol]
                native = self._string(instrument.get("altname")) or symbol
                if native not in native_pairs:
                    native_pairs.append(native)
            elif symbol not in native_pairs:
                native_pairs.append(symbol)

        return self._get_public(
            "/0/public/Ticker",
            {"pair": ",".join(native_pairs)},
        )

    # ------------------------------------------------------------------
    # Provider response parsing
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_result_token(response: Dict[str, Any]) -> Optional[str]:
        token = ((response.get("result") or {}).get("token"))
        return str(token) if token else None

    def _build_account_evidence(
        self,
        balance_result: Dict[str, Any],
        trade_balance_result: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        observed_at = self._utcnow().isoformat()
        account_id = self._canonical_account()
        trade_balance = (trade_balance_result or {}).get("result") or {}
        account_currency = self._string(
            trade_balance.get("asset")
        ) or self._string(
            trade_balance.get("currency")
        ) or DEFAULT_TRADE_BALANCE_ASSET
        return {
            "gateway_account_id": account_id,
            "account_id": account_id,
            "account_name": "Kraken Spot Account",
            "account_alias": "Kraken Spot",
            "broker_name": "Kraken",
            "currency": account_currency,
            "account_currency": account_currency,
            "environment": self._normalize_environment(
                self.configuration.environment
            ),
            "active": self.is_connected,
            "read_only": True,
            "permissions": [
                "Query Funds",
                "Query Open Orders & Trades",
                "Query Closed Orders & Trades",
            ],
            "observed_at": observed_at,
            "provider_reference": f"kraken-api-key:{self._api_key_fingerprint()}",
            "provider_reference_type": "api_key_fingerprint",
            "_provider_fields": {
                "balance_asset_count": len(
                    balance_result.get("result") or {}
                ),
            },
        }

    def _build_balance_evidence(
        self,
        balance_result: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        result = balance_result.get("result") or {}
        observed_at = self._utcnow().isoformat()
        output: List[Dict[str, Any]] = []

        for asset, raw_value in result.items():
            amount = self._as_float(raw_value)
            if amount is None:
                continue

            output.append(
                {
                    "balance_id": (
                        f"kraken:{self._api_key_fingerprint()}:{asset}"
                    ),
                    "account_id": self._canonical_account(),
                    "currency": str(asset),
                    "balance": amount,
                    "available_balance": amount,
                    "ledger_balance": amount,
                    "observed_at": observed_at,
                    "provider_reference": str(asset),
                    "provider_reference_type": "asset_balance",
                    "_provider_fields": {
                        "asset": str(asset),
                        "native_balance": raw_value,
                    },
                }
            )

        return output

    def _build_equity_evidence(
        self,
        trade_balance_result: Optional[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        result = (trade_balance_result or {}).get("result") or {}

        # Kraken TradeBalance defines ``e`` as account equity. ``eb`` is
        # equivalent balance and ``tb`` is trade balance; neither should be
        # substituted for equity.  When a provider response omits ``e`` but
        # exposes both ``eb`` and ``n``, the documented relationship
        # ``equity = eb + n`` is provider-derived and remains evidence-backed.
        equity = self._as_float(result.get("e"))
        equivalent_balance = self._as_float(result.get("eb"))
        unrealized_pnl = self._as_float(result.get("n"))

        if equity is None and equivalent_balance is not None and unrealized_pnl is not None:
            equity = equivalent_balance + unrealized_pnl

        if equity is None:
            return []

        now = self._utcnow().isoformat()
        currency = (
            self._string(result.get("asset"))
            or DEFAULT_TRADE_BALANCE_ASSET
        )

        return [
            {
                "equity_id": (
                    f"kraken:{self._api_key_fingerprint()}:equity"
                ),
                "account_id": self._canonical_account(),
                "currency": currency,
                "equity": equity,
                "value": equity,
                "balance": equivalent_balance,
                "current_equity": equity,
                "current_balance": equivalent_balance,
                "unrealized_pnl": unrealized_pnl,
                "floating_profit": unrealized_pnl,
                "observed_at": now,
                "provider_reference": (
                    f"kraken:{self._api_key_fingerprint()}:trade-balance"
                ),
                "provider_reference_type": "trade_balance",
                "_provider_fields": dict(result),
            }
        ]

    def _build_margin_evidence(
        self,
        trade_balance_result: Optional[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        result = (trade_balance_result or {}).get("result") or {}

        # ``m`` is Kraken's margin amount. ``ml`` is the actual margin level.
        margin_level = self._as_float(result.get("ml"))
        if margin_level is None:
            return []

        now = self._utcnow().isoformat()
        return [
            {
                "margin_id": f"kraken:{self._api_key_fingerprint()}:margin",
                "account_id": self._canonical_account(),
                "margin_level": margin_level,
                "margin_used": self._as_float(result.get("m")),
                "free_margin": self._as_float(result.get("mf")),
                "observed_at": now,
                "provider_reference": (
                    f"kraken:{self._api_key_fingerprint()}:trade-balance"
                ),
                "provider_reference_type": "trade_balance",
                "_provider_fields": {
                    "margin_level": result.get("ml"),
                    "equity": result.get("e"),
                    "equivalent_balance": result.get("eb"),
                    "trade_balance": result.get("tb"),
                    "unrealized_net_profit_loss": result.get("n"),
                    "free_margin": result.get("mf"),
                    "margin": result.get("m"),
                },
            }
        ]

    def _build_order_evidence(
        self,
        open_orders: Dict[str, Any],
        closed_orders: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        output: List[Dict[str, Any]] = []

        for status, response in (
            ("open", open_orders),
            ("closed", closed_orders),
        ):
            result = response.get("result") or {}
            orders = result.get("open") if status == "open" else result.get("closed")
            orders = orders or {}

            if not isinstance(orders, dict):
                continue

            for native_id, order in orders.items():
                if not isinstance(order, dict):
                    continue

                descr = order.get("descr") or {}
                quantity = self._as_float(order.get("vol")) or 0.0
                executed = self._as_float(order.get("vol_exec")) or 0.0
                remaining = max(quantity - executed, 0.0)

                opened_at = self._parse_timestamp(order.get("opentm"))
                closed_at = self._parse_timestamp(order.get("closetm"))

                output.append(
                    {
                        "order_id": str(native_id),
                        "broker_order_id": str(native_id),
                        "client_order_id": None,
                        "account_id": self._canonical_account(),
                        "symbol": self._string(order.get("descr", {}).get("pair")),
                        "side": self._string(descr.get("type")),
                        "order_type": self._string(descr.get("ordertype")),
                        "status": (
                            "OPEN"
                            if status == "open"
                            else self._string(order.get("status"))
                        ),
                        "quantity": quantity,
                        "price": self._as_float(
                            order.get("price")
                            or descr.get("price")
                        ) or 0.0,
                        "value": self._as_float(order.get("cost")) or 0.0,
                        "filled_quantity": executed,
                        "remaining_quantity": remaining,
                        "average_fill_price": self._as_float(
                            order.get("price")
                        ),
                        "limit_price": self._as_float(
                            descr.get("price")
                        ),
                        "time_in_force": self._string(order.get("timeinforce")),
                        "created_at": (
                            opened_at.isoformat()
                            if opened_at
                            else None
                        ),
                        "updated_at": (
                            closed_at.isoformat()
                            if closed_at
                            else None
                        ),
                        "closed_at": (
                            closed_at.isoformat()
                            if closed_at
                            else None
                        ),
                        "provider_reference": str(native_id),
                        "provider_reference_type": "order_id",
                        "_provider_fields": dict(order),
                    }
                )

        return self._dedupe_records(
            output,
            identity_fields=("order_id", "provider_reference"),
        )

    def _build_execution_evidence(
        self,
        trades_history: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        result = trades_history.get("result") or {}
        trades = result.get("trades") or {}
        output: List[Dict[str, Any]] = []

        if not isinstance(trades, dict):
            return output

        for trade_id, trade in trades.items():
            if not isinstance(trade, dict):
                continue

            execution_time = self._parse_timestamp(trade.get("time"))
            volume = self._as_float(trade.get("vol")) or 0.0
            price = self._as_float(trade.get("price")) or 0.0
            fee = self._as_float(trade.get("fee"))

            output.append(
                {
                    "execution_id": str(trade_id),
                    "broker_execution_id": str(trade_id),
                    "order_id": self._string(trade.get("ordertxid")),
                    "account_id": self._canonical_account(),
                    "symbol": self._string(trade.get("pair")),
                    "side": self._string(trade.get("type")),
                    "quantity": volume,
                    "price": price,
                    "value": (
                        self._as_float(trade.get("cost"))
                        if trade.get("cost") is not None
                        else volume * price
                    ) or 0.0,
                    "execution_time": (
                        execution_time.isoformat()
                        if execution_time
                        else None
                    ),
                    "execution_status": "filled",
                    "execution_type": "trade_fill",
                    "commission": fee,
                    "fees": fee,
                    "exchange": "Kraken",
                    "venue": "Kraken Spot",
                    "provider_reference": str(trade_id),
                    "provider_reference_type": "trade_id",
                    "_provider_fields": dict(trade),
                }
            )

        return self._dedupe_records(
            output,
            identity_fields=("execution_id", "provider_reference"),
        )

    def _build_position_evidence(
        self,
        open_positions: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        result = open_positions.get("result") or {}
        output: List[Dict[str, Any]] = []

        if not isinstance(result, dict):
            return output

        for position_id, position in result.items():
            if not isinstance(position, dict):
                continue

            volume = self._as_float(position.get("vol")) or 0.0
            if volume == 0:
                continue

            opening_price = self._as_float(position.get("price"))
            pnl = self._as_float(position.get("net"))

            output.append(
                {
                    "position_id": str(position_id),
                    "account_id": self._canonical_account(),
                    "symbol": self._string(position.get("pair")),
                    "direction": self._string(position.get("type")),
                    "quantity": volume,
                    "price": opening_price or 0.0,
                    "average_price": opening_price,
                    "current_price": None,
                    "market_value": None,
                    "unrealized_pnl": pnl,
                    "realized_pnl": None,
                    "margin_used": self._as_float(position.get("margin")),
                    "provider_reference": str(position_id),
                    "provider_reference_type": "position_id",
                    "opened_at": self._parse_timestamp(position.get("time")),
                    "observed_at": self._utcnow().isoformat(),
                    "_provider_fields": dict(position),
                }
            )

        return self._dedupe_records(
            output,
            identity_fields=("position_id", "provider_reference"),
        )

    def _build_instrument_evidence(
        self,
        assets: Dict[str, Any],
        symbols: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Build instruments only for current-cycle evidence-relevant symbols.

        Kraken ``AssetPairs`` is a provider catalogue. It is metadata used to
        enrich concrete symbols observed in the current synchronization cycle;
        the catalogue itself is never registered as INSTRUMENT evidence.
        """
        requested = self._unique_symbols(symbols)
        if not requested:
            return []

        pair_index = self._asset_pair_index(assets)
        output: List[Dict[str, Any]] = []
        seen: set[str] = set()

        for requested_symbol in requested:
            instrument = pair_index.get(requested_symbol)
            if not instrument:
                continue

            pair_key = next(
                (
                    key
                    for key in (
                        instrument.get("altname"),
                        instrument.get("wsname"),
                    )
                    if self._normalize_symbol(key) == requested_symbol
                ),
                None,
            )

            if pair_key is None:
                # Fall back to the concrete requested symbol when no alias was
                # exposed by AssetPairs. This remains an explicit provider input.
                pair_key = requested_symbol

            # Find the native AssetPairs key when possible.
            native_key = requested_symbol
            result = assets.get("result") or {}
            if isinstance(result, dict):
                for candidate_key, candidate in result.items():
                    if candidate is instrument:
                        native_key = str(candidate_key)
                        break

            identity = self._normalize_symbol(
                instrument.get("altname")
                or instrument.get("wsname")
                or native_key
            )
            if not identity or identity in seen:
                continue
            seen.add(identity)

            altname = self._string(instrument.get("altname")) or identity
            output.append(
                {
                    "instrument_id": native_key,
                    "symbol": altname,
                    "security_type": "spot",
                    "symbol_description": altname,
                    "base_currency": self._string(instrument.get("base")),
                    "quote_currency": self._string(instrument.get("quote")),
                    "tick_size": (
                        10 ** -int(instrument["pair_decimals"])
                        if str(instrument.get("pair_decimals", "")).isdigit()
                        else None
                    ),
                    "minimum_quantity": self._as_float(
                        instrument.get("ordermin")
                    ),
                    "quantity_increment": (
                        10 ** -int(instrument["lot_decimals"])
                        if str(instrument.get("lot_decimals", "")).isdigit()
                        else None
                    ),
                    "trading_enabled": True,
                    "observed_at": self._utcnow().isoformat(),
                    "provider_reference": native_key,
                    "provider_reference_type": "asset_pair",
                    "_provider_fields": dict(instrument),
                }
            )

        return output

    def _build_market_data(
        self,
        ticker_result: Dict[str, Any],
    ) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        result = ticker_result.get("result") or {}
        market_data: List[Dict[str, Any]] = []
        quotes: List[Dict[str, Any]] = []

        if not isinstance(result, dict):
            return market_data, quotes

        observed_at = self._utcnow().isoformat()

        for pair, ticker in result.items():
            if not isinstance(ticker, dict):
                continue

            ask = self._as_float(
                (ticker.get("a") or [None])[0]
            )
            bid = self._as_float(
                (ticker.get("b") or [None])[0]
            )
            last = self._as_float(
                (ticker.get("c") or [None])[0]
            )
            volume = self._as_float(
                (ticker.get("v") or [None, None])[-1]
            )

            market_data.append(
                {
                    "market_data_id": f"{pair}:ticker",
                    "symbol": str(pair),
                    "bid": bid,
                    "ask": ask,
                    "last": last,
                    "volume": volume,
                    "market_timestamp": observed_at,
                    "observed_at": observed_at,
                    "provider_reference": f"{pair}:ticker",
                    "provider_reference_type": "ticker",
                    "_provider_fields": dict(ticker),
                }
            )

            quotes.append(
                {
                    "quote_id": f"{pair}:quote",
                    "symbol": str(pair),
                    "bid_price": bid,
                    "ask_price": ask,
                    "spread": (
                        ask - bid
                        if ask is not None and bid is not None
                        else None
                    ),
                    "quote_timestamp": observed_at,
                    "executable": bid is not None and ask is not None,
                    "observed_at": observed_at,
                    "provider_reference": f"{pair}:quote",
                    "provider_reference_type": "ticker",
                    "_provider_fields": dict(ticker),
                }
            )

        market_data = self._dedupe_records(
            market_data,
            identity_fields=("market_data_id", "provider_reference"),
        )
        quotes = self._dedupe_records(
            quotes,
            identity_fields=("quote_id", "provider_reference"),
        )
        return market_data, quotes

    # ------------------------------------------------------------------
    # Snapshot
    # ------------------------------------------------------------------

    def _collect_snapshot(self) -> KrakenSnapshot:
        self.accounts.clear()
        self.balances.clear()
        self.equities.clear()
        self.margins.clear()
        self.instruments.clear()
        self.positions.clear()
        self.orders.clear()
        self.executions.clear()
        self.trades.clear()
        self.market_data.clear()
        self.quotes.clear()
        self.errors.clear()
        self.warnings.clear()
        self.status_messages.clear()
        self._canonical_account_id = None

        # ------------------------------------------------------------------
        # 1. Current account state
        # ------------------------------------------------------------------
        balance_result = self._acquire_balance()
        self.balances = self._build_balance_evidence(balance_result)

        trade_balance_result: Optional[Dict[str, Any]] = None
        try:
            trade_balance_result = self._acquire_trade_balance()
            self.equities = self._build_equity_evidence(trade_balance_result)
            self.margins = self._build_margin_evidence(trade_balance_result)
        except Exception as exc:
            self.warnings.append(
                {
                    "stage": "trade_balance",
                    "message": str(exc),
                    "observed_at": self._utcnow().isoformat(),
                }
            )

        self.accounts = [
            self._build_account_evidence(
                balance_result,
                trade_balance_result,
            )
        ]

        # ------------------------------------------------------------------
        # 2. Current orders / positions are acquired before instrument discovery
        # ------------------------------------------------------------------
        open_orders = self._acquire_open_orders()

        try:
            open_positions = self._acquire_open_positions()
            self.positions = self._build_position_evidence(open_positions)
        except Exception as exc:
            open_positions = {"error": [], "result": {}}
            self.warnings.append(
                {
                    "stage": "open_positions",
                    "message": str(exc),
                    "observed_at": self._utcnow().isoformat(),
                }
            )

        # ------------------------------------------------------------------
        # 3. Current-cycle symbol scope
        # ------------------------------------------------------------------
        current_symbols = self._current_evidence_symbols(
            open_orders=open_orders,
            open_positions=open_positions,
        )

        # ------------------------------------------------------------------
        # 4. Historical account evidence
        #
        # Historical orders/executions remain legitimate evidence, but they
        # cannot expand the current instrument/market-data universe.
        # ------------------------------------------------------------------
        closed_orders: Dict[str, Any] = {
            "error": [],
            "result": {"closed": {}},
        }
        now = int(time.time())
        start = max(
            0,
            now - (
                max(1, int(self.configuration.historical_days))
                * 86400
            ),
        )

        try:
            first_page = self._acquire_closed_orders(
                start=start,
                end=now,
                ofs=0,
            )
            closed_orders = first_page

            for page in range(
                1,
                max(1, int(self.configuration.max_history_pages)),
            ):
                closed = (
                    (closed_orders.get("result") or {})
                    .get("closed")
                    or {}
                )
                if not isinstance(closed, dict):
                    break
                if len(closed) < DEFAULT_HISTORY_PAGE_SIZE:
                    break

                next_page = self._acquire_closed_orders(
                    start=start,
                    end=now,
                    ofs=page * DEFAULT_HISTORY_PAGE_SIZE,
                )
                next_closed = (
                    (next_page.get("result") or {})
                    .get("closed")
                    or {}
                )
                if not next_closed:
                    break

                closed.update(next_closed)
                closed_orders = {
                    "error": [],
                    "result": {"closed": closed},
                }
        except Exception as exc:
            self.warnings.append(
                {
                    "stage": "closed_orders",
                    "message": str(exc),
                    "observed_at": self._utcnow().isoformat(),
                }
            )

        try:
            trades_history = self._acquire_trades_history(
                start=start,
                end=now,
                ofs=0,
            )
        except Exception as exc:
            trades_history = {
                "error": [],
                "result": {"trades": {}},
            }
            self.warnings.append(
                {
                    "stage": "trades_history",
                    "message": str(exc),
                    "observed_at": self._utcnow().isoformat(),
                }
            )

        self.orders = self._build_order_evidence(
            open_orders,
            closed_orders,
        )
        self.executions = self._build_execution_evidence(
            trades_history,
        )

        # ------------------------------------------------------------------
        # 5. Instrument catalogue enrichment is strictly current-cycle scoped
        # ------------------------------------------------------------------
        assets: Dict[str, Any] = {"error": [], "result": {}}
        if current_symbols:
            try:
                assets = self._acquire_asset_pairs()
                self.instruments = self._build_instrument_evidence(
                    assets,
                    current_symbols,
                )
            except Exception as exc:
                self.warnings.append(
                    {
                        "stage": "instruments",
                        "message": str(exc),
                        "observed_at": self._utcnow().isoformat(),
                    }
                )
        else:
            self.instruments = []

        # ------------------------------------------------------------------
        # 6. Market data only for the exact same current-cycle scope
        # ------------------------------------------------------------------
        if current_symbols:
            try:
                ticker = self._acquire_ticker(
                    current_symbols,
                    assets=assets,
                )
                self.market_data, self.quotes = self._build_market_data(
                    ticker
                )
            except Exception as exc:
                self.warnings.append(
                    {
                        "stage": "ticker",
                        "message": str(exc),
                        "observed_at": self._utcnow().isoformat(),
                    }
                )
        else:
            self.market_data = []
            self.quotes = []

        # Stable current-cycle deduplication across every evidence collection.
        self.accounts = self._dedupe_records(
            self.accounts,
            identity_fields=("account_id", "provider_reference"),
        )[:1]
        self.balances = self._dedupe_records(
            self.balances,
            identity_fields=("balance_id", "provider_reference"),
        )
        self.equities = self._dedupe_records(
            self.equities,
            identity_fields=("equity_id", "provider_reference"),
        )
        self.margins = self._dedupe_records(
            self.margins,
            identity_fields=("margin_id", "provider_reference"),
        )
        self.orders = self._dedupe_records(
            self.orders,
            identity_fields=("order_id", "provider_reference"),
        )
        self.executions = self._dedupe_records(
            self.executions,
            identity_fields=("execution_id", "provider_reference"),
        )
        self.positions = self._dedupe_records(
            self.positions,
            identity_fields=("position_id", "provider_reference"),
        )
        self.instruments = self._dedupe_records(
            self.instruments,
            identity_fields=("instrument_id", "provider_reference"),
        )
        self.market_data = self._dedupe_records(
            self.market_data,
            identity_fields=("market_data_id", "provider_reference"),
        )
        self.quotes = self._dedupe_records(
            self.quotes,
            identity_fields=("quote_id", "provider_reference"),
        )

        # ------------------------------------------------------------------
        # 7. Infrastructure evidence
        # ------------------------------------------------------------------
        now_dt = self._utcnow()
        environment = self._normalize_environment(
            self.configuration.environment
        )

        gateway_id = (
            f"kraken:{self._api_key_fingerprint()}:gateway"
        )
        session_id = (
            f"kraken:{self._api_key_fingerprint()}:session"
        )
        authentication_id = (
            f"kraken:{self._api_key_fingerprint()}:authentication"
        )
        endpoint_id = self.configuration.base_url.rstrip("/")
        connection_id = (
            f"kraken:{self._api_key_fingerprint()}:connection"
        )

        self.managed_accounts = [
            account_id
            for account_id in (
                item.get("account_id")
                for item in self.accounts
            )
            if account_id
        ]

        endpoint_host, endpoint_port = self._endpoint_parts()

        gateway = {
            "gateway_id": gateway_id,
            "gateway_name": "Kraken Spot REST Gateway",
            "gateway_type": self.gateway_type.value,
            "gateway_version": self.API_VERSION,
            "implementation": "KrakenAdapter",
            "vendor": "Kraken",
            "host": endpoint_host,
            "port": endpoint_port,
            "secure_connection": (
                urlparse(self.configuration.base_url)
                .scheme.lower() == "https"
            ),
            "connection_status": (
                "connected"
                if self.is_connected
                else "disconnected"
            ),
            "connected_at": (
                self.connected_at.isoformat()
                if self.connected_at
                else None
            ),
            "last_heartbeat": now_dt.isoformat(),
            "protocol": "Kraken Spot REST API",
            "transport": "HTTPS",
            "environment": environment,
            "provider_reference": gateway_id,
            "provider_reference_type": "gateway_id",
            "observed_at": now_dt.isoformat(),
        }

        session = {
            "session_id": session_id,
            "session_status": (
                "active"
                if self.is_connected
                else "closed"
            ),
            "login_time": (
                self.connected_at.isoformat()
                if self.connected_at
                else None
            ),
            "authenticated": self.is_connected,
            "last_heartbeat": now_dt.isoformat(),
            "remote_address": self.configuration.base_url,
            "reconnect_count": 0,
            "environment": environment,
            "provider_reference": session_id,
            "provider_reference_type": "session_id",
            "observed_at": now_dt.isoformat(),
        }

        authentication = {
            "authentication_id": authentication_id,
            "authentication_method": (
                "Kraken API-Key HMAC-SHA512"
            ),
            "authenticated": self.is_connected,
            "account_id": self._canonical_account(),
            "api_key_present": bool(self.configuration.api_key),
            "certificate_present": False,
            "token_present": False,
            "permissions": [
                "Query Funds",
                "Query Open Orders & Trades",
                "Query Closed Orders & Trades",
            ],
            "environment": environment,
            "provider_reference": authentication_id,
            "native_identifier": authentication_id,
            "observed_at": now_dt.isoformat(),
        }

        endpoint = {
            "endpoint_id": endpoint_id,
            "endpoint_name": "Kraken Spot REST API",
            "endpoint_url": endpoint_id,
            "host": endpoint_host,
            "port": endpoint_port,
            "protocol": "HTTPS",
            "transport": "REST",
            "secure": (
                urlparse(self.configuration.base_url)
                .scheme.lower() == "https"
            ),
            "available": self.is_connected,
            "timeout_seconds": int(
                self.configuration.timeout_seconds
            ),
            "metadata": {
                "api_version": self.API_VERSION,
                "environment": environment,
            },
            "provider_reference": endpoint_id,
            "provider_reference_type": "endpoint_url",
            "observed_at": now_dt.isoformat(),
        }

        connection = {
            "connection_id": connection_id,
            "provider_connection_id": (
                f"kraken:{self._api_key_fingerprint()}"
            ),
            "environment": environment,
            "status": (
                "connected"
                if self.is_connected
                else "disconnected"
            ),
            "healthy": self.is_connected,
            "established_at": (
                self.connected_at.isoformat()
                if self.connected_at
                else None
            ),
            "provider_reference": connection_id,
            "provider_reference_type": "connection_id",
            "observed_at": now_dt.isoformat(),
        }

        self.gateways = [gateway]
        self.sessions = [session]
        self.authentications = [authentication]
        self.endpoints = [endpoint]
        self.connections = [connection]
        self.last_snapshot_at = now_dt

        if not current_symbols and not self.instruments:
            self.warnings.append(
                {
                    "warning_type": "instruments_unavailable",
                    "message": (
                        "No INSTRUMENT evidence was emitted because no "
                        "configured or current-cycle order/position symbol "
                        "was available. The Kraken AssetPairs catalogue "
                        "is intentionally not registered as evidence."
                    ),
                    "observed_at": now_dt.isoformat(),
                }
            )

        if not self.market_data:
            self.warnings.append(
                {
                    "warning_type": "market_data_unavailable",
                    "message": (
                        "No MARKET_DATA observations were returned for "
                        "current-cycle evidence-relevant Kraken symbols."
                    ),
                    "observed_at": now_dt.isoformat(),
                }
            )

        if not self.quotes:
            self.warnings.append(
                {
                    "warning_type": "quote_unavailable",
                    "message": (
                        "No QUOTE observations were returned for "
                        "current-cycle evidence-relevant Kraken symbols."
                    ),
                    "observed_at": now_dt.isoformat(),
                }
            )

        if not self.executions:
            self.warnings.append(
                {
                    "warning_type": "executions_unavailable",
                    "message": (
                        "No executed account fills were returned by "
                        "Kraken TradesHistory for the selected history window."
                    ),
                    "observed_at": now_dt.isoformat(),
                }
            )

        return KrakenSnapshot(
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
            positions=self.positions,
            orders=self.orders,
            executions=self.executions,
            trades=self.trades,
            market_data=self.market_data,
            quotes=self.quotes,
            errors=self.errors,
            warnings=self.warnings,
            status_messages=self.status_messages,
        )

    # ------------------------------------------------------------------
    # Public acquisition
    # ------------------------------------------------------------------

    def acquire(self) -> KrakenSnapshot:
        try:
            snapshot = self._collect_snapshot()
            self.record_acquisition()
            return snapshot
        except Exception as exc:
            self.record_failure(exc)
            raise

    # ------------------------------------------------------------------
    # WebSocket helpers
    # ------------------------------------------------------------------

    def websocket_subscription(
        self,
        feed: str = "openOrders",
    ) -> Dict[str, Any]:
        return {
            "event": "subscribe",
            "subscription": {
                "name": feed,
                "token": self.websocket_token,
            },
        }

    @staticmethod
    def heartbeat() -> Dict[str, Any]:
        return {"event": "ping"}

    # ------------------------------------------------------------------
    # Capabilities / diagnostics
    # ------------------------------------------------------------------

    def capabilities(self) -> Dict[str, Any]:
        capabilities = super().capabilities()
        capabilities.update(
            {
                "provider_name": self.provider_name,
                "gateway_type": self.gateway_type.value,
                "crypto_exchange": True,
                "spot": True,
                "rest": True,
                "public_websocket_supported": True,
                "private_websocket_supported": True,
                "streaming": False,
                "streaming_transport": "REST",
                "environment_agnostic": True,
                "market_data": True,
                "quotes": True,
                "orders": True,
                "positions": True,
                "balances": True,
                "equities": True,
                "margins": True,
                "executions": True,
                "trades": False,
                "trade_history": True,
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
                    "balances",
                    "equities",
                    "margins",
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

    def diagnostics(self) -> Dict[str, Any]:
        diagnostics = super().diagnostics()
        endpoint_host, endpoint_port = self._endpoint_parts()
        diagnostics["kraken"] = {
            "adapter_version": self.ADAPTER_VERSION,
            "api_version": self.API_VERSION,
            "base_url": self.configuration.base_url,
            "endpoint_host": endpoint_host,
            "endpoint_port": endpoint_port,
            "canonical_account_id": self._canonical_account_id,
            "public_ws": self.configuration.public_ws,
            "private_ws": self.configuration.private_ws,
            "environment": self._normalize_environment(
                self.configuration.environment
            ),
            "connection_state": self.state.value,
            "connected": self.is_connected,
            "authenticated": self.state == KrakenState.ACTIVE,
            "websocket_token": self.websocket_token is not None,
            "api_key_fingerprint": self._api_key_fingerprint(),
            "accounts": len(self.accounts),
            "balances": len(self.balances),
            "equities": len(self.equities),
            "margins": len(self.margins),
            "instruments": len(self.instruments),
            "positions": len(self.positions),
            "orders": len(self.orders),
            "executions": len(self.executions),
            "trades": len(self.trades),
            "market_data": len(self.market_data),
            "quotes": len(self.quotes),
            "warnings": len(self.warnings),
            "errors": len(self.errors),
        }
        return diagnostics

    def close(self) -> None:
        if self.is_connected:
            self.disconnect()
        self.mark_closed()


__all__ = [
    "KRAKEN_SPOT_API",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_HISTORY_PAGE_SIZE",
    "DEFAULT_MAX_HISTORY_PAGES",
    "DEFAULT_TRADE_BALANCE_ASSET",
    "KrakenSnapshot",
    "KrakenConfiguration",
    "KrakenState",
    "KrakenAPIError",
    "KrakenAdapter",
]
