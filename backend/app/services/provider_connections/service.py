"""
Trading Truth Layer (TTL)

Provider Connections

Application Service

Institutional application service responsible for exposing
Provider Connection capabilities to the API layer.

Responsibilities
----------------

• Aggregate Desktop Engine
• Aggregate Gateway Engine
• Aggregate Financial Engine

• Produce frontend view models

This service intentionally does NOT:

• authenticate providers
• synchronize providers
• acquire evidence
• verify evidence
• manage adapters

Those responsibilities remain owned by the
Evidence Acquisition engines.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from datetime import datetime, timedelta, timezone
from typing import Any

from collections.abc import Mapping
from urllib.parse import quote, urlsplit
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import json

import os
import secrets
import logging
import hmac
import hashlib

from app.services.evidence_acquisition.desktop_trading_engine.engine import (
    desktop_trading_engine,
)
from app.core.config import settings
from app.services.provider_connections.ctrader_oauth_authorization import (
    CTraderOAuthAuthorizationError,
    build_ctrader_authorization_url,
    create_signed_oauth_state,
    exchange_ctrader_authorization_code,
    normalize_authorized_accounts,
    oauth_state_digest,
    select_ctrader_redirect_uri,
    verify_signed_oauth_state,
)
from app.services.provider_connections.ctrader_token_lifecycle import (
    CTraderTokenLifecycleError,
    CTraderReauthorizationRequired,
    CTraderTokenRefreshUnavailable,
    DEFAULT_EXPIRES_IN_SECONDS,
    VAULT_KEY as CTRADER_OAUTH_VAULT_KEY,
    open_token_bundle as open_ctrader_token_bundle,
    refresh_token_bundle as refresh_ctrader_token_bundle,
    seal_token_bundle as seal_ctrader_token_bundle,
    seal_legacy_access_token as seal_legacy_ctrader_access_token,
    strip_inline_ctrader_tokens,
    token_bundle_due_for_refresh,
    utc_now as ctrader_utc_now,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt5_adapter import (
    MT5Adapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt4_adapter import (
    MT4Adapter,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.motivewave_bridge import (
    register_motivewave_pairing,
    unregister_motivewave_pairing,
)
from app.services.provider_connections.desktop_bridge_provisioning import (
    BridgePairingState,
    DesktopConnectionMode,
    get_bridge_definition,
    generate_pairing_token,
)
from app.services.provider_connections.bridge_artifact_generator import (
    build_mql4_artifact,
    build_mql5_artifact,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
    CTraderAdapter,
    CTraderAuthorizationError,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.ninjatrader_adapter import (
    NinjaTraderAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.tradestation_adapter import (
    TradeStationAdapter as DesktopTradeStationAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.sierrachart_adapter import (
    SierraChartAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.quantower_adapter import (
    QuantowerAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.multicharts_adapter import (
    MultiChartsAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.motivewave_adapter import (
    MotiveWaveAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.tradingtechnologies_adapter import (
    TradingTechnologiesAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.base_adapter import (
    BaseDesktopAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.translators import (
    DesktopTranslator,
    BaseTranslator,
)

from app.services.evidence_acquisition.desktop_trading_engine.connectors import (
    ConnectorConfiguration,
)

from app.services.evidence_acquisition.desktop_trading_engine.desktop_connector import (
    DesktopConnector,
)

from app.services.evidence_acquisition.desktop_trading_engine.provider import (
    DesktopEvidenceProvider,
)

from .registry import (
    ConnectionRegistry,
    connection_registry,
)
from .provider_dependencies import ProviderRuntimeUnavailable, load_optional_provider_adapter

from .workspace_isolation import connections_for_workspace
from .credential_references import (
    CredentialReferenceError,
    ensure_provider_credential_override_encryption_ready,
    open_mt4_bridge_pairing_token,
    seal_mt4_bridge_pairing_token,
    open_mt5_bridge_pairing_token,
    seal_mt5_bridge_pairing_token,
    open_ibkr_bridge_pairing_token,
    seal_ibkr_bridge_pairing_token,
    open_provider_account_identity,
    persist_provider_credential_overrides,
    prepare_desktop_connection_credentials,
    prepare_provider_connection_credentials,
    resolve_connection_credentials,
)

from .persistence import (
    BaseConnectionPersistence,
)

from .persistence.database import (
    database_connection_persistence,
)

from .models import (
    ProviderConnection,
    RuntimeConnection,
    ConnectionEnvironment,
    ConnectionStatus,
    ConnectionHealth,
    DesktopConnectionCreateResponse,
    DesktopConnectionTestResponse,
    DesktopConnectionVerificationResponse,
)

from .synchronization_orchestrator import (
    provider_synchronization_orchestrator,
)

from app.services.evidence_acquisition.gateway_engine.raw_evidence_adapter import (
    GatewayPackageRawEvidenceAdapter,
)

from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    UniversalEvidenceSynchronizer,
)

from app.services.evidence_acquisition.gateway_engine.adapters.binance_adapter import (
    BinanceAdapter,
    BinanceConfiguration,
)

from app.services.evidence_acquisition.gateway_engine.adapters.tradestation_adapter import (
    TradeStationAdapter as GatewayTradeStationAdapter,
    TradeStationConfiguration,
    TRADESTATION_TOKEN_URL,
    TRADESTATION_LIVE_API,
    TRADESTATION_SIM_API,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_HISTORICAL_DAYS,
)

from app.services.evidence_acquisition.gateway_engine.adapters.bybit_adapter import (
    BybitAdapter,
    BybitConfiguration,
)

from app.services.evidence_acquisition.gateway_engine.adapters.kraken_adapter import (
    KrakenAdapter,
    KrakenConfiguration,
)
from app.services.evidence_acquisition.gateway_engine.adapters.fix_adapter import (
    FIXAdapter,
    FIXConfiguration,
)
from app.services.evidence_acquisition.gateway_engine.adapters.rest_adapter import (
    RESTAdapter,
    RESTConfiguration,
)

from app.services.evidence_acquisition.gateway_engine.connectors import (
    ConnectorConfiguration as GatewayConnectorConfiguration,
)

from app.services.evidence_acquisition.gateway_engine.gateway_connector import (
    GatewayConnector,
)

from app.services.evidence_acquisition.gateway_engine.ibkr_paired_adapter import (
    IBKRPairedGatewayAdapter,
)

from app.services.evidence_acquisition.gateway_engine.normalizer import (
    create_normalization_manager,
)

from app.services.evidence_acquisition.gateway_engine.translators import (
    create_translation_manager,
)

from app.services.evidence_acquisition.gateway_engine.synchronizer import (
    GatewaySynchronizer,
)

from app.services.evidence_acquisition.gateway_engine.validators import (
    GatewayEvidencePackageValidator,
)

from app.services.evidence_acquisition.gateway_engine.provider import (
    BaseGatewayProvider,
)

from app.services.evidence_acquisition.financial_engine.engine import (
    financial_engine as financial_acquisition_engine,
)
from app.services.evidence_acquisition.financial_engine.financial_runtime import (
    AdapterBackedFinancialProvider,
    ProviderConnectionFinancialConnector,
)
from app.services.evidence_acquisition.financial_engine.exceptions import (
    FinancialAuthenticationError,
    FinancialConnectionError,
)
from app.services.evidence_acquisition.financial_engine.adapters.swift.swift_adapter import (
    SwiftAdapter,
    SwiftConfiguration,
)
from app.services.evidence_acquisition.financial_engine.raw_evidence_adapter import (
    FinancialPackageRawEvidenceAdapter,
)



_LOGGER = logging.getLogger(__name__)


def _is_hosted_backend_runtime() -> bool:
    """Return whether provider code is executing in a hosted application runtime."""
    return any(
        os.getenv(name)
        for name in (
            "RENDER_SERVICE_ID",
            "RENDER_EXTERNAL_HOSTNAME",
            "RENDER_EXTERNAL_URL",
            "K_SERVICE",
            "DYNO",
        )
    )


def _is_loopback_host(value: Any) -> bool:
    host = str(value or "").strip().lower().strip("[]")
    return (
        host in {"localhost", "localhost.localdomain", "::1"}
        or host.startswith("127.")
    )


def _endpoint_hostname(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    parsed = urlsplit(raw if "://" in raw else f"//{raw}")
    return parsed.hostname



def _canonical_public_bridge_origin(parsed) -> str:
    """Return the canonical public host used by MetaTrader terminal clients.

    The apex domain redirects POST requests to the www host with HTTP 307.
    urllib-based MT5 verification deliberately does not follow that redirect,
    so generated EA and hosted-client URLs must target the canonical host
    directly.
    """
    scheme = str(parsed.scheme or "").strip().lower()
    hostname = str(parsed.hostname or "").strip().lower()
    if not scheme or not hostname:
        raise ValueError("A valid public bridge URL is required.")
    if hostname == "tradingtruthlayer.com":
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("The public bridge URL contains an invalid port.") from exc
        netloc = "www.tradingtruthlayer.com"
        if port is not None:
            netloc = f"{netloc}:{port}"
    else:
        netloc = parsed.netloc
    return f"{scheme}://{netloc}"


def _mt5_connection_bridge_endpoint(*, workspace_id: int, connection_id: str) -> str:
    """Build the public, connection-scoped MT5 Expert Advisor HTTPS route."""
    base = (
        os.getenv("MT5_BRIDGE_PUBLIC_BASE_URL")
        or os.getenv("MT4_BRIDGE_PUBLIC_BASE_URL")
        or getattr(settings, "FRONTEND_BASE_URL", None)
        or os.getenv("PUBLIC_BACKEND_URL")
        or os.getenv("TTL_PUBLIC_API_BASE_URL")
        or os.getenv("TTL_BASE_URL")
        or os.getenv("RENDER_EXTERNAL_URL")
        or "https://www.tradingtruthlayer.com"
    )
    parsed = urlsplit(str(base).strip())
    if not parsed.scheme or not parsed.netloc or parsed.username or parsed.password:
        raise ProviderRuntimeUnavailable(
            provider="MetaTrader 5",
            runtime="public MT5 Expert Advisor HTTPS endpoint",
            reason="Configure MT5_BRIDGE_PUBLIC_BASE_URL with the public TTL HTTPS origin.",
        )
    if _is_hosted_backend_runtime() and parsed.scheme.lower() != "https":
        raise ProviderRuntimeUnavailable(
            provider="MetaTrader 5",
            runtime="public MT5 Expert Advisor HTTPS endpoint",
            reason="The hosted MT5 Expert Advisor endpoint must use HTTPS.",
        )
    try:
        origin = _canonical_public_bridge_origin(parsed)
    except ValueError as exc:
        raise ProviderRuntimeUnavailable(provider="MetaTrader 5", runtime="public MT5 Expert Advisor HTTPS endpoint", reason=str(exc)) from exc
    return f"{origin}/api/evidence-acquisition/mt5-bridge"



def _mt4_connection_bridge_endpoint(*, workspace_id: int, connection_id: str) -> str:
    """Build the public, connection-scoped MT4 Expert Advisor HTTPS route."""
    # MT4 Expert Advisors should call the branded frontend origin. Vercel
    # proxies /api/* to this backend, so the EA does not need the Render host.
    # Keep the explicit MT4 override first, then the configured public frontend;
    # backend-only origins are compatibility fallbacks for non-proxied setups.
    base = (
        os.getenv("MT4_BRIDGE_PUBLIC_BASE_URL")
        or getattr(settings, "FRONTEND_BASE_URL", None)
        or os.getenv("PUBLIC_BACKEND_URL")
        or os.getenv("TTL_PUBLIC_API_BASE_URL")
        or os.getenv("TTL_BASE_URL")
        or os.getenv("RENDER_EXTERNAL_URL")
        or "https://www.tradingtruthlayer.com"
    )
    parsed = urlsplit(str(base).strip())
    if not parsed.scheme or not parsed.netloc or parsed.username or parsed.password:
        raise ProviderRuntimeUnavailable(
            provider="MetaTrader 4",
            runtime="public MT4 Expert Advisor HTTPS endpoint",
            reason="Configure MT4_BRIDGE_PUBLIC_BASE_URL with the public TTL HTTPS origin.",
        )
    if _is_hosted_backend_runtime() and parsed.scheme.lower() != "https":
        raise ProviderRuntimeUnavailable(
            provider="MetaTrader 4",
            runtime="public MT4 Expert Advisor HTTPS endpoint",
            reason="The hosted MT4 bridge endpoint must use HTTPS.",
        )
    try:
        origin = _canonical_public_bridge_origin(parsed)
    except ValueError as exc:
        raise ProviderRuntimeUnavailable(provider="MetaTrader 4", runtime="public MT4 Expert Advisor HTTPS endpoint", reason=str(exc)) from exc
    return f"{origin}/api/evidence-acquisition/mt4-bridge"


def _require_hosted_desktop_agent(
    provider: str,
    credentials: Mapping[str, Any],
) -> None:
    """Reject customer-desktop loopback defaults from a hosted API process."""
    if not _is_hosted_backend_runtime():
        return

    provider_key = " ".join(str(provider or "").strip().lower().split())
    secure_transport_required = False
    if provider_key in {"metatrader 5", "metatrader5", "mt5"}:
        endpoint = credentials.get("bridge_endpoint")
        runtime = "MT5 connection-scoped native Expert Advisor HTTPS endpoint"
        secure_transport_required = True
        host = _endpoint_hostname(endpoint)
    elif provider_key in {"metatrader 4", "metatrader4", "mt4"}:
        endpoint = credentials.get("bridge_endpoint")
        runtime = "MT4 connection-scoped native Expert Advisor HTTPS endpoint"
        secure_transport_required = True
        host = _endpoint_hostname(endpoint)
    elif provider_key == "motivewave":
        mode = str(credentials.get("connection_mode") or "remote").strip().lower()
        if mode != "remote":
            raise ProviderRuntimeUnavailable(
                provider="MotiveWave",
                runtime="remote MotiveWave rendezvous bridge",
                reason=(
                    "MotiveWave local mode points to the TTL process's own "
                    "loopback address when used by a hosted backend. Select "
                    "remote bridge mode or configure a reachable remote "
                    "MotiveWave rendezvous endpoint."
                ),
            )
        endpoint = (
            credentials.get("bridge_endpoint")
            or os.getenv("MOTIVEWAVE_BRIDGE_PRODUCTION_ENDPOINT")
            or "https://www.tradingtruthlayer.com/api/evidence-acquisition/motivewave-bridge"
        )
        runtime = "remote MotiveWave rendezvous bridge"
        secure_transport_required = True
        host = _endpoint_hostname(endpoint)
    elif provider_key in {"ninjatrader"}:
        endpoint = (
            credentials.get("bridge_endpoint")
            or credentials.get("endpoint")
            or os.getenv("NINJATRADER_BRIDGE_URL")
        )
        runtime = "NinjaTrader authenticated desktop bridge agent"
        api_key = (
            credentials.get("bridge_api_key")
            or credentials.get("api_key")
            or os.getenv("NINJATRADER_BRIDGE_API_KEY")
        )
        if not api_key:
            raise ProviderRuntimeUnavailable(
                provider=provider,
                runtime=runtime,
                reason=(
                    "Hosted NinjaTrader connections require a provider-side "
                    "bridge API key. Configure bridge_api_key or "
                    "NINJATRADER_BRIDGE_API_KEY; unauthenticated remote agents "
                    "are not accepted."
                ),
            )
        secure_transport_required = True
        host = _endpoint_hostname(endpoint)
    elif provider_key in {"quantower"}:
        endpoint = (
            credentials.get("bridge_url")
            or credentials.get("bridge_endpoint")
            or credentials.get("base_url")
            or credentials.get("endpoint")
            or os.getenv("QUANTOWER_BRIDGE_URL")
        )
        runtime = "Quantower authenticated desktop bridge agent"
        session_token = (
            credentials.get("bridge_token")
            or os.getenv("QUANTOWER_BRIDGE_TOKEN")
        )
        if not session_token:
            raise ProviderRuntimeUnavailable(
                provider=provider,
                runtime=runtime,
                reason=(
                    "Hosted Quantower connections require a provider-side "
                    "bridge_token or QUANTOWER_BRIDGE_TOKEN. Unauthenticated "
                    "remote agents are not accepted."
                ),
            )
        secure_transport_required = True
        host = _endpoint_hostname(endpoint)
    elif provider_key in {"multicharts"}:
        raise ProviderRuntimeUnavailable(
            provider=provider,
            runtime="authenticated MultiCharts hosted relay",
            reason=(
                "The current MultiCharts Python bridge is a local-pull client "
                "and does not send the bearer authorization required by the "
                "server-side compatibility handler. A hosted relay transport "
                "with HTTPS and bearer-token support must be implemented before "
                "MultiCharts can be used from the hosted TTL API. Local desktop "
                "bridge operation remains the supported execution mode."
            ),
        )
    elif provider_key in {"sierra chart", "sierrachart"}:
        raise ProviderRuntimeUnavailable(
            provider=provider,
            runtime="secure Sierra Chart DTC tunnel",
            reason=(
                "The current Sierra Chart Desktop adapter opens raw TCP DTC "
                "connections without TLS. The hosted TTL API will not open an "
                "internet-facing unencrypted DTC socket. A TLS tunnel or secure "
                "relay client must be implemented before hosted Sierra Chart "
                "connectivity is enabled; local desktop runtime remains "
                "supported."
            ),
        )
    else:
        return

    if not host or _is_loopback_host(host):
        raise ProviderRuntimeUnavailable(
            provider=provider,
            runtime=runtime,
            reason=(
                f"{provider} requires a reachable customer-side desktop agent or "
                "DTC endpoint. This TTL API is hosted, so 127.0.0.1/localhost "
                "would refer to the server rather than the customer's computer. "
                "Configure a reachable, authenticated bridge endpoint or run the "
                "matching TTL agent on the desktop before testing or creating "
                "the connection."
            ),
        )

    if secure_transport_required and urlsplit(str(endpoint or "")).scheme.lower() != "https":
        raise ProviderRuntimeUnavailable(
            provider=provider,
            runtime=runtime,
            reason=(
                f"{provider} hosted bridge endpoints must use HTTPS. "
                "Configure a valid HTTPS rendezvous endpoint before testing "
                "or creating the connection."
            ),
        )


# ============================================================
# Engine View Models
# ============================================================


@dataclass(slots=True)
class EngineOverview:
    """
    High-level engine summary displayed on the
    Provider Connections dashboard.
    """

    name: str

    display_name: str

    supported_providers: int

    configured_connections: int

    active_connections: int

    synchronizing_connections: int

    healthy_connections: int

    initialized: bool

    running: bool

    healthy: bool


# ============================================================
# Runtime Models
# ============================================================


@dataclass(slots=True)
class EngineRuntime:

    initialized: bool

    running: bool

    healthy: bool

    statistics: dict[str, Any]


# ============================================================
# Discovery Models
# ============================================================


@dataclass(slots=True)
class DiscoveredAccountIdentity:
    """
    Provider-native account identity discovered from an already available
    Provider Connection runtime or its persisted, non-secret discovery
    snapshot.

    This model intentionally contains identity/context fields only. It never
    carries credentials, tokens, passwords, or private connection settings.
    """

    account_id: str
    account_name: str | None = None
    account_type: str | None = None
    currency: str | None = None
    platform: str | None = None
    source: str = "persisted_discovery"
    observed_at: datetime = field(default_factory=datetime.utcnow)


@dataclass(slots=True)
class ConnectionAccountDiscovery:
    """
    Canonical account-discovery result for one Provider Connection.
    """

    workspace_id: int
    connection_id: str
    provider: str
    engine: str
    environment: str
    verified: bool
    connected: bool
    accounts: list[DiscoveredAccountIdentity] = field(default_factory=list)
    discovery_state: str = "EMPTY"


@dataclass(slots=True)
class ProviderDiscovery:
    """
    Canonical provider discovery model returned to
    the Provider Connections frontend.
    """

    provider: str

    provider_registered: bool

    engine_version: str

    engine_running: bool

    engine_initialized: bool

    provider_version: str | None = None

    broker_name: str | None = None

    terminal_company: str | None = None

    terminal_version: str | None = None

    terminal_build: str | None = None

    terminal_architecture: str | None = None

    terminal_path: str | None = None

    account_number: str | None = None

    server: str | None = None

    supported_evidence: list[str] = field(default_factory=list)

    healthy: bool = False


# ============================================================
# Synchronization Models
# ============================================================


@dataclass(slots=True)
class SynchronizationOverview:
    """
    Canonical synchronization state returned by the
    Provider Connections application service.
    """

    engine: str

    initialized: bool

    running: bool

    healthy: bool

    synchronization_profile: str

    synchronization_state: str

    synchronized_categories: list[str] = field(
        default_factory=list,
    )

    evidence_packages: int = 0

    synchronized_at: datetime | None = None


# ============================================================
# Connection Models
# ============================================================


@dataclass(slots=True)
class ConnectionOverview:

    workspace_id: int

    provider: str

    connection_name: str

    environment: str

    synchronization_profile: str

    verification_status: str

    connection_status: str

    evidence_categories: list[str]


# ============================================================
# Provider Connections Overview
# ============================================================


@dataclass(slots=True)
class ProviderConnectionsOverview:

    summary: dict[str, Any]

    engines: dict[str, EngineOverview]


# ============================================================
# Canonical Responses
# ============================================================


@dataclass(slots=True)
class DesktopConnectionResponse:

    success: bool

    message: str

    connection: ConnectionOverview

    discovery: ProviderDiscovery

    synchronization: SynchronizationOverview

    runtime: EngineRuntime


# ============================================================
# Provider Connections Service
# ============================================================

class ProviderConnectionsService:

    def __init__(
        self,
        *,
        registry: ConnectionRegistry = connection_registry,
        persistence: BaseConnectionPersistence = database_connection_persistence,
    ) -> None:

        #
        # Runtime registry
        #

        self.registry = registry

        #
        # Persistence backend
        #

        self.persistence = persistence

        #
        # Canonical acquisition engines
        #

        self.desktop_engine = desktop_trading_engine

        # Gateway orchestration is composed per Provider Connection.
        # The application service owns the canonical Gateway -> RawEvidence
        # boundary and routes the resulting stream through the UEA.
        self.gateway_engine = None
        self.gateway_raw_evidence_adapter = (
            GatewayPackageRawEvidenceAdapter()
        )
        self.gateway_uea = UniversalEvidenceSynchronizer()

        # Financial orchestration uses the same canonical UEA lifecycle, but
        # keeps its own synchronizer instance so Financial synchronization
        # state does not share an in-memory registry with Gateway state.
        self.financial_raw_evidence_adapter = (
            FinancialPackageRawEvidenceAdapter()
        )
        self.financial_uea = UniversalEvidenceSynchronizer()

        #
        # Synchronization session registry
        #
        self._synchronization_sessions: dict[
            str,
            dict[str, Any],
        ] = {}
        # Tracks create requests executing in this process. The durable lease
        # stored on the canonical provider row handles cross-process recovery.
        self._provider_create_in_progress: set[str] = set()

    # ============================================================
    # Provider Connection Lifecycle
    # ============================================================

    def _ensure_provider_source_context(
        self,
        connection: ProviderConnection,
    ) -> str:
        """Resolve/create the durable PSC for a Provider Connection."""
        from app.services.provider_source_context.service import (
            provider_source_context_service,
        )

        context = provider_source_context_service.ensure_for_connection(
            connection,
        )
        configuration = dict(connection.configuration or {})
        if configuration.get("provider_source_context_id") != context.psc_id:
            configuration["provider_source_context_id"] = context.psc_id
            connection.configuration = configuration
            connection.updated_at = datetime.utcnow()
        return context.psc_id

    @staticmethod
    def _same_create_identity(existing: ProviderConnection, requested: ProviderConnection) -> bool:
        existing_config = dict(existing.configuration or {})
        requested_config = dict(requested.configuration or {})
        return bool(
            str(existing.provider).strip().lower() == str(requested.provider).strip().lower()
            and str(existing.connection_name).strip() == str(requested.connection_name).strip()
            and str(existing.engine).strip().lower() == str(requested.engine).strip().lower()
            and str(existing.environment.value).strip().lower() == str(requested.environment.value).strip().lower()
            and str(existing_config.get("synchronization_profile") or "") == str(requested_config.get("synchronization_profile") or "")
            and list(existing_config.get("evidence_categories") or []) == list(requested_config.get("evidence_categories") or [])
        )

    def _repair_provider_source_context_if_missing(
        self,
        connection: ProviderConnection,
        *,
        db: Any | None = None,
    ) -> bool:
        """Retry the PSC association after the canonical resource transaction commits."""
        if (connection.configuration or {}).get("provider_source_context_id"):
            return True
        try:
            self._ensure_provider_source_context(connection)
            updater = getattr(self.persistence, "update_in_session", None)
            if db is not None and callable(updater):
                updater(db, connection)
                db.commit()
            else:
                self.persistence.update(connection)
            return True
        except Exception:
            if db is not None:
                try:
                    db.rollback()
                except Exception:
                    pass
            _LOGGER.warning(
                "Provider Source Context association remains pending for provider connection %s",
                connection.id,
                exc_info=True,
            )
            return False

    def _mark_provider_create_post_commit_pending(
        self,
        connection: ProviderConnection,
        *,
        db: Any,
        runtime: RuntimeConnection | None,
        phase: str,
        error_code: str,
    ) -> bool:
        """Persist retry state after the canonical provider and capacity commit."""
        configuration = dict(connection.configuration or {})
        configuration["_ttl_provider_create_lifecycle"] = {
            "state": "post_commit_recovery_pending",
            "phase": str(phase)[:48],
            "last_error_code": str(error_code)[:96],
            "last_attempt_at": datetime.utcnow().isoformat(),
            "version": "a2c1-v1",
        }
        connection.configuration = configuration
        connection.updated_at = datetime.utcnow()
        persisted = False
        try:
            updater = getattr(self.persistence, "update_in_session", None)
            if not callable(updater):
                raise RuntimeError("provider_connection_recovery_update_unavailable")
            updater(db, connection)
            db.commit()
            persisted = True
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            _LOGGER.exception(
                "Post-commit provider recovery marker could not be persisted: connection_id=%s phase=%s",
                connection.id, phase,
            )
        if runtime is not None and phase == "source_context":
            try:
                if not self.registry.exists(str(connection.id)):
                    self.registry.register(runtime)
            except Exception:
                _LOGGER.exception(
                    "Connected provider runtime could not be retained during source-context recovery: connection_id=%s",
                    connection.id,
                )
        return persisted

    def _recover_provider_create_post_commit(
        self,
        connection: ProviderConnection,
        *,
        db: Any | None,
    ) -> None:
        """Retry PSC/runtime registration without reserving capacity a second time."""
        lifecycle = self._provider_create_lifecycle(connection)
        if lifecycle.get("state") != "post_commit_recovery_pending":
            return

        phase = str(lifecycle.get("phase") or "")
        if phase == "source_context":
            if not self._repair_provider_source_context_if_missing(connection, db=db):
                raise RuntimeError(f"provider_connection_source_context_recovery_pending:{connection.id}")
        elif phase != "runtime_registry":
            raise RuntimeError(f"provider_connection_recovery_phase_unknown:{connection.id}")

        # A source-context failure may have coincided with runtime-registry
        # registration failure. Retry registry hydration in both recovery phases.
        try:
            if not self.registry.exists(str(connection.id)):
                runtime = self._hydrate_runtime_connection(connection, connect=False)
                self.registry.register(runtime)
        except Exception as exc:
            self._mark_provider_create_post_commit_pending(
                connection, db=db, runtime=None, phase="runtime_registry",
                error_code="provider_runtime_registration_retry_failed",
            )
            raise RuntimeError(f"provider_connection_runtime_registration_pending:{connection.id}") from exc

        configuration = dict(connection.configuration or {})
        configuration.pop("_ttl_provider_create_lifecycle", None)
        connection.configuration = configuration
        connection.updated_at = datetime.utcnow()
        updater = getattr(self.persistence, "update_in_session", None)
        try:
            if db is not None and callable(updater):
                updater(db, connection)
                db.commit()
            else:
                self.persistence.update(connection)
        except Exception:
            if db is not None:
                try:
                    db.rollback()
                except Exception:
                    pass
            raise RuntimeError(f"provider_connection_recovery_marker_clear_failed:{connection.id}")

    def _find_existing_connection_for_create(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        provider: str,
        connection_name: str,
        engine: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        db: Any | None = None,
    ) -> ProviderConnection | None:
        """Return an existing natural-key resource for a safe create replay."""
        getter = getattr(self.persistence, "get_for_workspace_in_session", None)
        if db is not None and callable(getter):
            existing = getter(db, workspace_id=int(workspace_id), connection_id=connection_id)
        else:
            existing = next(
                (item for item in self.persistence.workspace_connections(int(workspace_id)) if item.id == connection_id),
                None,
            )
        provider_key = " ".join(str(provider or "").strip().lower().split())
        if provider_key in {"metatrader 4", "metatrader4", "mt4"}:
            # MT4 record IDs are immutable. After correcting a legacy display
            # name, the canonical ID generated from that name can still be
            # occupied by a prior unpaired row. Resolve the requested MT4
            # natural identity before rejecting that legacy-key collision.
            candidates = [
                item
                for item in self.persistence.workspace_connections(int(workspace_id))
                if str(item.provider).strip().lower() == str(provider).strip().lower()
                and str(item.connection_name).strip() == str(connection_name).strip()
                and str(item.engine).strip().lower() == str(engine).strip().lower()
                and str(item.environment.value).strip().lower() == str(environment).strip().lower()
            ]
            if len(candidates) > 1:
                raise ValueError("provider_connection_create_natural_identity_ambiguous")
            if candidates:
                candidate = candidates[0]
                # Prefer the exact requested ID when it is itself the intended
                # record; otherwise the canonical MT4 name may have moved to
                # an older immutable key whose lineage must be preserved.
                if existing is None or candidate.id != existing.id:
                    existing = candidate

        if existing is None:
            return None

        requested = ProviderConnection(
            id=connection_id,
            workspace_id=int(workspace_id),
            connection_name=connection_name,
            provider=provider,
            engine=engine,
            environment=ConnectionEnvironment(str(environment).lower()),
            configuration={
                "synchronization_profile": synchronization_profile,
                "evidence_categories": list(evidence_categories or []),
            },
        )
        if not self._same_create_identity(existing, requested):
            raise ValueError("provider_connection_create_idempotency_conflict")
        lifecycle = dict((existing.configuration or {}).get("_ttl_provider_create_lifecycle") or {})
        lifecycle_state = str(lifecycle.get("state") or "")
        if lifecycle_state == "cleanup_pending":
            raise RuntimeError(f"provider_connection_create_cleanup_pending:{existing.id}")
        if lifecycle_state == "cleanup_in_progress":
            raise RuntimeError(f"provider_connection_cleanup_in_progress:{existing.id}")
        if lifecycle_state == "in_progress" or existing.status == ConnectionStatus.CONNECTING:
            raise RuntimeError(f"provider_connection_create_in_progress:{existing.id}")
        self._repair_provider_source_context_if_missing(existing, db=db)
        if lifecycle_state == "post_commit_recovery_pending":
            self._recover_provider_create_post_commit(existing, db=db)
        return existing

    @staticmethod
    def _existing_connection_summary(connection: ProviderConnection) -> dict[str, Any]:
        """Return a non-secret create response for an idempotent replay."""
        return {
            "id": connection.id,
            "provider": connection.provider,
            "connection_name": connection.connection_name,
            "engine": connection.engine,
            "environment": connection.environment.value,
            "status": connection.status.value,
            "health": connection.health.value,
            "verified": bool(connection.verified),
            "connected": bool(connection.connected),
            "created_at": connection.created_at,
            "idempotent_replay": True,
        }

    def _existing_desktop_create_response(
        self,
        connection: ProviderConnection,
        *,
        workspace_id: int,
    ) -> DesktopConnectionCreateResponse:
        """Return an existing Desktop resource without exposing pairing secrets again."""
        bridge = dict((connection.configuration or {}).get("bridge") or {})
        try:
            definition = get_bridge_definition(connection.provider)
        except Exception:
            definition = None
        mode = str(bridge.get("mode") or "")
        provider_key = " ".join(str(connection.provider or "").strip().lower().split())
        bridge_endpoint = (
            _mt4_connection_bridge_endpoint(
                workspace_id=int(workspace_id), connection_id=str(connection.id),
            )
            if provider_key in {"metatrader 4", "metatrader4", "mt4"}
            else _mt5_connection_bridge_endpoint(
                workspace_id=int(workspace_id), connection_id=str(connection.id),
            )
            if provider_key in {"metatrader 5", "metatrader5", "mt5"}
            else None
        )
        bridge_required = mode in {
            DesktopConnectionMode.LOCAL_BRIDGE.value,
            DesktopConnectionMode.PAIRING_AGENT.value,
            DesktopConnectionMode.NATIVE_CONNECTOR.value,
        }
        return DesktopConnectionCreateResponse(
            id=connection.id,
            provider=connection.provider,
            connection_name=connection.connection_name,
            status=connection.status.value,
            synchronization_profile=str((connection.configuration or {}).get("synchronization_profile") or ""),
            created_at=connection.created_at,
            bridge_required=bridge_required,
            bridge_pairing_state=str(bridge.get("pairing_state") or BridgePairingState.NOT_APPLICABLE.value),
            bridge_name=bridge.get("name"),
            bridge_version=bridge.get("version"),
            bridge_download_url=(
                f"/api/workspaces/{workspace_id}/provider-connections/"
                f"{quote(connection.id, safe='')}/bridge/download"
                if definition is not None and definition.template_path and (bridge.get("pairing_token_envelope") or bridge.get("pairing_token"))
                else None
            ),
            bridge_endpoint=bridge_endpoint,
            bridge_pairing_token=None,
        )

    @staticmethod
    def _disconnect_runtime_after_failed_create(runtime: RuntimeConnection) -> bool:
        """Attempt provider cleanup and report whether it completed successfully."""
        provider = getattr(runtime, "provider", None)
        if provider is None:
            return True
        seen: set[int] = set()
        for candidate in (
            provider,
            getattr(provider, "connector", None),
            getattr(provider, "adapter", None),
        ):
            if candidate is None or id(candidate) in seen:
                continue
            seen.add(id(candidate))
            disconnect = getattr(candidate, "disconnect", None)
            if not callable(disconnect):
                continue
            try:
                cleanup_result = disconnect()
                if cleanup_result is False:
                    return False
                return True
            except Exception:
                _LOGGER.warning(
                    "Provider cleanup failed after create lifecycle failure; durable recovery is required",
                    exc_info=True,
                )
                return False
        # No disconnect method means the cleanup contract cannot be established.
        return False

    @staticmethod
    def _provider_create_lifecycle(connection: ProviderConnection) -> dict[str, Any]:
        configuration = getattr(connection, "configuration", None) or {}
        return dict(configuration.get("_ttl_provider_create_lifecycle") or {})

    def _stage_provider_connection_create(
        self,
        connection: ProviderConnection,
        *,
        db: Any | None,
        actor_user_id: int | None,
    ) -> tuple[bool, ProviderConnection | None]:
        """Reserve capacity and persist a CONNECTING resource before provider I/O.

        The reservation, provisional canonical row and capacity finalization are
        committed in one short request transaction. No network operation occurs
        while the advisory lock or database transaction is open.
        """
        from app.services.entitlements_v2.provider_connection_capacity import (
            commit_provider_connection,
            provider_connection_metering_enabled,
            reserve_provider_connection,
        )

        if not provider_connection_metering_enabled():
            return False, None

        save_in_session = getattr(self.persistence, "save_in_session", None)
        getter = getattr(self.persistence, "get_for_workspace_in_session", None)
        if db is None or not callable(save_in_session) or not callable(getter):
            raise RuntimeError("provider_connection_metering_requires_verified_request_session")

        lifecycle = {
            "state": "in_progress",
            "started_at": datetime.utcnow().isoformat(),
            "lease_expires_at": (datetime.utcnow() + timedelta(seconds=900)).isoformat(),
            "version": "a2c1-v1",
        }
        configuration = dict(connection.configuration or {})
        configuration["_ttl_provider_create_lifecycle"] = lifecycle
        connection.configuration = configuration
        if connection.status != ConnectionStatus.WAITING_FOR_BRIDGE:
            connection.status = ConnectionStatus.CONNECTING
        connection.connected = False
        connection.verified = False
        connection.updated_at = datetime.utcnow()

        try:
            reservation = reserve_provider_connection(
                db,
                workspace_id=int(connection.workspace_id),
                connection_id=str(connection.id),
                actor_user_id=actor_user_id,
            )
            if reservation is None:
                raise RuntimeError("provider_connection_capacity_reservation_not_created")
            save_in_session(db, connection)
            commit_provider_connection(
                db,
                workspace_id=int(connection.workspace_id),
                reservation=reservation,
                actor_user_id=actor_user_id,
            )
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            # A concurrent identical request may have committed the canonical
            # row first. Return only a completed resource; in-progress and
            # cleanup-pending rows remain explicit conflicts.
            existing = None
            try:
                existing = getter(
                    db,
                    workspace_id=int(connection.workspace_id),
                    connection_id=str(connection.id),
                )
            except Exception:
                existing = None
            if existing is not None and self._same_create_identity(existing, connection):
                existing_lifecycle = self._provider_create_lifecycle(existing)
                if existing_lifecycle.get("state") == "cleanup_pending":
                    raise RuntimeError(f"provider_connection_create_cleanup_pending:{existing.id}")
                if existing_lifecycle.get("state") == "cleanup_in_progress":
                    raise RuntimeError(f"provider_connection_cleanup_in_progress:{existing.id}")
                if existing_lifecycle.get("state") == "in_progress" or existing.status == ConnectionStatus.CONNECTING:
                    raise RuntimeError(f"provider_connection_create_in_progress:{existing.id}")
                if existing_lifecycle.get("state") == "post_commit_recovery_pending":
                    self._repair_provider_source_context_if_missing(existing, db=db)
                    self._recover_provider_create_post_commit(existing, db=db)
                return False, existing
            raise

        in_progress = getattr(self, "_provider_create_in_progress", None)
        if in_progress is None:
            in_progress = set()
            self._provider_create_in_progress = in_progress
        in_progress.add(str(connection.id))
        return True, None

    def _mark_provider_create_cleanup_pending(
        self,
        connection: ProviderConnection,
        *,
        db: Any,
        runtime: RuntimeConnection | None,
        error_code: str,
    ) -> bool:
        """Persist a retryable canonical recovery marker without storing secrets in logs."""
        configuration = dict(connection.configuration or {})
        previous = dict(configuration.get("_ttl_provider_create_lifecycle") or {})
        configuration["_ttl_provider_create_lifecycle"] = {
            **previous,
            "state": "cleanup_pending",
            "lease_expires_at": None,
            "last_error_code": str(error_code)[:96],
            "last_attempt_at": datetime.utcnow().isoformat(),
            "external_cleanup_state": "unconfirmed",
            "version": "a2c1-v1",
        }
        connection.configuration = configuration
        connection.status = ConnectionStatus.FAILED
        connection.health = ConnectionHealth.ERROR
        # Keep the last known connection flag; the lifecycle marker records
        # that external cleanup is unconfirmed rather than asserting disconnect.
        connection.updated_at = datetime.utcnow()
        persisted = False
        try:
            updater = getattr(self.persistence, "update_in_session", None)
            if not callable(updater):
                raise RuntimeError("provider_connection_cleanup_recovery_update_unavailable")
            updater(db, connection)
            db.commit()
            persisted = True
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            _LOGGER.exception(
                "Provider create cleanup marker could not be refreshed; the durable CONNECTING row is retained: connection_id=%s",
                connection.id,
            )
        if runtime is not None:
            try:
                self.registry.register(runtime)
            except Exception:
                _LOGGER.exception(
                    "Provider runtime handle could not be retained for cleanup retry: connection_id=%s",
                    connection.id,
                )
        in_progress = getattr(self, "_provider_create_in_progress", None)
        if in_progress is not None:
            in_progress.discard(str(connection.id))
        return persisted

    def _remove_staged_provider_connection(
        self,
        connection: ProviderConnection,
        *,
        db: Any,
        runtime: RuntimeConnection | None,
        error_code: str,
    ) -> bool:
        """Remove a staged row only after external cleanup has completed."""
        try:
            deleter = getattr(self.persistence, "delete_for_workspace_in_session", None)
            if not callable(deleter):
                raise RuntimeError("provider_connection_staged_delete_unavailable")
            deleted = deleter(
                db,
                workspace_id=int(connection.workspace_id),
                connection_id=str(connection.id),
            )
            if not deleted:
                raise RuntimeError("provider_connection_staged_row_not_deleted")
            db.commit()
            in_progress = getattr(self, "_provider_create_in_progress", None)
            if in_progress is not None:
                in_progress.discard(str(connection.id))
            return True
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            self._mark_provider_create_cleanup_pending(
                connection,
                db=db,
                runtime=runtime,
                error_code=error_code,
            )
            return False

    def _abort_staged_provider_connection_create(
        self,
        connection: ProviderConnection,
        *,
        db: Any,
        runtime: RuntimeConnection | None = None,
        cleanup_complete: bool | None = None,
        error_code: str,
    ) -> bool:
        """Compensate a staged create; retain a durable FAILED row if cleanup is uncertain."""
        if runtime is not None:
            cleanup_ok = self._disconnect_runtime_after_failed_create(runtime)
        else:
            cleanup_ok = bool(cleanup_complete)
        if cleanup_ok:
            removed = self._remove_staged_provider_connection(
                connection,
                db=db,
                runtime=runtime,
                error_code=error_code,
            )
            if removed:
                return True
        self._mark_provider_create_cleanup_pending(
            connection,
            db=db,
            runtime=runtime,
            error_code=error_code,
        )
        return False

    def _finalize_staged_provider_connection_create(
        self,
        runtime: RuntimeConnection,
        *,
        db: Any,
        actor_user_id: int | None,
    ) -> ProviderConnection:
        """Finalize provider state after network I/O without holding the capacity lock."""
        connection = runtime.connection
        configuration = dict(connection.configuration or {})
        configuration.pop("_ttl_provider_create_lifecycle", None)
        connection.configuration = configuration
        connection.updated_at = datetime.utcnow()
        try:
            updater = getattr(self.persistence, "update_in_session", None)
            if not callable(updater):
                raise RuntimeError("provider_connection_request_session_update_unavailable")
            updater(db, connection)
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            self._abort_staged_provider_connection_create(
                connection, db=db, runtime=runtime,
                error_code="provider_connection_finalize_failed",
            )
            raise

        self._provider_create_in_progress.discard(str(connection.id))

        # PSC is outside the capacity transaction. A failure is made durable
        # and is retried by the next authorized idempotent create/read path.
        if not self._repair_provider_source_context_if_missing(connection, db=db):
            self._mark_provider_create_post_commit_pending(
                connection, db=db, runtime=runtime, phase="source_context",
                error_code="provider_source_context_association_failed",
            )
            raise RuntimeError(f"provider_connection_source_context_recovery_pending:{connection.id}")

        try:
            self.registry.register(runtime)
        except Exception as exc:
            self._mark_provider_create_post_commit_pending(
                connection, db=db, runtime=None, phase="runtime_registry",
                error_code="provider_runtime_registration_failed",
            )
            raise RuntimeError(f"provider_connection_runtime_registration_pending:{connection.id}") from exc
        return connection



    def _register_connection(
        self,
        runtime: RuntimeConnection,
        *,
        db: Any | None = None,
        actor_user_id: int | None = None,
    ) -> ProviderConnection:
        """Legacy/non-metered registration; metered creates must stage before external I/O."""
        from app.services.entitlements_v2.provider_connection_capacity import (
            provider_connection_metering_enabled,
        )

        if provider_connection_metering_enabled():
            self._disconnect_runtime_after_failed_create(runtime)
            raise RuntimeError("provider_connection_capacity_lifecycle_requires_pre_network_stage")

        save_in_session = getattr(self.persistence, "save_in_session", None)
        getter = getattr(self.persistence, "get_for_workspace_in_session", None)
        if db is None or not callable(save_in_session) or not callable(getter):
            self.persistence.save(runtime.connection)
            self._repair_provider_source_context_if_missing(runtime.connection)
            self.registry.register(runtime)
            return runtime.connection

        try:
            save_in_session(db, runtime.connection)
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            existing = None
            try:
                existing = getter(
                    db,
                    workspace_id=int(runtime.connection.workspace_id),
                    connection_id=str(runtime.connection.id),
                )
            except Exception:
                existing = None
            if existing is not None and self._same_create_identity(existing, runtime.connection):
                self._disconnect_runtime_after_failed_create(runtime)
                self._repair_provider_source_context_if_missing(existing)
                return existing
            self._disconnect_runtime_after_failed_create(runtime)
            raise

        self._repair_provider_source_context_if_missing(runtime.connection, db=db)
        self.registry.register(runtime)
        return runtime.connection


    def _cleanup_connection_runtime(self, *, workspace_id: int, connection_id: str) -> bool:
        """Retry runtime cleanup only for state owned by the verified workspace."""
        expected_workspace_id = int(workspace_id)
        normalized_connection_id = str(connection_id)
        failures = 0

        # Bridge pairing registries are process-global. Their cleanup functions
        # must filter by the request's verified workspace as well as connection ID.
        for cleanup in (unregister_motivewave_pairing,):
            try:
                cleanup(
                    connection_id=normalized_connection_id,
                    workspace_id=expected_workspace_id,
                )
            except Exception:
                failures += 1
                _LOGGER.warning(
                    "Workspace-scoped provider bridge cleanup is pending for %s in workspace %s",
                    normalized_connection_id,
                    expected_workspace_id,
                    exc_info=True,
                )

        runtime_workspace_matches = False
        try:
            if self.registry.exists(normalized_connection_id):
                runtime = self.registry.get(normalized_connection_id)
                runtime_connection = getattr(runtime, "connection", None)
                runtime_workspace_id = getattr(runtime_connection, "workspace_id", None)
                try:
                    runtime_owner_workspace_id = int(runtime_workspace_id)
                except (TypeError, ValueError):
                    runtime_owner_workspace_id = None
                    failures += 1
                    _LOGGER.warning(
                        "Provider runtime cleanup is pending because workspace ownership cannot be verified: %s",
                        normalized_connection_id,
                    )

                # A globally keyed runtime is not authority to operate across
                # tenants. Unknown ownership fails closed and remains pending;
                # a known foreign runtime is left untouched without failing this workspace's cleanup.
                runtime_workspace_matches = runtime_owner_workspace_id == expected_workspace_id
                if runtime_workspace_matches:
                    provider = getattr(runtime, "provider", None)
                    candidates = (
                        provider,
                        getattr(provider, "connector", None),
                        getattr(provider, "adapter", None),
                    )
                    can_unregister = True
                    for candidate in candidates:
                        disconnect = getattr(candidate, "disconnect", None)
                        if callable(disconnect):
                            try:
                                cleanup_result = disconnect()
                                if cleanup_result is False:
                                    failures += 1
                                    can_unregister = False
                                    _LOGGER.warning(
                                        "Provider disconnect reported incomplete cleanup for %s",
                                        normalized_connection_id,
                                    )
                            except Exception:
                                failures += 1
                                can_unregister = False
                                _LOGGER.warning(
                                    "Provider disconnect is pending for %s",
                                    normalized_connection_id,
                                    exc_info=True,
                                )
                            break
                    # Retain a same-workspace runtime handle after a failed
                    # disconnect so a later authorized DELETE can retry it.
                    if can_unregister:
                        self.registry.unregister(normalized_connection_id)
        except Exception:
            failures += 1
            _LOGGER.warning(
                "Workspace-scoped provider runtime cleanup is pending for %s in workspace %s",
                normalized_connection_id,
                expected_workspace_id,
                exc_info=True,
            )

        # Synchronization state is also keyed globally by connection ID. Clear
        # it only when its recorded workspace matches this request's scope.
        if failures == 0:
            raw_session = self._synchronization_sessions.get(normalized_connection_id)
            if raw_session is not None:
                try:
                    session_workspace_id = int(raw_session.get("workspace_id"))
                except (TypeError, ValueError, AttributeError):
                    failures += 1
                    _LOGGER.warning(
                        "Provider synchronization cleanup is pending because workspace ownership cannot be verified: %s",
                        normalized_connection_id,
                    )
                else:
                    if session_workspace_id == expected_workspace_id:
                        self._synchronization_sessions.pop(normalized_connection_id, None)
        return failures == 0

    def _register_synchronization_session(
        self,
        *,
        connection_id: str,
        workspace_id: int,
        provider: str,
        synchronization_profile: str,
        evidence_categories: list[str],
    ) -> dict[str, Any]:
        """Register a process-local synchronization with its owning workspace."""
        session = {
            "connection_id": connection_id,
            "workspace_id": int(workspace_id),
            "provider": str(provider),
            "synchronization_profile": str(synchronization_profile),
            "evidence_categories": list(evidence_categories or []),
            "status": "running",
            "registered_at": datetime.utcnow().isoformat(),
        }
        self._synchronization_sessions[str(connection_id)] = session
        return session

    def _get_synchronization_session(
        self,
        connection_id: str,
        *,
        workspace_id: int | None = None,
    ) -> dict[str, Any] | None:
        """Return a synchronization session, optionally constrained to its owner workspace."""
        session = self._synchronization_sessions.get(str(connection_id))
        if session is None or workspace_id is None:
            return session
        try:
            session_workspace_id = int(session.get("workspace_id"))
        except (TypeError, ValueError, AttributeError):
            return None
        if session_workspace_id != int(workspace_id):
            return None
        return session

    def delete_connection(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        db: Any | None = None,
        actor_user_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete a provider row while retaining capacity until pending cleanup succeeds."""
        session_state = self._get_synchronization_session(str(connection_id), workspace_id=int(workspace_id))
        if session_state is not None and session_state.get("status") == "running":
            raise RuntimeError("provider_connection_synchronization_in_progress")

        existing = None
        precleaned_create = False
        if db is not None and callable(getattr(self.persistence, "get_for_workspace_in_session", None)):
            getter = self.persistence.get_for_workspace_in_session
            updater = getattr(self.persistence, "update_in_session", None)
            deleter = getattr(self.persistence, "delete_for_workspace_in_session", None)
            try:
                existing = getter(db, workspace_id=int(workspace_id), connection_id=str(connection_id))
                if existing is not None and existing.status == ConnectionStatus.SYNCHRONIZING:
                    raise RuntimeError("provider_connection_synchronization_in_progress")

                lifecycle = self._provider_create_lifecycle(existing) if existing is not None else {}
                lifecycle_state = str(lifecycle.get("state") or "")
                recoverable_states = {
                    "in_progress", "cleanup_pending", "cleanup_in_progress",
                    "post_commit_recovery_pending",
                }

                if lifecycle_state in recoverable_states:
                    if str(connection_id) in self._provider_create_in_progress:
                        raise RuntimeError("provider_connection_create_in_progress")

                    if lifecycle_state in {"in_progress", "cleanup_in_progress"}:
                        lease_text = lifecycle.get("lease_expires_at")
                        try:
                            lease_expires_at = datetime.fromisoformat(str(lease_text))
                        except (TypeError, ValueError):
                            lease_expires_at = None
                        if lease_expires_at is None or lease_expires_at > datetime.utcnow():
                            raise RuntimeError("provider_connection_cleanup_in_progress")

                    if not callable(updater) or not callable(deleter):
                        raise RuntimeError("provider_connection_cleanup_request_session_methods_unavailable")

                    # Claim cleanup in a short transaction, then release the row
                    # lock before any provider/network disconnect is attempted.
                    cleanup_token = secrets.token_hex(16)
                    claimed_lifecycle = dict(lifecycle)
                    claimed_lifecycle.update({
                        "state": "cleanup_in_progress",
                        "cleanup_owner_token": cleanup_token,
                        "lease_expires_at": (datetime.utcnow() + timedelta(seconds=900)).isoformat(),
                        "last_attempt_at": datetime.utcnow().isoformat(),
                        "version": "a2c1-v1",
                    })
                    claimed_configuration = dict(existing.configuration or {})
                    claimed_configuration["_ttl_provider_create_lifecycle"] = claimed_lifecycle
                    existing.configuration = claimed_configuration
                    existing.updated_at = datetime.utcnow()
                    updater(db, existing)
                    db.commit()

                    # External cleanup is deliberately outside a database transaction.
                    cleanup_complete = False
                    try:
                        if not self.registry.exists(str(connection_id)):
                            runtime = self._hydrate_runtime_connection(existing, connect=False)
                            self.registry.register(runtime)
                        cleanup_complete = self._cleanup_connection_runtime(workspace_id=int(workspace_id), connection_id=str(connection_id))
                    except Exception:
                        _LOGGER.warning(
                            "Provider create cleanup retry raised; durable capacity row is retained: connection_id=%s",
                            connection_id,
                            exc_info=True,
                        )
                        cleanup_complete = False

                    # Re-lock and prove this request still owns the cleanup claim.
                    claimed_row = getter(
                        db, workspace_id=int(workspace_id), connection_id=str(connection_id)
                    )
                    if claimed_row is None:
                        db.rollback()
                        return {
                            "connection_id": str(connection_id),
                            "deleted": False,
                            "capacity_released": False,
                            "runtime_cleanup_complete": cleanup_complete,
                            "provider_source_context_cleanup_complete": False,
                            "provider_source_context_bindings_deactivated": 0,
                            "cleanup_pending": not cleanup_complete,
                        }

                    current_lifecycle = self._provider_create_lifecycle(claimed_row)
                    if (
                        current_lifecycle.get("state") != "cleanup_in_progress"
                        or current_lifecycle.get("cleanup_owner_token") != cleanup_token
                    ):
                        db.rollback()
                        return {
                            "connection_id": str(connection_id),
                            "deleted": False,
                            "capacity_released": False,
                            "runtime_cleanup_complete": cleanup_complete,
                            "provider_source_context_cleanup_complete": False,
                            "provider_source_context_bindings_deactivated": 0,
                            "cleanup_pending": True,
                        }

                    if not cleanup_complete:
                        pending_configuration = dict(claimed_row.configuration or {})
                        pending_lifecycle = dict(current_lifecycle)
                        pending_lifecycle.update({
                            "state": "cleanup_pending",
                            "cleanup_owner_token": None,
                            "lease_expires_at": None,
                            "external_cleanup_state": "unconfirmed",
                            "last_error_code": "provider_runtime_cleanup_unconfirmed",
                            "last_attempt_at": datetime.utcnow().isoformat(),
                        })
                        pending_configuration["_ttl_provider_create_lifecycle"] = pending_lifecycle
                        claimed_row.configuration = pending_configuration
                        claimed_row.status = ConnectionStatus.FAILED
                        claimed_row.health = ConnectionHealth.ERROR
                        claimed_row.updated_at = datetime.utcnow()
                        updater(db, claimed_row)
                        db.commit()
                        return {
                            "connection_id": str(connection_id),
                            "deleted": False,
                            "capacity_released": False,
                            "runtime_cleanup_complete": False,
                            "provider_source_context_cleanup_complete": False,
                            "provider_source_context_bindings_deactivated": 0,
                            "cleanup_pending": True,
                        }

                    deleted = bool(
                        deleter(
                            db,
                            workspace_id=int(workspace_id),
                            connection_id=str(connection_id),
                        )
                    )
                    if not deleted:
                        raise RuntimeError("provider_connection_cleanup_claimed_row_delete_failed")
                    db.commit()
                    existing = claimed_row
                    precleaned_create = True
                else:
                    # Preserve established normal DELETE behavior: commit the
                    # canonical row removal before post-delete runtime cleanup.
                    deleted = bool(
                        deleter(
                            db,
                            workspace_id=int(workspace_id),
                            connection_id=str(connection_id),
                        )
                    )
                    db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
                raise
        else:
            existing = next(
                (item for item in self.persistence.workspace_connections(int(workspace_id)) if item.id == connection_id),
                None,
            )
            if existing is not None and existing.status == ConnectionStatus.SYNCHRONIZING:
                raise RuntimeError("provider_connection_synchronization_in_progress")
            lifecycle = self._provider_create_lifecycle(existing) if existing is not None else {}
            if lifecycle.get("state") in {
                "in_progress", "cleanup_pending", "cleanup_in_progress", "post_commit_recovery_pending",
            }:
                raise RuntimeError("provider_connection_cleanup_requires_request_session")
            deleted = existing is not None
            if deleted:
                self.persistence.delete(connection_id, workspace_id=int(workspace_id))

        # Retry workspace-scoped PSC cleanup on repeated DELETE requests even
        # when the canonical Provider Connection row is already absent. This
        # never releases capacity a second time; capacity_released remains tied
        # exclusively to the durable row deletion result above.
        source_context_cleanup_complete = False
        source_context_bindings_deactivated = 0
        try:
            from app.services.provider_source_context.service import provider_source_context_service
            source_context_bindings_deactivated = provider_source_context_service.deactivate_connection_bindings(
                workspace_id=int(workspace_id),
                provider_connection_id=str(connection_id),
                actor_id=str(actor_user_id) if actor_user_id is not None else None,
                reason="Provider Connection deleted by an authorized workspace operator.",
            )
            source_context_cleanup_complete = True
        except Exception:
            source_context_cleanup_complete = False
            _LOGGER.warning(
                "Provider Source Context binding cleanup remains pending for %s",
                connection_id,
                exc_info=True,
            )

        # Release provider runtime/connector resources before changing account
        # capacity state. An unconfirmed network cleanup keeps topology bindings
        # active, so quota.accounts cannot release capacity prematurely.
        runtime_cleanup_complete = True if precleaned_create else self._cleanup_connection_runtime(workspace_id=int(workspace_id), connection_id=str(connection_id))

        # The canonical account topology is deactivated only after the provider
        # row is gone (or a repeated DELETE is retrying cleanup), PSC cleanup is
        # confirmed, and external runtime cleanup is confirmed. Any uncertain
        # lifecycle stage retains active account bindings (fail-closed).
        topology_binding_cleanup_complete = False
        topology_bindings_deactivated = 0
        topology_accounts_staled = 0
        connection_absent_or_deleted = bool(deleted) or existing is None
        if (
            source_context_cleanup_complete
            and runtime_cleanup_complete
            and connection_absent_or_deleted
        ):
            try:
                from app.services.institutional_source_topology.service import (
                    institutional_account_topology_service,
                )
                topology_result = institutional_account_topology_service.deactivate_connection_bindings(
                    workspace_id=int(workspace_id),
                    provider_connection_id=str(connection_id),
                    db=db,
                    reason="Provider Connection deleted by an authorized workspace operator.",
                )
                topology_bindings_deactivated = int(topology_result.get("bindings_deactivated", 0))
                topology_accounts_staled = int(topology_result.get("accounts_staled", 0))
                topology_binding_cleanup_complete = True
            except Exception:
                _LOGGER.warning(
                    "Institutional account topology binding cleanup remains pending for %s",
                    connection_id,
                    exc_info=True,
                )

        return {
            "connection_id": str(connection_id),
            "deleted": deleted,
            "capacity_released": deleted,
            "runtime_cleanup_complete": runtime_cleanup_complete,
            "provider_source_context_cleanup_complete": source_context_cleanup_complete,
            "provider_source_context_bindings_deactivated": source_context_bindings_deactivated,
            "institutional_account_bindings_deactivated": topology_bindings_deactivated,
            "institutional_accounts_marked_stale": topology_accounts_staled,
            "institutional_account_topology_cleanup_complete": topology_binding_cleanup_complete,
            "cleanup_pending": (
                not runtime_cleanup_complete
                or not source_context_cleanup_complete
                or not topology_binding_cleanup_complete
            ),
        }




    def _recover_stale_synchronization(
        self,
        connection: ProviderConnection,
    ) -> bool:
        """
        Recover a Provider Connection left in SYNCHRONIZING state by a
        terminated/restarted application process.

        Synchronization sessions are intentionally process-local.  Therefore,
        after an application restart there cannot be a live in-process
        synchronization session for a persisted connection.  During normal
        operation an active synchronization registers its session with
        ``status=running`` before the provider acquisition begins, so the
        recovery path does not interrupt an active synchronization in the
        current process.

        This recovery is lifecycle-only.  It does not acquire evidence, modify
        provider configuration, change verification state, or count an
        interrupted run as a failed synchronization.
        """

        if connection.status != ConnectionStatus.SYNCHRONIZING:
            return False

        session = self._get_synchronization_session(
            connection.id,
            workspace_id=int(connection.workspace_id),
        )

        if session is not None and session.get("status") == "running":
            return False

        # No live synchronization session exists in this application process.
        # The persisted SYNCHRONIZING state is therefore stale and can be
        # safely normalized back to the last known connectivity state.
        if connection.connected:
            connection.status = ConnectionStatus.CONNECTED
            if connection.health == ConnectionHealth.ERROR:
                connection.health = ConnectionHealth.WARNING
        else:
            connection.status = ConnectionStatus.DISCONNECTED

        connection.updated_at = datetime.utcnow()
        self.persistence.update(
            connection,
        )

        return True

    def _load_workspace_connections(
        self,
        workspace_id: int,
        *,
        connect: bool = False,
    ) -> None:
        """
        Restore persisted Provider Connections into the
        runtime registry.

        Hydration is non-invasive by default.

        Read-only application-service operations must not
        establish external provider connections.

        Explicit operational paths may request connection
        establishment with connect=True.
        """

        persisted_connections = (
            self.persistence.workspace_connections(
                workspace_id,
            )
        )

        for connection in persisted_connections:

            # --------------------------------------------------------
            # Stale synchronization recovery
            # --------------------------------------------------------

            self._recover_stale_synchronization(
                connection,
            )
            self._repair_provider_source_context_if_missing(connection)

            # --------------------------------------------------------
            # Existing runtime
            # --------------------------------------------------------

            if self.registry.exists(
                connection.id,
            ):
                runtime = self.registry.get(
                    connection.id,
                )

                # Explicit operational paths may require a live
                # provider connection.
                if (
                    connect
                    and not runtime.provider.connected
                ):
                    runtime.provider.connect()

                continue

            # --------------------------------------------------------
            # New runtime hydration
            # --------------------------------------------------------

            runtime = self._hydrate_runtime_connection(
                connection,
                connect=connect,
            )

            self.registry.register(
                runtime,
            )

    
    @staticmethod
    def _is_ctrader_provider(provider: Any) -> bool:
        normalized = " ".join(str(provider or "").strip().lower().split())
        return normalized in {"ctrader", "c trader"}

    @staticmethod
    def _ctrader_application_credentials() -> tuple[str | None, str | None]:
        """Resolve TTL's shared cTrader app credentials from typed settings.

        Pydantic Settings reads the configured env_file without populating
        os.environ, so settings are authoritative. Process environment remains
        supported for deployments that inject secrets directly.
        """
        configured_id = getattr(settings, "CTRADER_CLIENT_ID", None)
        client_id = str(configured_id).strip() if configured_id not in (None, "") else None
        configured_secret = getattr(settings, "CTRADER_CLIENT_SECRET", None)
        getter = getattr(configured_secret, "get_secret_value", None)
        if callable(getter):
            client_secret = getter().strip()
        else:
            client_secret = str(configured_secret).strip() if configured_secret not in (None, "") else None
        client_id = client_id or (os.getenv("CTRADER_CLIENT_ID") or "").strip() or None
        client_secret = client_secret or (os.getenv("CTRADER_CLIENT_SECRET") or "").strip() or None
        return client_id, client_secret

    @staticmethod
    def _ctrader_token_encryption_key() -> str | None:
        configured = getattr(settings, "CTRADER_TOKEN_ENCRYPTION_KEY", None)
        if configured is None:
            return None
        getter = getattr(configured, "get_secret_value", None)
        return getter() if callable(getter) else str(configured)

    @staticmethod
    def _store_ctrader_safe_credential_source(
        configuration: dict[str, Any],
        resolved_credentials: Mapping[str, Any],
    ) -> None:
        """Remove plaintext tokens without discarding an env credential reference.

        Provider Connections treats ``credential_reference`` and inline
        ``credentials`` as mutually exclusive. Preserve the authoritative
        reference when present; otherwise retain only safe non-token metadata.
        """
        if configuration.get("credential_reference"):
            inline = configuration.get("credentials")
            if isinstance(inline, Mapping) and inline:
                raise CredentialReferenceError(
                    "Provider Connection contains both credential_reference and inline credentials; reconcile it before cTrader token storage."
                )
            configuration.pop("credentials", None)
            return
        safe_credentials = strip_inline_ctrader_tokens(resolved_credentials)
        safe_credentials.pop("client_id", None)
        safe_credentials.pop("client_secret", None)
        configuration["credentials"] = safe_credentials

    def _ctrader_oauth_redirect_uri(self, browser_origin: str | None = None) -> str:
        """Resolve the exact callback for this browser origin and effective environment."""
        environment = str(getattr(settings, "environment_name", "production") or "production").strip().lower()
        plural = getattr(settings, "CTRADER_OAUTH_REDIRECT_URIS", None)
        fallback = getattr(settings, "CTRADER_OAUTH_REDIRECT_URI", None)
        if not fallback:
            fallback = f"{str(getattr(settings, 'FRONTEND_BASE_URL', '')).rstrip('/')}/ctrader/oauth/callback"
        return select_ctrader_redirect_uri(
            redirect_uris=plural,
            fallback_redirect_uri=fallback,
            browser_origin=browser_origin,
            environment=environment,
        )

    @staticmethod
    def _ctrader_oauth_signing_secret() -> str:
        configured = getattr(settings, "CTRADER_OAUTH_STATE_SIGNING_KEY", None)
        getter = getattr(configured, "get_secret_value", None)
        value = getter() if callable(getter) else configured
        if not value:
            configured = getattr(settings, "SECRET_KEY", None)
            getter = getattr(configured, "get_secret_value", None)
            value = getter() if callable(getter) else configured
        value = str(value or "").strip()
        if len(value) < 32:
            raise CTraderOAuthAuthorizationError(
                "oauth_state_signing_unavailable",
                "Configure CTRADER_OAUTH_STATE_SIGNING_KEY with at least 32 characters on the backend.",
            )
        return value

    def _workspace_ctrader_connection(self, *, workspace_id: int, connection_id: str) -> ProviderConnection:
        rows = self.persistence.workspace_connections(int(workspace_id))
        connection = next((item for item in rows if str(item.id) == str(connection_id)), None)
        if connection is None:
            raise KeyError("cTrader Provider Connection was not found in the requested workspace.")
        if not self._is_ctrader_provider(connection.provider):
            raise ValueError("cTrader OAuth is supported only for cTrader Provider Connections.")
        if str(connection.engine).strip().lower() != "desktop_trading_engine":
            raise ValueError("cTrader OAuth requires a Desktop Trading Engine connection.")
        return connection

    def begin_ctrader_oauth_authorization(
        self, *, workspace_id: int, connection_id: str, user_id: int, browser_origin: str | None = None
    ) -> dict[str, Any]:
        """Begin a one-time customer OAuth grant bound to this workspace connection and member."""
        connection = self._workspace_ctrader_connection(workspace_id=workspace_id, connection_id=connection_id)
        client_id, client_secret = self._ctrader_application_credentials()
        if not client_id or not client_secret:
            raise CTraderOAuthAuthorizationError(
                "oauth_app_not_configured",
                "The TTL cTrader Open API application credentials are not configured on the backend.",
            )
        environment = str(getattr(settings, "environment_name", "production") or "production").strip().lower()
        redirect_uri = self._ctrader_oauth_redirect_uri(browser_origin=browser_origin)
        signing_secret = self._ctrader_oauth_signing_secret()
        state = create_signed_oauth_state(signing_secret=signing_secret)
        authorization_url = build_ctrader_authorization_url(
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            allow_local_http=environment in {"local", "development"},
        )
        state_payload = verify_signed_oauth_state(signing_secret=signing_secret, state=state)
        now = ctrader_utc_now()
        pending = {
            "status": "PENDING",
            "state_hash": oauth_state_digest(state),
            "workspace_id": int(workspace_id),
            "connection_id": str(connection_id),
            "initiated_by_user_id": int(user_id),
            "redirect_uri": redirect_uri,
            "environment": str(getattr(connection.environment, "value", connection.environment)),
            "created_at": now.isoformat(),
            "expires_at": datetime.fromtimestamp(int(state_payload["exp"]), tz=now.tzinfo).isoformat(),
        }

        def transform(configuration: dict[str, Any]):
            updated = dict(configuration or {})
            authorization = dict(updated.get("ctrader_oauth_authorization") or {})
            owner = authorization.get("authorized_by_user_id") or authorization.get("initiated_by_user_id") or authorization.get("connection_created_by_user_id")
            if owner not in (None, "") and int(owner) != int(user_id):
                raise PermissionError(
                    "This cTrader connection is owned by another workspace member. Create a separate connection for your cTrader identity."
                )
            existing = updated.get("ctrader_oauth_pending")
            if isinstance(existing, Mapping) and str(existing.get("status")) in {"PENDING", "PROCESSING"}:
                existing_user = int(existing.get("initiated_by_user_id", -1))
                existing_status = str(existing.get("status"))
                if existing_status == "PROCESSING":
                    consumed = str(existing.get("consumed_at") or "")
                    try:
                        processing_is_stale = datetime.fromisoformat(consumed) <= now - timedelta(minutes=10)
                    except (TypeError, ValueError):
                        processing_is_stale = False
                    if not processing_is_stale:
                        raise CTraderOAuthAuthorizationError(
                            "oauth_authorization_in_progress",
                            "A cTrader authorization is already being completed for this connection. Retry after it finishes.",
                            retryable=True,
                        )
                elif existing_user != int(user_id):
                    raise PermissionError(
                        "Another workspace member has already started authorization for this cTrader connection. Use a separate connection for your cTrader identity."
                    )
                else:
                    # Same member may restart; replacing the stored digest
                    # invalidates the superseded callback state immediately.
                    try:
                        if datetime.fromisoformat(str(existing.get("expires_at") or "")) > now:
                            pass
                    except (TypeError, ValueError):
                        pass
            updated["ctrader_oauth_pending"] = pending
            vault = updated.get(CTRADER_OAUTH_VAULT_KEY)
            selected_account = updated.get("ctrader_account")
            existing_authorization_active = (
                isinstance(vault, Mapping)
                and str(vault.get("status") or "").upper() == "ACTIVE"
                and isinstance(selected_account, Mapping)
                and bool(selected_account.get("ctid_trader_account_id") or selected_account.get("account_id"))
                and str(authorization.get("status") or "").upper() == "ACTIVE"
            )
            authorization.update({
                # Do not interrupt a currently working connection simply because
                # its owner has opened a reauthorization window. New/unbound
                # connections remain non-operational until OAuth and selection finish.
                "status": "ACTIVE" if existing_authorization_active else "AUTHORIZATION_PENDING",
                "initiated_by_user_id": int(user_id),
                "authorized_by_user_id": int(user_id),
                "scope": "accounts",
                "environment": pending["environment"],
                "authorization_attempt_started_at": now.isoformat(),
            })
            updated["ctrader_oauth_authorization"] = authorization
            return updated, {"status": "PENDING"}

        self.persistence.transform_configuration_for_workspace(
            workspace_id=int(workspace_id), connection_id=str(connection_id), transform=transform
        )
        return {
            "authorization_url": authorization_url,
            "status": "PENDING",
            "expires_at": pending["expires_at"],
            # Internal-only signal consumed by the API route; never returned to the browser.
            "_oauth_cookie_secure": redirect_uri.lower().startswith("https://"),
        }

    def complete_ctrader_oauth_authorization(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        user_id: int,
        code: str,
        state: str,
    ) -> dict[str, Any]:
        """Validate and consume the callback once, exchange the code server-side, then seal tokens."""
        signing_secret = self._ctrader_oauth_signing_secret()
        verify_signed_oauth_state(signing_secret=signing_secret, state=state)
        connection = self._workspace_ctrader_connection(workspace_id=workspace_id, connection_id=connection_id)
        client_id, client_secret = self._ctrader_application_credentials()
        if not client_id or not client_secret:
            raise CTraderOAuthAuthorizationError("oauth_app_not_configured", "The TTL cTrader application credentials are unavailable.")

        digest = oauth_state_digest(state)
        consumed_context: dict[str, Any] = {}
        now = ctrader_utc_now()

        def consume(configuration: dict[str, Any]):
            updated = dict(configuration or {})
            pending = updated.get("ctrader_oauth_pending")
            if not isinstance(pending, Mapping):
                raise CTraderOAuthAuthorizationError("oauth_state_replayed", "This cTrader authorization request is no longer pending. Start again.")
            if (
                str(pending.get("status")) != "PENDING"
                or not hmac.compare_digest(str(pending.get("state_hash") or ""), digest)
                or int(pending.get("workspace_id", -1)) != int(workspace_id)
                or str(pending.get("connection_id") or "") != str(connection_id)
                or int(pending.get("initiated_by_user_id", -1)) != int(user_id)
            ):
                raise CTraderOAuthAuthorizationError("oauth_state_replayed", "The cTrader authorization state is invalid, belongs to another member or has already been used.")
            try:
                expired = datetime.fromisoformat(str(pending.get("expires_at") or "")) <= now
            except (TypeError, ValueError):
                expired = True
            if expired:
                updated.pop("ctrader_oauth_pending", None)
                raise CTraderOAuthAuthorizationError("oauth_state_expired", "The cTrader authorization session expired. Start again.")
            authorization = dict(updated.get("ctrader_oauth_authorization") or {})
            owner = authorization.get("authorized_by_user_id") or authorization.get("initiated_by_user_id") or authorization.get("connection_created_by_user_id")
            if owner not in (None, "") and int(owner) != int(user_id):
                raise PermissionError("Only the member who initiated this cTrader authorization may complete it.")
            consumed_context.update({
                "redirect_uri": str(pending.get("redirect_uri") or ""),
                "environment": str(pending.get("environment") or ""),
            })
            updated["ctrader_oauth_pending"] = {
                "status": "PROCESSING",
                "state_hash": digest,
                "workspace_id": int(workspace_id),
                "connection_id": str(connection_id),
                "initiated_by_user_id": int(user_id),
                "consumed_at": now.isoformat(),
            }
            return updated, {"consumed": True}

        self.persistence.transform_configuration_for_workspace(
            workspace_id=int(workspace_id), connection_id=str(connection_id), transform=consume
        )
        try:
            token_pair = exchange_ctrader_authorization_code(
                code=str(code), client_id=client_id, client_secret=client_secret,
                redirect_uri=consumed_context["redirect_uri"],
            )
            if str(token_pair.get("scope") or "accounts").strip().lower() != "accounts":
                raise CTraderOAuthAuthorizationError(
                    "oauth_scope_invalid",
                    "The cTrader authorization returned permissions outside the approved read-only accounts scope. Revoke the grant and authorize again with accounts-only access.",
                )
            envelope = seal_ctrader_token_bundle(
                encryption_key=self._ctrader_token_encryption_key(),
                workspace_id=int(workspace_id), connection_id=str(connection_id),
                access_token=token_pair["access_token"], refresh_token=token_pair["refresh_token"],
                expires_in=int(token_pair["expires_in"]), now=ctrader_utc_now(), status="ACTIVE",
            )
        except Exception as exc:
            failure_code = getattr(exc, "code", "oauth_exchange_failed")

            def fail(configuration: dict[str, Any]):
                updated = dict(configuration or {})
                active_pending = updated.get("ctrader_oauth_pending")
                if not (
                    isinstance(active_pending, Mapping)
                    and str(active_pending.get("status")) == "PROCESSING"
                    and hmac.compare_digest(str(active_pending.get("state_hash") or ""), digest)
                    and int(active_pending.get("initiated_by_user_id", -1)) == int(user_id)
                ):
                    # A newer authorization attempt owns the pending slot.
                    # Never clear it or overwrite its owner/status from this
                    # superseded callback.
                    return updated, {"failed": True, "superseded": True}
                updated.pop("ctrader_oauth_pending", None)
                authorization = dict(updated.get("ctrader_oauth_authorization") or {})
                old_vault = updated.get(CTRADER_OAUTH_VAULT_KEY)
                old_account = updated.get("ctrader_account")
                previous_grant_usable = (
                    isinstance(old_vault, Mapping)
                    and str(old_vault.get("status") or "").upper() == "ACTIVE"
                    and isinstance(old_account, Mapping)
                    and bool(old_account.get("ctid_trader_account_id") or old_account.get("account_id"))
                    and str(authorization.get("status") or "").upper() == "ACTIVE"
                )
                authorization.update({
                    "status": "ACTIVE" if previous_grant_usable else "REAUTHORIZATION_REQUIRED",
                    "authorized_by_user_id": int(user_id),
                    "initiated_by_user_id": int(user_id),
                    "last_authorization_failure_code": failure_code,
                    "last_authorization_failed_at": ctrader_utc_now().isoformat(),
                })
                updated["ctrader_oauth_authorization"] = authorization
                return updated, {"failed": True, "superseded": False}
            self.persistence.transform_configuration_for_workspace(
                workspace_id=int(workspace_id), connection_id=str(connection_id), transform=fail
            )
            raise

        def store(configuration: dict[str, Any]):
            updated = dict(configuration or {})
            active_pending = updated.get("ctrader_oauth_pending")
            if not (
                isinstance(active_pending, Mapping)
                and str(active_pending.get("status")) == "PROCESSING"
                and hmac.compare_digest(str(active_pending.get("state_hash") or ""), digest)
                and int(active_pending.get("workspace_id", -1)) == int(workspace_id)
                and str(active_pending.get("connection_id") or "") == str(connection_id)
                and int(active_pending.get("initiated_by_user_id", -1)) == int(user_id)
            ):
                raise CTraderOAuthAuthorizationError(
                    "oauth_state_superseded",
                    "A newer cTrader authorization attempt replaced this callback. Start or complete the current authorization instead.",
                )
            updated[CTRADER_OAUTH_VAULT_KEY] = envelope
            updated.pop("ctrader_oauth_pending", None)
            updated.pop("ctrader_account", None)
            authorization = dict(updated.get("ctrader_oauth_authorization") or {})
            authorization.update({
                "status": "ACCOUNT_SELECTION_REQUIRED",
                "authorized_by_user_id": int(user_id),
                "initiated_by_user_id": int(user_id),
                "scope": "accounts",
                "environment": consumed_context["environment"],
                "authorized_at": ctrader_utc_now().isoformat(),
                "expires_at": str(envelope.get("expires_at") or ""),
            })
            updated["ctrader_oauth_authorization"] = authorization
            return updated, {"status": "ACCOUNT_SELECTION_REQUIRED"}

        try:
            self.persistence.transform_configuration_for_workspace(
                workspace_id=int(workspace_id), connection_id=str(connection_id), transform=store
            )
        except CTraderOAuthAuthorizationError:
            # A newer attempt superseded this in-flight callback. Preserve the
            # newer pending state and never convert this into a token-store
            # failure that could mutate the active connection.
            raise
        except Exception:
            # A DB/network error can occur after COMMIT has succeeded. Re-read
            # the scoped record and accept only the exact envelope we just sealed.
            stored = False
            try:
                current = self._workspace_ctrader_connection(
                    workspace_id=workspace_id, connection_id=connection_id
                )
                current_configuration = current.configuration or {}
                stored = (
                    current_configuration.get(CTRADER_OAUTH_VAULT_KEY) == envelope
                    and "ctrader_oauth_pending" not in current_configuration
                    and str((current_configuration.get("ctrader_oauth_authorization") or {}).get("status"))
                    == "ACCOUNT_SELECTION_REQUIRED"
                )
            except Exception:
                stored = False
            if not stored:
                def mark_store_failure(configuration: dict[str, Any]):
                    updated = dict(configuration or {})
                    updated.pop("ctrader_oauth_pending", None)
                    authorization = dict(updated.get("ctrader_oauth_authorization") or {})
                    previous_vault = updated.get(CTRADER_OAUTH_VAULT_KEY)
                    previous_account = updated.get("ctrader_account")
                    previous_active = (
                        isinstance(previous_vault, Mapping)
                        and str(previous_vault.get("status") or "").upper() == "ACTIVE"
                        and isinstance(previous_account, Mapping)
                        and bool(previous_account.get("ctid_trader_account_id") or previous_account.get("account_id"))
                        and str(authorization.get("status") or "").upper() == "ACTIVE"
                    )
                    authorization.update({
                        "status": "ACTIVE" if previous_active else "REAUTHORIZATION_REQUIRED",
                        "authorized_by_user_id": int(user_id),
                        "initiated_by_user_id": int(user_id),
                        "last_authorization_failure_code": "oauth_token_persistence_failed",
                        "last_authorization_failed_at": ctrader_utc_now().isoformat(),
                    })
                    updated["ctrader_oauth_authorization"] = authorization
                    return updated, {"marked": True}
                try:
                    self.persistence.transform_configuration_for_workspace(
                        workspace_id=int(workspace_id), connection_id=str(connection_id),
                        transform=mark_store_failure,
                    )
                except Exception:
                    pass
                raise CTraderOAuthAuthorizationError(
                    "oauth_token_persistence_failed",
                    "cTrader authorized the application, but TTL could not confirm secure token persistence. Start authorization again; do not reuse the previous callback.",
                    retryable=True,
                ) from None
        return {
            "status": "ACCOUNT_SELECTION_REQUIRED",
            "expires_at": str(envelope.get("expires_at") or ""),
            "scope": "accounts",
            # The route removes this internal signal before serializing the response.
            "_oauth_cookie_secure": str(consumed_context.get("redirect_uri") or "").lower().startswith("https://"),
        }

    def list_ctrader_authorized_accounts(
        self, *, workspace_id: int, connection_id: str, user_id: int
    ) -> list[dict[str, Any]]:
        connection = self._workspace_ctrader_connection(workspace_id=workspace_id, connection_id=connection_id)
        authorization = (connection.configuration or {}).get("ctrader_oauth_authorization") or {}
        owner = authorization.get("authorized_by_user_id") or authorization.get("initiated_by_user_id") or authorization.get("connection_created_by_user_id")
        if owner in (None, "") or int(owner) != int(user_id):
            raise PermissionError("Only the member who authorized this cTrader connection may retrieve and select its accounts.")
        if str(authorization.get("status")) not in {"ACCOUNT_SELECTION_REQUIRED", "ACTIVE"}:
            raise CTraderOAuthAuthorizationError("oauth_account_selection_not_ready", "Complete cTrader authorization before retrieving accounts.")
        fresh_connection, token_bundle, _rotated = self._ensure_ctrader_oauth_fresh(
            connection, require_selected_account=False
        )
        client_id, client_secret = self._ctrader_application_credentials()
        if not client_id or not client_secret:
            raise CTraderOAuthAuthorizationError("oauth_app_not_configured", "The TTL cTrader application credentials are not configured.")
        try:
            raw_accounts = CTraderAdapter.discover_authorized_accounts(
                client_id=client_id,
                client_secret=client_secret,
                access_token=token_bundle["access_token"],
                environment=str(getattr(fresh_connection.environment, "value", fresh_connection.environment)),
            )
        except (CTraderOAuthAuthorizationError, CTraderReauthorizationRequired):
            raise
        except Exception:
            raise CTraderOAuthAuthorizationError(
                "oauth_account_discovery_failed",
                "TTL could not retrieve accounts granted to this cTrader authorization. Reauthorize the intended cTrader ID and account.",
                retryable=True,
            ) from None
        return normalize_authorized_accounts(raw_accounts, environment=str(getattr(fresh_connection.environment, "value", fresh_connection.environment)))

    def select_ctrader_authorized_account(
        self, *, workspace_id: int, connection_id: str, user_id: int, account_id: str
    ) -> dict[str, Any]:
        requested = str(account_id or "").strip()
        if not requested or len(requested) > 40 or not requested.isdigit():
            raise CTraderOAuthAuthorizationError("oauth_account_id_invalid", "Select a valid cTrader trader account ID.")
        accounts = self.list_ctrader_authorized_accounts(
            workspace_id=workspace_id, connection_id=connection_id, user_id=user_id
        )
        selected = next((item for item in accounts if item["account_id"] == requested), None)
        if selected is None:
            raise CTraderOAuthAuthorizationError("oauth_account_not_granted", "The selected cTrader account is not among the accounts granted to this application.")
        if not selected.get("eligible"):
            raise CTraderOAuthAuthorizationError(
                "oauth_account_environment_mismatch",
                "The selected cTrader account environment does not match this Provider Connection. Create a connection with the matching demo/live environment.",
            )
        connection = self._workspace_ctrader_connection(workspace_id=workspace_id, connection_id=connection_id)

        def transform(configuration: dict[str, Any]):
            updated = dict(configuration or {})
            current_auth = dict(updated.get("ctrader_oauth_authorization") or {})
            owner = current_auth.get("authorized_by_user_id") or current_auth.get("initiated_by_user_id")
            if owner in (None, "") or int(owner) != int(user_id):
                raise PermissionError("The cTrader authorization owner changed before account selection.")
            envelope = updated.get(CTRADER_OAUTH_VAULT_KEY)
            if not isinstance(envelope, dict) or str(envelope.get("status", "")).upper() != "ACTIVE":
                raise CTraderReauthorizationRequired("Complete cTrader OAuth authorization again before selecting an account.")
            updated["ctrader_account"] = {
                "ctid_trader_account_id": selected["account_id"],
                "is_live": selected["environment"] == "live",
                "trader_login": selected.get("trader_login"),
                "broker_title_short": selected.get("broker_title_short"),
                "selected_by_user_id": int(user_id),
                "selected_at": ctrader_utc_now().isoformat(),
            }
            current_auth.update({
                "status": "ACTIVE",
                "selected_account_id": selected["account_id"],
                "selected_at": ctrader_utc_now().isoformat(),
            })
            updated["ctrader_oauth_authorization"] = current_auth
            return updated, {"selected": True}

        updated_connection, _ = self.persistence.transform_configuration_for_workspace(
            workspace_id=int(workspace_id), connection_id=str(connection_id), transform=transform
        )
        updated_connection.status = ConnectionStatus.DISCONNECTED
        updated_connection.health = ConnectionHealth.UNKNOWN
        updated_connection.connected = False
        updated_connection.verified = False
        updated_connection.updated_at = ctrader_utc_now().replace(tzinfo=None)
        self.persistence.update(updated_connection)
        # Remove any stale unselected runtime so the next hydration sees the
        # newly selected ctidTraderAccountId. Do not suppress unregister errors.
        try:
            self.registry.unregister(str(connection_id))
        except KeyError:
            pass
        self._load_workspace_connections(int(workspace_id), connect=False)
        return {
            "status": "ACTIVE",
            "connection_id": str(connection_id),
            "account_id": selected["account_id"],
            "environment": selected["environment"],
            "trader_login": selected.get("trader_login"),
            "broker_title_short": selected.get("broker_title_short"),
        }

    def set_ctrader_oauth_tokens(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        access_token: str,
        refresh_token: str,
        expires_in: int = DEFAULT_EXPIRES_IN_SECONDS,
        user_id: int | None = None,
    ) -> ProviderConnection:
        """Bootstrap/replace a cTrader token pair through the existing verify route.

        Only a verified, workspace-scoped Provider Connection may be changed.
        The token pair is encrypted before persistence and never returned.
        """
        connection = self.persistence.get(str(connection_id), workspace_id=int(workspace_id))
        if connection is None or int(connection.workspace_id) != int(workspace_id):
            raise KeyError("Provider connection was not found in the requested workspace.")
        if not self._is_ctrader_provider(connection.provider):
            raise ValueError("OAuth token bootstrap is supported only for cTrader connections.")
        key = self._ctrader_token_encryption_key()
        envelope = seal_ctrader_token_bundle(
            encryption_key=key,
            workspace_id=int(workspace_id),
            connection_id=str(connection_id),
            access_token=str(access_token),
            refresh_token=str(refresh_token),
            expires_in=int(expires_in),
            now=ctrader_utc_now(),
            status="ACTIVE",
        )

        def transform(configuration: dict[str, Any]):
            updated = dict(configuration or {})
            authorization = dict(updated.get("ctrader_oauth_authorization") or {})
            existing_owner = authorization.get("authorized_by_user_id") or authorization.get("initiated_by_user_id") or authorization.get("connection_created_by_user_id")
            if user_id is None:
                # Backward compatibility for unowned legacy connections that are
                # migrated by trusted internal lifecycle code. The authenticated
                # API route always supplies current_user.id. Never allow an
                # ownerless call to mutate an existing member-owned or otherwise
                # initialized multi-tenant OAuth authorization record.
                if authorization or existing_owner not in (None, ""):
                    raise PermissionError("An authenticated workspace member is required for this cTrader authorization.")
            elif existing_owner not in (None, "") and int(existing_owner) != int(user_id):
                raise PermissionError("Only the member who owns this cTrader authorization may replace its token pair.")
            if updated.get("credential_reference"):
                # A reference-only connection stays reference-only. Refuse a
                # mixed reference + inline record instead of silently deleting
                # either credential source during bootstrap.
                inline = updated.get("credentials")
                if isinstance(inline, Mapping) and inline:
                    raise CTraderTokenLifecycleError(
                        "The cTrader connection has both a credential reference and inline credentials. Reconcile the connection configuration before token bootstrap."
                    )
                self._store_ctrader_safe_credential_source(updated, {})
            else:
                resolved = resolve_connection_credentials(updated)
                # Preserve safe account metadata while removing any stale
                # inline token aliases and app credentials.
                self._store_ctrader_safe_credential_source(updated, resolved)
            updated[CTRADER_OAUTH_VAULT_KEY] = envelope
            selected = updated.get("ctrader_account")
            selected_id = (
                (selected.get("ctid_trader_account_id") or selected.get("account_id"))
                if isinstance(selected, Mapping) else None
            ) or updated.get("ctid_trader_account_id") or updated.get("account_id")
            if user_id is not None:
                authorization.update({
                    "status": "ACTIVE" if selected_id else "ACCOUNT_SELECTION_REQUIRED",
                    "authorized_by_user_id": int(user_id),
                    "scope": "accounts",
                    "authorized_at": ctrader_utc_now().isoformat(),
                })
                if selected_id:
                    authorization["selected_account_id"] = str(selected_id)
                updated["ctrader_oauth_authorization"] = authorization
            return updated, {"updated": True}

        updated_connection, _ = self.persistence.transform_configuration_for_workspace(
            workspace_id=int(workspace_id),
            connection_id=str(connection_id),
            transform=transform,
        )
        return updated_connection

    @staticmethod
    def _selected_ctrader_account_id(configuration: Mapping[str, Any]) -> str | None:
        """Resolve selected cTrader ID, including enrollment's encrypted identity.

        Enrollment V2 deliberately omits the raw cTrader account ID from the
        customer-visible projection and stores it in ciphertext. The
        verification/token guard runs before runtime hydration, so it must
        decrypt that server-side identity instead of treating the safe
        projection as an unselected account.
        """
        selected = configuration.get("ctrader_account")
        selected_id = (
            (selected.get("ctid_trader_account_id") or selected.get("account_id"))
            if isinstance(selected, Mapping) else None
        ) or configuration.get("ctid_trader_account_id") or configuration.get("account_id")

        credentials = configuration.get("credentials")
        if not selected_id and isinstance(credentials, Mapping):
            selected_id = (
                credentials.get("ctid_trader_account_id")
                or credentials.get("ctidTraderAccountId")
                or credentials.get("account_id")
            )

        if not selected_id and configuration.get("credential_reference"):
            try:
                referenced_credentials = resolve_connection_credentials(configuration)
                selected_id = (
                    referenced_credentials.get("ctid_trader_account_id")
                    or referenced_credentials.get("ctidTraderAccountId")
                    or referenced_credentials.get("account_id")
                )
            except CredentialReferenceError:
                selected_id = None

        if not selected_id:
            encrypted_identity = configuration.get("ctrader_account_identity_ciphertext")
            if encrypted_identity:
                try:
                    selected_id = open_provider_account_identity(str(encrypted_identity))
                except CredentialReferenceError:
                    selected_id = None

        normalized = str(selected_id).strip() if selected_id not in (None, "") else ""
        return normalized or None

    def _ensure_ctrader_oauth_fresh(
        self,
        connection: ProviderConnection,
        *,
        force_refresh: bool = False,
        require_selected_account: bool = False,
    ) -> tuple[ProviderConnection, dict[str, str], bool]:
        """Load or rotate a cTrader token bundle under a workspace row lock.

        The persistence callback holds a SELECT FOR UPDATE lock while the
        provider's single-use refresh token is exchanged and both replacement
        tokens are committed together. RLS remains enabled and the query is
        additionally filtered by workspace_id and connection_id.

        Legacy token maintenance defaults to not requiring a modern selected
        account record so pre-OAuth credentials can be safely migrated. Every
        operational runtime/reporting consumer must explicitly set
        require_selected_account=True. The account-discovery flow explicitly
        leaves it False because selection has not happened yet.
        """
        if not self._is_ctrader_provider(connection.provider):
            raise ValueError("cTrader OAuth lifecycle called for a non-cTrader connection.")
        configuration = connection.configuration or {}
        authorization = configuration.get("ctrader_oauth_authorization") or {}
        authorization_status = str(authorization.get("status") or "").strip().upper()
        if authorization_status and authorization_status not in {"ACTIVE", "ACCOUNT_SELECTION_REQUIRED"}:
            raise CTraderReauthorizationRequired(
                "The cTrader authorization is not active. Complete customer authorization again before using this connection."
            )
        if require_selected_account:
            selected_id = self._selected_ctrader_account_id(configuration)
            if not selected_id or authorization_status == "ACCOUNT_SELECTION_REQUIRED":
                raise CTraderReauthorizationRequired(
                    "Select an authorized cTrader trading account before verification or synchronization."
                )
        key = self._ctrader_token_encryption_key()
        if not key:
            raise CTraderTokenLifecycleError(
                "CTRADER_TOKEN_ENCRYPTION_KEY must be configured before cTrader token refresh or migration."
            )
        client_id, client_secret = self._ctrader_application_credentials()
        if not client_id or not client_secret:
            raise CTraderTokenLifecycleError(
                "cTrader application credentials are not configured on the backend."
            )

        rotation_succeeded = False

        def transform(configuration: dict[str, Any]):
            nonlocal rotation_succeeded
            updated = dict(configuration or {})
            latest_authorization = updated.get("ctrader_oauth_authorization") or {}
            latest_status = str(latest_authorization.get("status") or "").strip().upper()
            if latest_status and latest_status not in {"ACTIVE", "ACCOUNT_SELECTION_REQUIRED"}:
                return updated, {"error": "reauthorization", "message": "The cTrader authorization is no longer active."}
            if require_selected_account:
                latest_selected_id = self._selected_ctrader_account_id(updated)
                if not latest_selected_id or latest_status == "ACCOUNT_SELECTION_REQUIRED":
                    return updated, {"error": "reauthorization", "message": "Select an authorized cTrader trading account before using this connection."}
            envelope = updated.get(CTRADER_OAUTH_VAULT_KEY)
            resolved: dict[str, Any] = {}
            if not isinstance(envelope, dict):
                try:
                    resolved = resolve_connection_credentials(updated)
                except CredentialReferenceError as exc:
                    return updated, {"error": "configuration", "message": str(exc)}
                access = resolved.get("access_token") or resolved.get("accessToken") or resolved.get("token")
                refresh = resolved.get("refresh_token") or resolved.get("refreshToken")
                if not refresh:
                    # A legacy access-only token cannot refresh itself. Preserve
                    # it as encrypted inactive material when present; if neither
                    # token exists, record the reauthorization state without
                    # manufacturing a placeholder token such as the string None.
                    self._store_ctrader_safe_credential_source(updated, resolved)
                    if access:
                        updated[CTRADER_OAUTH_VAULT_KEY] = seal_legacy_ctrader_access_token(
                            encryption_key=key,
                            workspace_id=int(connection.workspace_id),
                            connection_id=str(connection.id),
                            access_token=str(access),
                            now=ctrader_utc_now(),
                        )
                    else:
                        updated[CTRADER_OAUTH_VAULT_KEY] = {
                            "version": 1,
                            "status": "REAUTHORIZATION_REQUIRED",
                            "ciphertext": None,
                            "expires_at": None,
                            "updated_at": ctrader_utc_now().isoformat(),
                        }
                    return updated, {"error": "reauthorization", "message": "A fresh cTrader access/refresh token pair is required."}
                try:
                    # Existing inline tokens do not carry a trusted expiry field
                    # in the legacy schema. Exchange the old refresh token once
                    # and store only the rotated, encrypted pair.
                    refreshed = refresh_ctrader_token_bundle(
                        client_id=str(client_id),
                        client_secret=str(client_secret),
                        refresh_token=str(refresh),
                    )
                    rotation_succeeded = True
                except CTraderReauthorizationRequired as exc:
                    self._store_ctrader_safe_credential_source(updated, resolved)
                    if access:
                        # Keep the previous access token only as encrypted,
                        # inactive evidence; a rejected refresh token must never
                        # be retried, but the credential itself is not silently
                        # destroyed during the migration.
                        updated[CTRADER_OAUTH_VAULT_KEY] = seal_legacy_ctrader_access_token(
                            encryption_key=key,
                            workspace_id=int(connection.workspace_id),
                            connection_id=str(connection.id),
                            access_token=str(access),
                            now=ctrader_utc_now(),
                        )
                    else:
                        updated[CTRADER_OAUTH_VAULT_KEY] = {
                            "version": 1,
                            "status": "REAUTHORIZATION_REQUIRED",
                            "ciphertext": None,
                            "expires_at": None,
                            "updated_at": ctrader_utc_now().isoformat(),
                        }
                    return updated, {"error": "reauthorization", "message": str(exc)}
                except CTraderTokenRefreshUnavailable as exc:
                    # A rate-limit response is retryable and does not indicate
                    # that the provider consumed the refresh token. Migrate the
                    # legacy pair into the vault when an access token exists;
                    # if only a refresh token exists, leave the config untouched
                    # and retry under the same row lock on the next operation.
                    if access:
                        self._store_ctrader_safe_credential_source(updated, resolved)
                        updated[CTRADER_OAUTH_VAULT_KEY] = seal_ctrader_token_bundle(
                            encryption_key=key,
                            workspace_id=int(connection.workspace_id),
                            connection_id=str(connection.id),
                            access_token=str(access),
                            refresh_token=str(refresh),
                            expires_in=1,
                            now=ctrader_utc_now(),
                        )
                    return updated, {"error": "unavailable", "message": str(exc)}

                self._store_ctrader_safe_credential_source(updated, resolved)
                updated[CTRADER_OAUTH_VAULT_KEY] = seal_ctrader_token_bundle(
                    encryption_key=key,
                    workspace_id=int(connection.workspace_id),
                    connection_id=str(connection.id),
                    access_token=refreshed["access_token"],
                    refresh_token=refreshed["refresh_token"],
                    expires_in=refreshed["expires_in"],
                    now=ctrader_utc_now(),
                )
                bundle = {
                    "access_token": refreshed["access_token"],
                    "refresh_token": refreshed["refresh_token"],
                    "token_expires_at": refreshed["expires_at"],
                }
                return updated, {"bundle": bundle, "rotated": True}

            if str(envelope.get("status", "ACTIVE")).upper() != "ACTIVE":
                return updated, {"error": "reauthorization", "message": "cTrader authorization must be renewed."}

            try:
                bundle = open_ctrader_token_bundle(
                    encryption_key=key,
                    workspace_id=int(connection.workspace_id),
                    connection_id=str(connection.id),
                    envelope=envelope,
                )
            except CTraderTokenLifecycleError as exc:
                return updated, {"error": "configuration", "message": str(exc)}

            # Clean any legacy plaintext token aliases if a mixed record was
            # left by an older or partial integration.
            inline = updated.get("credentials")
            if updated.get("credential_reference"):
                # Never discard an ambiguous inline credential record. The
                # canonical resolver deliberately rejects mixed sources.
                if isinstance(inline, dict) and inline:
                    return updated, {
                        "error": "configuration",
                        "message": "The cTrader connection has both a credential reference and inline credentials. Reconcile the configuration before token rotation.",
                    }
                updated.pop("credentials", None)
            elif isinstance(inline, dict):
                safe_credentials = strip_inline_ctrader_tokens(inline)
                safe_credentials.pop("client_id", None)
                safe_credentials.pop("client_secret", None)
                if safe_credentials != inline:
                    updated["credentials"] = safe_credentials

            expires_at = envelope.get("expires_at")
            if not force_refresh and not token_bundle_due_for_refresh(expires_at):
                return updated, {
                    "bundle": {
                        **bundle,
                        "token_expires_at": str(expires_at),
                    },
                    "rotated": False,
                }

            try:
                refreshed = refresh_ctrader_token_bundle(
                    client_id=str(client_id),
                    client_secret=str(client_secret),
                    refresh_token=bundle["refresh_token"],
                )
                rotation_succeeded = True
            except CTraderReauthorizationRequired as exc:
                envelope = dict(envelope)
                envelope["status"] = "REAUTHORIZATION_REQUIRED"
                envelope["updated_at"] = ctrader_utc_now().isoformat()
                updated[CTRADER_OAUTH_VAULT_KEY] = envelope
                return updated, {"error": "reauthorization", "message": str(exc)}
            except CTraderTokenRefreshUnavailable as exc:
                return updated, {"error": "unavailable", "message": str(exc)}

            updated[CTRADER_OAUTH_VAULT_KEY] = seal_ctrader_token_bundle(
                encryption_key=key,
                workspace_id=int(connection.workspace_id),
                connection_id=str(connection.id),
                access_token=refreshed["access_token"],
                refresh_token=refreshed["refresh_token"],
                expires_in=refreshed["expires_in"],
                now=ctrader_utc_now(),
            )
            return updated, {
                "bundle": {
                    "access_token": refreshed["access_token"],
                    "refresh_token": refreshed["refresh_token"],
                    "token_expires_at": refreshed["expires_at"],
                },
                "rotated": True,
            }

        try:
            updated_connection, result = self.persistence.transform_configuration_for_workspace(
                workspace_id=int(connection.workspace_id),
                connection_id=str(connection.id),
                transform=transform,
            )
        except NotImplementedError as exc:
            raise CTraderTokenLifecycleError(
                "The active Provider Connections persistence backend does not support safe cTrader token rotation."
            ) from exc
        except Exception:
            if rotation_succeeded:
                # Spotware invalidates the previous refresh token as soon as
                # it issues a replacement. If TTL cannot durably commit that
                # pair, fail closed and require a new authorization rather
                # than retrying a possibly consumed refresh token.
                raise CTraderReauthorizationRequired(
                    "cTrader issued a replacement token pair but TTL could not persist it safely. Reauthorize the cTrader account."
                ) from None
            raise CTraderTokenLifecycleError(
                "TTL could not safely access or update the workspace-scoped cTrader credential record. Retry the operation."
            ) from None

        if result.get("error") == "reauthorization":
            raise CTraderReauthorizationRequired(result.get("message") or "Reauthorize the cTrader account.")
        if result.get("error") == "unavailable":
            raise CTraderTokenRefreshUnavailable(result.get("message") or "cTrader token refresh is temporarily unavailable.")
        if result.get("error") == "configuration":
            raise CTraderTokenLifecycleError(result.get("message") or "Stored cTrader tokens are unavailable.")
        bundle = result.get("bundle")
        if not isinstance(bundle, dict):
            raise CTraderTokenLifecycleError("cTrader token lifecycle did not return a valid in-memory token bundle.")
        return updated_connection, bundle, bool(result.get("rotated"))

    @staticmethod
    def _apply_ctrader_tokens_to_runtime(
        runtime: RuntimeConnection,
        connection: ProviderConnection,
        bundle: Mapping[str, Any],
    ) -> None:
        """Update only in-memory cTrader credentials; persisted values stay encrypted."""
        runtime.connection.configuration = dict(connection.configuration or {})
        provider = runtime.provider
        connector = getattr(provider, "connector", None)
        adapter = getattr(connector, "adapter", None)
        if adapter is None:
            return
        client = getattr(adapter, "client", None)
        previous_access_token = getattr(client, "access_token", None) if client is not None else None
        next_access_token = bundle.get("access_token")
        access_token_changed = bool(
            next_access_token and previous_access_token != next_access_token
        )
        for name, value in (
            ("access_token", next_access_token),
            ("refresh_token", bundle.get("refresh_token")),
            ("token_expires_at", bundle.get("token_expires_at")),
        ):
            if value is not None and hasattr(adapter, name):
                setattr(adapter, name, value)
        if client is not None:
            for name, value in (
                ("access_token", next_access_token),
                ("refresh_token", bundle.get("refresh_token")),
                ("token_expires_at", bundle.get("token_expires_at")),
            ):
                if value is not None and hasattr(client, name):
                    setattr(client, name, value)
            if access_token_changed:
                # An already-open cTrader socket remains bound to the prior
                # authorization. Clear only its authorization latch so the
                # provider's next connect() re-runs application/account auth
                # with the replacement access token.
                authorized = getattr(client, "_authorized", None)
                clear = getattr(authorized, "clear", None)
                if callable(clear):
                    clear()

    def _load_connection(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        connect: bool = False,
    ) -> RuntimeConnection:
        """
        Restore one persisted Provider Connection into the
        runtime registry.

        This method is intentionally scoped to a single
        connection so explicit operational actions such as
        synchronization and verification cannot initialize or
        connect unrelated workspace providers.
        """

        persisted_connections = (
            self.persistence.workspace_connections(
                workspace_id,
            )
        )

        connection = next(
            (
                item
                for item in persisted_connections
                if item.id == connection_id
            ),
            None,
        )

        if connection is None:
            raise KeyError(
                f"Provider connection '{connection_id}' "
                f"was not found in workspace {workspace_id}."
            )

        ctrader_bundle: dict[str, str] | None = None
        if connect and self._is_ctrader_provider(connection.provider):
            connection, ctrader_bundle, _token_rotated = self._ensure_ctrader_oauth_fresh(
                connection, require_selected_account=True
            )

        # Backfill/retry PSC after a previously transient association failure.
        self._repair_provider_source_context_if_missing(connection)

        if self.registry.exists(
            connection_id,
        ):
            runtime = self.registry.get(
                connection_id,
            )

            if connect:
                if ctrader_bundle is not None and self._is_ctrader_provider(connection.provider):
                    self._apply_ctrader_tokens_to_runtime(runtime, connection, ctrader_bundle)
                provider = runtime.provider

                # Desktop providers expose a direct connected flag.
                if hasattr(
                    provider,
                    "connected",
                ):
                    if not provider.connected:
                        try:
                            provider.connect()
                        except CTraderAuthorizationError:
                            if ctrader_bundle is None or not self._is_ctrader_provider(connection.provider):
                                raise
                            connection, ctrader_bundle, _ = self._ensure_ctrader_oauth_fresh(
                                connection,
                                force_refresh=True,
                                require_selected_account=True,
                            )
                            self._apply_ctrader_tokens_to_runtime(runtime, connection, ctrader_bundle)
                            provider.connect()

                # Gateway providers expose connection state through their
                # connector/adapter lifecycle rather than `provider.connected`.
                elif hasattr(provider, "is_connected"):
                    connection_probe = getattr(provider, "is_connected", None)
                    currently_connected = bool(
                        connection_probe() if callable(connection_probe) else connection_probe
                    )
                    if not currently_connected:
                        try:
                            provider.connect()
                        except Exception:
                            # Do not keep a stale green Provider Connection
                            # when a remote desktop session has expired.
                            connection.connected = False
                            connection.status = ConnectionStatus.FAILED
                            connection.health = ConnectionHealth.ERROR
                            connection.updated_at = datetime.utcnow()
                            try:
                                self.persistence.update(connection)
                                runtime.connection = connection
                            except Exception:
                                _LOGGER.exception(
                                    "Failed to persist disconnected desktop Provider Connection state: connection_id=%s",
                                    connection.id,
                                )
                            raise

                elif hasattr(
                    provider,
                    "state",
                ):
                    state = getattr(
                        provider,
                        "state",
                        None,
                    )

                    state_value = getattr(
                        state,
                        "value",
                        state,
                    )

                    if state_value != "connected":
                        provider.connect()

                else:
                    # Last-resort lifecycle invocation for providers which
                    # deliberately do not expose a connection-state property.
                    provider.connect()

            return runtime

        if self._is_ctrader_provider(connection.provider):
            runtime = self._hydrate_runtime_connection(connection, connect=False)
            if connect:
                try:
                    runtime.provider.connect()
                except CTraderAuthorizationError:
                    if ctrader_bundle is None:
                        raise
                    connection, ctrader_bundle, _ = self._ensure_ctrader_oauth_fresh(
                        connection,
                        force_refresh=True,
                        require_selected_account=True,
                    )
                    self._apply_ctrader_tokens_to_runtime(runtime, connection, ctrader_bundle)
                    runtime.provider.connect()
        else:
            runtime = self._hydrate_runtime_connection(
                connection,
                connect=connect,
            )

        self.registry.register(
            runtime,
        )

        return runtime


    # ============================================================
    # Engine Resolution
    # ============================================================

    def _desktop_engine(self):
        """
        Return the canonical Desktop Trading Engine.
        """

        return self.desktop_engine

    def _gateway_engine(self):
        """
        Return the canonical Gateway Engine boundary.

        Gateway provider lifecycle is currently composed per Provider
        Connection through GatewayConnector. No separate global Gateway
        Engine singleton is required at this application-service layer.
        """
        return self.gateway_engine

    # ============================================================
    # Engine Lifecycle
    # ============================================================

    def _ensure_desktop_engine_running(self) -> None:
        """
        Ensure the Desktop Trading Engine has been initialized
        and started before orchestration begins.
        """

        engine = self._desktop_engine()

        if not engine.is_initialized:

            engine.initialize()

        if not engine.is_running:

            engine.start()

    def _desktop_runtime(self) -> EngineRuntime:
        """
        Return the current Desktop Trading Engine runtime state.
        """

        engine = self._desktop_engine()

        return EngineRuntime(

            initialized=engine.is_initialized,

            running=engine.is_running,

            healthy=engine.health().get(
                "healthy",
                False,
            ),

            statistics=engine.statistics(),

        )

    def _gateway_runtime(
        self,
        *,
        adapter,
        connector=None,
    ) -> EngineRuntime:
        """
        Build Gateway runtime information from the live Gateway adapter
        and optional connector.

        This intentionally avoids Desktop Engine state.
        """

        connected = bool(
            getattr(
                adapter,
                "is_connected",
                False,
            )
        )

        state = getattr(
            getattr(adapter, "state", None),
            "value",
            getattr(
                adapter,
                "state",
                "unknown",
            ),
        )

        return EngineRuntime(
            initialized=bool(
                getattr(
                    adapter,
                    "initialized",
                    True,
                )
            ),
            running=connected,
            healthy=connected,
            statistics={
                "state": state,
                "connected": connected,
                "provider": getattr(
                    adapter,
                    "provider_name",
                    "unknown",
                ),
                "gateway_type": getattr(
                    getattr(
                        adapter,
                        "gateway_type",
                        None,
                    ),
                    "value",
                    None,
                ),
                "provider_version": getattr(
                    adapter,
                    "provider_version",
                    None,
                ),
                "connector": (
                    connector.__class__.__name__
                    if connector is not None
                    else None
                ),
            },
        )

    # ============================================================
    # Runtime Builders
    # ============================================================

    def _connection_overview(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
    ) -> ConnectionOverview:
        """
        Build the canonical connection overview returned
        to the frontend.
        """

        return ConnectionOverview(

            workspace_id=workspace_id,

            provider=provider,

            connection_name=connection_name,

            environment=environment,

            synchronization_profile=synchronization_profile,

            verification_status="pending",

            connection_status=("waiting_for_bridge" if provider.strip().lower() in {"metatrader 4", "mt4"} else "connecting"),

            evidence_categories=evidence_categories,

        )

    def _provider_discovery(
        self,
        *,
        provider: str,
        evidence_categories: list[str],
    ) -> ProviderDiscovery:
        """
        Build the provider discovery model.

        Actual provider metadata will be populated by the
        Desktop Trading Engine once synchronization completes.
        """

        engine = self._desktop_engine()

        runtime = engine.statistics()

        health = engine.health()

        return ProviderDiscovery(

            provider=provider,

            provider_registered=engine.has_provider(
                provider,
            ),

            engine_version=engine.version,

            engine_running=runtime["running"],

            engine_initialized=runtime["initialized"],

            provider_version=None,

            broker_name=None,

            terminal_company=None,

            terminal_version=None,

            terminal_build=None,

            terminal_architecture=None,

            terminal_path=None,

            account_number=None,

            server=None,

            supported_evidence=evidence_categories,

            healthy=health["healthy"],

        )

    def _synchronization_overview(
        self,
        *,
        evidence_categories: list[str],
    ) -> SynchronizationOverview:
        """
        Build the synchronization overview.

        Actual synchronization statistics will be supplied
        by the acquisition engine.
        """

        engine = self._desktop_engine()

        runtime = engine.statistics()

        health = engine.health()

        return SynchronizationOverview(

            engine="Desktop Trading Engine",

            initialized=runtime["initialized"],

            running=runtime["running"],

            healthy=health["healthy"],

            synchronization_profile=(
                self._default_synchronization_profile()
            ),

            synchronization_state=(
                "running"
                if runtime["running"]
                else "stopped"
            ),

            synchronized_categories=evidence_categories,

            evidence_packages=0,

            synchronized_at=None,

        )

    # ============================================================
    # Response Builders
    # ============================================================

    def _desktop_response(
        self,
        *,
        success: bool,
        message: str,
        connection: ConnectionOverview,
        discovery: ProviderDiscovery,
        synchronization: SynchronizationOverview,
    ) -> DesktopConnectionResponse:
        """
        Build the canonical Desktop Connection response.
        """

        return DesktopConnectionResponse(

            success=success,

            message=message,

            connection=connection,

            discovery=discovery,

            synchronization=synchronization,

            runtime=self._desktop_runtime(),

        )


    # --------------------------------------------------------
    # Overview
    # --------------------------------------------------------

    def overview(
        self,
        workspace_id: int,
        *,
        connections: list[dict[str, Any]] | None = None,
    ) -> ProviderConnectionsOverview:
        """
        Return the institutional Provider Connections overview.

        This aggregates the current acquisition engines while
        remaining completely independent from provider-specific
        implementations.
        """

        if connections is None:
            self._load_workspace_connections(workspace_id)
            connection_rows = connections_for_workspace(
                self.registry.connections(),
                workspace_id,
            )
        else:
            connection_rows = connections

        def connection_value(item: Any, name: str) -> Any:
            value = item.get(name) if isinstance(item, Mapping) else getattr(item, name, None)
            return getattr(value, "value", value)

        connections = connection_rows
        desktop_runtime = self._desktop_runtime()
        desktop_statistics = desktop_runtime.statistics

        desktop_connections = [
            c
            for c in connections
            if connection_value(c, "engine") == "desktop_trading_engine"
        ]

        configured_connections = len(desktop_connections)

        active_connections = sum(
            bool(connection_value(c, "connected"))
            for c in desktop_connections
        )

        healthy_connections = sum(
            str(connection_value(c, "health") or "").lower() == "healthy"
            for c in desktop_connections
        )

        synchronizing_connections = sum(
            str(connection_value(c, "status") or "").lower() == "synchronizing"
            for c in desktop_connections
        )

        desktop_supported = int(
            desktop_statistics.get(
                "providers",
                0,
            )
        )

        desktop_engine = EngineOverview(

            name="desktop",

            display_name="Desktop Trading Engine",

            supported_providers=desktop_supported,

            configured_connections=configured_connections,

            active_connections=active_connections,

            synchronizing_connections=synchronizing_connections,

            healthy_connections=healthy_connections,

            initialized=desktop_runtime.initialized,

            running=desktop_runtime.running,

            healthy=desktop_runtime.healthy,

        )

        gateway_connections = [
            c
            for c in connections
            if connection_value(c, "engine") == "gateway_trading_engine"
        ]

        gateway_configured_connections = len(
            gateway_connections
        )

        gateway_active_connections = sum(
            bool(connection_value(c, "connected"))
            for c in gateway_connections
        )

        gateway_healthy_connections = sum(
            str(connection_value(c, "health") or "").lower() == "healthy"
            for c in gateway_connections
        )

        gateway_synchronizing_connections = sum(
            str(connection_value(c, "status") or "").lower() == "synchronizing"
            for c in gateway_connections
        )

        gateway_engine = EngineOverview(
            name="gateway",
            display_name="Gateway Trading Engine",
            # Runtime Gateway adapters currently wired into this application
            # service: IBKR, Binance, TradeStation, Bybit, Kraken.
            supported_providers=5,
            configured_connections=(
                gateway_configured_connections
            ),
            active_connections=(
                gateway_active_connections
            ),
            synchronizing_connections=(
                gateway_synchronizing_connections
            ),
            healthy_connections=(
                gateway_healthy_connections
            ),
            initialized=(
                gateway_configured_connections > 0
            ),
            running=(
                gateway_active_connections > 0
            ),
            healthy=(
                gateway_configured_connections > 0
                and
                gateway_healthy_connections
                == gateway_configured_connections
            ),
        )

        financial_connections = [
            c
            for c in connections
            if connection_value(c, "engine") == "financial_engine"
        ]

        financial_configured_connections = len(
            financial_connections
        )

        financial_active_connections = sum(
            bool(bool(connection_value(c, "connected")))
            for c in financial_connections
        )

        financial_healthy_connections = sum(
            str(connection_value(c, "health") or "").lower() == "healthy"
            for c in financial_connections
        )

        financial_synchronizing_connections = sum(
            str(connection_value(c, "status") or "").lower() == "synchronizing"
            for c in financial_connections
        )

        financial_engine = EngineOverview(

            name="financial",

            display_name="Financial Engine",

            # Current Financial Engine provider implemented in this
            # Provider Connections integration.
            supported_providers=1,

            configured_connections=financial_configured_connections,

            active_connections=financial_active_connections,

            synchronizing_connections=(
                financial_synchronizing_connections
            ),

            healthy_connections=financial_healthy_connections,

            initialized=(
                financial_configured_connections > 0
            ),

            running=(
                financial_active_connections > 0
            ),

            healthy=(
                financial_configured_connections > 0
                and
                financial_healthy_connections
                == financial_configured_connections
            ),

        )

        engines = {

            "desktop": desktop_engine,

            "gateway": gateway_engine,

            "financial": financial_engine,

        }

        latest_successful_sync: tuple[datetime, str] | None = None
        for connection in connections:
            raw_success_count = connection_value(
                connection,
                "successful_synchronizations",
            )
            if isinstance(raw_success_count, bool):
                continue
            try:
                successful_count = int(raw_success_count or 0)
            except (TypeError, ValueError):
                continue
            if successful_count <= 0:
                continue

            raw_timestamp = connection_value(
                connection,
                "last_synchronization",
            )
            if raw_timestamp is None:
                continue
            timestamp_text = (
                raw_timestamp.isoformat()
                if isinstance(raw_timestamp, datetime)
                else str(raw_timestamp).strip()
            )
            if not timestamp_text:
                continue
            try:
                parsed_timestamp = datetime.fromisoformat(
                    timestamp_text.replace("Z", "+00:00"),
                )
            except (TypeError, ValueError, OverflowError):
                continue

            if parsed_timestamp.tzinfo is None:
                parsed_timestamp = parsed_timestamp.replace(tzinfo=timezone.utc)
            else:
                parsed_timestamp = parsed_timestamp.astimezone(timezone.utc)

            if (
                latest_successful_sync is None
                or parsed_timestamp > latest_successful_sync[0]
            ):
                latest_successful_sync = (
                    parsed_timestamp,
                    timestamp_text,
                )

        summary = {

            "supported_providers": (

                desktop_engine.supported_providers
                + gateway_engine.supported_providers
                + financial_engine.supported_providers
            ),

            "configured_connections": (

                desktop_engine.configured_connections
                + gateway_engine.configured_connections
                + financial_engine.configured_connections
            ),

            "verified_connections": sum(
                bool(bool(connection_value(c, "verified")))
                for c in connections
            ),

            "healthy_connections": (

                desktop_engine.healthy_connections
                + gateway_engine.healthy_connections
                + financial_engine.healthy_connections
            ),

            "synchronizing": (

                desktop_engine.synchronizing_connections
                + gateway_engine.synchronizing_connections
                + financial_engine.synchronizing_connections
            ),

            "evidence_packages": 0,

            "last_successful_sync": (
                latest_successful_sync[1]
                if latest_successful_sync is not None
                else None
            ),

        }

        return ProviderConnectionsOverview(

            summary=summary,

            engines=engines,

        )

    # --------------------------------------------------------
    # Engines
    # --------------------------------------------------------

    def engines(
        self,
        workspace_id: int,
        *,
        connections: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Return every acquisition engine currently managed by the
        Provider Connections domain.
        """

        overview = self.overview(workspace_id, connections=connections)

        desktop = overview.engines["desktop"]

        gateway = overview.engines["gateway"]

        financial = overview.engines["financial"]

        return [

            {

                "id": "desktop",

                "name": desktop.display_name,

                "engine": desktop.name,

                "supported_providers": desktop.supported_providers,

                "configured_connections": desktop.configured_connections,

                "active_connections": desktop.active_connections,

                "healthy_connections": desktop.healthy_connections,

                "synchronizing_connections": (
                    desktop.synchronizing_connections
                ),

                "initialized": desktop.initialized,

                "running": desktop.running,

                "healthy": desktop.healthy,

            },

            {

                "id": "gateway",

                "name": gateway.display_name,

                "engine": gateway.name,

                "supported_providers": gateway.supported_providers,

                "configured_connections": gateway.configured_connections,

                "active_connections": gateway.active_connections,

                "healthy_connections": gateway.healthy_connections,

                "synchronizing_connections": (
                    gateway.synchronizing_connections
                ),

                "initialized": gateway.initialized,

                "running": gateway.running,

                "healthy": gateway.healthy,

            },

            {

                "id": "financial",

                "name": financial.display_name,

                "engine": financial.name,

                "supported_providers": (
                    financial.supported_providers
                ),

                "configured_connections": (
                    financial.configured_connections
                ),

                "active_connections": (
                    financial.active_connections
                ),

                "healthy_connections": (
                    financial.healthy_connections
                ),

                "synchronizing_connections": (
                    financial.synchronizing_connections
                ),

                "initialized": financial.initialized,

                "running": financial.running,

                "healthy": financial.healthy,

            },

        ]

    # --------------------------------------------------------
    # Connections
    # --------------------------------------------------------

    def workspace_connection_summary_readonly(
        self,
        workspace_id: int,
        *,
        db: Any,
    ) -> list[dict[str, Any]]:
        """Read connection-state aggregates without lifecycle repair or runtime hydration.

        The supplied request Session retains the caller's verified workspace
        RLS context. Persistence implementations must perform a SELECT-only
        workspace-scoped aggregate and must not open a second database Session.
        """
        if isinstance(workspace_id, bool):
            raise ValueError("workspace_id must be a positive integer.")
        try:
            normalized_workspace_id = int(workspace_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("workspace_id must be a positive integer.") from exc
        if normalized_workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer.")
        reader = getattr(self.persistence, "workspace_connection_summary", None)
        if not callable(reader):
            raise RuntimeError("provider_connection_readonly_summary_unavailable")
        rows = reader(normalized_workspace_id, db=db)
        if not isinstance(rows, list):
            raise TypeError("Provider Connection read-only summary returned an invalid result.")
        return rows

    def workspace_connections_readonly(
        self,
        workspace_id: int,
        *,
        db: Any,
    ) -> list[dict[str, Any]]:
        """Read safe connection display fields without provider hydration or lifecycle repair.

        The supplied request Session carries the authenticated workspace RLS context.
        Credential/configuration documents and provider adapters are not loaded.
        """
        if isinstance(workspace_id, bool):
            raise ValueError("workspace_id must be a positive integer.")
        try:
            normalized_workspace_id = int(workspace_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("workspace_id must be a positive integer.") from exc
        if normalized_workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer.")
        reader = getattr(self.persistence, "workspace_connections_readonly", None)
        if not callable(reader):
            raise RuntimeError("provider_connection_readonly_listing_unavailable")
        rows = reader(normalized_workspace_id, db=db)
        if not isinstance(rows, list):
            raise TypeError("Provider Connection read-only listing returned an invalid result.")
        return rows
    def connections(
        self,
        workspace_id: int,
    ):
        """
        Return all registered Provider Connections.
        """

        self._load_workspace_connections(
            workspace_id,
        )

        return [

            {

                "id": connection.id,

                "workspace_id": connection.workspace_id,

                "provider": connection.provider,

                "connection_name": connection.connection_name,

                "engine": connection.engine,

                "environment": connection.environment.value,

                "status": connection.status.value,

                "health": connection.health.value,

                "connected": connection.connected,

                "verified": connection.verified,
                "provider_source_context_id": connection.configuration.get("provider_source_context_id"),
                "bridge_required": bool(
                    (connection.configuration.get("bridge") or {}).get("mode")
                    in {
                        DesktopConnectionMode.LOCAL_BRIDGE.value,
                        DesktopConnectionMode.PAIRING_AGENT.value,
                        DesktopConnectionMode.NATIVE_CONNECTOR.value,
                    }
                ),
                "bridge_mode": (connection.configuration.get("bridge") or {}).get("mode"),
                "bridge_name": (connection.configuration.get("bridge") or {}).get("name"),
                "bridge_version": (connection.configuration.get("bridge") or {}).get("version"),
                "bridge_pairing_state": (connection.configuration.get("bridge") or {}).get(
                    "pairing_state", BridgePairingState.NOT_APPLICABLE.value
                ),

            }

            for connection in connections_for_workspace(
                self.registry.connections(),
                workspace_id,
            )

        ]

    # --------------------------------------------------------
    # Account Identity Discovery
    # --------------------------------------------------------

    @staticmethod
    def _normalize_discovered_account(value: Any) -> DiscoveredAccountIdentity | None:
        """
        Normalize provider/runtime account representations without retaining
        credentials or provider-private connection data.
        """
        if value is None or callable(value):
            return None

        if isinstance(value, Mapping):
            account_id = (
                value.get("account_id")
                or value.get("AccountID")
                or value.get("account_number")
                or value.get("account")
                or value.get("login")
                or value.get("user")
                or value.get("acctNumber")
            )
            if account_id in (None, ""):
                return None

            observed_at = value.get("observed_at") or datetime.utcnow()
            if not isinstance(observed_at, datetime):
                observed_at = datetime.utcnow()

            return DiscoveredAccountIdentity(
                account_id=str(account_id).strip(),
                account_name=(
                    str(
                        value.get("account_name")
                        or value.get("broker_account_name")
                        or value.get("name")
                    ).strip()
                    if value.get("account_name")
                    or value.get("broker_account_name")
                    or value.get("name")
                    else None
                ),
                account_type=(
                    str(value.get("account_type") or value.get("type")).strip()
                    if value.get("account_type") or value.get("type")
                    else None
                ),
                currency=(
                    str(
                        value.get("currency")
                        or value.get("account_currency")
                        or value.get("currency_code")
                    ).strip()
                    if value.get("currency")
                    or value.get("account_currency")
                    or value.get("currency_code")
                    else None
                ),
                platform=(
                    str(
                        value.get("platform")
                        or value.get("provider_platform")
                        or value.get("system_name")
                    ).strip()
                    if value.get("platform")
                    or value.get("provider_platform")
                    or value.get("system_name")
                    else None
                ),
                source=str(value.get("source") or "runtime_discovery"),
                observed_at=observed_at,
            )

        account_id = (
            getattr(value, "account_id", None)
            or getattr(value, "account_number", None)
            or getattr(value, "account", None)
            or getattr(value, "login", None)
            or getattr(value, "user", None)
        )
        if account_id in (None, ""):
            if isinstance(value, (str, int)):
                account_id = value
            else:
                return None

        observed_at = getattr(value, "observed_at", None)
        if not isinstance(observed_at, datetime):
            observed_at = datetime.utcnow()

        return DiscoveredAccountIdentity(
            account_id=str(account_id).strip(),
            account_name=(
                str(
                    getattr(value, "account_name", None)
                    or getattr(value, "broker_account_name", None)
                    or getattr(value, "name", None)
                ).strip()
                if getattr(value, "account_name", None)
                or getattr(value, "broker_account_name", None)
                or getattr(value, "name", None)
                else None
            ),
            account_type=(
                str(
                    getattr(value, "account_type", None)
                    or getattr(value, "type", None)
                ).strip()
                if getattr(value, "account_type", None)
                or getattr(value, "type", None)
                else None
            ),
            currency=(
                str(
                    getattr(value, "currency", None)
                    or getattr(value, "account_currency", None)
                ).strip()
                if getattr(value, "currency", None)
                or getattr(value, "account_currency", None)
                else None
            ),
            platform=(
                str(
                    getattr(value, "platform", None)
                    or getattr(value, "provider_platform", None)
                    or getattr(value, "system_name", None)
                ).strip()
                if getattr(value, "platform", None)
                or getattr(value, "provider_platform", None)
                or getattr(value, "system_name", None)
                else None
            ),
            source="runtime_discovery",
            observed_at=observed_at,
        )

    @classmethod
    def _collect_discovered_accounts(cls, value: Any) -> list[DiscoveredAccountIdentity]:
        """
        Recursively normalize common provider account containers.
        """
        if value is None or callable(value):
            return []

        if isinstance(value, Mapping):
            nested = []
            for key in (
                "accounts",
                "managed_accounts",
                "available_accounts",
                "provider_accounts",
            ):
                if key in value:
                    nested.extend(cls._collect_discovered_accounts(value.get(key)))

            direct = cls._normalize_discovered_account(value)
            if direct is not None:
                nested.append(direct)
            return nested

        if isinstance(value, (list, tuple, set)):
            result: list[DiscoveredAccountIdentity] = []
            for item in value:
                result.extend(cls._collect_discovered_accounts(item))
            return result

        direct = cls._normalize_discovered_account(value)
        return [direct] if direct is not None else []

    @classmethod
    def _runtime_account_identities(
        cls,
        runtime: RuntimeConnection,
    ) -> list[DiscoveredAccountIdentity]:
        """
        Read account identity from a live runtime that is already hydrated.

        This method never calls connect(), synchronize(), or acquire(). It only
        inspects identities already exposed by the runtime/provider adapters.
        """
        provider = runtime.provider
        holders = [provider]

        connector = getattr(provider, "connector", None)
        adapter = getattr(connector, "adapter", None) if connector is not None else None
        session = getattr(adapter, "session", None) if adapter is not None else None

        holders.extend(
            holder
            for holder in (connector, adapter, session)
            if holder is not None
        )

        result: list[DiscoveredAccountIdentity] = []

        for holder in holders:
            for attr in (
                "managed_accounts",
                "accounts",
                "available_accounts",
                "provider_accounts",
            ):
                try:
                    result.extend(
                        cls._collect_discovered_accounts(
                            getattr(holder, attr, None)
                        )
                    )
                except Exception:
                    continue

        # Desktop verification snapshots expose the canonical provider-native
        # account identifier without requiring evidence synchronization.
        if getattr(provider, "connected", False):
            try:
                snapshot_reader = getattr(
                    getattr(provider, "connector", None),
                    "adapter",
                )
                snapshot_reader = getattr(
                    snapshot_reader,
                    "get_verification_snapshot",
                    None,
                )
                if callable(snapshot_reader):
                    result.extend(
                        cls._collect_discovered_accounts(
                            snapshot_reader()
                        )
                    )
            except Exception:
                pass

        deduped: dict[str, DiscoveredAccountIdentity] = {}
        for account in result:
            account_id = account.account_id.strip()
            if not account_id:
                continue

            current = deduped.get(account_id)
            if current is None:
                deduped[account_id] = account
                continue

            deduped[account_id] = DiscoveredAccountIdentity(
                account_id=account_id,
                account_name=current.account_name or account.account_name,
                account_type=current.account_type or account.account_type,
                currency=current.currency or account.currency,
                platform=current.platform or account.platform,
                source=(
                    current.source
                    if current.source != "runtime_discovery"
                    else account.source
                ),
                observed_at=account.observed_at,
            )

        return list(deduped.values())

    def discover_account_identities(
        self,
        workspace_id: int,
    ) -> list[ConnectionAccountDiscovery]:
        """
        Discover account identities for the workspace without acquiring
        evidence.

        Sources, in order of authority:
          1. already persisted non-secret discovery snapshots
          2. already hydrated/connected Provider Connection runtimes
          3. provider-native verification snapshots where available

        The discovered identities are persisted back to the Provider
        Connection as a safe ``discovered_accounts`` snapshot so subsequent
        topology reconciliation survives process restarts.
        """
        self._load_workspace_connections(
            workspace_id,
            connect=False,
        )

        connections = self.persistence.workspace_connections(workspace_id)
        results: list[ConnectionAccountDiscovery] = []

        for connection in connections:
            now = datetime.utcnow()
            discovered: dict[str, DiscoveredAccountIdentity] = {}

            configuration = dict(connection.configuration or {})
            persisted_records = configuration.get("discovered_accounts")
            if isinstance(persisted_records, (list, tuple)):
                for record in persisted_records:
                    normalized = self._normalize_discovered_account(record)
                    if normalized is not None:
                        normalized.source = "persisted_discovery"
                        discovered[normalized.account_id] = normalized

            # Provider Connections may already hold an explicit account
            # identity from creation/verification. Carry that identity into
            # the discovery contract even when no live runtime is available.
            for container in (
                configuration,
                configuration.get("credentials")
                if isinstance(configuration.get("credentials"), Mapping)
                else {},
            ):
                if not isinstance(container, Mapping):
                    continue
                for key in (
                    "account_id",
                    "account_number",
                    "account",
                    "login",
                    "user",
                ):
                    value = container.get(key)
                    if value in (None, ""):
                        continue
                    normalized = self._normalize_discovered_account(
                        {
                            "account_id": value,
                            "source": "persisted_connection_identity",
                        }
                    )
                    if normalized is not None:
                        discovered.setdefault(
                            normalized.account_id,
                            normalized,
                        )

            if self.registry.exists(connection.id):
                runtime = self.registry.get(connection.id)
                runtime_accounts = self._runtime_account_identities(runtime)
                for account in runtime_accounts:
                    discovered[account.account_id] = account

            safe_snapshot = [
                {
                    "account_id": account.account_id,
                    "account_name": account.account_name,
                    "account_type": account.account_type,
                    "currency": account.currency,
                    "platform": account.platform,
                    "source": account.source,
                    "observed_at": account.observed_at.isoformat(),
                }
                for account in sorted(
                    discovered.values(),
                    key=lambda item: item.account_id,
                )
            ]

            if safe_snapshot != configuration.get("discovered_accounts"):
                configuration["discovered_accounts"] = safe_snapshot
                connection.configuration = configuration
                connection.updated_at = now
                self.persistence.update(connection)

            discovery_state = (
                "DISCOVERED" if discovered else "EMPTY"
            )

            results.append(
                ConnectionAccountDiscovery(
                    workspace_id=int(connection.workspace_id),
                    connection_id=str(connection.id),
                    provider=str(connection.provider),
                    engine=str(connection.engine),
                    environment=str(connection.environment.value),
                    verified=bool(connection.verified),
                    connected=bool(connection.connected),
                    accounts=list(
                        sorted(
                            discovered.values(),
                            key=lambda item: item.account_id,
                        )
                    ),
                    discovery_state=discovery_state,
                )
            )

        return results

    # --------------------------------------------------------
    # Connection Detail
    # --------------------------------------------------------

    def get_connection(
        self,
        workspace_id: int,
        connection_id: str,
        *,
        db: Any | None = None,
    ):
        """
        Return the canonical operational detail for one
        Provider Connection.

        The authoritative lookup is persistence.
        Runtime registry state is not required for detail retrieval.

        Credentials and configuration secrets are intentionally
        excluded from the response.
        """

        request_session_getter = getattr(
            self.persistence,
            "get_for_workspace_readonly_in_session",
            None,
        )
        if db is not None and callable(request_session_getter):
            connection = request_session_getter(
                db,
                workspace_id=int(workspace_id),
                connection_id=str(connection_id),
            )
        else:
            connection = self.persistence.get(
                connection_id,
                workspace_id=int(workspace_id),
            )

        if connection is None:
            raise KeyError(
                f"Provider connection not found: {connection_id}"
            )

        if connection.workspace_id != workspace_id:
            raise KeyError(
                f"Provider connection not found: {connection_id}"
            )

        configuration = connection.configuration if isinstance(connection.configuration, Mapping) else {}
        bridge_configuration = configuration.get("bridge", {}) or {}
        ibkr_bridge_configuration = configuration.get("ibkr_bridge", {}) or {}
        is_ibkr_paired = (
            str(ibkr_bridge_configuration.get("mode") or "").strip().lower() == "paired_https"
            if isinstance(ibkr_bridge_configuration, Mapping) else False
        )
        if is_ibkr_paired:
            bridge_configuration = ibkr_bridge_configuration

        return {
            "id": connection.id,
            "workspace_id": connection.workspace_id,
            "connection_name": connection.connection_name,
            "provider": connection.provider,
            "engine": connection.engine,
            "environment": connection.environment.value,
            "status": connection.status.value,
            "health": connection.health.value,
            "verified": connection.verified,
            "connected": connection.connected,
            "bridge_required": bool(
                is_ibkr_paired
                or bridge_configuration.get("mode") in {
                    DesktopConnectionMode.LOCAL_BRIDGE.value,
                    DesktopConnectionMode.PAIRING_AGENT.value,
                    DesktopConnectionMode.NATIVE_CONNECTOR.value,
                }
            ),
            "bridge_mode": bridge_configuration.get("mode"),
            "bridge_name": bridge_configuration.get("name"),
            "bridge_version": bridge_configuration.get("version"),
            "bridge_pairing_state": bridge_configuration.get(
                "pairing_state", BridgePairingState.NOT_APPLICABLE.value
            ),
            "bridge_download_url": (
                f"/api/workspaces/{int(connection.workspace_id)}/provider-connections/"
                f"{quote(str(connection.id), safe='')}/bridge/download"
                if is_ibkr_paired else None
            ),
            "bridge_endpoint": (
                "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge"
                if is_ibkr_paired else None
            ),
            "bridge_local_port": (
                int(ibkr_bridge_configuration.get("local_port") or 4002)
                if is_ibkr_paired else None
            ),
            "bridge_client_id": (
                int(ibkr_bridge_configuration.get("client_id") or 1)
                if is_ibkr_paired else None
            ),
            "created_at": (
                connection.created_at.isoformat()
                if connection.created_at
                else None
            ),
            "updated_at": (
                connection.updated_at.isoformat()
                if connection.updated_at
                else None
            ),
            "statistics": {
                "synchronization_count":
                    connection.statistics.synchronization_count,
                "successful_synchronizations":
                    connection.statistics.successful_synchronizations,
                "failed_synchronizations":
                    connection.statistics.failed_synchronizations,
                "evidence_packages":
                    connection.statistics.evidence_packages,
                "last_synchronization": (
                    connection.statistics.last_synchronization.isoformat()
                    if connection.statistics.last_synchronization
                    else None
                ),
            },
        }

    # ============================================================
    # Desktop Verification
    # ============================================================

    def verify_desktop_connection(
        self,
        *,
        workspace_id: int,
        connection_id: str,
    ) -> DesktopConnectionVerificationResponse:
        """Execute canonical Desktop verification for one persisted connection."""

        runtime = self._load_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
            connect=True,
        )

        runtime = next(
            (
                item
                for item in self.registry.runtimes()
                if item.id == connection_id
                and item.connection.workspace_id == workspace_id
            ),
            None,
        )
        if runtime is None:
            raise KeyError(f"Provider connection not found: {connection_id}")

        connection = runtime.connection
        if connection.engine != "desktop_trading_engine":
            raise ValueError("Provider connection does not belong to the Desktop Trading Engine.")

        configuration = connection.configuration or {}
        credentials = configuration.get("credentials", {}) or {}
        selected_ctrader_account_id = self._selected_ctrader_account_id(configuration)
        expected_account_id = (
            selected_ctrader_account_id
            or credentials.get("account_id")
            or credentials.get("account")
            or credentials.get("login")
            or credentials.get("account_number")
            or credentials.get("user")
            or configuration.get("ctid_trader_account_id")
            or configuration.get("account_id")
        )
        if expected_account_id is not None:
            expected_account_id = str(expected_account_id)

        expected_server = credentials.get("server") or credentials.get("broker_server")

        result = runtime.provider.verify(
            expected_provider=connection.provider,
            expected_account_id=expected_account_id,
            expected_server=expected_server,
        )

        connection.verified = result.verified
        if result.snapshot is not None:
            connection.connected = bool(result.snapshot.connected)

            # Persist only the provider-native account identity observed during
            # successful verification when the canonical connection does not
            # already carry an explicit account identity.  This does not change
            # the verification gate; the provider-native snapshot has already
            # passed the configured account/server checks above.  Persisting the
            # observed identity lets downstream projections such as Provider
            # Reporting bind to the same canonical account without inventing a
            # second account source.
            observed_account_id = getattr(
                result.snapshot,
                "account_id",
                None,
            )
            if result.verified and observed_account_id not in (None, ""):
                configuration = dict(connection.configuration or {})
                credentials = dict(configuration.get("credentials") or {})
                existing_account_id = (
                    credentials.get("account_id")
                    or credentials.get("account")
                    or credentials.get("login")
                    or credentials.get("account_number")
                    or credentials.get("user")
                    or configuration.get("ctid_trader_account_id")
                    or configuration.get("account_id")
                )
                if existing_account_id in (None, ""):
                    if self._is_ctrader_provider(connection.provider) and configuration.get("credential_reference"):
                        # Keep reference-only credentials reference-only. A
                        # discovered cTrader account ID is non-secret canonical
                        # connection metadata, so store it at the configuration
                        # root instead of introducing mixed reference/inline
                        # credentials that the resolver correctly rejects.
                        configuration["ctid_trader_account_id"] = str(observed_account_id)
                    else:
                        credentials["account_id"] = str(observed_account_id)
                        configuration["credentials"] = credentials
                    connection.configuration = configuration

        bridge = connection.configuration.get("bridge")
        if isinstance(bridge, dict) and bridge.get("pairing_supported"):
            bridge["pairing_state"] = (
                BridgePairingState.PAIRED.value
                if result.verified
                else BridgePairingState.PENDING.value
            )

        if result.verified:
            connection.status = ConnectionStatus.CONNECTED
            connection.health = ConnectionHealth.HEALTHY
        elif connection.connected:
            connection.status = ConnectionStatus.CONNECTING
            connection.health = ConnectionHealth.WARNING
        else:
            connection.status = ConnectionStatus.WAITING_FOR_BRIDGE
            connection.health = ConnectionHealth.UNKNOWN

        connection.updated_at = datetime.utcnow()
        self.persistence.update(connection)

        return DesktopConnectionVerificationResponse(
            provider=result.provider,
            verified=result.verified,
            checks=[
                {
                    "name": check.name,
                    "passed": check.passed,
                    "message": check.message,
                    "observed": check.observed,
                    "expected": check.expected,
                }
                for check in result.checks
            ],
            error=result.error,
            snapshot=result.to_dict().get("snapshot") if result.snapshot is not None else None,
        )

    def _gateway_connection_state(
        self,
        runtime: RuntimeConnection,
    ) -> tuple[bool, str]:
        """
        Resolve Gateway connectivity without assuming a single provider
        implementation shape.

        Gateway adapters may expose connection state as `is_connected`,
        `state`, or through their connector.
        """

        provider = runtime.provider

        is_connected = getattr(
            provider,
            "is_connected",
            None,
        )

        if callable(is_connected):
            try:
                return bool(is_connected()), "connected"
            except TypeError:
                pass

        if is_connected is not None:
            return bool(is_connected), (
                "connected" if bool(is_connected) else "disconnected"
            )

        connector = getattr(
            provider,
            "connector",
            None,
        )

        connector_connected = getattr(
            connector,
            "is_connected",
            None,
        )

        if callable(connector_connected):
            try:
                connected = bool(
                    connector_connected()
                )
                return connected, (
                    "connected"
                    if connected
                    else "disconnected"
                )
            except TypeError:
                pass

        if connector_connected is not None:
            connected = bool(
                connector_connected
            )
            return connected, (
                "connected"
                if connected
                else "disconnected"
            )

        state = getattr(
            provider,
            "state",
            None,
        )

        state_value = getattr(
            state,
            "value",
            state,
        )

        normalized = str(
            state_value
        ).strip().lower()

        if normalized == "connected":
            return True, "connected"

        if normalized in {
            "running",
            "ready",
        }:
            return True, normalized

        return False, normalized or "unknown"

    @staticmethod
    def _gateway_provider_reference(evidence: Any) -> str | None:
        """
        Resolve the provider-native reference already carried by Gateway
        RawEvidence without changing the Gateway/UEA evidence contract.

        Existing Gateway rows created before provider-reference propagation may
        have a durable record with provider_id=None. This helper lets the
        application service repair that presentation identity in-place without
        re-registering evidence or altering evidence hashes.
        """
        custom_fields = getattr(
            evidence,
            "custom_fields",
            None,
        ) or {}

        for key in (
            "provider_reference",
            "native_identifier",
            "gateway_id",
            "session_id",
            "authentication_id",
            "endpoint_id",
            "provider_connection_id",
            "connection_id",
            "account_id",
            "gateway_account_id",
            "instrument_id",
            "market_data_id",
            "quote_id",
        ):
            value = custom_fields.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()

        provider_ids = getattr(
            evidence,
            "provider_ids",
            None,
        )

        if provider_ids is not None:
            for key in (
                "external_id",
                "order_id",
                "execution_id",
                "deal_id",
                "position_id",
                "trade_id",
                "ticket_id",
            ):
                value = getattr(provider_ids, key, None)
                if value is not None and str(value).strip():
                    return str(value).strip()

        return None

    def _repair_gateway_provider_references(
        self,
        raw_evidence: list[Any],
    ) -> dict[str, int]:
        """
        Backfill provider-native references on durable V2 Gateway records.

        This is deliberately idempotent and only changes records whose
        provider_id/provider_reference is missing. It does not create a second
        registry record, change the evidence hash, or alter canonical payloads.
        """
        from app.services.evidence_registry_v2.persistence.database import (
            database_evidence_registry_persistence,
        )

        repaired = 0
        skipped = 0

        for evidence in raw_evidence:
            evidence_hash = getattr(
                evidence,
                "evidence_hash",
                None,
            )
            evidence_metadata = getattr(evidence, "metadata", None)
            workspace_metadata = getattr(evidence_metadata, "workspace", None)
            evidence_workspace_id = getattr(workspace_metadata, "workspace_id", None)
            provider_reference = (
                self._gateway_provider_reference(
                    evidence,
                )
            )

            if not evidence_hash or evidence_workspace_id is None or not provider_reference:
                skipped += 1
                continue

            record = (
                database_evidence_registry_persistence
                .get_by_evidence_hash(
                    str(evidence_hash).strip(),
                    workspace_id=int(evidence_workspace_id),
                )
            )

            if record is None:
                skipped += 1
                continue

            current_provider_id = (
                str(record.provider_id).strip()
                if record.provider_id is not None
                else ""
            )
            metadata = dict(
                record.metadata or {}
            )
            current_metadata_reference = (
                str(
                    metadata.get(
                        "provider_reference",
                        "",
                    )
                ).strip()
            )

            changed = False

            if not current_provider_id:
                record.provider_id = provider_reference
                changed = True

            if not current_metadata_reference:
                metadata["provider_reference"] = provider_reference
                metadata["native_identifier"] = provider_reference
                metadata["provider_reference_type"] = (
                    getattr(
                        evidence,
                        "evidence_type",
                        None,
                    ).value
                    if hasattr(
                        getattr(
                            evidence,
                            "evidence_type",
                            None,
                        ),
                        "value",
                    )
                    else str(
                        getattr(
                            evidence,
                            "evidence_type",
                            "",
                        )
                    )
                )
                record.metadata = metadata
                changed = True

            if changed:
                database_evidence_registry_persistence.update(
                    record,
                )
                repaired += 1

        return {
            "repaired": repaired,
            "skipped": skipped,
        }

    def _synchronize_gateway_package(
        self,
        *,
        connection: ProviderConnection,
        package: Any,
    ) -> dict[str, Any]:
        """
        Route a canonical GatewayEvidencePackage through the single
        broker-neutral evidence path.

        Gateway-specific acquisition ends at GatewayEvidencePackage.
        Durable evidence registration belongs to the UEA and is therefore
        performed here rather than inside the Gateway adapter.
        """

        raw_evidence = (
            self.gateway_raw_evidence_adapter.adapt(
                package,
                workspace_id=connection.workspace_id,
                provider_source_context_id=connection.configuration.get("provider_source_context_id"),
            )
        )

        # Provider-native references are expected to arrive with RawEvidence
        # and be persisted by the canonical UEA path. Do not traverse the
        # durable V2 registry here before synchronization: that creates an
        # N+1 database lookup/update path on every Gateway synchronization and
        # can turn an otherwise valid acquisition into a hard database failure.
        #
        # Historical provider-reference repair remains available through the
        # dedicated repair helper, but it is intentionally not part of the
        # hot synchronization path.
        provider_reference_repair = {
            "repaired": 0,
            "skipped": len(raw_evidence),
            "deferred": True,
            "reason": (
                "historical provider-reference repair is not part "
                "of hot synchronization"
            ),
        }

        uea_result = (
            self.gateway_uea.synchronize_batch(
                raw_evidence,
            )
        )

        registered = int(
            getattr(
                uea_result.metrics,
                "registered",
                0,
            )
        )

        published = int(
            getattr(
                uea_result.metrics,
                "published",
                0,
            )
        )

        failed = int(
            getattr(
                uea_result.metrics,
                "failed",
                0,
            )
        )

        duplicate_count = int(
            getattr(
                uea_result.metrics,
                "duplicates",
                0,
            )
        )

        successful = bool(
            getattr(
                package,
                "successful",
                False,
            )
            and not uea_result.errors
        )

        return {
            "raw_evidence_count": len(
                raw_evidence
            ),
            "uea_synchronization_id": (
                getattr(
                    uea_result,
                    "synchronization_id",
                    None,
                )
            ),
            "uea_status": (
                getattr(
                    getattr(
                        uea_result,
                        "status",
                        None,
                    ),
                    "value",
                    getattr(
                        uea_result,
                        "status",
                        None,
                    ),
                )
            ),
            "registered": registered,
            "published": published,
            "failed": failed,
            "duplicates": duplicate_count,
            "provider_reference_repair": provider_reference_repair,
            "errors": [
                {
                    "stage": error.stage,
                    "error": error.error,
                    "evidence_hash": error.evidence_hash,
                    "provider_name": error.provider_name,
                    "broker_account_id": (
                        error.broker_account_id
                    ),
                }
                for error in (
                    getattr(
                        uea_result,
                        "errors",
                        [],
                    )
                    or []
                )
            ],
            "successful": successful,
        }

    def verify_gateway_connection(
        self,
        *,
        workspace_id: int,
        connection_id: str,
    ) -> dict[str, Any]:
        """Verify a persisted Gateway provider by opening its real runtime session.

        Verification is a connectivity/authentication operation. It deliberately
        does not acquire or synchronize evidence; that remains the responsibility
        of the separately gated synchronize_connection() operation.
        """
        runtime = self._load_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
            connect=True,
        )
        provider = runtime.provider
        connection = runtime.connection
        connected, connectivity_state = self._gateway_connection_state(runtime)

        adapter = getattr(getattr(provider, "connector", None), "adapter", None)
        provider_name = str(
            getattr(adapter, "provider_name", None)
            or getattr(provider, "provider_name", None)
            or connection.provider
        )
        gateway_type = getattr(adapter, "gateway_type", None) or getattr(provider, "gateway_type", None)
        gateway_type_value = getattr(gateway_type, "value", gateway_type)

        provider_key = str(connection.provider or provider_name).strip().lower().replace("-", "_")
        adapter_provider_key = str(getattr(adapter, "provider_name", "") or "").strip().lower().replace("-", "_")
        is_ibkr_gateway = (
            provider_key in {
                "interactive_brokers", "interactive brokers", "interactive brokers desktop",
                "ibkr", "ibkr desktop", "ibkr gateway", "ibkr_gateway",
                "interactive brokers gateway", "interactive_brokers_gateway",
                "tws", "trader workstation", "trader workstation (tws)",
            }
            or adapter_provider_key in {"interactive_brokers", "ibkr", "interactive_brokers_gateway"}
            or str(gateway_type_value or "").strip().lower() == "ibkr_gateway"
        )
        account_ids = []
        verification_error = None

        # A socket handshake alone does not prove the broker account scope.
        # Require IBKR's provider-native managedAccounts callback.
        if connected and is_ibkr_gateway:
            discover_accounts = getattr(adapter, "discover_accounts", None)
            if not callable(discover_accounts):
                verification_error = "IBKR Gateway adapter does not expose managed-account discovery."
            else:
                try:
                    account_ids = list(discover_accounts() or [])
                    if not account_ids:
                        verification_error = "IBKR Gateway returned no managed accounts."
                except Exception as exc:
                    verification_error = str(exc).strip() or type(exc).__name__
            if verification_error:
                try:
                    disconnect = getattr(provider, "disconnect", None)
                    if callable(disconnect):
                        disconnect()
                except Exception:
                    _LOGGER.warning("IBKR Gateway cleanup after failed account verification failed", exc_info=True)
                connected = False

        # Most provider adapters authenticate during connect(). Generic gRPC
        # channels only prove transport/TLS reachability unless the remote
        # service exposes an application-level health RPC.
        verification_scope = (
            "provider_account_discovery"
            if is_ibkr_gateway
            else "transport_only"
            if str(connection.provider).strip().lower() in {"grpc", "grpc services"}
            else "provider_connection"
        )
        verified = bool(
            connected
            and verification_scope != "transport_only"
            and (not is_ibkr_gateway or account_ids)
        )

        connection.connected = bool(connected)
        connection.verified = verified
        connection.updated_at = datetime.utcnow()
        if connected:
            connection.status = ConnectionStatus.CONNECTED
            connection.health = (
                ConnectionHealth.HEALTHY if verified else ConnectionHealth.WARNING
            )
        else:
            connection.status = ConnectionStatus.DISCONNECTED
            connection.health = ConnectionHealth.ERROR

        self._persist_gateway_runtime_credentials(
            connection,
            provider,
            self.persistence,
        )
        self.persistence.update(connection)

        try:
            health = provider.health() if hasattr(provider, "health") else None
        except Exception:
            health = None
        try:
            diagnostics = provider.diagnostics() if hasattr(provider, "diagnostics") else None
        except Exception:
            diagnostics = None

        return {
            "connection_id": connection_id,
            "workspace_id": workspace_id,
            "provider": provider_name,
            "provider_version": getattr(adapter, "provider_version", None),
            "gateway_type": gateway_type_value,
            "successful": bool(verified),
            "verified": verified,
            "account_ids": account_ids,
            "account_count": len(account_ids),
            "verification_error": verification_error,
            "connected": bool(connected),
            "status": connection.status.value,
            "health_state": connection.health.value,
            "connectivity_state": connectivity_state,
            "verification_scope": verification_scope,
            "evidence_acquired": False,
            "evidence_count": 0,
            "synchronization_performed": False,
            "health": health,
            "diagnostics": diagnostics,
            "message": (
                "IBKR Gateway connection and managed-account discovery verified."
                if verified and is_ibkr_gateway
                else "Gateway provider connection established."
                if verified
                else (
                    f"IBKR Gateway verification failed: {verification_error}"
                    if is_ibkr_gateway and verification_error
                    else (
                        "Gateway transport is reachable, but application-level "
                        "provider verification is not implemented for this protocol."
                        if connected
                        else "Gateway provider connection could not be established."
                    )
                )
            ),
        }


    def activity(
        self,
        workspace_id: int,
    ) -> dict[str, int]:
        """Return activity counts for one workspace only.

        Registry-wide aggregate statistics are intentionally not used here:
        the in-process registry contains connections belonging to multiple
        workspaces.
        """
        self._load_workspace_connections(workspace_id)
        connections = connections_for_workspace(
            self.registry.connections(),
            workspace_id,
        )

        return {
            "total": len(connections),
            "connected": sum(bool(connection.connected) for connection in connections),
            "disconnected": sum(not bool(connection.connected) for connection in connections),
            "failed": sum(
                getattr(connection.status, "value", connection.status) == ConnectionStatus.FAILED.value
                for connection in connections
            ),
            "synchronizing": sum(
                getattr(connection.status, "value", connection.status) == ConnectionStatus.SYNCHRONIZING.value
                for connection in connections
            ),
        }

    # ============================================================
    # Shared Builders
    # ============================================================

    def _default_synchronization_profile(
        self,
    ) -> str:
        """
        Return the canonical synchronization profile.

        Until workspace-level synchronization policies are
        introduced, every Provider Connection uses the
        Institutional profile.
        """

        return "institutional"

    def _supported_evidence_categories(
        self,
        provider: str,
    ) -> list[str]:
        """
        Return the canonical evidence categories supported by
        the selected provider.

        Later this will be resolved directly from the Desktop
        Trading Engine provider registry.
        """

        return [

            "trades",

            "orders",

            "deals",

            "positions",

            "account",

            "balance",

            "equity",

            "margin",

            "history",

            "terminal",

            "broker",

            "symbols",

            "execution",

            "sessions",

        ]

    def _runtime_statistics(
        self,
    ) -> dict[str, Any]:
        """
        Convenience wrapper used by orchestration methods.
        """

        self._ensure_desktop_engine_running()

        return self.desktop_engine.statistics()

    def _build_desktop_provider(
        self,
        *,
        workspace_id: int,
        provider: str,
        environment: str,
        credentials: dict[str, Any],
        require_runtime: bool = True,
    ):
        """
        Compose the canonical Desktop Evidence Provider.

        This method performs composition only.

        It intentionally does NOT:

            • synchronize
            • acquire evidence
            • verify evidence
        """

        #
        # Resolve the adapter.
        #

        adapter = self._resolve_desktop_adapter(
            provider=provider,
            environment=environment,
            credentials=credentials,
            require_runtime=require_runtime,
        )

        #
        # Resolve the translator.
        #

        translator = self._resolve_desktop_translator(

            provider=provider,

        )

        #
        # Connector configuration.
        #

        configuration = self._build_connector_configuration(

            workspace_id=workspace_id,

            provider=provider,

            environment=environment,

        )

        #
        # Connector.
        #

        connector = DesktopConnector(

            adapter=adapter,

            translator=translator,

            configuration=configuration,

        )

        #
        # Canonical Provider.
        #

        return DesktopEvidenceProvider(

            connector,

        )

    @staticmethod
    def _gateway_provider_descriptor(adapter: Any) -> Any:
        """
        Resolve the ProviderDescriptor exposed by a Gateway adapter.

        Gateway Engine adapters currently expose this descriptor through either
        ``adapter.descriptor`` or ``adapter.provider``. This application-service
        compatibility boundary keeps provider-specific differences out of the
        persistence/runtime hydration paths.
        """
        descriptor = getattr(adapter, "descriptor", None)
        if descriptor is not None:
            return descriptor

        descriptor = getattr(adapter, "provider", None)
        if descriptor is not None:
            return descriptor

        raise AttributeError(
            f"Gateway adapter '{adapter.__class__.__name__}' does not expose "
            "a ProviderDescriptor via 'descriptor' or 'provider'."
        )

    def _build_financial_provider(
        self,
        *,
        workspace_id: int,
        provider: str,
        environment: str,
        credentials: dict[str, Any],
        connect: bool = False,
    ):
        """
        Compose one connection-scoped Financial provider.

        The current implemented provider boundary is SWIFT. The persisted
        ProviderConnection must explicitly supply the provider-issued
        endpoint and OAuth credentials. No synthetic demo/sandbox endpoint
        is inferred here.
        """

        provider_key = provider.strip().lower()

        if provider_key not in {
            "swift",
            "swift api",
        }:
            raise ValueError(
                f"Unsupported financial provider '{provider}'."
            )

        values = dict(credentials or {})

        def required(name: str) -> str:
            value = values.get(name)
            if value is None or not str(value).strip():
                raise ValueError(
                    f"Financial provider credential '{name}' is required."
                )
            return str(value).strip()

        token_url = required("token_url")
        client_id = required("client_id")
        client_secret = required("client_secret")
        api_base_url = required("api_base_url")

        timeout_value = values.get("timeout", 30)
        try:
            timeout = max(1, int(timeout_value))
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Financial provider timeout must be an integer."
            ) from exc

        configuration = SwiftConfiguration(
            token_url=token_url,
            client_id=client_id,
            client_secret=client_secret,
            api_base_url=api_base_url,
            timeout=timeout,
            # Replay is intentionally never enabled through a persisted
            # production ProviderConnection.
            replay_enabled=False,
        )

        connector = ProviderConnectionFinancialConnector(
            provider_name=provider_key,
            endpoint=api_base_url,
            timeout_seconds=timeout,
            metadata={
                "workspace_id": str(workspace_id),
                "environment": str(environment),
                "engine": "financial_engine",
                "provider_connection": "true",
            },
        )

        adapter = SwiftAdapter(
            connector=connector,
            configuration=configuration,
        )

        connector.set_authenticator(
            adapter.authentication.authenticate,
        )

        financial_provider = AdapterBackedFinancialProvider(
            descriptor=adapter.descriptor(),
            capability=adapter.capability(),
            adapter=adapter,
            connector=connector,
            connection_id=None,
            workspace_id=workspace_id,
            environment=environment,
        )

        if connect:
            financial_provider.connect()
            financial_provider.authenticate()

        return financial_provider

    def _hydrate_runtime_connection(
        self,
        connection: ProviderConnection,
        *,
        connect: bool = False,
    ) -> RuntimeConnection:
        """
        Rebuild a RuntimeConnection from a persisted
        ProviderConnection.

        Provider-specific runtime reconstruction is selected
        by the persisted engine.
        """

        # Resolve server-side credentials in process memory. The MT4 pairing
        # token is encrypted in the Provider Connection and only decrypted for
        # this connection's native Expert Advisor transport.
        credentials = resolve_connection_credentials(connection.configuration or {})
        provider_key = " ".join(str(connection.provider or "").strip().lower().split())
        if provider_key in {"metatrader 4", "metatrader4", "mt4"}:
            configuration = connection.configuration or {}
            bridge = configuration.get("bridge") if isinstance(configuration, Mapping) else {}
            bridge = bridge if isinstance(bridge, Mapping) else {}
            envelope = bridge.get("pairing_token_envelope")
            token = None
            if isinstance(envelope, Mapping):
                try:
                    token = open_mt4_bridge_pairing_token(envelope)
                except CredentialReferenceError:
                    if connect:
                        raise
            # Legacy records are read only as a migration compatibility path.
            if not token:
                legacy_token = bridge.get("pairing_token")
                token = str(legacy_token).strip() if legacy_token else None
            if connect and not token:
                raise ProviderRuntimeUnavailable(
                    provider="MetaTrader 4",
                    runtime="encrypted per-connection MT4 pairing credential",
                    reason="This MT4 Provider Connection has no usable pairing credential. Recreate its personalized Expert Advisor download.",
                )
            if token:
                credentials["pairing_token"] = token
            credentials["bridge_endpoint"] = str(
                bridge.get("endpoint")
                or _mt4_connection_bridge_endpoint(
                    workspace_id=int(connection.workspace_id),
                    connection_id=str(connection.id),
                )
            )
            credentials["mt4_workspace_id"] = str(int(connection.workspace_id))
            credentials["mt4_connection_id"] = str(connection.id)
            state = bridge.get("runtime_state")
            session = state.get("session") if isinstance(state, Mapping) else None
            if isinstance(session, Mapping):
                if session.get("account") not in (None, ""):
                    credentials.setdefault("account_id", str(session["account"]))
                if session.get("server") not in (None, ""):
                    credentials.setdefault("server", str(session["server"]))
        elif provider_key in {"metatrader 5", "metatrader5", "mt5"}:
            # Account identity is persisted as verification metadata and must
            # remain available on ProviderConnection.configuration. It is not
            # an adapter credential: MT5Adapter must receive only the native
            # bridge credential, never broker login/account/server fields.
            credentials = {
                key: value
                for key, value in credentials.items()
                if key == "pairing_token"
            }
            configuration = connection.configuration or {}
            bridge = configuration.get("bridge") if isinstance(configuration, Mapping) else {}
            bridge = bridge if isinstance(bridge, Mapping) else {}
            envelope = bridge.get("pairing_token_envelope")
            token = None
            if isinstance(envelope, Mapping):
                try:
                    token = open_mt5_bridge_pairing_token(envelope)
                except CredentialReferenceError:
                    if connect:
                        raise
            if not token:
                legacy_token = bridge.get("pairing_token")
                token = str(legacy_token).strip() if legacy_token else None
            if connect and not token:
                raise ProviderRuntimeUnavailable(
                    provider="MetaTrader 5",
                    runtime="encrypted per-connection MT5 pairing credential",
                    reason="This MT5 Provider Connection has no usable pairing credential. Recreate its personalized Expert Advisor download.",
                )
            if token:
                credentials["pairing_token"] = token
            # Always derive the canonical public endpoint. Persisted bridge
            # endpoints may predate the apex-to-www redirect normalization.
            # Do not keep using the stale apex URL for hosted verification.
            credentials["bridge_endpoint"] = _mt5_connection_bridge_endpoint(
                workspace_id=int(connection.workspace_id),
                connection_id=str(connection.id),
            )
            credentials["mt5_workspace_id"] = str(int(connection.workspace_id))
            credentials["mt5_connection_id"] = str(connection.id)
        elif provider_key in {
            "interactive brokers", "interactive_brokers", "interactive brokers gateway",
            "interactive_brokers_gateway", "ibkr", "ibkr gateway", "ibkr_gateway",
            "tws", "trader workstation", "trader workstation (tws)",
        }:
            configuration = connection.configuration or {}
            bridge = configuration.get("ibkr_bridge") if isinstance(configuration, Mapping) else None
            if isinstance(bridge, Mapping) and str(bridge.get("mode") or "") == "paired_https":
                envelope = bridge.get("pairing_token_envelope")
                token = None
                if isinstance(envelope, Mapping):
                    try:
                        token = open_ibkr_bridge_pairing_token(envelope)
                    except CredentialReferenceError:
                        if connect:
                            raise
                if connect and not token:
                    raise ProviderRuntimeUnavailable(
                        provider="Interactive Brokers Gateway",
                        runtime="encrypted connection-scoped IBKR bridge pairing credential",
                        reason="This IBKR connection has no usable bridge pairing credential. Re-pair the saved connection.",
                    )
                credentials = {
                    "pairing_token": token,
                    "port": int(bridge.get("local_port") or 4002),
                    "client_id": int(bridge.get("client_id") or 1),
                    "workspace_id": int(connection.workspace_id),
                    "connection_id": str(connection.id),
                    "connection_mode": "paired_https",
                }
        if self._is_ctrader_provider(connection.provider):
            configuration = connection.configuration or {}
            selected_account = configuration.get("ctrader_account")
            canonical_account_id = (
                (selected_account.get("ctid_trader_account_id") or selected_account.get("account_id"))
                if isinstance(selected_account, Mapping) else None
            ) or configuration.get("ctid_trader_account_id") or configuration.get("account_id")
            if canonical_account_id in (None, ""):
                canonical_account_id = (
                    credentials.get("ctid_trader_account_id")
                    or credentials.get("ctidTraderAccountId")
                    or credentials.get("account_id")
                )
            if canonical_account_id in (None, ""):
                encrypted_account_identity = configuration.get("ctrader_account_identity_ciphertext")
                if encrypted_account_identity:
                    try:
                        canonical_account_id = open_provider_account_identity(str(encrypted_account_identity))
                    except CredentialReferenceError:
                        if connect:
                            raise CTraderTokenLifecycleError(
                                "The encrypted cTrader account identity is unavailable. Reauthorize and select the account again."
                            ) from None
            if canonical_account_id not in (None, ""):
                credentials["account_id"] = str(canonical_account_id)
            authorization = configuration.get("ctrader_oauth_authorization") or {}
            authorization_status = str(authorization.get("status") or "").strip().upper()
            account_selection_pending = authorization_status == "ACCOUNT_SELECTION_REQUIRED"
            authorization_inactive = bool(authorization_status and authorization_status != "ACTIVE")
            envelope = configuration.get(CTRADER_OAUTH_VAULT_KEY)
            if authorization_inactive or account_selection_pending or not canonical_account_id or not isinstance(envelope, dict) or str(envelope.get("status", "ACTIVE")).upper() != "ACTIVE":
                if connect:
                    raise CTraderReauthorizationRequired(
                        "Complete cTrader authorization and select the exact authorized trading account before verification or synchronization."
                    )
                # Read-only workspace hydration remains available, but the
                # native adapter stays inert until a customer-selected account
                # ID and active encrypted token bundle are both present.
                credentials = strip_inline_ctrader_tokens(credentials)
                credentials.pop("client_id", None)
                credentials.pop("client_secret", None)
                credentials["_ttl_ctrader_reauthorization_required"] = True
            else:
                try:
                    bundle = open_ctrader_token_bundle(
                        encryption_key=self._ctrader_token_encryption_key(),
                        workspace_id=int(connection.workspace_id),
                        connection_id=str(connection.id),
                        envelope=envelope,
                    )
                    credentials.update(bundle)
                    credentials["account_id"] = str(canonical_account_id)
                    credentials["token_expires_at"] = str(envelope.get("expires_at") or "")
                except CTraderTokenLifecycleError:
                    if connect:
                        raise
                    credentials = strip_inline_ctrader_tokens(credentials)
                    credentials.pop("client_id", None)
                    credentials.pop("client_secret", None)
                    credentials["_ttl_ctrader_reauthorization_required"] = True

        provider_key = str(connection.provider).strip().lower()

        if provider_key == "motivewave" and credentials.get("pairing_token"):
            register_motivewave_pairing(
                pairing_token=str(credentials["pairing_token"]),
                connection_id=connection.id,
                workspace_id=connection.workspace_id,
                environment=connection.environment.value,
            )

        if connection.engine == (
            "desktop_trading_engine"
        ):

            desktop_provider = (
                self._build_desktop_provider(
                    workspace_id=(
                        connection.workspace_id
                    ),
                    provider=(
                        connection.provider
                    ),
                    environment=(
                        connection.environment.value
                    ),
                    credentials=credentials,
                    require_runtime=connect,
                )
            )

            if (
                connect
                and not desktop_provider.connected
            ):
                desktop_provider.connect()

            return RuntimeConnection(
                connection=connection,
                provider=desktop_provider,
            )

        if connection.engine == (
            "gateway_trading_engine"
        ):

            evidence_categories = (
                connection.configuration.get(
                    "evidence_categories",
                    [],
                )
            )

            synchronization_profile = (
                connection.configuration.get(
                    "synchronization_profile",
                    self._default_synchronization_profile(),
                )
            )

            connector = (
                self._build_gateway_connector(
                    workspace_id=(
                        connection.workspace_id
                    ),
                    provider=(
                        connection.provider
                    ),
                    environment=(
                        connection.environment.value
                    ),
                    synchronization_profile=(
                        synchronization_profile
                    ),
                    evidence_categories=(
                        evidence_categories
                    ),
                    credentials=credentials,
                )
            )

            gateway_provider = BaseGatewayProvider(
                self._gateway_provider_descriptor(
                    connector.adapter
                ),
                connector,
            )

            gateway_provider.initialize()

            if connect:
                gateway_provider.connect()

            return RuntimeConnection(
                connection=connection,
                provider=gateway_provider,
            )

        if str(connection.engine or "").strip().lower() in {
            "financial",
            "financial_engine",
        }:

            financial_provider = (
                self._build_financial_provider(
                    workspace_id=connection.workspace_id,
                    provider=connection.provider,
                    environment=connection.environment.value,
                    credentials=credentials,
                    connect=connect,
                )
            )

            financial_provider.connection_id = connection.id

            return RuntimeConnection(
                connection=connection,
                provider=financial_provider,
            )

        raise ValueError(
            f"Unsupported Provider Connection engine "
            f"'{connection.engine}'."
        )

    def _resolve_gateway_adapter(
        self,
        *,
        provider: str,
        environment: str,
        credentials: dict[str, Any],
    ):
        """
        Resolve the canonical Gateway provider adapter.

        Provider-specific construction remains inside the Provider Connections
        application-service boundary. The adapter owns provider-native I/O.

        Credential precedence:
            1. Provider Connection credentials submitted by the user.
            2. Provider-specific backend environment variables.

        No provider secret is logged or included in the returned runtime
        diagnostics.
        """
        provider_key = provider.strip().lower()
        credentials = dict(credentials or {})

        def _first_credential(
            *names: str,
            env_names: tuple[str, ...] = (),
        ):
            for name in names:
                value = credentials.get(name)
                if value is not None and str(value).strip():
                    return value

            for env_name in env_names:
                value = os.getenv(env_name)
                if value is not None and str(value).strip():
                    return value

            return None

        def _csv_list(value):
            if value is None:
                return None

            if isinstance(value, (list, tuple)):
                values = value
            else:
                values = str(value).split(",")

            normalized = [
                str(item).strip().upper()
                for item in values
                if str(item).strip()
            ]

            return normalized or None

        normalized_environment = (
            str(environment or "live").strip().lower()
        )

        # ------------------------------------------------------------------
        # Interactive Brokers Gateway
        # ------------------------------------------------------------------
        if provider_key in {
            "interactive_brokers",
            "interactive brokers",
            "interactive brokers desktop",
            "interactive_brokers_gateway",
            "ibkr",
            "ibkr desktop",
            "ibkr gateway",
            "ibkr_gateway",
            "tws",
            "trader workstation",
            "trader workstation (tws)",
        }:
            pairing_token = credentials.get("pairing_token")
            if pairing_token and str(credentials.get("connection_mode") or "") == "paired_https":
                return IBKRPairedGatewayAdapter(
                    workspace_id=int(credentials.get("workspace_id") or 0),
                    connection_id=str(credentials.get("connection_id") or ""),
                    pairing_token=str(pairing_token),
                    environment=normalized_environment,
                    port=int(credentials.get("port") or 4002),
                    client_id=int(credentials.get("client_id") or 1),
                )
            host = credentials.get("host") or credentials.get("ibkr_host") or os.getenv("IBKR_HOST")
            if not host:
                if _is_hosted_backend_runtime():
                    raise ProviderRuntimeUnavailable(
                        provider="Interactive Brokers Gateway",
                        runtime="customer TWS / IB Gateway network endpoint",
                        reason=(
                            "Configure a reachable TWS or IB Gateway host, port "
                            "and client ID. A hosted TTL backend cannot use its "
                            "own localhost as the customer's trading terminal."
                        ),
                    )
                host = "127.0.0.1"
            if _is_hosted_backend_runtime() and _is_loopback_host(host):
                raise ProviderRuntimeUnavailable(
                    provider="Interactive Brokers Gateway",
                    runtime="customer TWS / IB Gateway network endpoint",
                    reason=(
                        "The configured IBKR endpoint resolves to localhost, "
                        "which is the hosted TTL server. Configure the reachable "
                        "customer TWS or IB Gateway endpoint."
                    ),
                )
            try:
                port = int(
                    credentials.get("port")
                    or credentials.get("ibkr_port")
                    or os.getenv("IBKR_PORT")
                    or 4002
                )
                client_id = int(
                    credentials.get("client_id")
                    or credentials.get("ibkr_client_id")
                    or os.getenv("IBKR_CLIENT_ID")
                    or 1
                )
            except (TypeError, ValueError) as exc:
                raise ValueError("IBKR Gateway port and client_id must be integers.") from exc
            if not 1 <= port <= 65535 or client_id < 0:
                raise ValueError("IBKR Gateway port must be 1-65535 and client_id cannot be negative.")

            gateway_adapter_type = load_optional_provider_adapter(
                module_name=(
                    "app.services.evidence_acquisition.gateway_engine.adapters.ibkr_gateway_adapter"
                ),
                attribute_name="IBKRGatewayAdapter",
                provider="interactive_brokers_gateway",
                dependency="ibapi",
            )
            return gateway_adapter_type(
                host=host,
                port=port,
                client_id=client_id,
            )

        # ------------------------------------------------------------------
        # Binance Spot
        # ------------------------------------------------------------------
        if provider_key in {
            "binance",
            "binance spot",
        }:
            api_key = _first_credential(
                "api_key",
                "binance_api_key",
                env_names=("BINANCE_API_KEY",),
            )
            api_secret = _first_credential(
                "api_secret",
                "binance_api_secret",
                env_names=("BINANCE_API_SECRET",),
            )

            if not api_key:
                raise RuntimeError(
                    "Binance API key is not configured. "
                    "Enter it in the Binance Gateway form or set "
                    "BINANCE_API_KEY on the backend."
                )

            if not api_secret:
                raise RuntimeError(
                    "Binance API secret is not configured. "
                    "Enter it in the Binance Gateway form or set "
                    "BINANCE_API_SECRET on the backend."
                )

            base_url = _first_credential(
                "base_url",
                "binance_base_url",
                env_names=("BINANCE_BASE_URL",),
            )

            recv_window = int(
                _first_credential(
                    "recv_window",
                    env_names=("BINANCE_RECV_WINDOW",),
                )
                or 10000
            )

            timeout_seconds = int(
                _first_credential(
                    "timeout_seconds",
                    env_names=("BINANCE_TIMEOUT_SECONDS",),
                )
                or 10
            )

            history_symbols = _csv_list(
                _first_credential(
                    "history_symbols",
                    env_names=("BINANCE_HISTORY_SYMBOLS",),
                )
            )

            market_symbols = _csv_list(
                _first_credential(
                    "market_symbols",
                    env_names=("BINANCE_MARKET_SYMBOLS",),
                )
            )

            return BinanceAdapter(
                BinanceConfiguration(
                    api_key=str(api_key),
                    api_secret=str(api_secret),
                    environment=normalized_environment,
                    base_url=(
                        str(base_url).strip().rstrip("/")
                        if base_url
                        else None
                    ),
                    ttl_base_url=(
                        os.getenv("TTL_BASE_URL")
                        or os.getenv("NEXT_PUBLIC_APP_URL")
                    ),
                    public_base_url=(
                        _first_credential(
                            "public_base_url",
                            env_names=("BINANCE_PUBLIC_BASE_URL",),
                        )
                    ),
                    recv_window=recv_window,
                    timeout_seconds=timeout_seconds,
                    history_symbols=history_symbols,
                    market_symbols=market_symbols,
                )
            )

        # ------------------------------------------------------------------
        # TradeStation
        # ------------------------------------------------------------------
        if provider_key in {
            "tradestation",
            "trade station",
            "trade_station",
        }:
            client_id = _first_credential(
                "client_id",
                "tradestation_client_id",
                env_names=("TRADESTATION_CLIENT_ID",),
            )
            client_secret = _first_credential(
                "client_secret",
                "tradestation_client_secret",
                env_names=("TRADESTATION_CLIENT_SECRET",),
            )
            refresh_token = _first_credential(
                "refresh_token",
                "tradestation_refresh_token",
                env_names=("TRADESTATION_REFRESH_TOKEN",),
            )

            if not client_id:
                raise RuntimeError(
                    "TradeStation client ID is not configured."
                )

            if not client_secret:
                raise RuntimeError(
                    "TradeStation client secret is not configured."
                )

            if not refresh_token:
                raise RuntimeError(
                    "TradeStation refresh token is not configured."
                )

            requested_api_base = _first_credential(
                "api_base",
                "tradestation_api_base",
                env_names=("TRADESTATION_API_BASE",),
            )

            is_demo = normalized_environment in {
                "demo",
                "paper",
                "sandbox",
            }

            if requested_api_base:
                candidate_api_base = (
                    str(requested_api_base)
                    .strip()
                    .rstrip("/")
                )
                # The TradeStation form defaults API Base to the live URL.
                # When the operator selects Demo/Paper/Sandbox, protect the
                # connection path from accidentally using live infrastructure
                # merely because the UI supplied its live default.
                if is_demo and candidate_api_base == TRADESTATION_LIVE_API:
                    api_base = TRADESTATION_SIM_API
                else:
                    api_base = candidate_api_base
            elif is_demo:
                api_base = TRADESTATION_SIM_API
            else:
                api_base = TRADESTATION_LIVE_API

            token_url = _first_credential(
                "token_url",
                "tradestation_token_url",
                env_names=("TRADESTATION_TOKEN_URL",),
            ) or TRADESTATION_TOKEN_URL

            timeout_raw = _first_credential(
                "timeout_seconds",
                "tradestation_timeout_seconds",
                env_names=("TRADESTATION_TIMEOUT_SECONDS",),
            )
            try:
                timeout_seconds = int(
                    timeout_raw
                    if timeout_raw is not None
                    else DEFAULT_TIMEOUT_SECONDS
                )
            except (TypeError, ValueError):
                timeout_seconds = DEFAULT_TIMEOUT_SECONDS
            timeout_seconds = max(5, min(timeout_seconds, 120))

            history_raw = _first_credential(
                "historical_days",
                "history_days",
                "tradestation_historical_days",
                env_names=("TRADESTATION_HISTORICAL_DAYS",),
            )
            try:
                historical_days = int(
                    history_raw
                    if history_raw is not None
                    else DEFAULT_HISTORICAL_DAYS
                )
            except (TypeError, ValueError):
                historical_days = DEFAULT_HISTORICAL_DAYS
            historical_days = max(1, min(historical_days, DEFAULT_HISTORICAL_DAYS))

            market_symbols = _csv_list(
                _first_credential(
                    "market_symbols",
                    "tradestation_market_symbols",
                    env_names=("TRADESTATION_MARKET_SYMBOLS",),
                )
            ) or []

            return GatewayTradeStationAdapter(
                TradeStationConfiguration(
                    client_id=str(client_id),
                    client_secret=str(client_secret),
                    refresh_token=str(refresh_token),
                    api_base=api_base,
                    environment=normalized_environment,
                    token_url=str(token_url).strip(),
                    timeout_seconds=timeout_seconds,
                    historical_days=historical_days,
                    market_symbols=market_symbols,
                )
            )

        # ------------------------------------------------------------------
        # Bybit V5
        # ------------------------------------------------------------------
        if provider_key in {
            "bybit",
            "bybit v5",
        }:
            api_key = _first_credential(
                "api_key",
                "bybit_api_key",
                env_names=("BYBIT_API_KEY",),
            )
            api_secret = _first_credential(
                "api_secret",
                "bybit_api_secret",
                env_names=("BYBIT_API_SECRET",),
            )

            if not api_key:
                raise RuntimeError(
                    "Bybit API key is not configured."
                )

            if not api_secret:
                raise RuntimeError(
                    "Bybit API secret is not configured."
                )

            requested_base_url = _first_credential(
                "base_url",
                "bybit_base_url",
                env_names=("BYBIT_BASE_URL",),
            )
            requested_websocket_url = _first_credential(
                "websocket_url",
                "bybit_websocket_url",
                env_names=("BYBIT_WEBSOCKET_URL",),
            )

            # Bybit distinguishes Mainnet, Testnet and Mainnet Demo.
            # A Demo API key must be sent to api-demo.bybit.com; it must not
            # silently be routed to api-testnet.bybit.com. Conversely, an
            # explicit Testnet URL supplied by the user remains authoritative.
            if requested_base_url:
                base_url = (
                    str(requested_base_url)
                    .strip()
                    .rstrip("/")
                )
            elif normalized_environment in {
                "demo",
                "paper",
                "sandbox",
            }:
                base_url = "https://api-demo.bybit.com"
            elif normalized_environment == "testnet":
                base_url = "https://api-testnet.bybit.com"
            else:
                base_url = "https://api.bybit.com"

            base_host = base_url.lower()
            if "api-demo.bybit.com" in base_host:
                provider_environment = "demo"
            elif "api-testnet.bybit.com" in base_host:
                provider_environment = "testnet"
            else:
                provider_environment = "mainnet"

            if requested_websocket_url:
                websocket_url = (
                    str(requested_websocket_url)
                    .strip()
                    .rstrip("/")
                )
            elif provider_environment == "demo":
                websocket_url = (
                    "wss://stream-demo.bybit.com/v5/private"
                )
            elif provider_environment == "testnet":
                websocket_url = (
                    "wss://stream-testnet.bybit.com/v5/private"
                )
            else:
                websocket_url = (
                    "wss://stream.bybit.com/v5/private"
                )

            recv_window = int(
                _first_credential(
                    "recv_window",
                    "bybit_recv_window",
                    env_names=("BYBIT_RECV_WINDOW",),
                )
                or 5000
            )
            timeout_seconds = int(
                _first_credential(
                    "timeout_seconds",
                    "bybit_timeout_seconds",
                    env_names=("BYBIT_TIMEOUT_SECONDS",),
                )
                or 30
            )
            history_days = int(
                _first_credential(
                    "history_days",
                    "bybit_history_days",
                    env_names=("BYBIT_HISTORY_DAYS",),
                )
                or 7
            )
            categories = _csv_list(
                _first_credential(
                    "categories",
                    "bybit_categories",
                    env_names=("BYBIT_CATEGORIES",),
                )
            ) or ["linear", "spot"]
            market_symbols = _csv_list(
                _first_credential(
                    "market_symbols",
                    "bybit_market_symbols",
                    env_names=("BYBIT_MARKET_SYMBOLS",),
                )
            ) or []
            linear_settle_coins = _csv_list(
                _first_credential(
                    "linear_settle_coins",
                    "bybit_linear_settle_coins",
                    env_names=("BYBIT_LINEAR_SETTLE_COINS",),
                )
            ) or ["USDT", "USDC"]

            return BybitAdapter(
                BybitConfiguration(
                    api_key=str(api_key),
                    api_secret=str(api_secret),
                    base_url=base_url,
                    websocket_url=websocket_url,
                    environment=provider_environment,
                    recv_window=max(1000, recv_window),
                    timeout_seconds=max(5, timeout_seconds),
                    history_days=max(1, min(7, history_days)),
                    categories=categories,
                    market_symbols=market_symbols,
                    linear_settle_coins=linear_settle_coins,
                )
            )

        # ------------------------------------------------------------------
        # Kraken Spot
        # ------------------------------------------------------------------
        if provider_key in {
            "kraken",
            "kraken spot",
        }:
            api_key = _first_credential(
                "api_key",
                "kraken_api_key",
                env_names=("KRAKEN_API_KEY",),
            )
            api_secret = _first_credential(
                "api_secret",
                "kraken_api_secret",
                env_names=("KRAKEN_API_SECRET",),
            )

            if not api_key:
                raise RuntimeError(
                    "Kraken API key is not configured."
                )

            if not api_secret:
                raise RuntimeError(
                    "Kraken API secret is not configured."
                )

            requested_base_url = _first_credential(
                "base_url",
                "kraken_base_url",
                env_names=("KRAKEN_BASE_URL",),
            )

            is_demo = normalized_environment in {
                "demo",
                "paper",
                "sandbox",
            }

            # The current Kraken adapter has no separate demo endpoint.
            # Do not silently connect a Demo-labelled connection to Kraken
            # Live when no explicit endpoint was provided.
            if is_demo and not requested_base_url:
                raise RuntimeError(
                    "Kraken Spot does not have a separate Demo endpoint "
                    "in the current Gateway adapter. Select Live or provide "
                    "an explicit Kraken base URL."
                )

            base_url = (
                str(requested_base_url)
                .strip()
                .rstrip("/")
                if requested_base_url
                else "https://api.kraken.com"
            )

            timeout_raw = _first_credential(
                "timeout_seconds",
                "kraken_timeout_seconds",
                env_names=("KRAKEN_TIMEOUT_SECONDS",),
            )
            try:
                timeout_seconds = int(
                    timeout_raw if timeout_raw is not None else 30
                )
            except (TypeError, ValueError):
                timeout_seconds = 30
            timeout_seconds = max(5, min(timeout_seconds, 120))

            history_raw = _first_credential(
                "historical_days",
                "history_days",
                "kraken_historical_days",
                env_names=("KRAKEN_HISTORICAL_DAYS",),
            )
            try:
                historical_days = int(
                    history_raw if history_raw is not None else 7
                )
            except (TypeError, ValueError):
                historical_days = 7
            historical_days = max(1, min(historical_days, 30))

            max_pages_raw = _first_credential(
                "max_history_pages",
                "kraken_max_history_pages",
                env_names=("KRAKEN_MAX_HISTORY_PAGES",),
            )
            try:
                max_history_pages = int(
                    max_pages_raw if max_pages_raw is not None else 20
                )
            except (TypeError, ValueError):
                max_history_pages = 20
            max_history_pages = max(1, min(max_history_pages, 100))

            market_symbols = _csv_list(
                _first_credential(
                    "market_symbols",
                    "kraken_market_symbols",
                    env_names=("KRAKEN_MARKET_SYMBOLS",),
                )
            ) or ["XBT/USD", "ETH/USD"]

            request_ws_raw = _first_credential(
                "request_websocket_token",
                "kraken_request_websocket_token",
                env_names=("KRAKEN_REQUEST_WEBSOCKET_TOKEN",),
            )
            request_ws = str(request_ws_raw or "").strip().lower() in {
                "1", "true", "yes", "on"
            }

            return KrakenAdapter(
                KrakenConfiguration(
                    api_key=str(api_key),
                    api_secret=str(api_secret),
                    base_url=base_url,
                    public_ws=(
                        _first_credential(
                            "public_ws",
                            "public_websocket_url",
                            env_names=("KRAKEN_PUBLIC_WS",),
                        )
                        or "wss://ws.kraken.com"
                    ),
                    private_ws=(
                        _first_credential(
                            "private_ws",
                            "private_websocket_url",
                            env_names=("KRAKEN_PRIVATE_WS",),
                        )
                        or "wss://ws-auth.kraken.com"
                    ),
                    environment=normalized_environment,
                    timeout_seconds=timeout_seconds,
                    historical_days=historical_days,
                    max_history_pages=max_history_pages,
                    market_symbols=market_symbols,
                    request_websocket_token=request_ws,
                )
            )

        # ------------------------------------------------------------------
        # FIX protocol
        # ------------------------------------------------------------------
        if provider_key in {"fix", "fix protocol"}:
            host = _first_credential("host", "fix_host")
            port_raw = _first_credential("port", "fix_port")
            sender_comp_id = _first_credential("sender_comp_id", "senderCompID")
            target_comp_id = _first_credential("target_comp_id", "targetCompID")
            if not host or not port_raw or not sender_comp_id or not target_comp_id:
                raise ValueError(
                    "FIX Gateway requires host, port, SenderCompID and TargetCompID."
                )
            try:
                port = int(port_raw)
                heartbeat_interval = int(
                    _first_credential("heartbeat_interval") or 30
                )
            except (TypeError, ValueError) as exc:
                raise ValueError("FIX port and heartbeat interval must be integers.") from exc
            if not 1 <= port <= 65535 or not 5 <= heartbeat_interval <= 300:
                raise ValueError("FIX port or heartbeat interval is outside the supported range.")
            return FIXAdapter(
                FIXConfiguration(
                    host=str(host).strip(),
                    port=port,
                    sender_comp_id=str(sender_comp_id).strip(),
                    target_comp_id=str(target_comp_id).strip(),
                    begin_string=str(_first_credential("begin_string") or "FIX.4.4").strip(),
                    heartbeat_interval=heartbeat_interval,
                    username=(
                        str(_first_credential("username"))
                        if _first_credential("username") is not None else None
                    ),
                    password=(
                        str(_first_credential("password"))
                        if _first_credential("password") is not None else None
                    ),
                )
            )

        # ------------------------------------------------------------------
        # Generic REST and OpenAPI transports
        # ------------------------------------------------------------------
        if provider_key in {"rest", "rest api", "openapi", "openapi services"}:
            base_url = _first_credential("base_url", "url", "endpoint")
            if not base_url:
                raise ValueError("REST/OpenAPI Gateway requires a provider base URL.")
            base_url = str(base_url).strip().rstrip("/")
            if not base_url.startswith(("https://", "http://")):
                raise ValueError("REST/OpenAPI base URL must use http:// or https://.")
            try:
                timeout = int(_first_credential("timeout", "timeout_seconds") or 30)
            except (TypeError, ValueError) as exc:
                raise ValueError("REST timeout must be an integer.") from exc
            timeout = max(5, min(timeout, 120))
            verify_raw = _first_credential("verify_ssl")
            verify_ssl = str(verify_raw if verify_raw is not None else "true").strip().lower() not in {
                "0", "false", "no", "off"
            }
            authentication = _first_credential("authentication", "authorization")
            headers = dict(credentials.get("headers") or {})
            if authentication:
                headers.setdefault("Authorization", str(authentication))
            provider_name = "openapi" if provider_key in {"openapi", "openapi services"} else "rest"
            health_endpoint = str(
                _first_credential("health_endpoint") or (
                    "/openapi.json" if provider_name == "openapi" else "/health"
                )
            ).strip()
            snapshot_endpoint = str(
                _first_credential("snapshot_endpoint") or health_endpoint
            ).strip()
            if not health_endpoint.startswith("/") or not snapshot_endpoint.startswith("/"):
                raise ValueError("REST/OpenAPI health and snapshot endpoints must be absolute paths beginning with '/'.")
            return RESTAdapter(
                RESTConfiguration(
                    base_url=base_url,
                    headers=headers,
                    authentication=str(authentication) if authentication else None,
                    timeout=timeout,
                    verify_ssl=verify_ssl,
                    environment=normalized_environment,
                    provider_name=provider_name,
                    health_endpoint=health_endpoint,
                    snapshot_endpoint=snapshot_endpoint,
                )
            )

        # ------------------------------------------------------------------
        # Generic WebSocket transport
        # ------------------------------------------------------------------
        if provider_key in {"websocket", "websocket api"}:
            adapter_type = load_optional_provider_adapter(
                module_name=(
                    "app.services.evidence_acquisition.gateway_engine.adapters.websocket_adapter"
                ),
                attribute_name="WebSocketAdapter",
                provider="generic WebSocket Gateway",
                dependency="websocket-client",
            )
            from app.services.evidence_acquisition.gateway_engine.adapters import (
                websocket_adapter as websocket_adapter_module,
            )
            url = _first_credential("url", "websocket_url", "endpoint")
            if not url or not str(url).strip().startswith(("wss://", "ws://")):
                raise ValueError("WebSocket Gateway requires a ws:// or wss:// URL.")
            headers = dict(credentials.get("headers") or {})
            authentication = _first_credential("authentication", "authorization", "api_key")
            if authentication:
                headers.setdefault(
                    "Authorization",
                    str(authentication) if str(authentication).lower().startswith("bearer ") else f"Bearer {authentication}",
                )
            subscriptions = credentials.get("subscriptions") or []
            if not isinstance(subscriptions, list):
                raise ValueError("WebSocket subscriptions must be a JSON array.")
            try:
                heartbeat_interval = int(_first_credential("heartbeat_interval") or 30)
                reconnect_delay = int(_first_credential("reconnect_delay") or 5)
            except (TypeError, ValueError) as exc:
                raise ValueError("WebSocket heartbeat and reconnect delay must be integers.") from exc
            reconnect_raw = _first_credential("reconnect")
            reconnect = str(reconnect_raw if reconnect_raw is not None else "true").strip().lower() not in {
                "0", "false", "no", "off"
            }
            return adapter_type(
                websocket_adapter_module.WebSocketConfiguration(
                    url=str(url).strip(),
                    headers=headers,
                    subscriptions=subscriptions,
                    heartbeat_interval=max(5, min(heartbeat_interval, 300)),
                    reconnect=reconnect,
                    reconnect_delay=max(1, min(reconnect_delay, 120)),
                    provider_name="websocket",
                    environment=normalized_environment,
                )
            )

        # ------------------------------------------------------------------
        # Generic gRPC transport
        # ------------------------------------------------------------------
        if provider_key in {"grpc", "grpc services"}:
            adapter_type = load_optional_provider_adapter(
                module_name=(
                    "app.services.evidence_acquisition.gateway_engine.adapters.grpc_adapter"
                ),
                attribute_name="GRPCAdapter",
                provider="generic gRPC Gateway",
                dependency="grpcio",
            )
            from app.services.evidence_acquisition.gateway_engine.adapters import (
                grpc_adapter as grpc_adapter_module,
            )
            host = _first_credential("host", "grpc_host")
            port_raw = _first_credential("port", "grpc_port")
            if not host or not port_raw:
                raise ValueError("gRPC Gateway requires host and port.")
            try:
                port = int(port_raw)
            except (TypeError, ValueError) as exc:
                raise ValueError("gRPC port must be an integer.") from exc
            if not 1 <= port <= 65535:
                raise ValueError("gRPC port must be between 1 and 65535.")
            secure_raw = _first_credential("secure", "tls")
            secure = str(secure_raw if secure_raw is not None else "true").strip().lower() not in {
                "0", "false", "no", "off"
            }
            return adapter_type(
                grpc_adapter_module.GRPCConfiguration(
                    host=str(host).strip(),
                    port=port,
                    secure=secure,
                    provider_name="grpc",
                    environment=normalized_environment,
                )
            )

        raise ValueError(
            f"Unsupported Gateway provider '{provider}'."
        )

    @staticmethod
    def _persist_gateway_runtime_credentials(
        connection: ProviderConnection,
        provider: Any,
        persistence: BaseConnectionPersistence,
    ) -> None:
        """Persist provider-issued runtime credential rotations safely.

        TradeStation refresh tokens can rotate. The provider adapter owns the
        OAuth exchange; the application service owns durable ProviderConnection
        configuration. This bridge persists only the rotated refresh token and
        never exposes it in diagnostics or responses.
        """
        if connection.provider.strip().lower() not in {
            "tradestation",
            "trade station",
            "trade_station",
        }:
            return

        connector = getattr(provider, "connector", None)
        adapter = getattr(connector, "adapter", None) or provider
        rotated_token = getattr(adapter, "refresh_token", None)
        if rotated_token in (None, ""):
            return

        configuration = dict(connection.configuration or {})
        try:
            current_credentials = resolve_connection_credentials(configuration)
        except CredentialReferenceError as exc:
            raise RuntimeError(
                "The provider credential bundle could not be resolved; the rotated token was not persisted."
            ) from exc

        if str(current_credentials.get("refresh_token") or "") == str(rotated_token):
            return

        try:
            configuration = persist_provider_credential_overrides(
                configuration,
                {"refresh_token": str(rotated_token)},
            )
        except CredentialReferenceError as exc:
            raise RuntimeError(
                "The provider rotated its OAuth refresh token, but encrypted server-side persistence "
                "is unavailable. Configure TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY before retrying."
            ) from exc

        connection.configuration = configuration
        connection.updated_at = datetime.utcnow()
        persistence.update(connection)

    def _resolve_desktop_adapter(
        self,
        *,
        provider: str,
        environment: str,
        credentials: dict[str, Any],
        require_runtime: bool = True,
    ) -> BaseDesktopAdapter:
        """Resolve one provider through its native constructor or explicit factory."""
        provider_key = " ".join(str(provider or "").strip().lower().split())
        adapter_credentials = dict(credentials or {})

        if require_runtime and provider_key in {"tradestation", "trade station", "trade_station"}:
            selected_account_id = str(adapter_credentials.get("account_id") or "").strip()
            if not selected_account_id:
                raise ValueError(
                    "TradeStation requires an explicit account_id. Enter the exact account "
                    "ID issued by TradeStation; TTL will verify it against the accounts "
                    "permitted to the server-managed OAuth identity before connecting."
                )

        # cTrader application credentials belong to TTL, not the customer.
        if provider_key == "ctrader":
            client_id, client_secret = self._ctrader_application_credentials()
            if not client_id or not client_secret:
                raise ProviderRuntimeUnavailable(
                    provider="cTrader",
                    runtime="TTL cTrader Open API application credentials",
                    reason=(
                        "cTrader is not operational because the TTL backend is "
                        "missing CTRADER_CLIENT_ID or CTRADER_CLIENT_SECRET."
                    ),
                )
            adapter_credentials["client_id"] = client_id
            adapter_credentials["client_secret"] = client_secret

        # Hosted bridge transport must be independent of the trading environment.
        # Demo accounts still reach the hosted bridge service; they must not
        # resolve to the hosted process's own 127.0.0.1 endpoint.
        provider_aliases = {
            "metatrader 4", "metatrader4", "mt4",
            "metatrader 5", "metatrader5", "mt5",
        }
        if provider_key in provider_aliases:
            # Newly created connections always supply their exact
            # workspace/connection route before the adapter is built. Keep a
            # TLS compatibility target only for pre-existing MT4 records and
            # the adapter contract tests; it is not embedded in newly issued EAs.
            adapter_credentials.setdefault(
                "bridge_endpoint",
                os.getenv("MT4_BRIDGE_PRODUCTION_ENDPOINT")
                or "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt4-bridge",
            )
        if provider_key == "quantower":
            # The public connection form uses bridge_endpoint, while the
            # Quantower bridge factory consumes bridge_url/base_url.
            quantower_bridge_url = (
                adapter_credentials.get("bridge_url")
                or adapter_credentials.get("bridge_endpoint")
                or adapter_credentials.get("base_url")
                or adapter_credentials.get("endpoint")
                or os.getenv("QUANTOWER_BRIDGE_URL")
            )
            if quantower_bridge_url:
                adapter_credentials["bridge_url"] = str(quantower_bridge_url)

        if require_runtime and _is_hosted_backend_runtime():
            if provider_key in provider_aliases:
                endpoint = adapter_credentials.get("bridge_endpoint")
                if not endpoint or urlsplit(str(endpoint)).scheme.lower() != "https":
                    provider_name = "MetaTrader 5" if provider_key in {"metatrader 5", "metatrader5", "mt5"} else "MetaTrader 4"
                    raise ProviderRuntimeUnavailable(
                        provider=provider_name,
                        runtime="connection-scoped native Expert Advisor endpoint",
                        reason=f"The {provider_name} Expert Advisor endpoint must use HTTPS.",
                    )
            elif provider_key == "motivewave":
                requested_mode = str(
                    adapter_credentials.get("connection_mode") or "remote"
                ).strip().lower()
                if requested_mode != "remote":
                    raise ProviderRuntimeUnavailable(
                        provider="MotiveWave",
                        runtime="remote MotiveWave rendezvous bridge",
                        reason=(
                            "MotiveWave local mode uses a customer-side loopback "
                            "bridge and cannot be reached from the hosted TTL API. "
                            "Use remote bridge mode for hosted connections."
                        ),
                    )
                from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.motivewave_bridge import (
                    MotiveWaveBridge,
                )
                adapter_credentials["connection_mode"] = "remote"
                adapter_credentials.setdefault(
                    "bridge_endpoint",
                    os.getenv("MOTIVEWAVE_BRIDGE_PRODUCTION_ENDPOINT")
                    or MotiveWaveBridge.DEFAULT_PRODUCTION_ENDPOINT,
                )

        if provider_key in {"trading technologies", "tradingtechnologies", "tt"}:
            raise ProviderRuntimeUnavailable(
                provider="Trading Technologies",
                runtime="TT native SDK client or authenticated local agent",
                reason=(
                    "Trading Technologies is catalogued, but its adapter requires "
                    "a provider-native client object that is not currently built "
                    "or provisioned by TTL. It will remain unavailable rather "
                    "than being constructed with unrelated MT-style credentials."
                ),
            )

        adapter_map = {
            "metatrader 5": MT5Adapter,
            "metatrader5": MT5Adapter,
            "mt5": MT5Adapter,
            "metatrader 4": MT4Adapter,
            "metatrader4": MT4Adapter,
            "mt4": MT4Adapter,
            "ctrader": CTraderAdapter,
            "ninjatrader": NinjaTraderAdapter,
            "sierra chart": SierraChartAdapter,
            "sierrachart": SierraChartAdapter,
            "quantower": QuantowerAdapter,
            "multicharts": MultiChartsAdapter,
            "motivewave": MotiveWaveAdapter,
            "tradestation": DesktopTradeStationAdapter,
            "trade station": DesktopTradeStationAdapter,
            "trade_station": DesktopTradeStationAdapter,
        }

        if provider_key in {
            "interactive brokers", "interactive_brokers",
            "interactive brokers desktop", "interactive_brokers_desktop",
            "ibkr", "ibkr desktop", "ibkr gateway", "ibkr_gateway",
            "interactive brokers gateway", "interactive_brokers_gateway",
            "trader workstation", "trader workstation (tws)", "tws",
        }:
            raise ValueError(
                "Interactive Brokers is owned by the Gateway Engine. "
                "Create and manage this provider through Gateway Provider Connections."
            )

        adapter_type = adapter_map.get(provider_key)
        if adapter_type is None:
            raise ValueError(f"Unsupported desktop provider '{provider}'.")

        if require_runtime:
            _require_hosted_desktop_agent(provider, adapter_credentials)

        connection_factory = getattr(
            adapter_type,
            "from_connection_config",
            None,
        )
        if callable(connection_factory):
            return connection_factory(
                credentials=adapter_credentials,
                environment=environment,
            )

        # MT5 is the sole remaining Desktop adapter whose constructor contract
        # is explicitly login/password/server/path. No other adapter may fall
        # through to this legacy constructor shape.
        if adapter_type is MT5Adapter:
            account = (
                adapter_credentials.get("account")
                or adapter_credentials.get("login")
                or adapter_credentials.get("account_number")
                or adapter_credentials.get("user")
            )
            password = (
                adapter_credentials.get("password")
                or adapter_credentials.get("passwd")
            )
            server = (
                adapter_credentials.get("server")
                or adapter_credentials.get("broker_server")
            )
            terminal_path = (
                adapter_credentials.get("terminal_path")
                or adapter_credentials.get("path")
                or adapter_credentials.get("terminal")
            )
            try:
                login = int(account) if account not in (None, "") else None
            except (TypeError, ValueError) as exc:
                raise ValueError("MetaTrader 5 login must be an integer account ID.") from exc
            return adapter_type(
                login=login,
                password=password or "",
                server=server,
                path=terminal_path,
            )

        raise ProviderRuntimeUnavailable(
            provider=provider,
            runtime="provider-native Desktop adapter factory",
            reason=(
                f"{provider} has no supported provider-specific configuration "
                "factory. TTL will not pass generic MetaTrader credentials to "
                "a different provider's constructor."
            ),
        )

    def _resolve_desktop_translator(
        self,
        *,
        provider: str,
    ) -> BaseTranslator:
        """
        Resolve the canonical Desktop Translator.

        Every supported desktop trading platform produces the
        canonical desktop acquisition contract.

        Therefore all providers share the same translator.

        Responsibilities
        ----------------

        • Resolve translator
        • Never inspect provider credentials
        • Never acquire evidence
        • Never synchronize
        • Never verify
        """

        #
        # Future compatibility.
        #
        # Provider-specific translators can be introduced
        # without changing the orchestration layer.
        #

        _ = provider

        return DesktopTranslator()

    def _build_connector_configuration(
        self,
        *,
        workspace_id: int,
        provider: str,
        environment: str,
    ) -> ConnectorConfiguration:
        """
        Build the canonical Desktop Connector configuration.

        This method is responsible only for describing how the
        DesktopConnector should operate.

        It intentionally does NOT:

            • create adapters
            • create connectors
            • register providers
            • synchronize evidence
            • verify evidence
        """

        settings = {

            #
            # Workspace
            #

            "workspace_id": workspace_id,

            #
            # Environment
            #

            "environment": environment,

            #
            # Synchronization
            #

            "auto_connect": True,

            "auto_reconnect": True,

            "auto_synchronize": True,

            #
            # Discovery
            #

            "discover_terminal": True,

            "discover_broker": True,

            "discover_account": True,

            #
            # Evidence Acquisition
            #

            "acquire_trades": True,

            "acquire_orders": True,

            "acquire_positions": True,

            "acquire_deals": True,

            "acquire_account": True,

            "acquire_balance_history": True,

            "acquire_equity_history": True,

            "acquire_symbols": True,

            "acquire_market_watch": True,

            "acquire_terminal": True,

            "acquire_server": True,

            "acquire_logs": True,

            "acquire_journal": True,

            "acquire_execution": True,

            "acquire_margin": True,

            "acquire_exposure": True,

            "acquire_statistics": True,

        }

        return ConnectorConfiguration(

            provider=provider,

            settings=settings,

        )

    def _build_gateway_connector_configuration(
        self,
        *,
        workspace_id: int,
        provider: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
    ) -> GatewayConnectorConfiguration:
        """
        Build the canonical Gateway Connector configuration.

        This constructor mirrors the actual Gateway Engine
        ConnectorConfiguration contract used by the verified
        real-IBKR integration test.

        Credentials are not stored in connector metadata.
        Provider connection parameters belong in settings.
        """

        normalized_provider = (
            provider.strip().lower()
        )

        normalized_gateway_type = (
            "ibkr_gateway"
            if normalized_provider in {
                "interactive_brokers",
                "interactive brokers",
                "interactive brokers desktop",
                "interactive_brokers_gateway",
                "ibkr",
                "ibkr desktop",
                "ibkr gateway",
                "ibkr_gateway",
                "tws",
                "trader workstation",
                "trader workstation (tws)",
            }
            else "gateway"
        )

        settings = {
            "workspace_id": workspace_id,
            "environment": environment,
            "synchronization_profile": (
                synchronization_profile
            ),
            "evidence_categories": list(
                evidence_categories
            ),

            "auto_connect": False,
            "auto_reconnect": True,
            "auto_synchronize": False,

            "acquire_gateways": True,
            "acquire_sessions": True,
            "acquire_authentications": True,
            "acquire_endpoints": True,
            "acquire_connections": True,
            "acquire_accounts": True,
            "acquire_instruments": True,
            "acquire_market_data": True,
            "acquire_quotes": True,
            "acquire_orders": True,
            "acquire_executions": True,
            "acquire_positions": True,
            "acquire_trades": True,
        }

        return GatewayConnectorConfiguration(
            provider_name=normalized_provider,
            gateway_type=normalized_gateway_type,
            timeout_seconds=30,
            reconnect_attempts=3,
            reconnect_delay_seconds=5.0,
            auto_reconnect=True,
            validate_evidence=True,
            translate_evidence=True,
            metadata={
                "workspace_id": workspace_id,
                "environment": environment,
                "synchronization_profile": (
                    synchronization_profile
                ),
                "evidence_categories": list(
                    evidence_categories
                ),
                "service": "provider_connections",
            },
            settings=settings,
        )

    def _build_gateway_connector(
        self,
        *,
        workspace_id: int,
        provider: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any],
    ) -> GatewayConnector:
        """
        Compose the canonical Gateway Connector.

        This method performs composition only.
        It does not connect or synchronize.
        """

        adapter = self._resolve_gateway_adapter(
            provider=provider,
            environment=environment,
            credentials=credentials,
        )

        synchronizer = GatewaySynchronizer()

        normalization_manager = (
            create_normalization_manager()
        )

        translator_manager = (
            create_translation_manager()
        )

        validator = (
            GatewayEvidencePackageValidator()
        )

        configuration = (
            self._build_gateway_connector_configuration(
                workspace_id=workspace_id,
                provider=provider,
                environment=environment,
                synchronization_profile=(
                    synchronization_profile
                ),
                evidence_categories=(
                    evidence_categories
                ),
            )
        )

        return GatewayConnector(
            configuration,
            adapter=adapter,
            synchronizer=synchronizer,
            normalization_manager=normalization_manager,
            translator_manager=translator_manager,
            validator=validator,
        )

    # --------------------------------------------------------
    # Desktop Connections
    # --------------------------------------------------------

    def test_desktop_connection(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any] | None = None,
        credential_reference: str | None = None,
    ) -> DesktopConnectionResponse:
        """Temporarily connect and run provider-native verification without syncing."""
        self._ensure_desktop_engine_running()

        provider_key = " ".join(str(provider or "").strip().lower().split())
        runtime_credentials, _ = prepare_desktop_connection_credentials(
            provider=provider,
            credentials=credentials,
            credential_reference=credential_reference,
        )

        supported_evidence = (
            evidence_categories
            or self._supported_evidence_categories(provider)
        )

        # Pairing-agent providers need a persisted connection and its generated
        # pairing credential before the provider-side agent can authenticate.
        if provider_key in {"metatrader 4", "mt4", "motivewave"}:
            test_message = (
                f"{provider} uses a paired desktop bridge. Create the connection, "
                "install/start its provider bridge, complete pairing, and then "
                "use Verify on the saved connection. This pre-create test cannot "
                "authenticate an agent that has not yet received its pairing token."
            )
            verified = False
        elif provider_key in {"tradestation", "trade station", "trade_station"}:
            # A TradeStation OAuth exchange can rotate the refresh token. A
            # pre-create test has no durable ProviderConnection on which TTL
            # can safely persist that rotation, so authenticate after creation.
            test_message = (
                "TradeStation uses TTL-managed OAuth. Create the Provider "
                "Connection first; TTL will authenticate and discover permitted "
                "accounts. Then use Verify on the saved connection. Refresh-token "
                "rotation is preserved against the durable connection."
            )
            verified = False
        else:
            temporary_provider = None
            verified = False
            cleanup_complete = True
            test_message = (
                f"{provider} did not complete a provider-native connection test."
            )
            try:
                temporary_provider = self._build_desktop_provider(
                    workspace_id=workspace_id,
                    provider=provider,
                    environment=environment,
                    credentials=runtime_credentials,
                )
                temporary_provider.connect()

                if not bool(temporary_provider.connected):
                    raise ConnectionError(
                        f"{provider} did not report an established provider connection."
                    )

                expected_account_id = (
                    runtime_credentials.get("account_id")
                    or runtime_credentials.get("ctid_trader_account_id")
                    or runtime_credentials.get("ctidTraderAccountId")
                    or runtime_credentials.get("account")
                    or runtime_credentials.get("login")
                    or runtime_credentials.get("account_number")
                    or runtime_credentials.get("user")
                )
                expected_server = (
                    runtime_credentials.get("server")
                    or runtime_credentials.get("broker_server")
                )
                result = temporary_provider.verify(
                    expected_provider=provider,
                    expected_account_id=(
                        str(expected_account_id)
                        if expected_account_id not in (None, "")
                        else None
                    ),
                    expected_server=(
                        str(expected_server)
                        if expected_server not in (None, "")
                        else None
                    ),
                )
                verified = bool(getattr(result, "verified", False))
                if verified:
                    test_message = (
                        f"{provider} connected and passed provider-native identity "
                        "verification. No evidence synchronization was performed."
                    )
                else:
                    failures = [
                        f"{getattr(check, 'name', 'verification')}: "
                        f"{getattr(check, 'message', 'check failed')}"
                        for check in (getattr(result, "failed_checks", ()) or ())
                    ]
                    details = "; ".join(failures[:5])
                    test_message = (
                        f"{provider} connected, but provider-native verification "
                        "did not pass."
                        + (f" Failed checks: {details}" if details else "")
                    )
            except Exception as exc:
                details = getattr(exc, "as_detail", None)
                safe_detail = details() if callable(details) else None
                if isinstance(safe_detail, dict) and safe_detail.get("message"):
                    error_message = str(safe_detail["message"])
                elif isinstance(exc, CTraderAuthorizationError):
                    error_message = str(exc)
                elif type(exc).__name__ in {
                    "MT5RuntimeUnavailableError",
                    "CTraderSdkUnavailableError",
                    "CTraderReauthorizationRequired",
                }:
                    error_message = str(exc)
                else:
                    error_message = (
                        f"{type(exc).__name__}. Check the configured endpoint, "
                        "provider credentials, local agent and runtime logs."
                    )
                test_message = (
                    f"{provider} provider connection test failed: {error_message}"
                )
            finally:
                if temporary_provider is not None:
                    try:
                        temporary_provider.disconnect()
                    except Exception:
                        cleanup_complete = False
                        _LOGGER.warning(
                            "Desktop temporary connection cleanup failed for provider=%s",
                            provider,
                        )

            if not cleanup_complete:
                verified = False
                test_message = (
                    f"{provider} connected or verified, but temporary runtime "
                    "cleanup failed. The connection test is therefore not accepted."
                )

        connection = self._connection_overview(
            workspace_id=workspace_id,
            provider=provider,
            connection_name=connection_name,
            environment=environment,
            synchronization_profile=synchronization_profile,
            evidence_categories=supported_evidence,
        )
        discovery = self._provider_discovery(
            provider=provider,
            evidence_categories=supported_evidence,
        )
        synchronization = self._synchronization_overview(
            evidence_categories=supported_evidence,
        )

        return self._desktop_response(
            success=verified,
            message=test_message,
            connection=connection,
            discovery=discovery,
            synchronization=synchronization,
        )

    def test_gateway_connection(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any] | None = None,
        credential_reference: str | None = None,
    ) -> dict[str, Any]:
        """Test Gateway connectivity/authentication without synchronizing evidence."""
        connection_name = " ".join(connection_name.strip().split())
        provider = provider.strip()
        runtime_credentials, _ = prepare_provider_connection_credentials(
            credentials=credentials,
            credential_reference=credential_reference,
        )
        connector = None
        adapter = None
        connected = False
        cleanup_complete = True
        error_payload: dict[str, str] | None = None
        result_payload: dict[str, Any]
        is_ibkr_gateway = False
        account_ids: list[str] = []

        try:
            connector = self._build_gateway_connector(
                workspace_id=workspace_id,
                provider=provider,
                environment=environment,
                synchronization_profile=synchronization_profile or "institutional",
                evidence_categories=list(evidence_categories or []),
                credentials=runtime_credentials,
            )
            adapter = connector.adapter
            connector.initialize()
            connector.connect()

            connected_value = getattr(adapter, "is_connected", False)
            connected = bool(connected_value() if callable(connected_value) else connected_value)
            if not connected:
                raise ConnectionError(
                    f"{provider} connector returned without an established connection."
                )

            provider_key = provider.strip().lower().replace("-", "_")
            adapter_provider_key = str(getattr(adapter, "provider_name", "") or "").strip().lower().replace("-", "_")
            gateway_type = getattr(adapter, "gateway_type", None)
            gateway_type_value = getattr(gateway_type, "value", gateway_type)
            is_ibkr_gateway = (
                provider_key in {
                    "interactive_brokers", "interactive brokers", "interactive brokers desktop",
                    "ibkr", "ibkr desktop", "ibkr gateway", "ibkr_gateway",
                    "interactive brokers gateway", "interactive_brokers_gateway",
                    "tws", "trader workstation", "trader workstation (tws)",
                }
                or adapter_provider_key in {"interactive_brokers", "ibkr", "interactive_brokers_gateway"}
                or str(gateway_type_value or "").strip().lower() == "ibkr_gateway"
            )
            if is_ibkr_gateway:
                discover_accounts = getattr(adapter, "discover_accounts", None)
                if not callable(discover_accounts):
                    raise RuntimeError("IBKR Gateway adapter does not expose managed-account discovery.")
                account_ids = list(discover_accounts() or [])
                if not account_ids:
                    raise RuntimeError("IBKR Gateway returned no managed accounts.")

            gateway_type = getattr(adapter, "gateway_type", None)
            gateway_type_value = getattr(gateway_type, "value", gateway_type)
            provider_version = getattr(adapter, "provider_version", None)
            verification_scope = (
                "provider_account_discovery"
                if is_ibkr_gateway
                else "transport_only"
                if provider.lower() in {"grpc", "grpc services"}
                else "provider_connection"
            )
            result_payload = {
                "success": True,
                "message": (
                    "IBKR Gateway connection and managed-account discovery verified."
                    if is_ibkr_gateway
                    else "Gateway provider connectivity test completed successfully."
                ),
                "connection": {
                    "workspace_id": workspace_id,
                    "provider": provider,
                    "connection_name": connection_name,
                    "environment": environment,
                    "synchronization_profile": synchronization_profile,
                    "connection_status": "connected",
                },
                "discovery": {
                    "provider": provider,
                    "provider_registered": True,
                    "provider_version": provider_version,
                    "gateway_type": gateway_type_value,
                    "connected": True,
                    "verified": verification_scope != "transport_only" and (not is_ibkr_gateway or bool(account_ids)),
                    "verification_scope": verification_scope,
                    "account_ids": account_ids,
                    "account_count": len(account_ids),
                    "evidence_categories": list(evidence_categories or []),
                    "evidence_counts": {},
                    "synchronization_id": None,
                    "metadata": {},
                },
                "synchronization": {
                    "successful": False,
                    "not_attempted": True,
                    "reason": "Connectivity testing does not acquire or publish evidence.",
                    "synchronization_id": None,
                    "evidence_count": 0,
                    "evidence_counts": {},
                    "validation_errors": [],
                    "translation_errors": [],
                    "warnings": [],
                    "statistics": None,
                },
                "runtime": {
                    "state": getattr(
                        getattr(adapter, "state", None),
                        "value",
                        getattr(adapter, "state", "unknown"),
                    ),
                    "health": "healthy" if connected else "unhealthy",
                    "adapter": adapter.__class__.__name__,
                    "connector": connector.__class__.__name__,
                },
            }
        except Exception as exc:
            if is_ibkr_gateway:
                # The broker socket may have opened, but a failed managed-
                # account callback is not a verified usable connection.
                connected = False
            error_payload = {
                "type": type(exc).__name__,
                "message": (str(exc).strip() or "Unknown Gateway connection test error.")[:1000],
            }
            result_payload = {
                "success": False,
                "message": f"Gateway provider connection test failed: {error_payload['message']}",
                "connection": {
                    "workspace_id": workspace_id,
                    "provider": provider,
                    "connection_name": connection_name,
                    "environment": environment,
                    "synchronization_profile": synchronization_profile,
                    "connection_status": "connected" if connected else "disconnected",
                },
                "discovery": {
                    "provider": provider.lower(),
                    "provider_registered": adapter is not None,
                    "provider_version": getattr(adapter, "provider_version", None) if adapter is not None else None,
                    "connected": connected,
                    "verified": False,
                    "verification_scope": "provider_account_discovery" if is_ibkr_gateway else "provider_connection",
                    "account_ids": account_ids,
                    "account_count": len(account_ids),
                    "evidence_categories": list(evidence_categories or []),
                    "evidence_counts": {},
                    "synchronization_id": None,
                    "metadata": {},
                },
                "synchronization": {
                    "successful": False,
                    "not_attempted": True,
                    "reason": "Connectivity test failed before evidence acquisition.",
                    "synchronization_id": None,
                    "evidence_count": 0,
                    "evidence_counts": {},
                    "validation_errors": [],
                    "translation_errors": [],
                    "warnings": [],
                    "error": error_payload,
                    "statistics": None,
                },
                "runtime": {
                    "state": getattr(
                        getattr(adapter, "state", None),
                        "value",
                        getattr(adapter, "state", "unknown") if adapter is not None else "uninitialized",
                    ),
                    "health": "unhealthy",
                    "adapter": adapter.__class__.__name__ if adapter is not None else None,
                    "connector": connector.__class__.__name__ if connector is not None else None,
                },
                "error": error_payload,
            }
        finally:
            if connector is not None:
                try:
                    connector.disconnect()
                except Exception:
                    cleanup_complete = False
                    _LOGGER.exception("Gateway connectivity-test cleanup failed")
            elif adapter is not None:
                try:
                    adapter.disconnect()
                except Exception:
                    cleanup_complete = False
                    _LOGGER.exception("Gateway connectivity-test adapter cleanup failed")

        result_payload["cleanup_complete"] = cleanup_complete
        if not cleanup_complete:
            result_payload["success"] = False
            result_payload["cleanup_error"] = "gateway_test_cleanup_failed"
            result_payload["message"] = (
                "Gateway connectivity test completed, but runtime cleanup failed. "
                "The staged connection requires cleanup recovery."
            )
        return result_payload


    @staticmethod
    def _existing_ibkr_paired_connection_summary(connection: ProviderConnection) -> dict[str, Any]:
        """Return an idempotent, non-secret summary for a saved paired IBKR connection."""
        configuration = connection.configuration or {}
        bridge = configuration.get("ibkr_bridge") if isinstance(configuration, Mapping) else {}
        bridge = bridge if isinstance(bridge, Mapping) else {}
        return {
            **ProviderConnectionsService._existing_connection_summary(connection),
            "bridge_required": True,
            "bridge_mode": "paired_https",
            "bridge_pairing_state": str(bridge.get("pairing_state") or "pending"),
            "bridge_name": str(bridge.get("name") or "TTL IBKR Local Bridge"),
            "bridge_version": str(bridge.get("version") or "1.0"),
            "bridge_download_url": (
                f"/api/workspaces/{int(connection.workspace_id)}/provider-connections/"
                f"{quote(str(connection.id), safe='')}/bridge/download"
            ),
            "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
            "local_port": int(bridge.get("local_port") or 4002),
            "client_id": int(bridge.get("client_id") or 1),
        }

    def create_gateway_connection(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any] | None = None,
        credential_reference: str | None = None,
        db: Any | None = None,
        actor_user_id: int | None = None,
    ) -> dict[str, Any]:
        """Create a Gateway connection after pre-network capacity staging."""
        connection_name = " ".join(connection_name.strip().split())
        provider = provider.strip()
        provider_key = provider.lower()
        normalized_credentials, persisted_credential_config = prepare_provider_connection_credentials(
            credentials=credentials,
            credential_reference=credential_reference,
        )
        runtime_connection_id = f"{workspace_id}:{provider}:{connection_name}"
        existing = self._find_existing_connection_for_create(
            workspace_id=workspace_id, connection_id=runtime_connection_id,
            provider=provider, connection_name=connection_name,
            engine="gateway_trading_engine", environment=environment,
            synchronization_profile=synchronization_profile,
            evidence_categories=evidence_categories, db=db,
        )
        if existing is not None:
            existing_configuration = existing.configuration or {}
            existing_bridge = (
                existing_configuration.get("ibkr_bridge")
                if isinstance(existing_configuration, Mapping) else None
            )
            if (
                provider_key in {
                    "interactive_brokers", "interactive brokers", "interactive brokers desktop",
                    "interactive_brokers_gateway", "ibkr", "ibkr desktop",
                    "ibkr gateway", "ibkr_gateway", "tws",
                    "trader workstation", "trader workstation (tws)",
                }
                and isinstance(existing_bridge, Mapping)
                and str(existing_bridge.get("mode") or "") == "paired_https"
            ):
                return self._existing_ibkr_paired_connection_summary(existing)
            return self._existing_connection_summary(existing)

        is_ibkr = provider_key in {
            "interactive_brokers", "interactive brokers", "interactive brokers desktop",
            "interactive_brokers_gateway", "ibkr", "ibkr desktop",
            "ibkr gateway", "ibkr_gateway", "tws",
            "trader workstation", "trader workstation (tws)",
        }
        # New hosted IBKR connections use a local loopback bridge by default.
        # Existing/direct connections remain readable when an explicit host is supplied.
        if is_ibkr and not (
            (credentials or {}).get("host")
            or (credentials or {}).get("ibkr_host")
            or os.getenv("IBKR_HOST")
        ):
            try:
                local_port = int((credentials or {}).get("port") or os.getenv("IBKR_PORT") or 4002)
                client_id = int((credentials or {}).get("client_id") or os.getenv("IBKR_CLIENT_ID") or 1)
            except (TypeError, ValueError) as exc:
                raise ValueError("IBKR Gateway port and client ID must be integers.") from exc
            if not 1 <= local_port <= 65535 or client_id < 0:
                raise ValueError("IBKR Gateway port must be 1-65535 and client ID cannot be negative.")
            pairing_token = secrets.token_urlsafe(36)
            pairing_config = {
                "mode": "paired_https",
                "name": "TTL IBKR Local Bridge",
                "version": "1.0",
                "pairing_state": "pending",
                "pairing_token_sha256": hashlib.sha256(pairing_token.encode("utf-8")).hexdigest(),
                "pairing_token_envelope": seal_ibkr_bridge_pairing_token(pairing_token),
                "local_port": local_port,
                "client_id": client_id,
                "runtime_state": {},
            }
            runtime_connection = ProviderConnection(
                id=runtime_connection_id, workspace_id=workspace_id,
                connection_name=connection_name, provider=provider,
                engine="gateway_trading_engine",
                environment=ConnectionEnvironment(environment.lower()),
                configuration={
                    **persisted_credential_config,
                    "synchronization_profile": synchronization_profile,
                    "evidence_categories": list(evidence_categories),
                    "ibkr_bridge": pairing_config,
                },
                status=ConnectionStatus.WAITING_FOR_BRIDGE,
                health=ConnectionHealth.UNKNOWN,
                connected=False, verified=False,
            )
            staged, staged_existing = self._stage_provider_connection_create(
                runtime_connection, db=db, actor_user_id=actor_user_id,
            )
            if staged_existing is not None:
                return self._existing_ibkr_paired_connection_summary(staged_existing)

            bridge_credentials = {
                "pairing_token": pairing_token,
                "port": local_port,
                "client_id": client_id,
                "workspace_id": int(workspace_id),
                "connection_id": runtime_connection_id,
                "connection_mode": "paired_https",
            }
            try:
                connector = self._build_gateway_connector(
                    workspace_id=workspace_id,
                    provider=provider,
                    environment=environment,
                    synchronization_profile=synchronization_profile or "institutional",
                    evidence_categories=evidence_categories,
                    credentials=bridge_credentials,
                )
                gateway_provider = BaseGatewayProvider(
                    self._gateway_provider_descriptor(connector.adapter), connector,
                )
                gateway_provider.initialize()
            except Exception:
                if staged:
                    self._abort_staged_provider_connection_create(
                        runtime_connection, db=db, cleanup_complete=True,
                        error_code="ibkr_paired_gateway_composition_failed",
                    )
                raise

            runtime = RuntimeConnection(connection=runtime_connection, provider=gateway_provider)
            if staged:
                registered_connection = self._finalize_staged_provider_connection_create(
                    runtime, db=db, actor_user_id=actor_user_id,
                )
            else:
                registered_connection = self._register_connection(
                    runtime, db=db, actor_user_id=actor_user_id,
                )
            if registered_connection is not runtime_connection:
                return self._existing_ibkr_paired_connection_summary(registered_connection)
            return {
                "id": runtime_connection.id,
                "provider": runtime_connection.provider,
                "connection_name": runtime_connection.connection_name,
                "status": runtime_connection.status.value,
                "synchronization_profile": synchronization_profile,
                "created_at": runtime_connection.created_at,
                "bridge_required": True,
                "bridge_mode": "paired_https",
                "bridge_pairing_state": "pending",
                "bridge_name": "TTL IBKR Local Bridge",
                "bridge_version": "1.0",
                "bridge_download_url": f"/api/workspaces/{workspace_id}/provider-connections/{quote(runtime_connection.id, safe='')}/bridge/download",
                "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
                "local_port": local_port,
                "client_id": client_id,
            }

        if is_ibkr:
            normalized_credentials.setdefault("port", int(os.getenv("IBKR_PORT", "4002")))
            normalized_credentials.setdefault("client_id", int(os.getenv("IBKR_CLIENT_ID", "1")))

        runtime_connection = ProviderConnection(
            id=runtime_connection_id, workspace_id=workspace_id,
            connection_name=connection_name, provider=provider,
            engine="gateway_trading_engine",
            environment=ConnectionEnvironment(environment.lower()),
            configuration={
                **persisted_credential_config,
                "synchronization_profile": synchronization_profile,
                "evidence_categories": list(evidence_categories),
            },
            status=ConnectionStatus.CONNECTING, health=ConnectionHealth.UNKNOWN,
            connected=False, verified=False,
        )
        staged, staged_existing = self._stage_provider_connection_create(
            runtime_connection, db=db, actor_user_id=actor_user_id,
        )
        if staged_existing is not None:
            return self._existing_connection_summary(staged_existing)

        # With all release gates disabled, preserve the existing V1 test-then-
        # connect lifecycle. The metered path avoids a throwaway test session:
        # it tests the same provider connection that will be persisted.
        try:
            if not staged:
                test_result = self.test_gateway_connection(
                    workspace_id=workspace_id, provider=provider,
                    connection_name=connection_name, environment=environment,
                    synchronization_profile=synchronization_profile,
                    evidence_categories=evidence_categories,
                    credentials=credentials,
                    credential_reference=credential_reference,
                )
                if not test_result.get("success") or not test_result.get("cleanup_complete", True):
                    raise RuntimeError(test_result.get("message", "Gateway connection test failed."))

            # Connector construction is local composition; no provider I/O occurs.
            connector = self._build_gateway_connector(
                workspace_id=workspace_id, provider=provider, environment=environment,
                synchronization_profile=synchronization_profile or "institutional",
                evidence_categories=evidence_categories, credentials=normalized_credentials,
            )
            gateway_provider = BaseGatewayProvider(
                self._gateway_provider_descriptor(connector.adapter), connector,
            )
        except Exception:
            if staged:
                self._abort_staged_provider_connection_create(
                    runtime_connection, db=db, cleanup_complete=True,
                    error_code="gateway_provider_composition_failed",
                )
            raise

        runtime = RuntimeConnection(connection=runtime_connection, provider=gateway_provider)
        try:
            gateway_provider.initialize()
            gateway_provider.connect()

            adapter = connector.adapter
            provider_key = provider.strip().lower().replace("-", "_")
            adapter_provider_key = str(getattr(adapter, "provider_name", "") or "").strip().lower().replace("-", "_")
            gateway_type = getattr(adapter, "gateway_type", None)
            gateway_type_value = getattr(gateway_type, "value", gateway_type)
            is_ibkr_gateway = (
                provider_key in {
                    "interactive_brokers", "interactive brokers", "interactive brokers desktop",
                    "ibkr", "ibkr desktop", "ibkr gateway", "ibkr_gateway",
                    "interactive brokers gateway", "interactive_brokers_gateway",
                    "tws", "trader workstation", "trader workstation (tws)",
                }
                or adapter_provider_key in {"interactive_brokers", "ibkr", "interactive_brokers_gateway"}
                or str(gateway_type_value or "").strip().lower() == "ibkr_gateway"
            )
            if is_ibkr_gateway:
                discover_accounts = getattr(adapter, "discover_accounts", None)
                if not callable(discover_accounts):
                    raise RuntimeError("IBKR Gateway adapter does not expose managed-account discovery.")
                if not list(discover_accounts() or []):
                    raise RuntimeError("IBKR Gateway returned no managed accounts during durable connection creation.")
        except Exception:
            if staged:
                self._abort_staged_provider_connection_create(
                    runtime_connection, db=db, runtime=runtime,
                    error_code="gateway_provider_create_or_validation_failed",
                )
            else:
                self._disconnect_runtime_after_failed_create(runtime)
            raise

        rotated_refresh_token = getattr(getattr(connector, "adapter", None), "refresh_token", None)
        current_refresh_token = normalized_credentials.get("refresh_token")
        if (
            rotated_refresh_token not in (None, "")
            and str(rotated_refresh_token) != str(current_refresh_token or "")
        ):
            try:
                runtime_connection.configuration = persist_provider_credential_overrides(
                    dict(runtime_connection.configuration or {}),
                    {"refresh_token": str(rotated_refresh_token)},
                )
            except CredentialReferenceError as exc:
                if staged:
                    self._abort_staged_provider_connection_create(
                        runtime_connection,
                        db=db,
                        runtime=runtime,
                        error_code="gateway_credential_rotation_store_unavailable",
                    )
                else:
                    self._disconnect_runtime_after_failed_create(runtime)
                raise RuntimeError(
                    "The provider rotated its OAuth refresh token, but encrypted server-side "
                    "persistence is unavailable. Configure TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY "
                    "before retrying."
                ) from exc

        # Persist only the safe configuration fragment created before provider
        # I/O plus an encrypted provider-issued refresh-token override. Adapter
        # credentials and rotated tokens are never stored as plaintext.
        runtime_connection.configuration = dict(runtime_connection.configuration or {})
        runtime_connection.status = ConnectionStatus.CONNECTED
        runtime_connection.health = ConnectionHealth.HEALTHY
        runtime_connection.connected = True
        runtime_connection.verified = False

        if staged:
            registered_connection = self._finalize_staged_provider_connection_create(
                runtime, db=db, actor_user_id=actor_user_id,
            )
        else:
            registered_connection = self._register_connection(
                runtime, db=db, actor_user_id=actor_user_id,
            )
        if registered_connection is not runtime_connection:
            return self._existing_connection_summary(registered_connection)

        return {
            "id": runtime_connection.id,
            "provider": runtime_connection.provider,
            "connection_name": runtime_connection.connection_name,
            "status": runtime_connection.status.value,
            "synchronization_profile": synchronization_profile,
            "created_at": runtime_connection.created_at,
        }




    def _synchronize_financial_batch(
        self,
        *,
        connection: ProviderConnection,
        batch: Any,
    ) -> dict[str, Any]:
        """
        Route a canonical FinancialSynchronizationBatch through the single
        broker-neutral evidence path.

        Financial Engine acquisition/translation/validation ends at the
        canonical financial batch. The Financial -> RawEvidence adapter then
        hands the batch to the existing UEA lifecycle for deduplication,
        provenance, canonicalization and publication.
        """

        raw_evidence = self.financial_raw_evidence_adapter.adapt_batch(
            batch,
            workspace_id=connection.workspace_id,
            provider_source_context_id=connection.configuration.get("provider_source_context_id"),
        )

        uea_result = self.financial_uea.synchronize_batch(
            raw_evidence,
        )

        registered = int(
            getattr(
                uea_result.metrics,
                "registered",
                0,
            )
        )
        published = int(
            getattr(
                uea_result.metrics,
                "published",
                0,
            )
        )
        failed = int(
            getattr(
                uea_result.metrics,
                "failed",
                0,
            )
        )
        duplicates = int(
            getattr(
                uea_result.metrics,
                "duplicates",
                0,
            )
        )

        registry_complete = (
            registered + duplicates >= len(raw_evidence)
            and failed == 0
            and not getattr(uea_result, "errors", None)
        )

        return {
            "raw_evidence_count": len(raw_evidence),
            "uea_synchronization_id": getattr(
                uea_result,
                "synchronization_id",
                None,
            ),
            "uea_status": getattr(
                getattr(uea_result, "status", None),
                "value",
                getattr(uea_result, "status", None),
            ),
            "registered": registered,
            "published": published,
            "failed": failed,
            "duplicates": duplicates,
            "successful": registry_complete,
            "errors": [
                {
                    "stage": error.stage,
                    "error": error.error,
                    "evidence_hash": error.evidence_hash,
                    "provider_name": error.provider_name,
                    "broker_account_id": error.broker_account_id,
                }
                for error in (
                    getattr(uea_result, "errors", None) or []
                )
            ],
        }

    def test_financial_connection(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any] | None = None,
        credential_reference: str | None = None,
    ) -> dict[str, Any]:
        """Connect/authenticate a Financial provider without persisting it."""
        runtime_credentials, _ = prepare_provider_connection_credentials(
            credentials=credentials,
            credential_reference=credential_reference,
        )
        financial_provider = self._build_financial_provider(
            workspace_id=workspace_id,
            provider=provider,
            environment=environment,
            credentials=runtime_credentials,
            connect=False,
        )
        try:
            financial_provider.connect()
            financial_provider.authenticate()
            success = bool(financial_provider.connected() and financial_provider.authenticated())
            return {
                "success": success,
                "message": (
                    "Financial provider connection authenticated successfully."
                    if success
                    else "Financial provider connection did not reach an authenticated state."
                ),
                "provider": provider,
                "environment": environment,
                "connection_name": connection_name,
                "synchronization_profile": synchronization_profile,
                "evidence_categories": list(evidence_categories or []),
            }
        finally:
            connector = getattr(financial_provider, "connector", None)
            disconnect = getattr(connector, "disconnect", None)
            if callable(disconnect):
                try:
                    disconnect()
                except Exception:
                    _LOGGER.warning("Financial test connector cleanup failed", exc_info=True)

    def verify_financial_connection(
        self,
        *,
        workspace_id: int,
        connection_id: str,
    ) -> dict[str, Any]:
        """Re-authenticate and persist verification for one Financial connection.

        Verification is deliberately limited to the Financial Engine's
        connection-scoped provider adapter. It does not acquire financial data,
        synchronize evidence, or publish anything into the Universal Evidence
        Adapter. A fresh connector authentication cycle is forced so a cached
        in-memory ``authenticated`` flag cannot make a stale verification pass.
        """
        runtime = self._load_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
            connect=False,
        )
        connection = runtime.connection
        engine = str(connection.engine or "").strip().lower()
        if engine not in {"financial", "financial_engine"}:
            raise ValueError(
                "Provider connection does not belong to the Financial Engine."
            )

        sync_session = self._get_synchronization_session(
            connection.id, workspace_id=int(connection.workspace_id),
        )
        if sync_session is not None and sync_session.get("status") == "running":
            raise RuntimeError("provider_connection_synchronization_in_progress")
        if connection.status == ConnectionStatus.SYNCHRONIZING:
            if not self._recover_stale_synchronization(connection):
                raise RuntimeError("provider_connection_synchronization_in_progress")

        provider = runtime.provider
        disconnect = getattr(provider, "disconnect", None)
        connect = getattr(provider, "connect", None)
        authenticate = getattr(provider, "authenticate", None)
        is_connected = getattr(provider, "connected", None)
        is_authenticated = getattr(provider, "authenticated", None)
        if not all(
            callable(item)
            for item in (disconnect, connect, authenticate, is_connected, is_authenticated)
        ):
            raise NotImplementedError(
                "Financial provider does not expose the required connection and authentication lifecycle."
            )

        checks: list[dict[str, Any]] = []
        failure: Exception | None = None
        failure_stage = "reset"
        cleanup_complete: bool | None = None
        connected = False
        authenticated = False

        try:
            # The Financial connector can retain an authenticated state in the
            # process registry. Reset it before checking credentials so the
            # authenticate call is executed for this verification request.
            disconnect()
            checks.append({
                "name": "runtime_state_reset",
                "passed": True,
                "message": "Previous in-memory authentication state was reset.",
            })

            failure_stage = "connect"
            connect()
            connected = bool(is_connected())
            checks.append({
                "name": "provider_connection",
                "passed": connected,
                "message": (
                    "Financial connector entered the connected state."
                    if connected
                    else "Financial connector did not enter the connected state."
                ),
            })
            if not connected:
                raise FinancialConnectionError(
                    "Financial provider connection was not established."
                )

            failure_stage = "authenticate"
            authenticate()
            authenticated = bool(is_authenticated())
            checks.append({
                "name": "provider_authentication",
                "passed": authenticated,
                "message": (
                    "Financial provider authentication succeeded."
                    if authenticated
                    else "Financial provider authentication was not confirmed."
                ),
            })
            if not authenticated:
                raise FinancialAuthenticationError(
                    "Financial provider authentication was not confirmed."
                )

        except Exception as exc:
            # Do not return exception messages: provider errors may contain
            # endpoint details, OAuth response bodies, or credential material.
            failure = exc
            _LOGGER.warning(
                "Financial provider verification failed: connection_id=%s stage=%s error_type=%s",
                connection.id,
                failure_stage,
                type(exc).__name__,
            )
            try:
                disconnect()
                cleanup_complete = True
            except Exception as cleanup_exc:
                cleanup_complete = False
                _LOGGER.warning(
                    "Financial provider verification cleanup failed: connection_id=%s error_type=%s",
                    connection.id,
                    type(cleanup_exc).__name__,
                )

            connected = False
            authenticated = False
            if not any(item["name"] == "runtime_state_reset" for item in checks):
                checks.append({
                    "name": "runtime_state_reset",
                    "passed": False,
                    "message": "Previous in-memory authentication state could not be reset.",
                })
            if not any(item["name"] == "provider_connection" for item in checks):
                checks.append({
                    "name": "provider_connection",
                    "passed": False,
                    "message": "Financial provider connection could not be confirmed.",
                })
            if not any(item["name"] == "provider_authentication" for item in checks):
                checks.append({
                    "name": "provider_authentication",
                    "passed": False,
                    "message": (
                        "Authentication was not attempted because the connection check failed."
                        if failure_stage in {"reset", "connect"}
                        else "Financial provider authentication could not be confirmed."
                    ),
                })
            if cleanup_complete is False:
                checks.append({
                    "name": "runtime_cleanup",
                    "passed": False,
                    "message": "Financial provider runtime cleanup could not be confirmed.",
                })

        verified = failure is None and connected and authenticated
        connection.connected = bool(verified)
        connection.verified = bool(verified)
        if verified:
            connection.status = ConnectionStatus.CONNECTED
            connection.health = ConnectionHealth.HEALTHY
        else:
            connection.status = (
                ConnectionStatus.DISCONNECTED
                if cleanup_complete is not False
                else ConnectionStatus.FAILED
            )
            connection.health = ConnectionHealth.ERROR

        connection.updated_at = datetime.utcnow()
        # Persistence is deliberately outside the provider exception handler:
        # a failed database write must fail the request rather than report a
        # verification state that was not durably recorded.
        self.persistence.update(connection)

        error_code = None
        error_type = None
        if failure is not None:
            error_code = f"financial_provider_{failure_stage}_failed"
            error_type = type(failure).__name__

        return {
            "connection_id": connection.id,
            "workspace_id": connection.workspace_id,
            "provider": connection.provider,
            "engine": connection.engine,
            "verified": bool(verified),
            "connected": bool(connection.connected),
            "authenticated": bool(verified),
            "status": connection.status.value,
            "health": connection.health.value,
            "checks": checks,
            "error": error_code,
            "error_type": error_type,
            "cleanup_complete": cleanup_complete,
        }

    def create_financial_connection(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any] | None = None,
        credential_reference: str | None = None,
        db: Any | None = None,
        actor_user_id: int | None = None,
    ) -> dict[str, Any]:
        """Create a Financial connection after pre-network capacity reservation."""
        provider = provider.strip()
        connection_name = " ".join(connection_name.strip().split())
        runtime_credentials, persisted_credential_config = prepare_provider_connection_credentials(
            credentials=credentials,
            credential_reference=credential_reference,
        )
        connection_environment = ConnectionEnvironment(environment.lower())
        runtime_connection_id = f"{workspace_id}:{provider}:{connection_name}"
        existing = self._find_existing_connection_for_create(
            workspace_id=workspace_id, connection_id=runtime_connection_id,
            provider=provider, connection_name=connection_name,
            engine="financial_engine", environment=environment,
            synchronization_profile=synchronization_profile,
            evidence_categories=evidence_categories, db=db,
        )
        if existing is not None:
            return self._existing_connection_summary(existing)

        # Pure provider composition and credential validation happen before
        # staging; connect/authenticate are strictly after capacity commit.
        financial_provider = self._build_financial_provider(
            workspace_id=workspace_id, provider=provider, environment=environment,
            credentials=runtime_credentials, connect=False,
        )

        runtime_connection = ProviderConnection(
            id=runtime_connection_id, workspace_id=workspace_id,
            connection_name=connection_name, provider=provider,
            engine="financial_engine", environment=connection_environment,
            configuration={
                **persisted_credential_config,
                "synchronization_profile": synchronization_profile,
                "evidence_categories": list(evidence_categories),
            },
            status=ConnectionStatus.CONNECTING, health=ConnectionHealth.UNKNOWN,
            connected=False, verified=False,
        )
        staged, staged_existing = self._stage_provider_connection_create(
            runtime_connection, db=db, actor_user_id=actor_user_id,
        )
        if staged_existing is not None:
            return self._existing_connection_summary(staged_existing)

        runtime = RuntimeConnection(connection=runtime_connection, provider=financial_provider)
        try:
            financial_provider.connect()
            financial_provider.authenticate()
        except Exception:
            if staged:
                self._abort_staged_provider_connection_create(
                    runtime_connection, db=db, runtime=runtime,
                    error_code="financial_provider_authentication_failed",
                )
            else:
                self._disconnect_runtime_after_failed_create(runtime)
            raise

        financial_provider.connection_id = runtime_connection.id
        runtime_connection.status = ConnectionStatus.CONNECTED
        runtime_connection.health = ConnectionHealth.HEALTHY
        runtime_connection.connected = bool(financial_provider.connected())
        runtime_connection.verified = bool(financial_provider.authenticated())

        if staged:
            registered_connection = self._finalize_staged_provider_connection_create(
                runtime, db=db, actor_user_id=actor_user_id,
            )
        else:
            registered_connection = self._register_connection(
                runtime, db=db, actor_user_id=actor_user_id,
            )
        if registered_connection is not runtime_connection:
            return self._existing_connection_summary(registered_connection)

        return {
            "id": runtime_connection.id,
            "provider": runtime_connection.provider,
            "connection_name": runtime_connection.connection_name,
            "engine": runtime_connection.engine,
            "environment": runtime_connection.environment.value,
            "status": runtime_connection.status.value,
            "health": runtime_connection.health.value,
            "verified": runtime_connection.verified,
            "created_at": runtime_connection.created_at,
        }



    def create_desktop_connection(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any] | None = None,
        credential_reference: str | None = None,
        db: Any | None = None,
        actor_user_id: int | None = None,
        defer_runtime_activation: bool = False,
        ctrader_account_identity_ciphertext: str | None = None,
        ctrader_account_ref: str | None = None,
        ctrader_enrollment_id: str | None = None,
        ctrader_account_projection: dict[str, Any] | None = None,
        ctrader_enrollment_token_bundle: dict[str, str] | None = None,
        native_connector_enrollment_id: str | None = None,
        native_connector_id: str | None = None,
        native_account_identity_ciphertext: str | None = None,
        native_account_ref: str | None = None,
        native_account_projection: dict[str, Any] | None = None,
    ) -> DesktopConnectionCreateResponse:
        """Create a Desktop connection after pre-network capacity reservation.

        Enrollment finalization may persist a preauthorized or paired
        provider as DISCONNECTED without opening its native session. The
        normal path is unchanged; only explicit cTrader OAuth finalization or
        an approved native-connector account selection may request deferred
        activation.
        """
        from app.services.entitlements_v2.provider_connection_capacity import (
            provider_connection_metering_enabled,
        )

        provider_key = " ".join(provider.strip().lower().split())
        provider = provider.strip()
        native_bridge_mt5 = provider_key in {"metatrader 5", "metatrader5", "mt5"} and not credential_reference

        metering_enabled = provider_connection_metering_enabled()
        # Preserve the established non-metered startup sequence for hosted
        # providers. Native MT5 is created inert on the API host; the approved
        # Windows Agent owns the terminal session and starts only after the
        # exact adapter's certification gate passes at acquisition time.
        if not metering_enabled and not defer_runtime_activation and not native_bridge_mt5:
            self._ensure_desktop_engine_running()
        native_connector_deferred = False
        if defer_runtime_activation and provider_key in {"ctrader", "c trader"}:
            if (
                not ctrader_account_identity_ciphertext
                or not ctrader_account_ref
                or not ctrader_enrollment_id
            ):
                raise ValueError("cTrader enrollment finalization requires an encrypted account identity and enrollment binding.")
            token_bundle = dict(ctrader_enrollment_token_bundle or {})
            if (
                set(token_bundle) != {"access_token", "refresh_token"}
                or any(not isinstance(value, str) or not value.strip() for value in token_bundle.values())
            ):
                raise ValueError("cTrader enrollment finalization requires a complete server-held OAuth token pair.")
            if any((
                native_connector_enrollment_id,
                native_connector_id,
                native_account_identity_ciphertext,
                native_account_ref,
                native_account_projection,
            )):
                raise ValueError("Native connector enrollment fields cannot be mixed with cTrader OAuth finalization.")
        elif defer_runtime_activation:
            from app.services.provider_connections.enrollment_v2 import (
                PROVIDER_ENROLLMENT_CATALOG,
                ProviderEnrollmentError,
            )

            provider_code = {
                "metatrader 4": "metatrader_4",
                "metatrader4": "metatrader_4",
                "mt4": "metatrader_4",
                "metatrader 5": "metatrader_5",
                "metatrader5": "metatrader_5",
                "mt5": "metatrader_5",
                "motivewave": "motivewave",
                "ninjatrader": "ninjatrader",
                "ninja trader": "ninjatrader",
                "quantower": "quantower",
                "sierra chart": "sierra_chart",
                "sierra_chart": "sierra_chart",
                "multicharts": "multicharts",
                "multi charts": "multicharts",
                "interactive brokers desktop": "interactive_brokers",
                "interactive brokers": "interactive_brokers",
                "interactive_brokers": "interactive_brokers",
                "trading technologies": "trading_technologies",
                "trading_technologies": "trading_technologies",
            }.get(provider_key, provider_key.replace(" ", "_").replace("-", "_"))
            descriptor = PROVIDER_ENROLLMENT_CATALOG.get(provider_code)
            if (
                descriptor is None
                or not descriptor.get("connector_required")
                or descriptor.get("authorization_method") != "native_connector"
                or descriptor.get("availability") != "available"
            ):
                raise ValueError("Deferred native connection creation requires an available native connector provider.")
            if not all((
                native_connector_enrollment_id,
                native_connector_id,
                native_account_identity_ciphertext,
                native_account_ref,
            )):
                raise ValueError("Native connector finalization requires an encrypted account identity and connector/enrollment binding.")
            if ctrader_enrollment_token_bundle is not None:
                raise ValueError("Native connector finalization cannot accept OAuth token bundles.")
            ordinary_credentials = dict(credentials or {})
            sensitive_account_keys = {
                "account_id", "ctid_trader_account_id", "ctidTraderAccountId",
                "login", "password", "secret", "access_token", "refresh_token",
            }
            if any(key in ordinary_credentials for key in sensitive_account_keys):
                raise ValueError("Native connector account identity and credentials cannot be supplied as ordinary connection credentials.")
            native_connector_deferred = True
        else:
            if ctrader_enrollment_token_bundle is not None or any((
                native_connector_enrollment_id,
                native_connector_id,
                native_account_identity_ciphertext,
                native_account_ref,
                native_account_projection,
            )):
                raise ValueError("Server-held enrollment material is not accepted outside deferred enrollment finalization.")

        # Browser/API credential validation remains strict. Enrollment OAuth
        # tokens arrive through the separate server-only argument above and
        # are merged only into the in-memory runtime credential dictionary.
        desktop_credentials, persisted_credential_config = prepare_desktop_connection_credentials(
            provider=provider,
            credentials=credentials,
            credential_reference=credential_reference,
        )
        if defer_runtime_activation and not native_connector_deferred:
            # cTrader OAuth uses its dedicated server-held token bundle;
            # native connector finalization intentionally has no OAuth tokens.
            desktop_credentials.update(token_bundle)
        connection_name = " ".join(connection_name.strip().split())
        if native_bridge_mt5:
            bridge_definition = get_bridge_definition(provider)
            # MT5 uses its own provider-native MQL5 EA and a durable,
            # workspace-scoped HTTPS pairing credential. No Windows Agent
            # enrollment or broker credentials are required.
            pairing_supported = True
            bridge_required = True
            waiting_for_bridge = True
            bridge_configuration = {
                "mode": "native_connector",
                "name": "TTL MT5 Expert Advisor",
                "version": "1.0",
                "pairing_supported": True,
                "pairing_state": BridgePairingState.PENDING.value,
            }
        elif native_connector_deferred:
            # Native enrollment has already paired the customer's connector
            # with an Ed25519 proof. Do not create a second legacy bridge token
            # or leave the canonical connection waiting for an MQL/HTTP bridge.
            pairing_supported = False
            bridge_required = False
            waiting_for_bridge = False
            bridge_configuration = {
                "mode": "native_connector",
                "name": None,
                "version": None,
                "pairing_supported": False,
                "pairing_state": BridgePairingState.NOT_APPLICABLE.value,
            }
        else:
            bridge_definition = get_bridge_definition(provider)
            pairing_supported = bool(bridge_definition.pairing_supported)
            bridge_required = pairing_supported or bridge_definition.mode == DesktopConnectionMode.LOCAL_BRIDGE
            waiting_for_bridge = bridge_required
            bridge_configuration = {
                "mode": bridge_definition.mode.value,
                "name": bridge_definition.bridge_name,
                "version": bridge_definition.bridge_version,
                "pairing_supported": pairing_supported,
                "pairing_state": BridgePairingState.PENDING.value if pairing_supported else BridgePairingState.NOT_APPLICABLE.value,
            }
        runtime_connection_id = f"{workspace_id}:{provider}:{connection_name}"
        existing = self._find_existing_connection_for_create(
            workspace_id=workspace_id,
            connection_id=runtime_connection_id,
            provider=provider,
            connection_name=connection_name,
            engine="desktop_trading_engine",
            environment=environment,
            synchronization_profile=synchronization_profile,
            evidence_categories=evidence_categories,
            db=db,
        )
        if existing is not None:
            return self._existing_desktop_create_response(existing, workspace_id=workspace_id)

        if provider_key in {"tradestation", "trade station", "trade_station"}:
            # OAuth may rotate a refresh token while connecting. Fail before
            # network activity or staging a durable connection if encrypted
            # credential write-back cannot be guaranteed.
            ensure_provider_credential_override_encryption_ready()

        ctrader_oauth_pending = False
        if provider_key == "ctrader":
            access_token = desktop_credentials.get("access_token") or desktop_credentials.get("accessToken")
            refresh_token = desktop_credentials.get("refresh_token") or desktop_credentials.get("refreshToken")
            if bool(access_token) != bool(refresh_token):
                raise CTraderReauthorizationRequired(
                    "A cTrader connection requires both OAuth tokens. Use the customer authorization flow rather than supplying only one token."
                )
            if not access_token and not refresh_token:
                ctrader_oauth_pending = True
                if persisted_credential_config.get("credential_reference"):
                    # Preserve reference-only credentials exactly; do not mix
                    # the reference with inline values or customer tokens.
                    persisted_credential_config = dict(persisted_credential_config)
                    persisted_credential_config.pop("credentials", None)
                else:
                    safe_credentials = strip_inline_ctrader_tokens(desktop_credentials)
                    safe_credentials.pop("client_id", None)
                    safe_credentials.pop("client_secret", None)
                    persisted_credential_config = {"credentials": safe_credentials}
                initial_authorization = {"status": "NOT_AUTHORIZED"}
                if actor_user_id is not None:
                    initial_authorization["connection_created_by_user_id"] = int(actor_user_id)
                    initial_authorization["authorized_by_user_id"] = int(actor_user_id)
                persisted_credential_config["ctrader_oauth_authorization"] = initial_authorization
                desktop_credentials["_ttl_ctrader_reauthorization_required"] = True
            else:
                try:
                    expires_in = int(desktop_credentials.get("expires_in") or desktop_credentials.get("expiresIn") or DEFAULT_EXPIRES_IN_SECONDS)
                except (TypeError, ValueError) as exc:
                    raise CTraderTokenLifecycleError("cTrader token expiresIn must be a positive integer.") from exc
                oauth_envelope = seal_ctrader_token_bundle(
                    encryption_key=self._ctrader_token_encryption_key(),
                    workspace_id=int(workspace_id),
                    connection_id=str(runtime_connection_id),
                    access_token=str(access_token),
                    refresh_token=str(refresh_token),
                    expires_in=expires_in,
                    now=ctrader_utc_now(),
                )
                expires_at = oauth_envelope.get("expires_at")
                if persisted_credential_config.get("credential_reference"):
                    persisted_credential_config = dict(persisted_credential_config)
                    persisted_credential_config[CTRADER_OAUTH_VAULT_KEY] = oauth_envelope
                else:
                    safe_credentials = strip_inline_ctrader_tokens(desktop_credentials)
                    safe_credentials.pop("client_id", None)
                    safe_credentials.pop("client_secret", None)
                    if defer_runtime_activation:
                        # The selected cTrader account ID is runtime material,
                        # not ordinary JSON connection metadata.
                        safe_credentials.pop("account_id", None)
                        safe_credentials.pop("ctid_trader_account_id", None)
                        safe_credentials.pop("ctidTraderAccountId", None)
                    persisted_credential_config = {
                        "credentials": safe_credentials,
                        CTRADER_OAUTH_VAULT_KEY: oauth_envelope,
                    }
                if defer_runtime_activation:
                    persisted_credential_config["ctrader_account_identity_ciphertext"] = str(ctrader_account_identity_ciphertext)
                    persisted_credential_config["ctrader_enrollment_id"] = str(ctrader_enrollment_id)
                    persisted_credential_config["ctrader_account_ref"] = str(ctrader_account_ref)
                    projection = dict(ctrader_account_projection or {})
                    if str(projection.get("account_ref") or "") != str(ctrader_account_ref):
                        raise ValueError("The cTrader account projection does not match the selected opaque account reference.")
                    persisted_credential_config["ctrader_account"] = projection
                    # Raw provider account IDs must never be copied into
                    # customer-visible connection projection metadata.
                    for sensitive_key in ("account_id", "ctid_trader_account_id", "ctidTraderAccountId", "login"):
                        persisted_credential_config["ctrader_account"].pop(sensitive_key, None)
                    persisted_credential_config["ctrader_oauth_authorization"] = {
                        "status": "ACTIVE",
                        "authorized_by_user_id": int(actor_user_id) if actor_user_id is not None else None,
                        "initiated_by_user_id": int(actor_user_id) if actor_user_id is not None else None,
                        "scope": "accounts",
                        "selected_at": ctrader_utc_now().isoformat(),
                        "environment": str(environment).strip().lower(),
                        "enrollment_id": str(ctrader_enrollment_id),
                    }
                desktop_credentials["token_expires_at"] = expires_at

        if native_connector_deferred:
            safe_credentials = dict(persisted_credential_config.get("credentials") or {})
            for sensitive_key in (
                "account_id", "ctid_trader_account_id", "ctidTraderAccountId",
                "login", "password", "secret", "access_token", "refresh_token",
            ):
                safe_credentials.pop(sensitive_key, None)
            projection = dict(native_account_projection or {})
            if str(projection.get("account_ref") or "") != str(native_account_ref):
                raise ValueError("The native account projection does not match the selected opaque account reference.")
            for sensitive_key in (
                "account_id", "ctid_trader_account_id", "ctidTraderAccountId",
                "login", "password", "secret", "access_token", "refresh_token",
            ):
                projection.pop(sensitive_key, None)
            persisted_credential_config = {
                "credentials": safe_credentials,
                "native_connector_enrollment": {
                    "enrollment_id": str(native_connector_enrollment_id),
                    "connector_id": str(native_connector_id),
                    "account_identity_ciphertext": str(native_account_identity_ciphertext),
                    "account_ref": str(native_account_ref),
                    "account": projection,
                    "approved_by_user_id": int(actor_user_id) if actor_user_id is not None else None,
                },
            }

        pairing_token: str | None = None
        if pairing_supported:
            pairing_token = generate_pairing_token()
            desktop_credentials["pairing_token"] = pairing_token
            if provider_key in {"metatrader 4", "metatrader4", "mt4"}:
                # The adapter factory runs before the ProviderConnection row is
                # persisted. Give it the final, connection-scoped public route
                # now so hosted endpoint validation never falls back to a
                # process-local or shared legacy bridge address.
                desktop_credentials["bridge_endpoint"] = _mt4_connection_bridge_endpoint(
                    workspace_id=int(workspace_id),
                    connection_id=str(runtime_connection_id),
                )
                desktop_credentials["mt4_workspace_id"] = str(int(workspace_id))
                desktop_credentials["mt4_connection_id"] = str(runtime_connection_id)
            elif provider_key in {"metatrader 5", "metatrader5", "mt5"}:
                desktop_credentials["bridge_endpoint"] = _mt5_connection_bridge_endpoint(
                    workspace_id=int(workspace_id),
                    connection_id=str(runtime_connection_id),
                )
                desktop_credentials["mt5_workspace_id"] = str(int(workspace_id))
                desktop_credentials["mt5_connection_id"] = str(runtime_connection_id)

        if provider_key in {"sierra chart", "sierrachart"}:
            desktop_credentials.setdefault("dtc_host", "127.0.0.1")
            desktop_credentials.setdefault("dtc_port", 11099)
            desktop_credentials.setdefault("timeout", 10)
            desktop_credentials.setdefault("heartbeat_interval", 20)
            desktop_credentials.setdefault("history_days", 30)
            if not desktop_credentials.get("account_id"):
                for account_key in ("account", "login", "account_number", "user"):
                    account_value = desktop_credentials.get(account_key)
                    if account_value not in (None, ""):
                        desktop_credentials["account_id"] = str(account_value)
                        break
        if provider_key in {"metatrader 5", "mt5"} and not native_bridge_mt5:
            # Environment-backed MT5 credentials and local terminal paths are
            # strictly a legacy compatibility path. Agent-native connections
            # resolve both locally and never persist hosted machine defaults.
            desktop_credentials.setdefault("server", os.getenv("MT5_SERVER"))
            desktop_credentials.setdefault("terminal_path", os.getenv("MT5_TERMINAL"))

        desktop_provider = self._build_desktop_provider(
            workspace_id=workspace_id,
            provider=provider,
            environment=environment,
            credentials=desktop_credentials,
            # Agent-native MT5 connections are deliberately inert on the hosted
            # API. Native attach/test/acquisition occurs on the approved Windows
            # Agent, never by enabling the legacy hosted MT5 adapter.
            require_runtime=not native_bridge_mt5 and not defer_runtime_activation,
        )
        if pairing_token is not None:
            if provider_key in {"metatrader 4", "metatrader4", "mt4"}:
                envelope = seal_mt4_bridge_pairing_token(pairing_token)
                bridge_configuration["pairing_token_envelope"] = envelope
                bridge_configuration["pairing_token_sha256"] = hashlib.sha256(pairing_token.encode("utf-8")).hexdigest()
                bridge_configuration["endpoint"] = _mt4_connection_bridge_endpoint(workspace_id=int(workspace_id), connection_id=str(runtime_connection_id))
                desktop_credentials["bridge_endpoint"] = bridge_configuration["endpoint"]
                # No plaintext pairing secret is retained in Provider Connection JSON.
            elif provider_key in {"metatrader 5", "metatrader5", "mt5"}:
                bridge_configuration["pairing_token_envelope"] = seal_mt5_bridge_pairing_token(pairing_token)
                bridge_configuration["pairing_token_sha256"] = hashlib.sha256(pairing_token.encode("utf-8")).hexdigest()
                bridge_configuration["endpoint"] = _mt5_connection_bridge_endpoint(workspace_id=int(workspace_id), connection_id=str(runtime_connection_id))
                desktop_credentials["bridge_endpoint"] = bridge_configuration["endpoint"]
                desktop_credentials["mt5_workspace_id"] = str(int(workspace_id))
                desktop_credentials["mt5_connection_id"] = str(runtime_connection_id)
                # The plaintext token is delivered only in the personalized EA.
            else:
                bridge_configuration["pairing_token"] = pairing_token

        runtime_connection = ProviderConnection(
            id=runtime_connection_id,
            workspace_id=workspace_id,
            connection_name=connection_name,
            provider=provider,
            engine="desktop_trading_engine",
            environment=ConnectionEnvironment(environment.lower()),
            configuration={
                **persisted_credential_config,
                "bridge": bridge_configuration,
                "synchronization_profile": synchronization_profile,
                "evidence_categories": list(evidence_categories),
            },
            status=(
                ConnectionStatus.WAITING_FOR_BRIDGE if waiting_for_bridge
                else ConnectionStatus.DISCONNECTED if native_bridge_mt5 or native_connector_deferred or defer_runtime_activation
                else ConnectionStatus.CONNECTING
            ),
            health=ConnectionHealth.UNKNOWN,
            connected=False,
            verified=False,
        )
        staged, staged_existing = self._stage_provider_connection_create(
            runtime_connection,
            db=db,
            actor_user_id=actor_user_id,
        )
        if staged_existing is not None:
            return self._existing_desktop_create_response(staged_existing, workspace_id=workspace_id)

        if staged and not defer_runtime_activation and not native_bridge_mt5:
            try:
                self._ensure_desktop_engine_running()
            except Exception:
                self._abort_staged_provider_connection_create(
                    runtime_connection, db=db, cleanup_complete=True,
                    error_code="desktop_engine_start_failed",
                )
                raise

        runtime = RuntimeConnection(connection=runtime_connection, provider=desktop_provider)
        if not defer_runtime_activation and not waiting_for_bridge and not ctrader_oauth_pending and not native_bridge_mt5 and not desktop_provider.connected:
            try:
                desktop_provider.connect()
            except Exception:
                if staged:
                    self._abort_staged_provider_connection_create(
                        runtime_connection,
                        db=db,
                        runtime=runtime,
                        error_code="desktop_provider_connect_failed",
                    )
                else:
                    self._disconnect_runtime_after_failed_create(runtime)
                raise

        if waiting_for_bridge:
            runtime_connection.status = ConnectionStatus.WAITING_FOR_BRIDGE
            runtime_connection.health = ConnectionHealth.UNKNOWN
            runtime_connection.connected = False
        elif ctrader_oauth_pending or native_bridge_mt5 or defer_runtime_activation:
            runtime_connection.status = ConnectionStatus.DISCONNECTED
            runtime_connection.health = ConnectionHealth.UNKNOWN
            runtime_connection.connected = False
            runtime_connection.verified = False
        else:
            runtime_connection.status = ConnectionStatus.CONNECTED
            runtime_connection.health = ConnectionHealth.HEALTHY
            runtime_connection.connected = bool(getattr(desktop_provider, "connected", False))

        if staged:
            registered_connection = self._finalize_staged_provider_connection_create(
                runtime,
                db=db,
                actor_user_id=actor_user_id,
            )
        else:
            registered_connection = self._register_connection(
                runtime,
                db=db,
                actor_user_id=actor_user_id,
            )
        if registered_connection is not runtime_connection:
            return self._existing_desktop_create_response(registered_connection, workspace_id=workspace_id)

        if provider_key in {"tradestation", "trade station", "trade_station"}:
            # The client exposes the existing Gateway adapter's rotated token;
            # persist it only after the ProviderConnection exists durably.
            self._persist_gateway_runtime_credentials(
                runtime_connection,
                desktop_provider,
                self.persistence,
            )

        if provider_key == "motivewave" and pairing_token is not None:
            register_motivewave_pairing(
                pairing_token=pairing_token,
                connection_id=runtime_connection.id,
                workspace_id=workspace_id,
                environment=environment,
            )

        supported_evidence = evidence_categories or self._supported_evidence_categories(provider)
        return DesktopConnectionCreateResponse(
            id=runtime_connection.id,
            provider=runtime_connection.provider,
            connection_name=runtime_connection.connection_name,
            status=runtime_connection.status.value,
            synchronization_profile=synchronization_profile,
            created_at=runtime_connection.created_at,
            bridge_required=bridge_required,
            bridge_pairing_state=bridge_configuration["pairing_state"],
            bridge_name=bridge_configuration.get("name"),
            bridge_version=bridge_configuration.get("version"),
            bridge_download_url=(
                f"/api/workspaces/{workspace_id}/provider-connections/"
                f"{quote(runtime_connection.id, safe='')}/bridge/download"
                if (
                    not native_connector_deferred
                    and bridge_definition.template_path
                    and pairing_token
                )
                else None
            ),
            bridge_endpoint=(
                str(bridge_configuration.get("endpoint") or _mt4_connection_bridge_endpoint(
                    workspace_id=int(workspace_id), connection_id=str(runtime_connection.id),
                ))
                if provider_key in {"metatrader 4", "metatrader4", "mt4"}
                else _mt5_connection_bridge_endpoint(
                    workspace_id=int(workspace_id), connection_id=str(runtime_connection.id),
                )
                if provider_key in {"metatrader 5", "metatrader5", "mt5"}
                else None
            ),
            # The pairing secret is delivered only inside the personalized
            # Expert Advisor artifact, never in the JSON create response.
            bridge_pairing_token=None,
        )


    def download_desktop_bridge(
        self,
        *,
        workspace_id: int,
        connection_id: str,
    ) -> tuple[str, bytes, str]:
        """Return a personalized paired IBKR bundle or existing MT4/MT5 EA."""
        persisted_connections = self.persistence.workspace_connections(workspace_id)
        connection = next(
            (item for item in persisted_connections if item.id == connection_id),
            None,
        )
        if connection is None:
            raise KeyError(
                f"Provider connection '{connection_id}' was not found in workspace {workspace_id}."
            )

        provider_key = " ".join(
            str(connection.provider or "").strip().lower().split()
        )
        configuration = (
            connection.configuration
            if isinstance(connection.configuration, Mapping) else {}
        )
        ibkr_bridge = configuration.get("ibkr_bridge")

        is_ibkr_provider = provider_key in {
            "interactive brokers", "interactive_brokers",
            "interactive brokers desktop", "interactive brokers gateway",
            "interactive_brokers_gateway", "ibkr", "ibkr desktop",
            "ibkr gateway", "ibkr_gateway", "tws",
            "trader workstation", "trader workstation (tws)",
        }
        if (
            connection.engine == "gateway_trading_engine"
            and is_ibkr_provider
            and isinstance(ibkr_bridge, Mapping)
            and str(ibkr_bridge.get("mode") or "") == "paired_https"
        ):
            envelope = ibkr_bridge.get("pairing_token_envelope")
            if not isinstance(envelope, Mapping):
                raise ValueError(
                    "This IBKR Provider Connection has no active encrypted bridge pairing credential."
                )
            token = open_ibkr_bridge_pairing_token(envelope)
            expected_token_hash = str(
                ibkr_bridge.get("pairing_token_sha256") or ""
            ).strip().lower()
            actual_token_hash = hashlib.sha256(
                token.encode("utf-8")
            ).hexdigest()
            if (
                len(expected_token_hash) != 64
                or not hmac.compare_digest(expected_token_hash, actual_token_hash)
            ):
                raise ValueError(
                    "The IBKR bridge pairing credential has been revoked or corrupted."
                )

            repository_root = Path(__file__).resolve().parents[4]
            bridge_source = repository_root / "desktop" / "ibkr-bridge"
            bridge_script_path = bridge_source / "ttl_ibkr_bridge.py"
            bridge_requirements_path = bridge_source / "requirements.txt"
            try:
                bridge_script = bridge_script_path.read_bytes()
                bridge_requirements = bridge_requirements_path.read_bytes()
                bridge_package_files = []
                total_package_bytes = len(bridge_script) + len(bridge_requirements)
                package_root = bridge_source / "app"
                for package_file in sorted(package_root.rglob("*.py")):
                    if package_file.is_symlink() or not package_file.is_file():
                        continue
                    content = package_file.read_bytes()
                    total_package_bytes += len(content)
                    if total_package_bytes > 2_000_000:
                        raise ProviderRuntimeUnavailable(
                            provider="TTL IBKR Bridge",
                            runtime="bounded bridge package source",
                            reason="The TTL IBKR Bridge source package exceeds its configured size limit.",
                        )
                    bridge_package_files.append((
                        package_file.relative_to(bridge_source).as_posix(),
                        content,
                    ))
            except ProviderRuntimeUnavailable:
                raise
            except OSError as exc:
                raise ProviderRuntimeUnavailable(
                    provider="TTL IBKR Bridge",
                    runtime="versioned local bridge package",
                    reason=(
                        "The TTL IBKR Bridge source package is not present in this backend release. "
                        "Deploy the bridge package files before enabling IBKR pairing downloads."
                    ),
                ) from exc
            if (
                len(bridge_script) > 2_000_000
                or len(bridge_requirements) > 32_000
                or not bridge_package_files
            ):
                raise ProviderRuntimeUnavailable(
                    provider="TTL IBKR Bridge",
                    runtime="complete bounded bridge package source",
                    reason="The TTL IBKR Bridge source package is incomplete or exceeds its configured size limits.",
                )

            environment = (
                "live"
                if str(connection.environment.value).strip().lower() == "live"
                else "demo"
            )
            bridge_endpoint = (
                "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge"
            )
            bridge_config = {
                "bridge_endpoint": bridge_endpoint,
                "workspace_id": int(connection.workspace_id),
                "connection_id": str(connection.id),
                "environment": environment,
                "local_port": int(ibkr_bridge.get("local_port") or 4002),
                "client_id": int(ibkr_bridge.get("client_id") or 1),
                "connection_name": str(connection.connection_name),
                "pairing_token": token,
            }
            readme = (
                "TTL IBKR Gateway Bridge\\r\\n"
                "========================\\r\\n\\r\\n"
                "1. Keep IB Gateway open and logged in to the matching Paper or Live environment.\\r\\n"
                "2. Extract this ZIP into a private folder on the same Windows computer as IB Gateway.\\r\\n"
                "3. Install Python 3.11 or newer if it is not already installed.\\r\\n"
                "4. Double-click run_bridge.bat. The first run creates a private .venv and installs the pinned dependencies.\\r\\n"
                "5. Keep the bridge window open, then return to TTL and select Verify.\\r\\n"
                "6. Verification succeeds only after IBKR managed-account discovery succeeds; evidence synchronization remains a separate action.\\r\\n\\r\\n"
                "The bridge connects only to 127.0.0.1 on the configured IBKR socket port and makes outbound HTTPS requests to TTL.\\r\\n"
                "No VPN, router port forwarding, public IBKR API socket or TTL Windows Agent is used.\\r\\n"
                "Never share this ZIP or config.json. The package contains a private, connection-specific pairing credential.\\r\\n"
                "The bridge never requests your IBKR username, password or MFA code.\\r\\n"
            )

            archive_buffer = BytesIO()
            with ZipFile(
                archive_buffer,
                mode="w",
                compression=ZIP_DEFLATED,
                compresslevel=6,
            ) as archive:
                archive.writestr(
                    "TTL IBKR Bridge/ttl_ibkr_bridge.py",
                    bridge_script,
                )
                archive.writestr(
                    "TTL IBKR Bridge/requirements.txt",
                    bridge_requirements,
                )
                for package_path, package_content in bridge_package_files:
                    archive.writestr(
                        f"TTL IBKR Bridge/{package_path}",
                        package_content,
                    )
                archive.writestr(
                    "TTL IBKR Bridge/config.json",
                    json.dumps(
                        bridge_config,
                        ensure_ascii=False,
                        indent=2,
                    ).encode("utf-8"),
                )
                archive.writestr(
                    "TTL IBKR Bridge/run_bridge.bat",
                    (
                        "@echo off\\r\\n"
                        "setlocal\\r\\n"
                        "cd /d \"%~dp0\"\\r\\n"
                        "where py >nul 2>nul\\r\\n"
                        "if errorlevel 1 (echo Python Launcher was not found. Install Python 3.11 or newer from python.org. & pause & exit /b 1)\\r\\n"
                        "if not exist .venv\\Scripts\\python.exe py -3 -m venv .venv\\r\\n"
                        "if errorlevel 1 (echo Could not create the private bridge environment. & pause & exit /b 1)\\r\\n"
                        ".venv\\Scripts\\python.exe -m pip install --disable-pip-version-check -r requirements.txt\\r\\n"
                        "if errorlevel 1 (echo Could not install bridge dependencies. & pause & exit /b 1)\\r\\n"
                        ".venv\\Scripts\\python.exe ttl_ibkr_bridge.py\\r\\n"
                        "pause\\r\\n"
                    ).encode("utf-8"),
                )
                archive.writestr(
                    "TTL IBKR Bridge/README.txt",
                    readme.encode("utf-8"),
                )

            safe_name = "".join(
                character
                if character.isalnum() or character in {"-", "_"}
                else "_"
                for character in connection.connection_name
            ).strip("_") or "connection"
            return (
                f"TTL_IBKR_Bridge_{safe_name}.zip",
                archive_buffer.getvalue(),
                "application/zip",
            )

        if connection.engine != "desktop_trading_engine":
            raise ValueError(
                "Provider connection does not belong to a supported bridge engine."
            )

        bridge = configuration.get("bridge", {}) or {}
        if not isinstance(bridge, Mapping):
            raise ValueError("The Provider Connection bridge configuration is invalid.")

        if provider_key in {"metatrader 5", "metatrader5", "mt5"}:
            token = None
            envelope = bridge.get("pairing_token_envelope")
            if isinstance(envelope, Mapping):
                token = open_mt5_bridge_pairing_token(envelope)
            if not token:
                raise ValueError(
                    "This MT5 Provider Connection has no active encrypted pairing credential."
                )
            definition = get_bridge_definition("MetaTrader 5")
            safe_name = "".join(
                character
                if character.isalnum() or character in {"-", "_"}
                else "_"
                for character in connection.connection_name
            ).strip("_") or "connection"
            filename = f"TTLBridge_{safe_name}.mq5"
            artifact = build_mql5_artifact(
                definition=definition,
                token=str(token),
                environment=connection.environment.value,
                endpoint_override=_mt5_connection_bridge_endpoint(
                    workspace_id=int(connection.workspace_id),
                    connection_id=str(connection.id),
                ),
                workspace_id=int(connection.workspace_id),
                connection_id=str(connection.id),
                connection_name=str(connection.connection_name),
                template_path=definition.template_path,
                filename=filename,
            )
            return filename, artifact.content, "application/octet-stream"

        if provider_key not in {"metatrader 4", "metatrader4", "mt4"}:
            raise NotImplementedError(
                f"A downloadable bridge artifact is not configured for '{connection.provider}'."
            )

        token = bridge.get("pairing_token")
        if not token and isinstance(bridge.get("pairing_token_envelope"), Mapping):
            token = open_mt4_bridge_pairing_token(bridge["pairing_token_envelope"])
        if not token:
            raise ValueError(
                "This MT4 Provider Connection has no active bridge pairing credential."
            )

        definition = get_bridge_definition(connection.provider)
        safe_name = "".join(
            character
            if character.isalnum() or character in {"-", "_"}
            else "_"
            for character in connection.connection_name
        ).strip("_") or "connection"
        filename = f"TTLBridge_{safe_name}.mq4"
        artifact = build_mql4_artifact(
            definition=definition,
            token=str(token),
            environment=connection.environment.value,
            endpoint_override=_mt4_connection_bridge_endpoint(
                workspace_id=int(connection.workspace_id),
                connection_id=str(connection.id),
            ),
            workspace_id=int(connection.workspace_id),
            connection_id=str(connection.id),
            connection_name=str(connection.connection_name),
            template_path=definition.template_path,
            filename=filename,
        )
        return filename, artifact.content, "application/octet-stream"

    # =====================================================================
    # Synchronization
    # =====================================================================

    def synchronize_connection(
        self,
        *,
        workspace_id: int,
        connection_id: str,
    ):
        """
        Synchronize one configured Provider Connection.

        Desktop, Gateway and Financial connections are dispatched
        through their respective canonical engine boundaries.
        """

        runtime = self._load_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
            connect=True,
        )

        connection = runtime.connection
        psc_id = self._ensure_provider_source_context(connection)

        if connection.engine == (
            "desktop_trading_engine"
        ):
            # Desktop acquisition has already committed its RawEvidence through
            # the UEA when the orchestrator returns. This service owns the
            # ProviderConnection lifecycle summary and must persist it too.
            synchronization_session = self._register_synchronization_session(
                connection_id=connection_id,
                workspace_id=workspace_id,
                provider=connection.provider,
                synchronization_profile=(
                    connection.configuration.get(
                        "synchronization_profile",
                        self._default_synchronization_profile(),
                    )
                ),
                evidence_categories=list(
                    connection.configuration.get(
                        "evidence_categories",
                        [],
                    )
                ),
            )
            synchronization_session["started_at"] = datetime.utcnow().isoformat()
            connection.status = ConnectionStatus.SYNCHRONIZING
            connection.updated_at = datetime.utcnow()
            self.persistence.update(connection)

            try:
                result = (
                    provider_synchronization_orchestrator
                    .synchronize_connection(
                        workspace_id=workspace_id,
                        connection_id=connection_id,
                        provider_source_context_id=psc_id,
                    )
                )
                self._persist_gateway_runtime_credentials(
                    connection,
                    runtime.provider,
                    self.persistence,
                )

                metrics = getattr(result, "metrics", None)
                received_count = int(getattr(metrics, "received", 0) or 0)
                registered_count = int(getattr(metrics, "registered", 0) or 0)
                duplicate_count = int(getattr(metrics, "duplicates", 0) or 0)
                failed_count = int(getattr(metrics, "failed", 0) or 0)
                registry_complete = (
                    received_count > 0
                    and registered_count + duplicate_count >= received_count
                    and failed_count == 0
                )
                connected, _runtime_state = self._gateway_connection_state(runtime)
                synchronization_successful = bool(
                    registry_complete
                    and connected
                    and getattr(result, "succeeded", True)
                )

                connection.statistics.synchronization_count += 1
                if synchronization_successful:
                    connection.statistics.successful_synchronizations += 1
                else:
                    connection.statistics.failed_synchronizations += 1
                # One Desktop package is produced by each completed provider
                # acquisition, regardless of the number of RawEvidence items.
                connection.statistics.evidence_packages += 1
                connection.statistics.last_synchronization = datetime.utcnow()

                connection.connected = connected
                if synchronization_successful:
                    connection.status = ConnectionStatus.CONNECTED
                    connection.health = ConnectionHealth.HEALTHY
                    synchronization_session["status"] = "completed"
                elif connected:
                    connection.status = ConnectionStatus.CONNECTED
                    connection.health = ConnectionHealth.WARNING
                    synchronization_session["status"] = "completed_with_warnings"
                else:
                    connection.status = ConnectionStatus.DISCONNECTED
                    connection.health = ConnectionHealth.ERROR
                    synchronization_session["status"] = "completed_with_warnings"

                connection.updated_at = datetime.utcnow()
                self.persistence.update(connection)
                synchronization_session["completed_at"] = datetime.utcnow().isoformat()
                return result

            except Exception:
                synchronization_session["status"] = "failed"
                synchronization_session["failed_at"] = datetime.utcnow().isoformat()
                connection.statistics.synchronization_count += 1
                connection.statistics.failed_synchronizations += 1
                connection.updated_at = datetime.utcnow()

                try:
                    connected, _runtime_state = self._gateway_connection_state(runtime)
                except Exception:
                    connected = False

                connection.connected = connected
                connection.status = (
                    ConnectionStatus.CONNECTED
                    if connected
                    else ConnectionStatus.FAILED
                )
                connection.health = (
                    ConnectionHealth.WARNING
                    if connected
                    else ConnectionHealth.ERROR
                )
                self.persistence.update(connection)
                raise

        if connection.engine == (
            "gateway_trading_engine"
        ):

            gateway_provider = (
                runtime.provider
            )

            # Register the in-process synchronization session before the
            # persisted status is changed.  This prevents the stale-recovery
            # path from mistaking a live synchronization for an orphaned one.
            synchronization_session = self._register_synchronization_session(
                connection_id=connection_id,
                workspace_id=workspace_id,
                provider=connection.provider,
                synchronization_profile=(
                    connection.configuration.get(
                        "synchronization_profile",
                        self._default_synchronization_profile(),
                    )
                ),
                evidence_categories=list(
                    connection.configuration.get(
                        "evidence_categories",
                        [],
                    )
                ),
            )
            synchronization_session["status"] = "running"
            synchronization_session["started_at"] = datetime.utcnow().isoformat()

            #
            # Mark the connection as actively synchronizing before
            # provider acquisition begins.
            #
            connection.status = (
                ConnectionStatus.SYNCHRONIZING
            )
            connection.updated_at = datetime.utcnow()

            self.persistence.update(
                connection,
            )

            try:
                package = (
                    gateway_provider.synchronize()
                )

                self._persist_gateway_runtime_credentials(
                    connection,
                    gateway_provider,
                    self.persistence,
                )

                registry_result = (
                    self._synchronize_gateway_package(
                        connection=connection,
                        package=package,
                    )
                )

                package_successful = bool(
                    getattr(
                        package,
                        "successful",
                        False,
                    )
                )

                #
                # A Gateway synchronization is operationally successful when
                # the provider package succeeded and every acquired RawEvidence
                # item either registered or was correctly identified as a
                # duplicate.  This is deliberately independent of whether the
                # item was newly inserted during this invocation.
                #
                # First synchronization:
                #     registered = N, duplicates = 0
                #
                # Subsequent idempotent synchronization:
                #     registered = 0, duplicates = N
                #
                # Both are successful synchronizations and must leave the
                # connection HEALTHY.
                #
                raw_evidence_count = int(
                    registry_result.get(
                        "raw_evidence_count",
                        0,
                    )
                )
                registered_count = int(
                    registry_result.get(
                        "registered",
                        0,
                    )
                )
                duplicate_count = int(
                    registry_result.get(
                        "duplicates",
                        0,
                    )
                )
                failed_count = int(
                    registry_result.get(
                        "failed",
                        0,
                    )
                )
                registry_errors = (
                    registry_result.get(
                        "errors",
                        [],
                    )
                    or []
                )

                registry_complete = (
                    raw_evidence_count > 0
                    and (
                        registered_count
                        + duplicate_count
                    ) >= raw_evidence_count
                    and failed_count == 0
                )

                # The durable registry is the authoritative completion boundary
                # for an application-level synchronization. A provider package
                # may legitimately carry non-fatal warnings (for example,
                # delayed/optional market-data diagnostics); those warnings
                # must not downgrade a synchronization that completely
                # registered its acquired evidence.
                connected, gateway_state = (
                    self._gateway_connection_state(
                        runtime,
                    )
                )

                synchronization_successful = bool(
                    registry_complete
                    and connected
                )

                connection.statistics.synchronization_count += 1

                if synchronization_successful:
                    connection.statistics.successful_synchronizations += 1
                else:
                    connection.statistics.failed_synchronizations += 1

                connection.statistics.evidence_packages += 1
                connection.statistics.last_synchronization = (
                    datetime.utcnow()
                )

                connection.connected = connected

                if synchronization_successful:
                    connection.status = (
                        ConnectionStatus.CONNECTED
                    )
                    connection.health = (
                        ConnectionHealth.HEALTHY
                    )
                elif connected:
                    connection.status = (
                        ConnectionStatus.CONNECTED
                    )
                    connection.health = (
                        ConnectionHealth.WARNING
                    )
                else:
                    connection.status = (
                        ConnectionStatus.DISCONNECTED
                    )
                    connection.health = (
                        ConnectionHealth.ERROR
                    )

                connection.updated_at = datetime.utcnow()

                self.persistence.update(
                    connection,
                )

                synchronization_session["status"] = (
                    "completed" if synchronization_successful else "completed_with_warnings"
                )
                synchronization_session["completed_at"] = datetime.utcnow().isoformat()

                return {
                    "connection_id":
                        connection_id,

                    "workspace_id":
                        workspace_id,

                    "provider":
                        connection.provider,

                    "engine":
                        connection.engine,

                    "successful":
                        synchronization_successful,

                    "gateway_successful":
                        package_successful,

                    "synchronization_id":
                        package.synchronization_id,

                    "evidence_count":
                        package.evidence_count,

                    "evidence_counts":
                        package.evidence_counts(),

                    "registry":
                        registry_result,

                    "registered_evidence_count":
                        registry_result["registered"],

                    "published_evidence_count":
                        registry_result["published"],

                    "failed_evidence_count":
                        registry_result["failed"],

                    "duplicate_evidence_count":
                        registry_result["duplicates"],

                    "metadata":
                        package.metadata,
                }

            except Exception:
                synchronization_session["status"] = "failed"
                synchronization_session["failed_at"] = datetime.utcnow().isoformat()
                connection.statistics.synchronization_count += 1
                connection.statistics.failed_synchronizations += 1
                connection.updated_at = datetime.utcnow()

                try:
                    connected, _ = (
                        self._gateway_connection_state(
                            runtime,
                        )
                    )
                except Exception:
                    connected = False

                connection.connected = connected

                connection.status = (
                    ConnectionStatus.CONNECTED
                    if connected
                    else ConnectionStatus.FAILED
                )

                connection.health = (
                    ConnectionHealth.WARNING
                    if connected
                    else ConnectionHealth.ERROR
                )

                self.persistence.update(
                    connection,
                )

                raise

        if connection.engine == (
            "financial_engine"
        ):

            financial_provider = runtime.provider

            synchronization_session = (
                self._register_synchronization_session(
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    provider=connection.provider,
                    synchronization_profile=(
                        connection.configuration.get(
                            "synchronization_profile",
                            self._default_synchronization_profile(),
                        )
                    ),
                    evidence_categories=list(
                        connection.configuration.get(
                            "evidence_categories",
                            [],
                        )
                    ),
                )
            )

            synchronization_session["status"] = "running"
            synchronization_session["started_at"] = (
                datetime.utcnow().isoformat()
            )

            connection.status = (
                ConnectionStatus.SYNCHRONIZING
            )
            connection.updated_at = datetime.utcnow()

            self.persistence.update(
                connection
            )

            try:
                batch = (
                    financial_acquisition_engine
                    .synchronize_provider(
                        financial_provider,
                    )
                )

                registry_result = self._synchronize_financial_batch(
                    connection=connection,
                    batch=batch,
                )

                synchronization_successful = bool(
                    registry_result.get(
                        "successful",
                        False,
                    )
                )

                connection.statistics.synchronization_count += 1
                connection.statistics.evidence_packages += 1
                connection.statistics.last_synchronization = (
                    datetime.utcnow()
                )

                connection.status = (
                    ConnectionStatus.CONNECTED
                    if synchronization_successful
                    else ConnectionStatus.CONNECTED
                )
                connection.health = (
                    ConnectionHealth.HEALTHY
                    if synchronization_successful
                    else ConnectionHealth.WARNING
                )
                connection.connected = (
                    financial_provider.connected()
                )
                connection.verified = (
                    financial_provider.authenticated()
                )
                connection.updated_at = datetime.utcnow()

                synchronization_session["status"] = (
                    "completed"
                    if synchronization_successful
                    else "completed_with_warnings"
                )
                synchronization_session["completed_at"] = (
                    datetime.utcnow().isoformat()
                )

                if synchronization_successful:
                    connection.statistics.successful_synchronizations += 1
                else:
                    connection.statistics.failed_synchronizations += 1

                self.persistence.update(
                    connection
                )

                return {
                    "success": synchronization_successful,
                    "engine": "financial_engine",
                    "provider": connection.provider,
                    "connection_id": connection.id,
                    "evidence_count": len(
                        getattr(
                            batch,
                            "evidences",
                            [],
                        )
                    ),
                    "batch": batch,
                    "registry": registry_result,
                    "registered_evidence_count": registry_result[
                        "registered"
                    ],
                    "published_evidence_count": registry_result[
                        "published"
                    ],
                    "failed_evidence_count": registry_result[
                        "failed"
                    ],
                    "duplicate_evidence_count": registry_result[
                        "duplicates"
                    ],
                    "uea_synchronization_id": registry_result[
                        "uea_synchronization_id"
                    ],
                }

            except Exception:
                connection.statistics.failed_synchronizations += 1
                connection.status = ConnectionStatus.FAILED
                connection.health = ConnectionHealth.ERROR
                connection.connected = False
                connection.updated_at = datetime.utcnow()

                synchronization_session["status"] = "failed"
                synchronization_session["completed_at"] = (
                    datetime.utcnow().isoformat()
                )

                self.persistence.update(
                    connection
                )

                raise

        raise ValueError(
            f"Unsupported Provider Connection engine "
            f"'{connection.engine}'."
        )



provider_connections_service = ProviderConnectionsService()


__all__ = [

    "EngineOverview",

    "ProviderConnectionsOverview",

    "ProviderConnectionsService",

    "DiscoveredAccountIdentity",

    "ConnectionAccountDiscovery",

    "provider_connections_service",

]
