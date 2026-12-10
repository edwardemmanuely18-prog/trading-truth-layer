"""
Trading Truth Layer (TTL)

Gateway Engine

Binance Spot Adapter

Provider-specific Binance Spot acquisition only.

The adapter deliberately stops at the Gateway Engine acquisition boundary:

    Binance REST API
        -> BinanceAdapter
        -> BinanceSnapshot
        -> GatewaySynchronizer
        -> normalization
        -> translation
        -> GatewayEvidencePackage
        -> GatewayPackageRawEvidenceAdapter
        -> UEA / Evidence Registry

Deployment notes
----------------
- No TTL hostname is hard-coded here. The adapter is therefore usable by both
  local TTL deployments (for example localhost) and a deployed TTL domain.
- ``base_url`` selects the Binance environment, not the TTL deployment domain.
- Supported Binance Spot environments are ``live``, ``demo`` and ``testnet``.
- Binance Demo Mode and Spot Testnet are distinct environments. Callers may
  provide an explicit ``base_url`` when using Demo Mode or any provider-side
  routing variant.

This adapter is an evidence-acquisition adapter. It does not place, cancel,
or amend orders.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from urllib.parse import urlencode
from urllib.parse import urlparse

import requests

from ..models import GatewayType
from ..registry import ProviderDescriptor
from .base_adapter import BaseGatewayAdapter


# ============================================================================
# Environment defaults
# ============================================================================

BINANCE_ENVIRONMENT_DEFAULTS: Dict[str, str] = {
    # Binance Spot production REST API.
    "live": "https://api.binance.com",
    "production": "https://api.binance.com",
    "prod": "https://api.binance.com",
    # Binance Spot Demo Mode REST endpoint.
    # Keep this configurable because Demo Mode infrastructure can be changed
    # independently of TTL.
    "demo": "https://demo-api.binance.com",
    # Binance Spot Testnet REST API.
    "testnet": "https://testnet.binance.vision",
    "sandbox": "https://testnet.binance.vision",
}

SUPPORTED_ENVIRONMENTS = frozenset(BINANCE_ENVIRONMENT_DEFAULTS)


# ============================================================================
# Canonical Snapshot
# ============================================================================


@dataclass(slots=True)
class BinanceSnapshot:
    """
    Provider-native acquisition snapshot consumed by GatewaySynchronizer.

    Every Gateway Engine evidence category is represented explicitly so the
    shared synchronizer can run the standard acquire -> normalize -> translate
    -> assemble pipeline without provider-specific changes.
    """

    gateways: List[Dict[str, Any]]
    sessions: List[Dict[str, Any]]
    authentications: List[Dict[str, Any]]
    endpoints: List[Dict[str, Any]]
    connections: List[Dict[str, Any]]
    accounts: List[Dict[str, Any]]
    balances: List[Dict[str, Any]]
    equities: List[Dict[str, Any]]
    margins: List[Dict[str, Any]]
    instruments: List[Dict[str, Any]]
    market_data: List[Dict[str, Any]]
    quotes: List[Dict[str, Any]]
    orders: List[Dict[str, Any]]
    executions: List[Dict[str, Any]]
    positions: List[Dict[str, Any]]
    trades: List[Dict[str, Any]]
    errors: List[Dict[str, Any]]
    warnings: List[Dict[str, Any]]
    status_messages: List[Dict[str, Any]]


# ============================================================================
# Configuration
# ============================================================================


@dataclass(slots=True)
class BinanceConfiguration:
    """
    Binance Spot connection/acquisition configuration.

    ``environment`` controls the default Binance endpoint. ``base_url`` takes
    precedence and is useful when Binance or a network gateway exposes a
    different endpoint.

    ``history_symbols`` is intentionally explicit because Binance's historical
    order and trade REST APIs are symbol-scoped. Leaving it empty makes the
    adapter derive the symbol scope from concrete current-cycle evidence such as
    open orders and intentionally configured market symbols. Account asset
    balances are never converted into arbitrary trading pairs.
    """

    api_key: str
    api_secret: str

    # Binance environment: live | demo | testnet.
    environment: str = "live"

    # Explicit Binance REST endpoint. When omitted, derived from environment.
    base_url: Optional[str] = None

    # Optional TTL deployment metadata. The adapter never calls this URL.
    # It is retained only for deployment diagnostics and is safe to leave None.
    ttl_base_url: Optional[str] = None

    # Optional Binance public market-data endpoint. Public endpoints are still
    # queried through the primary base_url by default so one environment stays
    # internally consistent. Set this when a deployment intentionally routes
    # public market-data traffic elsewhere.
    public_base_url: Optional[str] = None

    # REST timing.
    recv_window: int = 10_000
    timeout_seconds: int = 10

    # Historical acquisition controls. Empty means the adapter derives the
    # symbol scope from evidence observed during the current cycle.
    history_symbols: Optional[List[str]] = None
    max_history_symbols: int = 100
    history_limit: int = 1_000

    # Market-data universe controls. Empty means symbols are resolved from
    # evidence observed in the current synchronization cycle; no fixed
    # market-symbol universe is invented by the adapter.
    market_symbols: Optional[List[str]] = None

    # Optional reporting currency for the Evidence Explorer account summary.
    # Binance Spot is multi-asset and does not expose one universal account
    # currency. When omitted, the adapter derives a deterministic reporting
    # currency from concrete evidence symbols (preferably their quote asset).
    account_currency: Optional[str] = None

    # Include zero balances in POSITION evidence. False keeps POSITION focused
    # on held assets; ACCOUNT evidence still retains the full balance payload.
    include_zero_positions: bool = False

    # Preserve full provider responses as provider metadata where practical.
    preserve_raw_provider_payloads: bool = True

    def resolved_environment(self) -> str:
        value = str(self.environment or "live").strip().lower()
        aliases = {
            "production": "live",
            "prod": "live",
            "sandbox": "testnet",
        }
        return aliases.get(value, value)

    def resolved_base_url(self) -> str:
        if self.base_url:
            return str(self.base_url).strip().rstrip("/")

        environment = self.resolved_environment()
        try:
            return BINANCE_ENVIRONMENT_DEFAULTS[environment]
        except KeyError as exc:
            supported = ", ".join(sorted({"live", "demo", "testnet"}))
            raise ValueError(
                f"Unsupported Binance environment '{self.environment}'. "
                f"Supported environments: {supported}."
            ) from exc

    def resolved_public_base_url(self) -> str:
        return (
            str(self.public_base_url).strip().rstrip("/")
            if self.public_base_url
            else self.resolved_base_url()
        )


# ============================================================================
# Runtime State
# ============================================================================


class BinanceState(str, Enum):
    DISCONNECTED = "disconnected"
    AUTHENTICATING = "authenticating"
    ACTIVE = "active"
    CLOSED = "closed"
    FAILED = "failed"


# ============================================================================
# Adapter
# ============================================================================


class BinanceAdapter(BaseGatewayAdapter):
    """
    Binance Spot evidence acquisition adapter.

    The implementation uses current Spot REST v3 endpoints. Public market
    observations are acquired independently from account/trading observations;
    executions/trades are based on Binance's actual account trade/fill records,
    never synthesized from open orders. The adapter is evidence-first: provider
    catalogue metadata is used only to enrich symbols already justified by the
    current synchronization cycle.
    """

    ADAPTER_VERSION = "2.5"
    API_VERSION = "v3"

    def __init__(
        self,
        configuration: BinanceConfiguration,
    ) -> None:
        super().__init__(
            provider_name="binance",
            gateway_type=GatewayType.BINANCE,
        )

        self.provider = ProviderDescriptor(
            provider_name="binance",
            gateway_type=GatewayType.BINANCE,
            display_name="Binance Spot",
            vendor="Binance",
            version=self.ADAPTER_VERSION,
        )

        self.configuration = configuration
        # Keep BaseGatewayAdapter.state authoritative for the shared Gateway
        # Engine lifecycle contract. Binance-specific state is separate.
        self.binance_state = BinanceState.DISCONNECTED
        self.session = requests.Session()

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
        self.gateways: List[Dict[str, Any]] = []
        self.sessions: List[Dict[str, Any]] = []
        self.authentications: List[Dict[str, Any]] = []
        self.endpoints: List[Dict[str, Any]] = []
        self.connections: List[Dict[str, Any]] = []

        self.errors: List[Dict[str, Any]] = []
        self.warnings: List[Dict[str, Any]] = []
        self.status_messages: List[Dict[str, Any]] = []

        self.connected_at: Optional[datetime] = None
        self.last_snapshot_at: Optional[datetime] = None
        self.server_time_offset_ms: Optional[int] = None
        self.last_request_latency_ms: Optional[float] = None

    @property
    def provider_version(self) -> str:
        return self.ADAPTER_VERSION

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def initialize(self) -> None:
        self._validate_configuration()
        self.mark_initialized()

    def connect(self) -> None:
        try:
            self._validate_configuration()
            self.binance_state = BinanceState.AUTHENTICATING

            # Recreate the HTTP session after a prior disconnect. This keeps
            # reconnects safe without changing the adapter contract.
            self.session = requests.Session()
            self.session.headers.update(
                {
                    "X-MBX-APIKEY": self.configuration.api_key,
                    "Accept": "application/json",
                    "User-Agent": "TradingTruthLayer-BinanceGateway/2.5",
                }
            )

            # Validate signed authentication immediately. This ensures the
            # adapter never reports ACTIVE merely because an API key string was
            # configured; Binance must actually accept the credentials.
            server_time = self._get("/api/v3/time", signed=False)
            if isinstance(server_time, dict):
                provider_time = self._as_int(server_time.get("serverTime"))
                if provider_time is not None:
                    local_ms = int(time.time() * 1000)
                    self.server_time_offset_ms = provider_time - local_ms

            self._get(
                "/api/v3/account",
                params={"recvWindow": self.configuration.recv_window},
                signed=True,
            )

            self.binance_state = BinanceState.ACTIVE
            self.connected_at = datetime.utcnow()
            self.mark_connected()
        except Exception as exc:
            self.binance_state = BinanceState.FAILED
            self.record_failure(exc)
            raise

    def disconnect(self) -> None:
        try:
            self.session.close()
        finally:
            self.binance_state = BinanceState.DISCONNECTED
            self.mark_disconnected()

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def _validate_configuration(self) -> None:
        if not str(self.configuration.api_key or "").strip():
            raise ValueError("Binance API key is required.")
        if not str(self.configuration.api_secret or "").strip():
            raise ValueError("Binance API secret is required.")

        environment = self.configuration.resolved_environment()
        if environment not in {"live", "demo", "testnet"}:
            raise ValueError(
                "Unsupported Binance environment "
                f"'{self.configuration.environment}'. "
                "Expected live, demo or testnet."
            )

        base_url = self.configuration.resolved_base_url()
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                f"Invalid Binance base_url '{base_url}'."
            )

        if self.configuration.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero.")
        if self.configuration.recv_window <= 0:
            raise ValueError("recv_window must be greater than zero.")
        if self.configuration.history_limit <= 0:
            raise ValueError("history_limit must be greater than zero.")
        if self.configuration.max_history_symbols <= 0:
            raise ValueError("max_history_symbols must be greater than zero.")

    # ------------------------------------------------------------------
    # Signature
    # ------------------------------------------------------------------

    def _timestamp_ms(self) -> int:
        # Provider offset improves resilience against small clock drift.
        offset = self.server_time_offset_ms or 0
        return int(time.time() * 1000) + offset

    def _signed_params(
        self,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        signed_params = dict(params or {})
        signed_params.setdefault(
            "recvWindow",
            self.configuration.recv_window,
        )
        signed_params["timestamp"] = self._timestamp_ms()

        # Binance requires the URL-encoded payload to be the object that is
        # signed. Sorting is disabled intentionally: Binance signs the exact
        # parameter order transmitted by the client.
        query = urlencode(
            signed_params,
            doseq=True,
        )
        signed_params["signature"] = hmac.new(
            self.configuration.api_secret.encode("utf-8"),
            query.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return signed_params

    # ------------------------------------------------------------------
    # REST
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_endpoint(endpoint: str) -> str:
        value = str(endpoint or "").strip()
        if not value.startswith("/"):
            value = "/" + value
        return value

    def _get(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        signed: bool = True,
        public: bool = False,
    ) -> Any:
        if signed:
            params = self._signed_params(params)

        base_url = (
            self.configuration.resolved_public_base_url()
            if public and not signed
            else self.configuration.resolved_base_url()
        )
        url = base_url + self._normalize_endpoint(endpoint)

        started = time.perf_counter()
        try:
            response = self.session.get(
                url,
                params=params,
                timeout=self.configuration.timeout_seconds,
            )
            self.last_request_latency_ms = (
                time.perf_counter() - started
            ) * 1000.0
            response.raise_for_status()
            return response.json()
        except requests.HTTPError as exc:
            self.last_request_latency_ms = (
                time.perf_counter() - started
            ) * 1000.0
            self._record_request_error(
                endpoint=endpoint,
                response=getattr(exc, "response", None),
                error=exc,
            )
            raise
        except Exception as exc:
            self.last_request_latency_ms = (
                time.perf_counter() - started
            ) * 1000.0
            self._record_request_error(
                endpoint=endpoint,
                response=None,
                error=exc,
            )
            raise

    def _record_request_error(
        self,
        *,
        endpoint: str,
        response: Any,
        error: Exception,
    ) -> None:
        code = None
        message = str(error)

        if response is not None:
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    code = payload.get("code")
                    message = str(payload.get("msg") or message)
            except Exception:
                pass

        self.errors.append(
            {
                "provider": "binance",
                "endpoint": endpoint,
                "code": code,
                "message": message,
                "status_code": getattr(response, "status_code", None),
                "environment": self.configuration.resolved_environment(),
                "recorded_at": datetime.utcnow().isoformat(),
            }
        )

    # ------------------------------------------------------------------
    # Provider acquisition: infrastructure
    # ------------------------------------------------------------------

    def _acquire_exchange_info(
        self,
        symbols: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Acquire exchange metadata only for symbols justified by evidence.

        A bare ``/api/v3/exchangeInfo`` request returns the provider's broad
        symbol catalogue. That catalogue is not user/account evidence and must
        not become INSTRUMENT evidence merely because the exchange supports it.
        When concrete symbols are known, request only those symbols. When no
        concrete symbols exist, skip the provider request entirely.
        """
        normalized = self._normalized_config_symbols(symbols)
        if not normalized:
            return {"symbols": []}

        params: Dict[str, Any]
        if len(normalized) == 1:
            params = {"symbol": normalized[0]}
        else:
            params = {"symbols": self._json_symbol_array(normalized[:100])}

        result = self._get(
            "/api/v3/exchangeInfo",
            params=params,
            signed=False,
            public=True,
        )
        if not isinstance(result, dict):
            raise TypeError("Binance exchangeInfo response must be a mapping.")
        return result

    def _build_gateway_evidence(self) -> Dict[str, Any]:
        base_url = self.configuration.resolved_base_url()
        now = datetime.utcnow().isoformat()
        environment = self.configuration.resolved_environment()

        return {
            "gateway_id": "binance-spot",
            "gateway_name": "Binance Spot",
            "gateway_type": GatewayType.BINANCE.value,
            "gateway_version": self.ADAPTER_VERSION,
            "implementation": "Binance REST v3",
            "vendor": "Binance",
            "host": urlparse(base_url).hostname,
            "port": self._port_from_url(base_url),
            "secure_connection": base_url.startswith("https://"),
            "connection_status": "connected" if self.is_connected else "unknown",
            "connected_at": self.connected_at,
            "last_heartbeat": datetime.utcnow(),
            "protocol": "binance_rest_v3",
            "transport": "https",
            "environment": environment,
            "provider_reference": "binance-spot",
            "provider_reference_type": "gateway_id",
            "observed_at": now,
        }

    def _build_session_evidence(
        self,
        account: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        account_id = self._account_id(account)
        return {
            "session_id": (
                f"binance:{self.configuration.resolved_environment()}"
                + (f":{account_id}" if account_id else "")
            ),
            "session_status": "active" if self.is_connected else "unknown",
            "login_time": self.connected_at,
            "authenticated": self.is_connected,
            "last_heartbeat": datetime.utcnow(),
            "remote_address": urlparse(
                self.configuration.resolved_base_url()
            ).hostname,
            "reconnect_count": 0,
            "environment": self.configuration.resolved_environment(),
            "provider_reference": account_id,
            "provider_reference_type": "account_id" if account_id else None,
        }

    def _build_authentication_evidence(
        self,
        account: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        account_id = self._account_id(account)
        permissions = self._string_list(
            (account or {}).get("permissions")
        )
        return {
            # The account UID is provider-supplied and is retained as the
            # authentication association reference. We never expose the API
            # secret and never use the raw API key as evidence data.
            "authentication_id": account_id,
            "authentication_method": "api_key_hmac_sha256",
            "authenticated": self.is_connected,
            "account_id": account_id,
            "api_key_present": bool(self.configuration.api_key),
            "certificate_present": False,
            "token_present": False,
            "permissions": permissions,
            "environment": self.configuration.resolved_environment(),
            "provider_reference": account_id,
            "provider_reference_type": "account_id" if account_id else None,
        }

    def _build_endpoint_evidence(self) -> Dict[str, Any]:
        base_url = self.configuration.resolved_base_url()
        parsed = urlparse(base_url)
        return {
            "endpoint_id": base_url,
            "endpoint_name": "Binance Spot REST API v3",
            "endpoint_url": base_url,
            "host": parsed.hostname,
            "port": self._port_from_url(base_url),
            "protocol": "https",
            "transport": "https",
            "secure": base_url.startswith("https://"),
            "available": self.is_connected,
            "latency_ms": self.last_request_latency_ms,
            "timeout_seconds": self.configuration.timeout_seconds,
            "environment": self.configuration.resolved_environment(),
            "provider_reference": base_url,
            "provider_reference_type": "endpoint_url",
        }

    def _build_connection_evidence(self) -> Dict[str, Any]:
        base_url = self.configuration.resolved_base_url()
        return {
            "connection_id": base_url,
            "provider_connection_id": base_url,
            "connection_status": "connected" if self.is_connected else "unknown",
            "established_at": self.connected_at,
            "remote_ip": urlparse(base_url).hostname,
            "remote_port": self._port_from_url(base_url),
            "encrypted": base_url.startswith("https://"),
            "compression_enabled": False,
            "environment": self.configuration.resolved_environment(),
            "latency_ms": self.last_request_latency_ms,
            "provider_reference": base_url,
            "provider_reference_type": "endpoint_url",
        }

    # ------------------------------------------------------------------
    # Provider acquisition: account / balances
    # ------------------------------------------------------------------

    def _acquire_account(self) -> Dict[str, Any]:
        result = self._get(
            "/api/v3/account",
            params={"recvWindow": self.configuration.recv_window},
            signed=True,
        )
        if not isinstance(result, dict):
            raise TypeError("Binance account response must be a mapping.")
        return result

    def _account_id(self, account: Optional[Dict[str, Any]]) -> Optional[str]:
        if not isinstance(account, dict):
            return None
        for key in ("uid", "accountId", "account_id"):
            value = account.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
        return None

    def _primary_account_currency(
        self,
        account: Dict[str, Any],
        *,
        evidence_symbols: Optional[Iterable[str]] = None,
        exchange_info: Optional[Dict[str, Any]] = None,
    ) -> Optional[str]:
        """Resolve a deterministic reporting currency without inventing one.

        Binance Spot is a multi-asset account and does not expose one universal
        account currency. Precedence:
        1. explicit configuration;
        2. quote currency of a concrete evidence-derived symbol;
        3. a single non-zero balance asset.

        This is a reporting currency for the account display. The complete
        multi-asset balance set remains preserved in account_summary.
        """
        explicit = self._string(
            getattr(self.configuration, "account_currency", None)
        )
        if explicit:
            return explicit.upper()

        requested = [
            str(symbol).strip().upper()
            for symbol in (evidence_symbols or [])
            if self._string(symbol)
        ]
        rows = (exchange_info or {}).get("symbols") or []
        quote_by_symbol = {
            self._string(row.get("symbol")): self._string(row.get("quoteAsset"))
            for row in rows
            if isinstance(row, dict)
            and self._string(row.get("symbol"))
            and self._string(row.get("quoteAsset"))
        }

        preferred = (
            "USDT",
            "USDC",
            "FDUSD",
            "BUSD",
            "EUR",
            "BTC",
            "ETH",
        )
        evidence_quotes = [
            quote_by_symbol.get(symbol)
            for symbol in requested
            if quote_by_symbol.get(symbol)
        ]
        evidence_quotes = [
            str(value).upper()
            for value in evidence_quotes
            if value
        ]
        for quote in preferred:
            if quote in evidence_quotes:
                return quote
        if evidence_quotes:
            return evidence_quotes[0]

        balances = account.get("balances") or []
        if not isinstance(balances, list):
            return None

        non_zero: List[str] = []
        for balance in balances:
            if not isinstance(balance, dict):
                continue
            asset = self._string(balance.get("asset"))
            if not asset:
                continue
            quantity = (
                self._as_float(balance.get("free")) or 0.0
            ) + (
                self._as_float(balance.get("locked")) or 0.0
            )
            if quantity != 0:
                non_zero.append(asset.upper())

        unique = sorted(set(non_zero))
        return unique[0] if len(unique) == 1 else None

    @staticmethod
    def _non_zero_assets(
        account: Dict[str, Any],
    ) -> List[str]:
        """Return unique assets represented by non-zero Spot balances.

        This helper is deliberately limited to factual account-balance
        evidence. It does not convert an asset into a trading symbol.
        """
        if not isinstance(account, dict):
            return []

        balances = account.get("balances") or []
        if not isinstance(balances, list):
            return []

        assets: List[str] = []
        seen: set[str] = set()

        for balance in balances:
            if not isinstance(balance, dict):
                continue

            asset = str(balance.get("asset") or "").strip().upper()
            if not asset or asset in seen:
                continue

            free = BinanceAdapter._as_float(balance.get("free")) or 0.0
            locked = BinanceAdapter._as_float(balance.get("locked")) or 0.0

            if (free + locked) == 0.0:
                continue

            seen.add(asset)
            assets.append(asset)

        return assets

    def _resolve_balance_symbols(
        self,
        account: Dict[str, Any],
        exchange_info: Dict[str, Any],
    ) -> Dict[str, Dict[str, Any]]:
        """Resolve held assets to concrete, actually-tradable Spot pairs.

        This is the Binance equivalent of IBKR's instrument discovery from
        concrete position/order/execution evidence. A balance is evidence that
        the asset exists in the account; ``exchangeInfo`` is used only to find a
        concrete Spot pair capable of marking that asset. We emit only the
        selected pair and never the complete Binance symbol catalogue.
        """
        rows = exchange_info.get("symbols") or []
        if not isinstance(rows, list):
            return {}

        quote_priority = (
            "USDT",
            "USDC",
            "FDUSD",
            "BUSD",
            "EUR",
            "BTC",
            "ETH",
        )
        allowed_status = {"TRADING", "AUCTION_MATCH"}
        resolved: Dict[str, Dict[str, Any]] = {}

        for asset in self._non_zero_assets(account):
            candidates: List[Dict[str, Any]] = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                symbol = self._string(row.get("symbol"))
                base = self._string(row.get("baseAsset"))
                quote = self._string(row.get("quoteAsset"))
                status = self._string(row.get("status"))
                if not symbol or base != asset or status not in allowed_status:
                    continue

                spot_allowed = row.get("isSpotTradingAllowed")
                permission_sets = row.get("permissionSets")
                permissions = row.get("permissions")
                if spot_allowed is False:
                    continue
                if isinstance(permission_sets, list) and permission_sets:
                    flattened = {
                        str(item).upper()
                        for group in permission_sets
                        for item in (group if isinstance(group, list) else [group])
                    }
                    if flattened and not ("SPOT" in flattened or "SPOT" in {asset}):
                        # Older Binance payloads may not provide permissionSets
                        # consistently; status + isSpotTradingAllowed remains the
                        # primary eligibility test.
                        pass
                if isinstance(permissions, list) and permissions:
                    normalized_permissions = {str(item).upper() for item in permissions}
                    if "SPOT" not in normalized_permissions and spot_allowed is not True:
                        continue

                candidates.append(row)

            if not candidates:
                continue

            rank = {
                quote: index
                for index, quote in enumerate(quote_priority)
            }
            candidates.sort(
                key=lambda row: (
                    rank.get(
                        self._string(row.get("quoteAsset")),
                        len(quote_priority) + 1,
                    ),
                    self._string(row.get("symbol")) or "",
                )
            )
            resolved[asset] = candidates[0]

        return resolved


    def _build_balance_evidence(
        self,
        account: Dict[str, Any],
        *,
        snapshot_time: datetime,
    ) -> List[Dict[str, Any]]:
        """Build one factual BALANCE observation for each held Spot asset.

        Binance Spot is multi-asset. A single account-level numeric balance in a
        reporting currency would require an FX/mark-to-market conversion that
        is not supplied by the account endpoint. Therefore this adapter emits
        native asset-denominated balances and preserves the complete provider
        response in the account evidence.
        """
        balances = account.get("balances") or []
        if not isinstance(balances, list):
            return []

        result: List[Dict[str, Any]] = []
        account_id = self._account_id(account)

        for row in balances:
            if not isinstance(row, dict):
                continue

            asset = self._string(row.get("asset"))
            if not asset:
                continue

            free = self._as_float(row.get("free")) or 0.0
            locked = self._as_float(row.get("locked")) or 0.0
            total = free + locked

            if total == 0.0 and not self.configuration.include_zero_positions:
                continue

            result.append({
                "balance_id": f"{account_id}:{asset}:balance",
                "account_id": account_id,
                "currency": asset.upper(),
                "balance": total,
                "cash": free,
                "available_funds": free,
                "reserved_funds": locked,
                "snapshot_time": snapshot_time,
                "environment": self.configuration.resolved_environment(),
                "provider_reference": asset.upper(),
                "provider_reference_type": "asset",
                "_provider_fields": {
                    "free": row.get("free"),
                    "locked": row.get("locked"),
                    "asset": asset.upper(),
                },
            })

        return result

    def _build_equity_evidence(
        self,
        account: Dict[str, Any],
        *,
        snapshot_time: datetime,
    ) -> List[Dict[str, Any]]:
        """Build factual asset-scoped Spot equity observations.

        Binance Spot exposes holdings by asset, not a universal account-equity
        amount. Each record is therefore denominated in its native asset and is
        explicitly marked as asset-scoped; no cross-currency valuation is made.
        """
        balances = account.get("balances") or []
        if not isinstance(balances, list):
            return []
        account_id = self._account_id(account)
        result: List[Dict[str, Any]] = []
        for row in balances:
            if not isinstance(row, dict):
                continue
            asset = self._string(row.get("asset"))
            if not asset:
                continue
            free = self._as_float(row.get("free")) or 0.0
            locked = self._as_float(row.get("locked")) or 0.0
            total = free + locked
            if total == 0.0 and not self.configuration.include_zero_positions:
                continue
            result.append({
                "equity_id": f"{account_id}:{asset}:equity:{int(snapshot_time.timestamp() * 1000)}",
                "account_id": account_id,
                "currency": asset.upper(),
                "current_balance": total,
                "current_equity": total,
                "snapshot_time": snapshot_time,
                "environment": self.configuration.resolved_environment(),
                "provider_reference": f"{account_id}:{asset}:balance",
                "provider_reference_type": "asset_balance",
                "financial_scope": "spot_asset",
                "_provider_fields": {"asset": asset.upper(), "free": free, "locked": locked, "source_endpoint": "/api/v3/account", "equity_basis": "spot_asset_quantity_no_cross_currency_conversion"},
            })
        return result

    def _build_margin_evidence(
        self,
        account: Dict[str, Any],
        *,
        snapshot_time: datetime,
    ) -> List[Dict[str, Any]]:
        """Build explicit unlevered Spot capacity observations.

        These are not cross/isolated margin calculations. They document that the
        Spot account has zero leveraged margin used and preserve each asset's free
        Spot capacity without summing unlike currencies.
        """
        balances = account.get("balances") or []
        if not isinstance(balances, list):
            return []
        account_id = self._account_id(account)
        result: List[Dict[str, Any]] = []
        for row in balances:
            if not isinstance(row, dict):
                continue
            asset = self._string(row.get("asset"))
            if not asset:
                continue
            free = self._as_float(row.get("free")) or 0.0
            locked = self._as_float(row.get("locked")) or 0.0
            total = free + locked
            if total == 0.0 and not self.configuration.include_zero_positions:
                continue
            result.append({
                "margin_id": f"{account_id}:{asset}:spot-margin:{int(snapshot_time.timestamp() * 1000)}",
                "account_id": account_id,
                "currency": asset.upper(),
                "margin_used": 0.0,
                "free_margin": free,
                "available_margin": free,
                "initial_margin": 0.0,
                "maintenance_margin": 0.0,
                "margin_level": None,
                "buying_power": free,
                "margin_utilization": 0.0,
                "snapshot_time": snapshot_time,
                "environment": self.configuration.resolved_environment(),
                "provider_reference": f"{account_id}:{asset}:spot-capacity",
                "provider_reference_type": "asset_balance",
                "margin_mode": "SPOT",
                "financial_scope": "spot_asset_capacity",
                "_provider_fields": {"asset": asset.upper(), "free": free, "locked": locked, "source_endpoint": "/api/v3/account", "margin_basis": "spot_account_no_leverage"},
            })
        return result

    def _build_account_evidence(
        self,
        account: Dict[str, Any],
        *,
        reporting_currency: Optional[str] = None,
    ) -> Dict[str, Any]:
        account_id = self._account_id(account)
        permissions = self._string_list(account.get("permissions"))
        account_currency = (
            reporting_currency
            or self._primary_account_currency(account)
        )

        payload: Dict[str, Any] = {
            "gateway_account_id": account_id,
            "account_id": account_id,
            "account_name": "Binance Spot Account",
            "account_alias": "Binance Spot",
            "broker_name": "Binance",
            "environment": self.configuration.resolved_environment(),
            "active": bool(account.get("accountType", "SPOT")),
            "read_only": (
                "SPOT" not in {str(item).upper() for item in permissions}
                if permissions
                else False
            ),
            "permissions": permissions,
            "currency": account_currency,
            "account_currency": account_currency,
            "account_summary": {
                "account_type": account.get("accountType", "SPOT"),
                "can_trade": account.get("canTrade"),
                "can_withdraw": account.get("canWithdraw"),
                "can_deposit": account.get("canDeposit"),
                "maker_commission": account.get("makerCommission"),
                "taker_commission": account.get("takerCommission"),
                "buyer_commission": account.get("buyerCommission"),
                "seller_commission": account.get("sellerCommission"),
                "update_time": account.get("updateTime"),
                "commission_rates": account.get("commissionRates"),
                "balances": account.get("balances", []),
                "uid": account.get("uid"),
            },
            "provider_reference": account_id,
            "provider_reference_type": (
                "account_id" if account_id else None
            ),
        }

        payload["_provider_fields"] = {
            "reporting_currency": account_currency,
            "reporting_currency_basis": (
                "explicit_configuration"
                if self._string(
                    getattr(
                        self.configuration,
                        "account_currency",
                        None,
                    )
                )
                else (
                    "evidence_symbol_quote_currency"
                    if reporting_currency
                    else "single_non_zero_balance_asset"
                )
                if account_currency
                else "not_resolved"
            ),
        }
        if self.configuration.preserve_raw_provider_payloads:
            payload["_provider_fields"]["raw_account"] = account
        return payload

    def _trade_cost_basis(
        self,
        trades: Iterable[Dict[str, Any]],
        *,
        symbol: str,
        asset: str,
        target_quantity: float,
    ) -> Dict[str, Any]:
        """Derive a transparent average-cost basis from actual account fills.

        This is an accounting derivation, not a Binance-native field. It is
        emitted only when the observed fills can explain the current balance.
        The calculation uses chronological average cost and never substitutes
        synchronization time or a guessed entry price.
        """
        relevant: List[Dict[str, Any]] = []
        for trade in trades:
            if not isinstance(trade, dict):
                continue
            if self._string(trade.get("symbol")) != symbol:
                continue
            relevant.append(trade)
        relevant.sort(key=lambda item: self._as_int(item.get("time")) or 0)

        inventory = 0.0
        cost = 0.0
        earliest_buy_time: Optional[datetime] = None
        saw_sell = False

        for trade in relevant:
            qty = self._as_float(trade.get("qty")) or 0.0
            price = self._as_float(trade.get("price")) or 0.0
            if qty <= 0 or price < 0:
                continue
            is_buyer = bool(trade.get("isBuyer"))
            timestamp = self._datetime_from_ms(trade.get("time"))

            if is_buyer:
                cost += qty * price
                inventory += qty
                if earliest_buy_time is None and timestamp is not None:
                    earliest_buy_time = timestamp
            else:
                saw_sell = True
                if inventory > 0:
                    average_cost = cost / inventory
                    reduction = min(qty, inventory)
                    cost -= reduction * average_cost
                    inventory -= reduction

        if inventory <= 0 or target_quantity <= 0:
            return {
                "opened_at": earliest_buy_time,
                "basis": (
                    "observed_account_trades_open_time_only"
                    if earliest_buy_time is not None
                    else None
                ),
                "trade_count": len(relevant),
                "saw_sell": saw_sell,
                "reconciled": False,
            }

        tolerance = max(1e-9, target_quantity * 1e-8)
        reconciled = abs(inventory - target_quantity) <= tolerance

        result = {
            "opened_at": earliest_buy_time,
            "basis": (
                "observed_account_trades_average_cost"
                if reconciled
                else "observed_account_trades_open_time_only"
            ),
            "trade_count": len(relevant),
            "saw_sell": saw_sell,
            "reconciled": reconciled,
        }

        # Do not assert an average/open price unless bounded provider history
        # reconciles to the current balance quantity.
        if reconciled:
            average_cost = cost / inventory
            result["average_price"] = average_cost
            result["open_price"] = average_cost

        return result

    def _build_position_evidence(
        self,
        account: Dict[str, Any],
        *,
        balance_symbols: Optional[Dict[str, Dict[str, Any]]] = None,
        market_data: Optional[Iterable[Dict[str, Any]]] = None,
        book_ticker: Optional[Iterable[Dict[str, Any]]] = None,
        trades: Optional[Iterable[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Build evidence-backed Spot balance positions with optional marking."""
        account_id = self._account_id(account)
        balance_symbols = balance_symbols or {}
        market_data = list(market_data or [])
        book_ticker = list(book_ticker or [])
        trades = list(trades or [])

        market_by_symbol = {
            self._string(item.get("symbol")): item
            for item in market_data
            if isinstance(item, dict) and self._string(item.get("symbol"))
        }
        book_by_symbol = {
            self._string(item.get("symbol")): item
            for item in book_ticker
            if isinstance(item, dict) and self._string(item.get("symbol"))
        }

        positions: List[Dict[str, Any]] = []
        balances = account.get("balances") or []
        if not isinstance(balances, list):
            return positions

        for balance in balances:
            if not isinstance(balance, dict):
                continue

            asset = self._string(balance.get("asset"))
            if not asset:
                continue

            free = self._as_float(balance.get("free")) or 0.0
            locked = self._as_float(balance.get("locked")) or 0.0
            quantity = free + locked

            if not self.configuration.include_zero_positions and quantity == 0:
                continue

            resolved = balance_symbols.get(asset)
            valuation_symbol = (
                self._string(resolved.get("symbol"))
                if isinstance(resolved, dict)
                else None
            )
            quote_currency = (
                self._string(resolved.get("quoteAsset"))
                if isinstance(resolved, dict)
                else asset
            )

            market = market_by_symbol.get(valuation_symbol or "", {})
            book = book_by_symbol.get(valuation_symbol or "", {})
            current_price = self._as_float(market.get("last"))
            if (
                current_price is None
                and isinstance(resolved, dict)
                and self._string(resolved.get("quoteAsset")) == asset.upper()
            ):
                current_price = 1.0

            if current_price is None:
                bid = self._as_float(book.get("bidPrice"))
                ask = self._as_float(book.get("askPrice"))
                if bid is not None and ask is not None:
                    current_price = (bid + ask) / 2.0
                elif bid is not None:
                    current_price = bid
                elif ask is not None:
                    current_price = ask

            cost_basis = self._trade_cost_basis(
                trades,
                symbol=valuation_symbol or "",
                asset=asset,
                target_quantity=quantity,
            ) if valuation_symbol else {}

            market_value = (
                quantity * current_price
                if current_price is not None
                else None
            )
            unrealized_pnl = None
            if (
                market_value is not None
                and cost_basis.get("average_price") is not None
            ):
                unrealized_pnl = (
                    (current_price - cost_basis["average_price"])
                    * quantity
                )

            side = "LONG" if quantity >= 0 else "SHORT"
            position_reference = (
                f"{account_id}:{asset}"
                if account_id
                else asset
            )

            provider_fields = {
                "balance_type": "spot_asset_balance",
                "free": free,
                "locked": locked,
                "asset": asset,
                "valuation_symbol": valuation_symbol,
                "valuation_currency": quote_currency,
                "valuation_price_source": (
                    "24hr_ticker_last"
                    if self._as_float(market.get("last")) is not None
                    else "book_ticker_midpoint_or_top"
                    if current_price is not None
                    else None
                ),
                "valuation_basis": (
                    "balance_quantity_x_current_price"
                    if market_value is not None
                    else None
                ),
                "cost_basis_basis": cost_basis.get("basis"),
                "cost_basis_trade_count": cost_basis.get("trade_count", 0),
                "cost_basis_saw_sell": cost_basis.get("saw_sell", False),
                "position_mark_source": (
                    "provider_market_observation"
                    if current_price is not None
                    else None
                ),
                "opened_at_source": (
                    cost_basis.get("basis")
                    if cost_basis.get("opened_at") is not None
                    else None
                ),
            }

            if self.configuration.preserve_raw_provider_payloads:
                provider_fields["raw_balance"] = balance

            positions.append(
                {
                    "position_id": position_reference,
                    "broker_position_id": position_reference,
                    "account_id": account_id,
                    # The provider-native balance asset remains explicit. When a
                    # concrete valuation pair exists, it becomes the market symbol
                    # used for marking while ``asset`` preserves the held asset.
                    "symbol": valuation_symbol or asset,
                    "asset": asset,
                    "side": side,
                    "direction": side.lower(),
                    "position_status": "OPEN" if quantity != 0 else "FLAT",
                    "quantity": quantity,
                    "average_price": cost_basis.get("average_price"),
                    "open_price": cost_basis.get("open_price"),
                    "current_price": current_price,
                    "market_value": market_value,
                    "exposure": market_value,
                    "unrealized_pnl": unrealized_pnl,
                    "realized_pnl": None,
                    "margin_used": None,
                    "leverage": None,
                    "currency": quote_currency,
                    "environment": self.configuration.resolved_environment(),
                    "opened_at": cost_basis.get("opened_at"),
                    "created_at": cost_basis.get("opened_at"),
                    "updated_at": datetime.utcnow().isoformat(),
                    "modified_at": datetime.utcnow().isoformat(),
                    "closed_at": None,
                    "observed_at": datetime.utcnow().isoformat(),
                    "provider_reference": position_reference,
                    "provider_reference_type": "account_asset_balance",
                    "_provider_fields": provider_fields,
                }
            )

        return positions

    # ------------------------------------------------------------------
    # Provider acquisition: instruments
    # ------------------------------------------------------------------

    def _build_instruments(
        self,
        exchange_info: Dict[str, Any],
        symbols: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Build instruments only for concrete evidence-relevant symbols.

        ``exchangeInfo`` is provider metadata used to enrich an already-known
        symbol; it is never treated as an independent instrument universe.
        """
        instruments: List[Dict[str, Any]] = []
        requested = self._normalized_config_symbols(symbols)
        requested_set = set(requested)
        symbol_rows = exchange_info.get("symbols") or []
        if not isinstance(symbol_rows, list):
            return instruments

        for symbol_info in symbol_rows:
            if not isinstance(symbol_info, dict):
                continue

            symbol = self._string(symbol_info.get("symbol"))
            if not symbol or (requested_set and symbol.upper() not in requested_set):
                continue

            filters = symbol_info.get("filters") or []
            filter_map = self._filter_map(filters)
            price_filter = filter_map.get("PRICE_FILTER", {})
            lot_filter = filter_map.get("LOT_SIZE", {})
            min_notional_filter = filter_map.get("NOTIONAL") or filter_map.get(
                "MIN_NOTIONAL", {}
            )

            status = self._string(symbol_info.get("status"))
            quote = self._string(symbol_info.get("quoteAsset"))
            base = self._string(symbol_info.get("baseAsset"))

            instrument = {
                "instrument_id": symbol,
                "security_id": symbol,
                "symbol": symbol,
                "symbol_description": (
                    f"{base}/{quote} Spot" if base and quote else None
                ),
                "security_type": "spot",
                "asset_class": "crypto",
                "exchange": "BINANCE",
                "market": "spot",
                "currency": quote,
                "environment": self.configuration.resolved_environment(),
                "base_currency": base,
                "quote_currency": quote,
                "trading_enabled": status in {"TRADING", "AUCTION_MATCH"},
                "provider_reference": symbol,
                "provider_reference_type": "symbol",
                "_provider_fields": {
                    "status": status,
                    "base_asset_precision": symbol_info.get("baseAssetPrecision"),
                    "quote_asset_precision": symbol_info.get("quoteAssetPrecision"),
                    "base_commission_precision": symbol_info.get(
                        "baseCommissionPrecision"
                    ),
                    "quote_commission_precision": symbol_info.get(
                        "quoteCommissionPrecision"
                    ),
                    "quote_order_qty_market_allowed": symbol_info.get(
                        "quoteOrderQtyMarketAllowed"
                    ),
                    "is_spot_trading_allowed": symbol_info.get(
                        "isSpotTradingAllowed"
                    ),
                    "permission_sets": symbol_info.get("permissionSets"),
                    "permissions": symbol_info.get("permissions"),
                    "default_self_trade_prevention_mode": symbol_info.get(
                        "defaultSelfTradePreventionMode"
                    ),
                    "allowed_self_trade_prevention_modes": symbol_info.get(
                        "allowedSelfTradePreventionModes"
                    ),
                    "filters": filters,
                    "price_filter": price_filter,
                    "lot_size_filter": lot_filter,
                    "notional_filter": min_notional_filter,
                },
            }

            if self.configuration.preserve_raw_provider_payloads:
                instrument["_provider_fields"]["raw_symbol"] = symbol_info

            instruments.append(instrument)

        return instruments

    # ------------------------------------------------------------------
    # Provider acquisition: orders
    # ------------------------------------------------------------------

    def _acquire_open_orders(self) -> List[Dict[str, Any]]:
        result = self._get(
            "/api/v3/openOrders",
            params={"recvWindow": self.configuration.recv_window},
            signed=True,
        )
        if not isinstance(result, list):
            raise TypeError("Binance openOrders response must be a list.")
        return result

    def _acquire_all_orders(
        self,
        symbol: str,
    ) -> List[Dict[str, Any]]:
        result = self._get(
            "/api/v3/allOrders",
            params={
                "symbol": symbol,
                "limit": min(self.configuration.history_limit, 1_000),
                "recvWindow": self.configuration.recv_window,
            },
            signed=True,
        )
        if not isinstance(result, list):
            raise TypeError(
                f"Binance allOrders response for {symbol} must be a list."
            )
        return result

    def _build_order_evidence(
        self,
        orders: Iterable[Dict[str, Any]],
        account_id: Optional[str],
    ) -> List[Dict[str, Any]]:
        output: List[Dict[str, Any]] = []
        seen: set[str] = set()

        for order in orders:
            if not isinstance(order, dict):
                continue

            order_id = self._string(order.get("orderId"))
            if not order_id:
                # Do not manufacture an order identity.
                continue
            if order_id in seen:
                continue
            seen.add(order_id)

            symbol = self._string(order.get("symbol"))
            quantity = self._as_float(order.get("origQty"))
            executed_qty = self._as_float(order.get("executedQty")) or 0.0
            price = self._as_float(order.get("price")) or 0.0
            avg_price = self._as_float(order.get("avgPrice"))
            stop_price = self._as_float(order.get("stopPrice"))
            order_type = self._string(order.get("type"))
            if stop_price == 0.0 and order_type not in {
                "STOP_LOSS",
                "STOP_LOSS_LIMIT",
                "TAKE_PROFIT",
                "TAKE_PROFIT_LIMIT",
                "TRAILING_STOP_MARKET",
            }:
                stop_price = None

            order_item: Dict[str, Any] = {
                "order_id": order_id,
                "broker_order_id": order_id,
                "client_order_id": self._string(order.get("clientOrderId")),
                "account_id": account_id,
                "symbol": symbol,
                "side": self._string(order.get("side")),
                "order_type": order_type,
                "quantity": quantity,
                "price": price,
                "limit_price": price if price else None,
                "stop_price": stop_price,
                "filled_quantity": executed_qty,
                "remaining_quantity": (
                    max(quantity - executed_qty, 0.0)
                    if quantity is not None
                    else 0.0
                ),
                "average_fill_price": avg_price,
                "status": self._string(order.get("status")),
                "time_in_force": self._string(order.get("timeInForce")),
                "routing_destination": "BINANCE",
                "currency": self._quote_currency_from_order(order),
                "environment": self.configuration.resolved_environment(),
                "created_at": self._datetime_from_ms(
                    order.get("time")
                ),
                "updated_at": self._datetime_from_ms(
                    order.get("updateTime")
                ),
                "closed_at": self._closed_time_for_order(order),
                "provider_reference": order_id,
                "provider_reference_type": "order_id",
            }

            if self.configuration.preserve_raw_provider_payloads:
                order_item["_provider_fields"] = {
                    "raw_order": order,
                }

            output.append(order_item)

        return output

    # ------------------------------------------------------------------
    # Provider acquisition: trades / executions
    # ------------------------------------------------------------------

    def _acquire_my_trades(
        self,
        symbol: str,
    ) -> List[Dict[str, Any]]:
        result = self._get(
            "/api/v3/myTrades",
            params={
                "symbol": symbol,
                "limit": min(self.configuration.history_limit, 1_000),
                "recvWindow": self.configuration.recv_window,
            },
            signed=True,
        )
        if not isinstance(result, list):
            raise TypeError(
                f"Binance myTrades response for {symbol} must be a list."
            )
        return result

    def _build_trade_and_execution_evidence(
        self,
        trades: Iterable[Dict[str, Any]],
        account_id: Optional[str],
        *,
        quote_currency_by_symbol: Optional[Dict[str, str]] = None,
    ) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Build fill executions and lifecycle-aware trade evidence.

        ``myTrades`` is a fill stream. BUY fills are opening events. Exit price
        and realized P&L are asserted only when a SELL fill can be matched to
        observable prior BUY inventory.
        """
        trade_output: List[Dict[str, Any]] = []
        execution_output: List[Dict[str, Any]] = []
        seen: set[str] = set()
        quote_currency_by_symbol = {
            str(key).upper(): str(value).upper()
            for key, value in (quote_currency_by_symbol or {}).items()
            if key and value
        }

        ordered = [
            trade
            for trade in trades
            if isinstance(trade, dict)
        ]
        ordered.sort(
            key=lambda item: self._as_int(item.get("time")) or 0
        )

        inventory: Dict[str, Dict[str, Any]] = {}

        for trade in ordered:
            trade_id = self._string(trade.get("id"))
            if not trade_id or trade_id in seen:
                continue
            seen.add(trade_id)

            order_id = self._string(trade.get("orderId"))
            symbol = self._string(trade.get("symbol"))
            symbol_key = symbol.upper() if symbol else ""
            quantity = self._as_float(trade.get("qty")) or 0.0
            price = self._as_float(trade.get("price")) or 0.0
            commission = self._as_float(trade.get("commission"))
            commission_asset = self._string(trade.get("commissionAsset"))
            timestamp = self._datetime_from_ms(trade.get("time"))
            side = "BUY" if bool(trade.get("isBuyer")) else "SELL"
            quote_currency = quote_currency_by_symbol.get(symbol_key)

            state = inventory.setdefault(
                symbol_key,
                {
                    "quantity": 0.0,
                    "cost": 0.0,
                    "opened_at": None,
                },
            )

            trade_status = "OPEN"
            entry_price = price
            exit_price = None
            average_entry_price = price
            average_exit_price = None
            realized_pnl = None
            gross_pnl = None
            net_pnl = None
            opened_at = timestamp
            closed_at = None
            realized_basis = None
            matched_quantity = 0.0

            if side == "BUY":
                if state["quantity"] <= 0 and timestamp is not None:
                    state["opened_at"] = timestamp
                elif state["opened_at"] is None and timestamp is not None:
                    state["opened_at"] = timestamp

                state["cost"] += quantity * price
                state["quantity"] += quantity
                opened_at = state["opened_at"]
                trade_status = "OPEN"

            else:
                previous_quantity = float(state["quantity"])
                previous_cost = float(state["cost"])
                average_cost = (
                    previous_cost / previous_quantity
                    if previous_quantity > 0
                    else None
                )
                matched_quantity = min(
                    quantity,
                    previous_quantity,
                )

                if matched_quantity > 0 and average_cost is not None:
                    realized_pnl = (
                        price - average_cost
                    ) * matched_quantity
                    gross_pnl = realized_pnl
                    realized_basis = (
                        "observed_buy_sell_average_cost"
                    )
                    entry_price = average_cost
                    average_entry_price = average_cost
                    exit_price = price
                    average_exit_price = price
                    opened_at = state["opened_at"]
                    closed_at = timestamp
                    trade_status = (
                        "CLOSED"
                        if matched_quantity >= quantity
                        else "PARTIAL"
                    )

                    if (
                        commission is not None
                        and commission_asset
                        and quote_currency
                        and commission_asset.upper()
                        == quote_currency.upper()
                    ):
                        net_pnl = realized_pnl - commission

                    state["cost"] -= (
                        matched_quantity * average_cost
                    )
                    state["quantity"] -= matched_quantity
                    if state["quantity"] <= 1e-12:
                        state["quantity"] = 0.0
                        state["cost"] = 0.0
                        state["opened_at"] = None
                else:
                    trade_status = "UNKNOWN"
                    opened_at = None

            provider_fields = {
                "symbol": symbol,
                "is_buyer": trade.get("isBuyer"),
                "is_maker": trade.get("isMaker"),
                "is_best_match": trade.get("isBestMatch"),
                "commission_asset": commission_asset,
                "quote_qty": trade.get("quoteQty"),
                "trade_status_basis": (
                    "chronological_buy_sell_inventory"
                    if side == "SELL"
                    else "provider_buy_fill"
                ),
                "realized_pnl_basis": realized_basis,
                "matched_quantity": matched_quantity,
            }
            if self.configuration.preserve_raw_provider_payloads:
                provider_fields["raw_trade"] = trade

            trade_item: Dict[str, Any] = {
                "trade_id": trade_id,
                "broker_trade_id": trade_id,
                "order_id": order_id,
                "execution_id": trade_id,
                "account_id": account_id,
                "symbol": symbol,
                "side": side,
                "trade_status": trade_status,
                "quantity": quantity,
                "price": price,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "average_entry_price": average_entry_price,
                "average_exit_price": average_exit_price,
                "commission": commission,
                "fees": commission,
                "realized_pnl": realized_pnl,
                "gross_pnl": gross_pnl,
                "net_pnl": net_pnl,
                "currency": quote_currency or commission_asset,
                "trade_time": timestamp,
                "opened_at": opened_at,
                "closed_at": closed_at,
                "environment": self.configuration.resolved_environment(),
                "provider_reference": trade_id,
                "provider_reference_type": "trade_id",
                "_provider_fields": provider_fields,
            }

            execution_item: Dict[str, Any] = {
                "execution_id": trade_id,
                "broker_execution_id": trade_id,
                "execution_type": "fill",
                "execution_status": "executed",
                "execution_time": timestamp,
                "order_id": order_id,
                "client_order_id": None,
                "account_id": account_id,
                "symbol": symbol,
                "side": side,
                "quantity": quantity,
                "price": price,
                "commission": commission,
                "fees": commission,
                "currency": quote_currency or commission_asset,
                "exchange": "BINANCE",
                "venue": "BINANCE",
                "environment": self.configuration.resolved_environment(),
                "provider_reference": trade_id,
                "provider_reference_type": "trade_id",
                "_provider_fields": provider_fields,
            }

            trade_output.append(trade_item)
            execution_output.append(execution_item)

        return trade_output, execution_output

    # ------------------------------------------------------------------
    # Provider acquisition: market data / quotes
    # ------------------------------------------------------------------

    def _acquire_24hr_ticker(
        self,
        symbols: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        normalized = self._normalized_config_symbols(symbols)
        if not normalized:
            return []

        params: Dict[str, Any] = {
            "symbols": self._json_symbol_array(normalized[:100])
        }

        result = self._get(
            "/api/v3/ticker/24hr",
            params=params,
            signed=False,
            public=True,
        )
        if not isinstance(result, list):
            # Binance returns an object when symbol= is used and an array for
            # bulk responses. We normalize the single object to a list.
            if isinstance(result, dict):
                return [result]
            raise TypeError("Binance 24hr ticker response must be a list or mapping.")
        return result

    def _acquire_book_ticker(
        self,
        symbols: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        normalized = self._normalized_config_symbols(symbols)
        if not normalized:
            return []

        params: Dict[str, Any] = {
            "symbols": self._json_symbol_array(normalized[:100])
        }

        result = self._get(
            "/api/v3/ticker/bookTicker",
            params=params,
            signed=False,
            public=True,
        )
        if not isinstance(result, list):
            if isinstance(result, dict):
                return [result]
            raise TypeError(
                "Binance bookTicker response must be a list or mapping."
            )
        return result

    def _build_market_data_and_quotes(
        self,
        ticker_24hr: Iterable[Dict[str, Any]],
        book_ticker: Iterable[Dict[str, Any]],
        instruments: Iterable[Dict[str, Any]],
    ) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        book_by_symbol: Dict[str, Dict[str, Any]] = {}
        for item in book_ticker:
            if not isinstance(item, dict):
                continue
            symbol = self._string(item.get("symbol"))
            if symbol:
                book_by_symbol[symbol] = item

        instrument_by_symbol: Dict[str, Dict[str, Any]] = {}
        for item in instruments:
            if isinstance(item, dict):
                symbol = self._string(item.get("symbol"))
                if symbol:
                    instrument_by_symbol[symbol] = item

        now = datetime.utcnow()
        market_output: List[Dict[str, Any]] = []
        quote_output: List[Dict[str, Any]] = []

        for item in ticker_24hr:
            if not isinstance(item, dict):
                continue

            symbol = self._string(item.get("symbol"))
            if not symbol:
                continue

            book = book_by_symbol.get(symbol, {})
            instrument = instrument_by_symbol.get(symbol, {})

            bid = self._as_float(book.get("bidPrice"))
            ask = self._as_float(book.get("askPrice"))
            bid_qty = self._as_float(book.get("bidQty"))
            ask_qty = self._as_float(book.get("askQty"))
            last = self._as_float(item.get("lastPrice"))
            quote_asset = self._string(
                instrument.get("quote_currency")
            ) or self._string(item.get("quoteAsset"))

            observed_at = self._datetime_from_ms(
                item.get("closeTime")
            ) or now

            market_output.append(
                {
                    "market_data_id": f"24hr:{symbol}:{item.get('closeTime') or int(time.time() * 1000)}",
                    "instrument_id": symbol,
                    "security_id": symbol,
                    "symbol": symbol,
                    "security_type": "spot",
                    "asset_class": "crypto",
                    "exchange": "BINANCE",
                    "market": "spot",
                    "currency": quote_asset,
                    "environment": self.configuration.resolved_environment(),
                    "bid": bid,
                    "ask": ask,
                    "last": last,
                    "open_price": self._as_float(item.get("openPrice")),
                    "high_price": self._as_float(item.get("highPrice")),
                    "low_price": self._as_float(item.get("lowPrice")),
                    "close_price": last,
                    "volume": self._as_float(item.get("volume")),
                    "market_timestamp": observed_at,
                    "provider_reference": symbol,
                    "provider_reference_type": "symbol",
                    "_provider_fields": {
                        "source_endpoint": "/api/v3/ticker/24hr",
                        "price_change": item.get("priceChange"),
                        "price_change_percent": item.get("priceChangePercent"),
                        "weighted_avg_price": item.get("weightedAvgPrice"),
                        "prev_close_price": item.get("prevClosePrice"),
                        "last_qty": item.get("lastQty"),
                        "open_time": item.get("openTime"),
                        "close_time": item.get("closeTime"),
                        "first_id": item.get("firstId"),
                        "last_id": item.get("lastId"),
                        "count": item.get("count"),
                    },
                }
            )

            if bid is not None or ask is not None:
                quote_output.append(
                    {
                        "quote_id": f"book:{symbol}:{int(time.time() * 1000)}",
                        "instrument_id": symbol,
                        "security_id": symbol,
                        "symbol": symbol,
                        "security_type": "spot",
                        "asset_class": "crypto",
                        "exchange": "BINANCE",
                        "market": "spot",
                        "currency": quote_asset,
                        "environment": self.configuration.resolved_environment(),
                        "bid_price": bid,
                        "ask_price": ask,
                        "bid_size": bid_qty,
                        "ask_size": ask_qty,
                        "spread": (
                            ask - bid
                            if bid is not None and ask is not None
                            else None
                        ),
                        "quote_timestamp": now,
                        "executable": True,
                        "provider_reference": symbol,
                        "provider_reference_type": "symbol",
                        "_provider_fields": {
                            "source_endpoint": "/api/v3/ticker/bookTicker",
                            "order_book_update_id": book.get("u"),
                        },
                    }
                )

        return market_output, quote_output

    # ------------------------------------------------------------------
    # Acquisition planning helpers
    # ------------------------------------------------------------------

    def _evidence_symbol_scope(
        self,
        *,
        account: Dict[str, Any],
        open_orders: Iterable[Dict[str, Any]],
        instruments: Iterable[Dict[str, Any]],
        balance_symbols: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> List[str]:
        """Resolve a bounded symbol scope from concrete account evidence.

        Priority:
        1. Explicit market symbols intentionally configured by the user.
        2. Explicit history symbols intentionally configured by the user.
        3. Symbols actually present in provider-returned open orders.
        4. Concrete Spot pairs resolved from non-zero account balances.

        The balance-derived pair is emitted only when Binance exchange metadata
        confirms that the pair actually exists and is currently tradable. The
        exchange catalogue itself is never emitted as evidence.
        """
        del instruments

        candidates: List[str] = []
        seen: set[str] = set()

        def add(symbol: Optional[str]) -> None:
            value = self._string(symbol)
            if not value:
                return
            normalized = value.upper()
            if normalized not in seen:
                seen.add(normalized)
                candidates.append(normalized)

        for symbol in self._normalized_config_symbols(
            self.configuration.market_symbols
        ):
            add(symbol)

        for symbol in self._normalized_config_symbols(
            self.configuration.history_symbols
        ):
            add(symbol)

        for order in open_orders:
            if isinstance(order, dict):
                add(order.get("symbol"))

        for row in (balance_symbols or {}).values():
            if isinstance(row, dict):
                add(row.get("symbol"))

        # Retain account in the contract intentionally: balances are part of the
        # evidence-derived scope even when no open orders exist.
        del account
        return candidates[: self.configuration.max_history_symbols]

    
    def _history_symbol_candidates(
        self,
        account: Dict[str, Any],
        open_orders: Iterable[Dict[str, Any]],
        instruments: Iterable[Dict[str, Any]],
        balance_symbols: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> List[str]:
        """Return only concrete, evidence-justified historical symbols."""
        explicit_history = self._normalized_config_symbols(
            self.configuration.history_symbols
        )
        if explicit_history:
            return explicit_history[: self.configuration.max_history_symbols]

        return self._evidence_symbol_scope(
            account=account,
            open_orders=open_orders,
            instruments=instruments,
            balance_symbols=balance_symbols,
        )

    # ------------------------------------------------------------------
    # Snapshot acquisition
    # ------------------------------------------------------------------

    def _collect_snapshot(self) -> BinanceSnapshot:
        self._clear_snapshot_state()
        self._ensure_connected()

        # ------------------------------------------------------------------
        # 1. Current provider evidence
        # ------------------------------------------------------------------
        account = self._acquire_account()
        open_orders = self._acquire_open_orders()

        # ------------------------------------------------------------------
        # 2. Resolve held assets to concrete Spot pairs
        # ------------------------------------------------------------------
        explicit_symbols = []
        explicit_symbols.extend(
            self._normalized_config_symbols(self.configuration.market_symbols)
        )
        explicit_symbols.extend(
            self._normalized_config_symbols(self.configuration.history_symbols)
        )
        open_order_symbols = [
            self._string(order.get("symbol"))
            for order in open_orders
            if isinstance(order, dict) and self._string(order.get("symbol"))
        ]
        known_symbols = list(dict.fromkeys(explicit_symbols + open_order_symbols))

        exchange_info = self._acquire_exchange_info(known_symbols)

        # Do not download the exchange-wide Binance catalogue merely because
        # an account has a balance. A balance proves the held asset exists, but
        # it does not prove which Spot pair should be used for valuation.
        #
        # Concrete instruments are resolved only from concrete current-cycle
        # evidence such as configured symbols, open orders, executions/trades,
        # or an already-known provider symbol.
        balance_symbols = self._resolve_balance_symbols(
            account,
            exchange_info,
        )

        evidence_symbols = self._evidence_symbol_scope(
            account=account,
            open_orders=open_orders,
            instruments=(),
            balance_symbols=balance_symbols,
        )

        # If balance resolution added concrete pairs that were not in the initial
        # scoped request, refresh exchange metadata for exactly those pairs when
        # the original call did not already carry them.
        exchange_info_symbols = {
            self._string(row.get("symbol"))
            for row in (exchange_info.get("symbols") or [])
            if isinstance(row, dict) and self._string(row.get("symbol"))
        }
        missing_symbols = [
            symbol
            for symbol in evidence_symbols
            if symbol not in exchange_info_symbols
        ]
        if missing_symbols:
            enriched_info = self._acquire_exchange_info(missing_symbols)
            merged_rows = []
            seen_rows: set[str] = set()
            for source in (
                exchange_info.get("symbols") or [],
                enriched_info.get("symbols") or [],
            ):
                if not isinstance(source, list):
                    continue
                for row in source:
                    if not isinstance(row, dict):
                        continue
                    symbol = self._string(row.get("symbol"))
                    if not symbol or symbol in seen_rows:
                        continue
                    seen_rows.add(symbol)
                    merged_rows.append(row)
            exchange_info = dict(exchange_info)
            exchange_info["symbols"] = merged_rows

        instruments = self._build_instruments(
            exchange_info,
            evidence_symbols,
        )

        # ------------------------------------------------------------------
        # 3. Market observations only for the evidence-derived symbol set
        # ------------------------------------------------------------------
        market_symbols: List[str] = []
        seen_market: set[str] = set()
        for symbol in evidence_symbols:
            if symbol and symbol not in seen_market:
                seen_market.add(symbol)
                market_symbols.append(symbol)

        market_symbols = market_symbols[: self.configuration.max_history_symbols]
        if market_symbols:
            ticker_24hr = self._acquire_24hr_ticker(market_symbols)
            book_ticker = self._acquire_book_ticker(market_symbols)
        else:
            ticker_24hr = []
            book_ticker = []

        # ------------------------------------------------------------------
        # 4. Historical account evidence only for those same concrete symbols
        # ------------------------------------------------------------------
        history_symbols = self._history_symbol_candidates(
            account,
            open_orders,
            instruments,
            balance_symbols=balance_symbols,
        )

        all_orders = list(open_orders)
        all_trades: List[Dict[str, Any]] = []

        for symbol in history_symbols:
            try:
                all_orders.extend(self._acquire_all_orders(symbol))
            except Exception as exc:
                self.warnings.append(
                    {
                        "warning_type": "history_orders_unavailable",
                        "symbol": symbol,
                        "message": str(exc),
                    }
                )

            try:
                all_trades.extend(self._acquire_my_trades(symbol))
            except Exception as exc:
                self.warnings.append(
                    {
                        "warning_type": "history_trades_unavailable",
                        "symbol": symbol,
                        "message": str(exc),
                    }
                )

        # ------------------------------------------------------------------
        # 5. Build all provider-native evidence after enrichment is available
        # ------------------------------------------------------------------
        reporting_currency = self._primary_account_currency(
            account,
            evidence_symbols=evidence_symbols,
            exchange_info=exchange_info,
        )
        snapshot_time = datetime.utcnow()

        account_evidence = self._build_account_evidence(
            account,
            reporting_currency=reporting_currency,
        )
        balance_evidence = self._build_balance_evidence(
            account,
            snapshot_time=snapshot_time,
        )
        equity_evidence = self._build_equity_evidence(
            account,
            snapshot_time=snapshot_time,
        )
        margin_evidence = self._build_margin_evidence(
            account,
            snapshot_time=snapshot_time,
        )
        order_evidence = self._build_order_evidence(
            all_orders,
            self._account_id(account),
        )
        quote_currency_by_symbol = {
            self._string(instrument.get("symbol")): self._string(
                instrument.get("quote_currency")
            )
            for instrument in instruments
            if isinstance(instrument, dict)
            and self._string(instrument.get("symbol"))
            and self._string(instrument.get("quote_currency"))
        }
        trade_evidence, execution_evidence = (
            self._build_trade_and_execution_evidence(
                all_trades,
                self._account_id(account),
                quote_currency_by_symbol=quote_currency_by_symbol,
            )
        )
        market_data, quotes = self._build_market_data_and_quotes(
            ticker_24hr,
            book_ticker,
            instruments,
        )
        positions = self._build_position_evidence(
            account,
            balance_symbols=balance_symbols,
            market_data=market_data,
            book_ticker=book_ticker,
            trades=all_trades,
        )

        # Current-cycle historical trades/orders may introduce a real symbol not
        # found in open orders. Preserve those records, but only create an
        # instrument/market record when that symbol was already evidence-derived
        # through configuration, current orders, or an account balance.
        self.accounts = [account_evidence]
        self.balances = balance_evidence
        self.equities = equity_evidence
        self.margins = margin_evidence
        self.instruments = instruments
        self.positions = positions
        self.orders = order_evidence
        self.executions = execution_evidence
        self.trades = trade_evidence
        self.market_data = market_data
        self.quotes = quotes

        self.gateways = [self._build_gateway_evidence()]
        self.sessions = [self._build_session_evidence(account)]
        self.authentications = [self._build_authentication_evidence(account)]
        self.endpoints = [self._build_endpoint_evidence()]
        self.connections = [self._build_connection_evidence()]
        self.last_snapshot_at = datetime.utcnow()

        if not balance_evidence:
            self.warnings.append(
                {
                    "warning_type": "balances_unavailable",
                    "message": (
                        "No non-zero Spot asset balances were returned by the Binance account snapshot."
                    ),
                }
            )

        if not instruments:
            self.warnings.append(
                {
                    "warning_type": "instruments_unavailable",
                    "message": (
                        "No concrete tradable Spot instrument could be resolved "
                        "from the current Binance account/order evidence."
                    ),
                }
            )
        if not market_data:
            self.warnings.append(
                {
                    "warning_type": "market_data_unavailable",
                    "message": "No MARKET_DATA observations were returned for evidence-relevant Binance symbols.",
                }
            )
        if not quotes:
            self.warnings.append(
                {
                    "warning_type": "quote_unavailable",
                    "message": "No QUOTE observations were returned for evidence-relevant Binance symbols.",
                }
            )
        if not execution_evidence:
            self.warnings.append(
                {
                    "warning_type": "executions_unavailable",
                    "message": (
                        "No executed account fills were returned for the selected "
                        "history symbols. This is normal for a new or inactive account."
                    ),
                }
            )
        if not trade_evidence:
            self.warnings.append(
                {
                    "warning_type": "trades_unavailable",
                    "message": (
                        "No account trades were returned for the selected history "
                        "symbols."
                    ),
                }
            )

        return BinanceSnapshot(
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
            errors=list(self.errors),
            warnings=list(self.warnings),
            status_messages=list(self.status_messages),
        )

    def _clear_snapshot_state(self) -> None:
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
        self.gateways.clear()
        self.sessions.clear()
        self.authentications.clear()
        self.endpoints.clear()
        self.connections.clear()
        self.errors.clear()
        self.warnings.clear()
        self.status_messages.clear()

    def _ensure_connected(self) -> None:
        if not self.is_connected:
            self.connect()

    # ------------------------------------------------------------------
    # Public acquisition
    # ------------------------------------------------------------------

    def acquire(self) -> BinanceSnapshot:
        try:
            snapshot = self._collect_snapshot()
            self.record_acquisition()
            return snapshot
        except Exception as exc:
            self.record_failure(exc)
            raise

    # ------------------------------------------------------------------
    # Capabilities
    # ------------------------------------------------------------------

    def capabilities(self) -> Dict[str, Any]:
        capabilities = super().capabilities()
        capabilities.update(
            {
                "provider_name": self.provider_name,
                "gateway_type": self.gateway_type.value,
                "provider_version": self.provider_version,
                "crypto_exchange": True,
                "rest": True,
                # This adapter is REST acquisition. WebSocket user-data/live
                # streaming is intentionally not claimed until a dedicated
                # streaming bridge is present.
                "websocket": False,
                "streaming": False,
                "historical_data": True,
                "market_data": True,
                "quotes": True,
                "orders": True,
                "positions": True,
                "balances": True,
                "equity": False,
                "margin": False,
                "executions": True,
                "trades": True,
                "portfolio": True,
                "gateway": True,
                "account": True,
                "demo": True,
                "live": True,
                "testnet": True,
                "evidence_categories": [
                    "gateway",
                    "session",
                    "authentication",
                    "endpoint",
                    "connection",
                    "account",
                    "balance",
                    "instrument",
                    "market_data",
                    "quote",
                    "order",
                    "execution",
                    "position",
                    "trade",
                ],
            }
        )
        return capabilities

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------

    def diagnostics(self) -> Dict[str, Any]:
        diagnostics = super().diagnostics()
        diagnostics["binance"] = {
            "adapter_version": self.ADAPTER_VERSION,
            "api_version": self.API_VERSION,
            "base_url": self.configuration.resolved_base_url(),
            "public_base_url": self.configuration.resolved_public_base_url(),
            "ttl_base_url": self.configuration.ttl_base_url,
            "environment": self.configuration.resolved_environment(),
            "connection_state": self.binance_state.value,
            "connected": self.is_connected,
            "authenticated": self.binance_state == BinanceState.ACTIVE,
            "server_time_offset_ms": self.server_time_offset_ms,
            "last_request_latency_ms": self.last_request_latency_ms,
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
            "balances_positions": len(self.positions),
            "orders": len(self.orders),
            "executions": len(self.executions),
            "trades": len(self.trades),
            "market_data": len(self.market_data),
            "quotes": len(self.quotes),
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "status_messages": len(self.status_messages),
            "market_symbol_scope": self._normalized_config_symbols(
                self.configuration.market_symbols
            ),
            "history_symbol_scope": self._normalized_config_symbols(
                self.configuration.history_symbols
            ),
        }
        return diagnostics

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def close(self) -> None:
        try:
            if self.is_connected:
                self.disconnect()
            else:
                self.session.close()
        finally:
            self.binance_state = BinanceState.CLOSED

    # ------------------------------------------------------------------
    # Generic helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _string(value: Any) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _as_float(value: Any) -> Optional[float]:
        if value is None or value == "":
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _as_int(value: Any) -> Optional[int]:
        if value is None or value == "":
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _datetime_from_ms(cls, value: Any) -> Optional[datetime]:
        timestamp_ms = cls._as_int(value)
        if timestamp_ms is None:
            return None
        try:
            return datetime.utcfromtimestamp(timestamp_ms / 1000.0)
        except (OverflowError, OSError, ValueError):
            return None

    @classmethod
    def _string_list(cls, value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, (list, tuple, set)):
            return [
                str(item).strip()
                for item in value
                if item is not None and str(item).strip()
            ]
        text = str(value).strip()
        return [text] if text else []

    @classmethod
    def _normalized_config_symbols(
        cls,
        symbols: Optional[Iterable[str]],
    ) -> List[str]:
        if not symbols:
            return []
        result: List[str] = []
        seen: set[str] = set()
        for symbol in symbols:
            value = cls._string(symbol)
            if not value:
                continue
            value = value.upper()
            if value not in seen:
                seen.add(value)
                result.append(value)
        return result

    @staticmethod
    def _json_symbol_array(symbols: List[str]) -> str:
        # Binance accepts symbols as a JSON array when using the bulk ticker
        # REST endpoints.
        import json

        return json.dumps(symbols, separators=(",", ":"))

    @staticmethod
    def _filter_map(filters: Any) -> Dict[str, Dict[str, Any]]:
        output: Dict[str, Dict[str, Any]] = {}
        if not isinstance(filters, list):
            return output
        for item in filters:
            if not isinstance(item, dict):
                continue
            filter_type = item.get("filterType")
            if filter_type:
                output[str(filter_type)] = item
        return output

    @classmethod
    def _quote_currency_from_order(
        cls,
        order: Dict[str, Any],
    ) -> Optional[str]:
        value = order.get("quoteAsset")
        return cls._string(value)

    @classmethod
    def _closed_time_for_order(
        cls,
        order: Dict[str, Any],
    ) -> Optional[datetime]:
        status = str(order.get("status") or "").upper()
        if status in {
            "FILLED",
            "CANCELED",
            "REJECTED",
            "EXPIRED",
            "EXPIRED_IN_MATCH",
        }:
            return cls._datetime_from_ms(
                order.get("updateTime")
                or order.get("time")
            )
        return None

    @staticmethod
    def _port_from_url(url: str) -> int:
        parsed = urlparse(url)
        if parsed.port:
            return int(parsed.port)
        return 443 if parsed.scheme == "https" else 80


__all__ = [
    "BINANCE_ENVIRONMENT_DEFAULTS",
    "SUPPORTED_ENVIRONMENTS",
    "BinanceSnapshot",
    "BinanceConfiguration",
    "BinanceState",
    "BinanceAdapter",
]
