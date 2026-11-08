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
from datetime import datetime
from typing import Any

from collections.abc import Mapping
from urllib.parse import quote

import os
import secrets

from app.services.evidence_acquisition.desktop_trading_engine.engine import (
    desktop_trading_engine,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt5_adapter import (
    MT5Adapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt4_adapter import (
    MT4Adapter,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt4_bridge import (
    register_mt4_pairing,
    unregister_mt4_pairing,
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
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.ibkr_adapter import (
    IBKRAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
    CTraderAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.ninjatrader_adapter import (
    NinjaTraderAdapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.tradestation_adapter import (
    TradeStationAdapter,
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

from .workspace_isolation import connections_for_workspace
from .credential_references import (
    CredentialReferenceError,
    prepare_desktop_connection_credentials,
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

from app.services.evidence_acquisition.gateway_engine.adapters.ibkr_gateway_adapter import (
    IBKRGatewayAdapter,
)

from app.services.evidence_acquisition.gateway_engine.adapters.binance_adapter import (
    BinanceAdapter,
    BinanceConfiguration,
)

from app.services.evidence_acquisition.gateway_engine.adapters.tradestation_adapter import (
    TradeStationAdapter,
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

from app.services.evidence_acquisition.gateway_engine.connectors import (
    ConnectorConfiguration as GatewayConnectorConfiguration,
)

from app.services.evidence_acquisition.gateway_engine.gateway_connector import (
    GatewayConnector,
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
from app.services.evidence_acquisition.financial_engine.adapters.swift.swift_adapter import (
    SwiftAdapter,
    SwiftConfiguration,
)
from app.services.evidence_acquisition.financial_engine.raw_evidence_adapter import (
    FinancialPackageRawEvidenceAdapter,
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

    def _register_connection(
        self,
        runtime: RuntimeConnection,
    ) -> None:
        """
        Register a RuntimeConnection with both the persistence
        backend and the runtime registry.

        Persistence is committed first so that a runtime connection
        is never registered without a durable Provider Connection.
        """

        # Persist the canonical Provider Connection first.
        self.persistence.save(
            runtime.connection,
        )

        # Establish/bind the durable PSC and persist only its safe reference
        # back to the connection. PSC itself never stores raw credentials.
        self._ensure_provider_source_context(
            runtime.connection,
        )
        self.persistence.update(
            runtime.connection,
        )

        # Runtime registration last.
        self.registry.register(
            runtime,
        )
        

    def _register_synchronization_session(
        self,
        *,
        connection_id: str,
        workspace_id: int,
        provider: str,
        synchronization_profile: str,
        evidence_categories: list[str],
    ) -> dict[str, Any]:
        """
        Register the canonical synchronization session for
        a Provider Connection.

        This method creates session state only.
        It does not execute synchronization.
        """

        session = {
            "connection_id": connection_id,
            "workspace_id": workspace_id,
            "provider": provider,
            "synchronization_profile": synchronization_profile,
            "evidence_categories": list(
                evidence_categories,
            ),
            "status": "registered",
        }

        self._synchronization_sessions[
            connection_id
        ] = session

        return session

    def _get_synchronization_session(
        self,
        connection_id: str,
    ) -> dict[str, Any] | None:
        """
        Return the registered synchronization session
        for a Provider Connection.
        """

        return self._synchronization_sessions.get(
            connection_id,
        )

    def _unregister_connection(
        self,
        connection_id: str,
    ) -> None:
        """
        Remove a Provider Connection from both runtime
        and persistence.
        """

        unregister_mt4_pairing(connection_id=connection_id)
        unregister_motivewave_pairing(connection_id=connection_id)

        self.registry.unregister(connection_id)

        self.persistence.delete(connection_id)

    
    def delete_connection(
        self,
        *,
        workspace_id: int,
        connection_id: str,
    ) -> None:
        """
        Delete one persisted Provider Connection after validating
        that it belongs to the requested workspace.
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

        self._unregister_connection(
            connection_id,
        )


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

        session = self._synchronization_sessions.get(
            connection.id,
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

        # Backfill PSC for connections created before the V2 contextual layer.
        psc_id = self._ensure_provider_source_context(connection)
        if connection.configuration.get("provider_source_context_id") == psc_id:
            self.persistence.update(connection)

        if self.registry.exists(
            connection_id,
        ):
            runtime = self.registry.get(
                connection_id,
            )

            if connect:
                provider = runtime.provider

                # Desktop providers expose a direct connected flag.
                if hasattr(
                    provider,
                    "connected",
                ):
                    if not provider.connected:
                        provider.connect()

                # Gateway providers expose connection state through their
                # connector/adapter lifecycle rather than `provider.connected`.
                elif hasattr(
                    provider,
                    "is_connected",
                ):
                    if not provider.is_connected:
                        provider.connect()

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
    ) -> ProviderConnectionsOverview:
        """
        Return the institutional Provider Connections overview.

        This aggregates the current acquisition engines while
        remaining completely independent from provider-specific
        implementations.
        """

        self._load_workspace_connections(
            workspace_id,
        )

        desktop_runtime = self._desktop_runtime()

        desktop_statistics = desktop_runtime.statistics

        connections = connections_for_workspace(
            self.registry.connections(),
            workspace_id,
        )

        desktop_connections = [
            c
            for c in connections
            if c.engine == "desktop_trading_engine"
        ]

        configured_connections = len(desktop_connections)

        active_connections = sum(
            c.connected
            for c in desktop_connections
        )

        healthy_connections = sum(
            c.health == ConnectionHealth.HEALTHY
            for c in desktop_connections
        )

        synchronizing_connections = sum(
            c.status == ConnectionStatus.SYNCHRONIZING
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
            if c.engine == "gateway_trading_engine"
        ]

        gateway_configured_connections = len(
            gateway_connections
        )

        gateway_active_connections = sum(
            c.connected
            for c in gateway_connections
        )

        gateway_healthy_connections = sum(
            c.health == ConnectionHealth.HEALTHY
            for c in gateway_connections
        )

        gateway_synchronizing_connections = sum(
            c.status == ConnectionStatus.SYNCHRONIZING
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
            if c.engine == "financial_engine"
        ]

        financial_configured_connections = len(
            financial_connections
        )

        financial_active_connections = sum(
            bool(c.connected)
            for c in financial_connections
        )

        financial_healthy_connections = sum(
            c.health == ConnectionHealth.HEALTHY
            for c in financial_connections
        )

        financial_synchronizing_connections = sum(
            c.status == ConnectionStatus.SYNCHRONIZING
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
                bool(c.verified)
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
    ) -> list[dict[str, Any]]:
        """
        Return every acquisition engine currently managed by the
        Provider Connections domain.
        """

        overview = self.overview(workspace_id)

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
    ):
        """
        Return the canonical operational detail for one
        Provider Connection.

        The authoritative lookup is persistence.
        Runtime registry state is not required for detail retrieval.

        Credentials and configuration secrets are intentionally
        excluded from the response.
        """

        connection = self.persistence.get(
            connection_id,
        )

        if connection is None:
            raise KeyError(
                f"Provider connection not found: {connection_id}"
            )

        if connection.workspace_id != workspace_id:
            raise KeyError(
                f"Provider connection not found: {connection_id}"
            )

        bridge_configuration = connection.configuration.get("bridge", {}) or {}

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
                bridge_configuration.get("mode") in {
                    DesktopConnectionMode.LOCAL_BRIDGE.value,
                    DesktopConnectionMode.PAIRING_AGENT.value,
                }
            ),
            "bridge_mode": bridge_configuration.get("mode"),
            "bridge_name": bridge_configuration.get("name"),
            "bridge_version": bridge_configuration.get("version"),
            "bridge_pairing_state": bridge_configuration.get(
                "pairing_state", BridgePairingState.NOT_APPLICABLE.value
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

        credentials = connection.configuration.get("credentials", {}) or {}
        expected_account_id = (
            credentials.get("account_id")
            or credentials.get("account")
            or credentials.get("login")
            or credentials.get("account_number")
            or credentials.get("user")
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
                )
                if existing_account_id in (None, ""):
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
    ):
        """
        Execute canonical Gateway Engine verification for one
        persisted Provider Connection.

        Verification is responsible for establishing and validating the
        live Gateway state. It does NOT publish a second evidence copy into
        the Evidence Registry; publication belongs to explicit
        `synchronize_connection()`.

        Workflow:

            persisted ProviderConnection
                ↓
            Gateway runtime hydration
                ↓
            Gateway Connector
                ↓
            real provider connection
                ↓
            Gateway synchronization
                ↓
            canonical GatewayEvidencePackage
                ↓
            canonical validation
                ↓
            ProviderConnection.verified / status / health persistence
        """

        runtime = self._load_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
            connect=True,
        )

        provider = runtime.provider
        connection = runtime.connection

        gateway_type = getattr(
            provider,
            "gateway_type",
            None,
        )

        gateway_type_value = getattr(
            gateway_type,
            "value",
            gateway_type,
        )

        if hasattr(
            provider,
            "synchronize",
        ):
            package = provider.synchronize()

        elif (
            hasattr(
                provider,
                "connector",
            )
            and hasattr(
                provider.connector,
                "synchronize",
            )
        ):
            package = provider.connector.synchronize()

        elif (
            hasattr(
                provider,
                "engine",
            )
            and hasattr(
                provider.engine,
                "synchronize_provider",
            )
        ):
            package = provider.engine.synchronize_provider(
                provider.provider_name,
            )

        else:
            raise NotImplementedError(
                "Gateway provider does not expose a supported "
                "Gateway synchronization workflow."
            )

        counts = (
            package.evidence_counts()
            if hasattr(
                package,
                "evidence_counts",
            )
            else {}
        )

        successful = bool(
            getattr(
                package,
                "successful",
                False,
            )
        )

        connected, connectivity_state = (
            self._gateway_connection_state(
                runtime,
            )
        )

        # Gateway verification is authoritative for the persisted
        # ProviderConnection state.
        connection.verified = (
            successful
            and connected
        )

        connection.connected = connected

        if connection.verified:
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

        return {
            "connection_id": connection_id,
            "workspace_id": workspace_id,
            "provider": getattr(
                package,
                "provider_name",
                getattr(
                    provider,
                    "provider_name",
                    None,
                ),
            ),
            "provider_version": getattr(
                package,
                "provider_version",
                None,
            ),
            "gateway_type": gateway_type_value,
            "successful": successful,
            "verified": connection.verified,
            "connected": connection.connected,
            "status": connection.status.value,
            "health_state": connection.health.value,
            "connectivity_state": connectivity_state,
            "evidence_count": getattr(
                package,
                "evidence_count",
                sum(
                    counts.values()
                ),
            ),
            "evidence_counts": counts,
            "synchronization_id": getattr(
                package,
                "synchronization_id",
                None,
            ),
            "health": (
                provider.health()
                if hasattr(
                    provider,
                    "health",
                )
                else None
            ),
            "diagnostics": (
                provider.diagnostics()
                if hasattr(
                    provider,
                    "diagnostics",
                )
                else None
            ),
        }

    # --------------------------------------------------------
    # Activity
    # --------------------------------------------------------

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

        # Resolve server-side credentials in process memory. New reference-only
        # MT5 configurations contain no inline secret values. Legacy non-MT5
        # configurations remain readable while their onboarding contracts are
        # migrated. Resolution failures fail closed and are not logged with data.
        credentials = resolve_connection_credentials(connection.configuration or {})

        provider_key = str(connection.provider).strip().lower()

        if provider_key in {"metatrader 4", "mt4"} and credentials.get("pairing_token"):
            register_mt4_pairing(
                pairing_token=str(credentials["pairing_token"]),
                connection_id=connection.id,
                workspace_id=connection.workspace_id,
                environment=connection.environment.value,
            )
        elif provider_key == "motivewave" and credentials.get("pairing_token"):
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

        if connection.engine == (
            "financial_engine"
        ):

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
            "ibkr",
            "ibkr gateway",
            "ibkr_gateway",
        }:
            host = (
                credentials.get("host")
                or os.getenv(
                    "IBKR_HOST",
                    "127.0.0.1",
                )
            )

            port = int(
                credentials.get(
                    "port",
                    os.getenv(
                        "IBKR_PORT",
                        "4002",
                    ),
                )
            )

            client_id = int(
                credentials.get(
                    "client_id",
                    os.getenv(
                        "IBKR_CLIENT_ID",
                        "1",
                    ),
                )
            )

            return IBKRGatewayAdapter(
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

            return TradeStationAdapter(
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
        credentials = dict(configuration.get("credentials") or {})
        if credentials.get("refresh_token") == rotated_token:
            return

        credentials["refresh_token"] = str(rotated_token)
        configuration["credentials"] = credentials
        connection.configuration = configuration
        connection.updated_at = datetime.utcnow()
        persistence.update(connection)

    def _resolve_desktop_adapter(
        self,
        *,
        provider: str,
        environment: str,
        credentials: dict[str, Any],
    ) -> BaseDesktopAdapter:
        """
        Resolve the canonical desktop adapter.

        Responsibilities
        ----------------

        • Select the correct adapter implementation.
        • Construct the adapter.
        • Never connect.
        • Never synchronize.
        """

        provider_key = provider.strip().lower()

        # ------------------------------------------------------------------
        # Provider-owned application credentials
        # ------------------------------------------------------------------
        #
        # cTrader Client ID and Client Secret belong to the TTL Open API
        # application, not to the end user. They are therefore supplied by
        # the backend and never persisted from the frontend form.
        #
        adapter_credentials = dict(credentials)

        if provider_key == "ctrader":
            client_id = os.getenv("CTRADER_CLIENT_ID")
            client_secret = os.getenv("CTRADER_CLIENT_SECRET")

            if not client_id:
                raise RuntimeError(
                    "CTRADER_CLIENT_ID is not configured on the backend."
                )

            if not client_secret:
                raise RuntimeError(
                    "CTRADER_CLIENT_SECRET is not configured on the backend."
                )

            adapter_credentials["client_id"] = client_id
            adapter_credentials["client_secret"] = client_secret

        adapter_map = {

            "metatrader 5": MT5Adapter,

            "mt5": MT5Adapter,

            "metatrader 4": MT4Adapter,

            "mt4": MT4Adapter,

            "interactive brokers": IBKRAdapter,

            "ibkr": IBKRAdapter,

            "ctrader": CTraderAdapter,

            "ninjatrader": NinjaTraderAdapter,

            "tradestation": TradeStationAdapter,

            "sierra chart": SierraChartAdapter,

            "quantower": QuantowerAdapter,

            "multicharts": MultiChartsAdapter,

            "motivewave": MotiveWaveAdapter,

            "trading technologies": TradingTechnologiesAdapter,

            "tt": TradingTechnologiesAdapter,

        }

        adapter_type = adapter_map.get(provider_key)

        if adapter_type is None:

            raise ValueError(

                f"Unsupported desktop provider '{provider}'."

            )

        #
        # Canonical credential normalization.
        #

        account = (

            credentials.get("account")

            or credentials.get("login")

            or credentials.get("account_number")

            or credentials.get("user")

        )

        password = (

            credentials.get("password")

            or credentials.get("passwd")

        )

        server = (

            credentials.get("server")

            or credentials.get("broker_server")

        )

        terminal_path = (

            credentials.get("terminal_path")

            or credentials.get("path")

            or credentials.get("terminal")

        )


        #
        # Provider-native construction hook.
        #
        # This is optional. Providers such as MotiveWave may expose
        # a provider-specific connection factory, while legacy desktop
        # adapters continue using their existing constructor contract.
        #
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

        return adapter_type(
            login=int(account) if account else 0,
            password=password or "",
            server=server,
            path=terminal_path,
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
                "ibkr",
                "ibkr gateway",
                "ibkr_gateway",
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
        """
        Validate a Desktop Provider Connection.

        This method performs orchestration only.

        It intentionally DOES NOT:

            • synchronize providers
            • acquire evidence
            • verify evidence

        Those responsibilities remain owned by the
        Desktop Trading Engine.
        """

        #
        # Ensure the Desktop Trading Engine is operational.
        #

        self._ensure_desktop_engine_running()

        provider_key = provider.strip().lower()

        # Validate the same credential-source contract as connection creation.
        # This does not claim to verify a live provider session; the canonical
        # connection lifecycle performs actual connection establishment.
        prepare_desktop_connection_credentials(
            provider=provider,
            credentials=credentials,
            credential_reference=credential_reference,
        )

        if provider_key in {"metatrader 4", "mt4"}:
            return self._desktop_response(
                success=False,
                message=(
                    "MT4 uses bridge pairing rather than pre-create authentication. "
                    "Create the MT4 connection first, copy its pairing token into "
                    "TTLBridge.mq4, then test or synchronize the paired connection."
                ),
                connection=self._connection_overview(
                    workspace_id=workspace_id,
                    provider=provider,
                    connection_name=connection_name,
                    environment=environment,
                    synchronization_profile=synchronization_profile,
                    evidence_categories=(evidence_categories or self._supported_evidence_categories(provider)),
                ),
                discovery=self._provider_discovery(
                    provider=provider,
                    evidence_categories=(evidence_categories or self._supported_evidence_categories(provider)),
                ),
                synchronization=self._synchronization_overview(
                    evidence_categories=(evidence_categories or self._supported_evidence_categories(provider)),
                ),
            )

        #
        # Resolve supported evidence.
        #

        supported_evidence = (

            evidence_categories

            or

            self._supported_evidence_categories(
                provider,
            )

        )

        #
        # Build canonical models.
        #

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

        #
        # Build canonical response.
        #

        return self._desktop_response(

            success=True,

            message=(
                "Desktop provider connection "
                "validated successfully."
            ),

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
        credentials: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Execute the canonical Gateway connection test.

        Pipeline:

            ProviderConnectionsService
                ->
            GatewayConnector
                ->
            Provider Gateway Adapter
                ->
            GatewaySynchronizer
                ->
            Gateway Normalization
                ->
            Gateway Translation
                ->
            Gateway Validation
                ->
            GatewayEvidencePackage

        No Desktop Engine state is consulted.
        """

        connection_name = (
            " ".join(
                connection_name.strip().split()
            )
        )

        provider = provider.strip()

        supported_evidence = (
            list(evidence_categories)
            if evidence_categories
            else [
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
            ]
        )

        connector = None
        adapter = None

        try:
            connector = (
                self._build_gateway_connector(
                    workspace_id=workspace_id,
                    provider=provider,
                    environment=environment,
                    synchronization_profile=(
                        synchronization_profile
                        or "institutional"
                    ),
                    evidence_categories=(
                        supported_evidence
                    ),
                    credentials=dict(credentials),
                )
            )

            adapter = connector.adapter
            connector.initialize()

            connector.connect()

            package = connector.synchronize()

            counts = (
                package.evidence_counts()
            )

            validation = (
                connector.validator.validate(
                    package
                )
            )

            success = bool(
                package.successful
                and validation.valid
            )

            managed_accounts = list(
                getattr(
                    adapter,
                    "managed_accounts",
                    [],
                )
                or []
            )

            # Preserve compatibility with providers whose managed account
            # identity is exposed through a session object.
            if not managed_accounts:
                session = getattr(
                    adapter,
                    "session",
                    None,
                )
                if session is not None:
                    managed_accounts = list(
                        getattr(
                            session,
                            "managed_accounts",
                            [],
                        )
                        or []
                    )

            if not managed_accounts:
                managed_accounts = [
                    str(
                        account.get("account_id")
                        or account.get("AccountID")
                    )
                    for account in (
                        getattr(adapter, "accounts", [])
                        or []
                    )
                    if account.get("account_id")
                    or account.get("AccountID")
                ]

            synchronization_statistics = (
                getattr(
                    package.summary,
                    "statistics",
                    None,
                )
            )

            return {
                "success": success,

                "message": (
                    "Gateway provider connection "
                    "test completed successfully."
                    if success
                    else
                    "Gateway provider connection "
                    "test failed."
                ),

                "connection": {
                    "workspace_id":
                        workspace_id,

                    "provider":
                        provider,

                    "connection_name":
                        connection_name,

                    "environment":
                        environment,

                    "synchronization_profile":
                        synchronization_profile,

                    "connection_status": (
                        "connected"
                        if getattr(
                            adapter,
                            "is_connected",
                            False,
                        )
                        else "disconnected"
                    ),
                },

                "discovery": {
                    "provider":
                        package.provider_name,

                    "provider_registered":
                        True,

                    "provider_version":
                        package.provider_version,

                    "gateway_type": (
                        getattr(
                            getattr(
                                package.summary,
                                "gateway_type",
                                None,
                            ),
                            "value",
                            getattr(
                                package.summary,
                                "gateway_type",
                                None,
                            ),
                        )
                    ),

                    "connected":
                        bool(
                            getattr(
                                adapter,
                                "is_connected",
                                False,
                            )
                        ),

                    "healthy":
                        bool(
                            getattr(
                                adapter,
                                "is_connected",
                                False,
                            )
                        ),

                    "host":
                        getattr(
                            adapter,
                            "host",
                            None,
                        ),

                    "port":
                        getattr(
                            adapter,
                            "port",
                            None,
                        ),

                    "client_id":
                        getattr(
                            adapter,
                            "client_id",
                            None,
                        ),

                    "account_ids":
                        managed_accounts,

                    "account_count":
                        len(managed_accounts),

                    "evidence_categories":
                        supported_evidence,

                    "evidence_counts":
                        counts,

                    "synchronization_id":
                        package.synchronization_id,

                    "metadata": {
                        **(
                            package.metadata
                            if isinstance(
                                getattr(
                                    package,
                                    "metadata",
                                    None,
                                ),
                                dict,
                            )
                            else {}
                        ),
                    },
                },

                "synchronization": {
                    "successful":
                        package.successful,

                    "synchronization_id":
                        package.synchronization_id,

                    "evidence_count":
                        package.evidence_count,

                    "evidence_counts":
                        counts,

                    "validation_errors":
                        list(
                            validation.errors
                        ),

                    "translation_errors":
                        list(
                            package.metadata.get(
                                "translation_errors",
                                [],
                            )
                        ),

                    "warnings":
                        list(
                            validation.warnings
                        ),

                    "statistics":
                        str(
                            synchronization_statistics
                        )
                        if synchronization_statistics
                        is not None
                        else None,
                },

                "runtime": {
                    "state": getattr(
                        getattr(
                            adapter,
                            "state",
                            None,
                        ),
                        "value",
                        getattr(
                            adapter,
                            "state",
                            "unknown",
                        ),
                    ),

                    "health": (
                        "healthy"
                        if getattr(
                            adapter,
                            "is_connected",
                            False,
                        )
                        else "unhealthy"
                    ),

                    "adapter":
                        adapter.__class__.__name__,

                    "connector":
                        connector.__class__.__name__,
                },
            }

        except Exception as exc:
            safe_message = str(exc).strip() or "Unknown Gateway connection test error."
            error_payload = {
                "type": type(exc).__name__,
                "message": safe_message[:1000],
            }
            return {
                "success": False,
                "message": (
                    f"Gateway provider connection test failed: "
                    f"{safe_message[:1000]}"
                ),
                "connection": {
                    "workspace_id": workspace_id,
                    "provider": provider,
                    "connection_name": connection_name,
                    "environment": environment,
                    "synchronization_profile": synchronization_profile,
                    "connection_status": (
                        "connected"
                        if adapter is not None
                        and bool(getattr(adapter, "is_connected", False))
                        else "disconnected"
                    ),
                },
                "discovery": {
                    "provider": provider.lower(),
                    "provider_registered": False,
                    "provider_version": getattr(
                        adapter,
                        "provider_version",
                        None,
                    ) if adapter is not None else None,
                    "connected": bool(
                        adapter is not None
                        and getattr(adapter, "is_connected", False)
                    ),
                    "healthy": False,
                    "account_ids": [],
                    "account_count": 0,
                    "evidence_categories": supported_evidence,
                    "evidence_counts": {},
                    "synchronization_id": None,
                    "metadata": {},
                },
                "synchronization": {
                    "successful": False,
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
                        getattr(adapter, "state", "unknown")
                        if adapter is not None
                        else "uninitialized",
                    ),
                    "health": "unhealthy",
                    "adapter": (
                        adapter.__class__.__name__
                        if adapter is not None
                        else None
                    ),
                    "connector": (
                        connector.__class__.__name__
                        if connector is not None
                        else None
                    ),
                },
                "error": error_payload,
            }

        finally:
            if connector is not None:
                try:
                    connector.disconnect()
                except Exception:
                    pass
            elif adapter is not None:
                try:
                    adapter.disconnect()
                except Exception:
                    pass

    def create_gateway_connection(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any],
    ):
        """
        Create and persist a Gateway Provider Connection.

        Creation is allowed only after the live Gateway test succeeds.
        """

        connection_name = (
            " ".join(
                connection_name.strip().split()
            )
        )

        provider = provider.strip()

        provider_key = (
            provider.lower()
        )

        normalized_credentials = dict(
            credentials
        )

        if provider_key in {
            "interactive_brokers",
            "interactive brokers",
            "ibkr",
            "ibkr gateway",
            "ibkr_gateway",
        }:
            normalized_credentials.setdefault(
                "host",
                os.getenv(
                    "IBKR_HOST",
                    "127.0.0.1",
                ),
            )

            normalized_credentials.setdefault(
                "port",
                int(
                    os.getenv(
                        "IBKR_PORT",
                        "4002",
                    )
                ),
            )

            normalized_credentials.setdefault(
                "client_id",
                int(
                    os.getenv(
                        "IBKR_CLIENT_ID",
                        "1",
                    )
                ),
            )

        test_result = (
            self.test_gateway_connection(
                workspace_id=workspace_id,
                provider=provider,
                connection_name=connection_name,
                environment=environment,
                synchronization_profile=(
                    synchronization_profile
                ),
                evidence_categories=(
                    evidence_categories
                ),
                credentials=(
                    normalized_credentials
                ),
            )
        )

        if not test_result["success"]:
            raise RuntimeError(
                test_result.get(
                    "message",
                    "Gateway connection test failed.",
                )
            )

        runtime_connection = ProviderConnection(
            id=(
                f"{workspace_id}:"
                f"{provider}:"
                f"{connection_name}"
            ),

            workspace_id=workspace_id,

            connection_name=connection_name,

            provider=provider,

            engine="gateway_trading_engine",

            environment=ConnectionEnvironment(
                environment.lower()
            ),

            configuration={
                "credentials":
                    normalized_credentials,

                "synchronization_profile":
                    synchronization_profile,

                "evidence_categories":
                    list(
                        evidence_categories
                    ),
            },

            status=(ConnectionStatus.WAITING_FOR_BRIDGE if mt4_waiting else ConnectionStatus.CONNECTED),

            health=(ConnectionHealth.UNKNOWN if mt4_waiting else ConnectionHealth.HEALTHY),

            connected=(False if mt4_waiting else True),

            verified=False,
        )

        connector = self._build_gateway_connector(
            workspace_id=workspace_id,
            provider=provider,
            environment=environment,
            synchronization_profile=(
                synchronization_profile
            ),
            evidence_categories=(
                evidence_categories
            ),
            credentials=normalized_credentials,
        )

        gateway_provider = BaseGatewayProvider(
            self._gateway_provider_descriptor(
                connector.adapter
            ),
            connector,
        )

        gateway_provider.initialize()

        gateway_provider.connect()

        # TradeStation may rotate the refresh token during OAuth refresh.
        # Capture the provider-issued token before the first durable save.
        rotated_refresh_token = getattr(
            getattr(connector, "adapter", None),
            "refresh_token",
            None,
        )
        if rotated_refresh_token:
            normalized_credentials["refresh_token"] = str(
                rotated_refresh_token
            )

        runtime = RuntimeConnection(
            connection=runtime_connection,
            provider=gateway_provider,
        )

        self._register_connection(
            runtime
        )

        return {
            "id":
                runtime_connection.id,

            "provider":
                runtime_connection.provider,

            "connection_name":
                runtime_connection.connection_name,

            "status":
                runtime_connection.status.value,

            "synchronization_profile":
                synchronization_profile,

            "created_at":
                runtime_connection.created_at,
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

    def create_financial_connection(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Create and persist a Financial Provider Connection.

        Creation is allowed only after the provider authentication test
        succeeds. The ProviderConnection stores the explicit provider-issued
        endpoint/credential configuration required to reconstruct the runtime.

        This method does not introduce a manual document/evidence upload path.
        """

        provider = provider.strip()
        connection_name = " ".join(
            connection_name.strip().split()
        )

        connection_environment = ConnectionEnvironment(
            environment.lower()
        )

        # Build and authenticate the exact provider connection submitted for
        # this workspace. No provider configuration is inferred.
        financial_provider = self._build_financial_provider(
            workspace_id=workspace_id,
            provider=provider,
            environment=environment,
            credentials=credentials,
            connect=True,
        )

        financial_provider.connector.connection.state = (
            financial_provider.connector.connection.state
        )

        runtime_connection = ProviderConnection(
            id=(
                f"{workspace_id}:"
                f"{provider}:"
                f"{connection_name}"
            ),
            workspace_id=workspace_id,
            connection_name=connection_name,
            provider=provider,
            engine="financial_engine",
            environment=connection_environment,
            configuration={
                "credentials": dict(credentials),
                "synchronization_profile": (
                    synchronization_profile
                ),
                "evidence_categories": list(
                    evidence_categories
                ),
            },
            status=ConnectionStatus.CONNECTED,
            health=ConnectionHealth.HEALTHY,
            connected=financial_provider.connected(),
            verified=financial_provider.authenticated(),
        )

        financial_provider.connection_id = runtime_connection.id

        runtime = RuntimeConnection(
            connection=runtime_connection,
            provider=financial_provider,
        )

        self._register_connection(
            runtime
        )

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
    ) -> DesktopConnectionCreateResponse:
        """
        Create and persist a Desktop Provider Connection.

        Bridge-enabled providers are provisioned without attempting to
        connect to an absent local terminal session. Direct providers retain
        their existing create-time connection behavior.
        """

        self._ensure_desktop_engine_running()

        provider_key = " ".join(provider.strip().lower().split())
        provider = provider.strip()
        desktop_credentials, persisted_credential_config = prepare_desktop_connection_credentials(
            provider=provider,
            credentials=credentials,
            credential_reference=credential_reference,
        )
        connection_name = " ".join(connection_name.strip().split())

        bridge_definition = get_bridge_definition(provider)
        # Bridge-capable Desktop providers use the common onboarding lifecycle
        # without changing their validated acquisition transport. PAIRING_AGENT
        # providers receive a connection-scoped pairing credential; the
        # provider-specific artifact/install path remains authoritative.
        # LOCAL_BRIDGE providers reuse their already-installed native/local
        # bridge and therefore do not receive a synthetic pairing credential.
        pairing_supported = bool(
            bridge_definition.pairing_supported
        )
        bridge_required = (
            pairing_supported
            or bridge_definition.mode == DesktopConnectionMode.LOCAL_BRIDGE
        )
        waiting_for_bridge = bridge_required

        pairing_token: str | None = None
        if pairing_supported:
            pairing_token = generate_pairing_token()
            desktop_credentials["pairing_token"] = pairing_token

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

        if provider_key in {"metatrader 5", "mt5"}:
            desktop_credentials.setdefault("server", os.getenv("MT5_SERVER"))
            desktop_credentials.setdefault("terminal_path", os.getenv("MT5_TERMINAL"))

        desktop_provider = self._build_desktop_provider(
            workspace_id=workspace_id,
            provider=provider,
            environment=environment,
            credentials=desktop_credentials,
        )

        if not waiting_for_bridge and not desktop_provider.connected:
            desktop_provider.connect()

        bridge_configuration = {
            "mode": bridge_definition.mode.value,
            "name": bridge_definition.bridge_name,
            "version": bridge_definition.bridge_version,
            "pairing_supported": pairing_supported,
            "pairing_state": (
                BridgePairingState.PENDING.value
                if pairing_supported
                else BridgePairingState.NOT_APPLICABLE.value
            ),
        }
        if pairing_token is not None:
            bridge_configuration["pairing_token"] = pairing_token

        runtime_connection = ProviderConnection(
            id=f"{workspace_id}:{provider}:{connection_name}",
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
                ConnectionStatus.WAITING_FOR_BRIDGE
                if waiting_for_bridge
                else ConnectionStatus.CONNECTED
            ),
            health=(
                ConnectionHealth.UNKNOWN
                if waiting_for_bridge
                else ConnectionHealth.HEALTHY
            ),
            connected=not waiting_for_bridge,
            verified=False,
        )

        runtime = RuntimeConnection(
            connection=runtime_connection,
            provider=desktop_provider,
        )
        self._register_connection(runtime)

        if (
            provider_key in {"metatrader 4", "mt4"}
            and pairing_token is not None
        ):
            register_mt4_pairing(
                pairing_token=pairing_token,
                connection_id=runtime_connection.id,
                workspace_id=workspace_id,
                environment=environment,
            )
        elif (
            provider_key == "motivewave"
            and pairing_token is not None
        ):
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
            bridge_name=bridge_definition.bridge_name,
            bridge_version=bridge_definition.bridge_version,
            bridge_download_url=(
                f"/api/workspaces/{workspace_id}/provider-connections/"
                f"{quote(runtime_connection.id, safe='')}/bridge/download"
                if bridge_definition.template_path and pairing_token
                else None
            ),
            bridge_pairing_token=pairing_token,
        )

    def download_desktop_bridge(
        self,
        *,
        workspace_id: int,
        connection_id: str,
    ) -> tuple[str, bytes, str]:
        """Generate the personalized bridge artifact for one connection."""

        persisted_connections = self.persistence.workspace_connections(workspace_id)
        connection = next((item for item in persisted_connections if item.id == connection_id), None)
        if connection is None:
            raise KeyError(f"Provider connection '{connection_id}' was not found in workspace {workspace_id}.")
        if connection.engine != "desktop_trading_engine":
            raise ValueError("Provider connection does not belong to the Desktop Trading Engine.")

        bridge = connection.configuration.get("bridge", {}) or {}
        token = bridge.get("pairing_token")
        if not token:
            raise ValueError("This provider connection has no active bridge pairing credential.")

        definition = get_bridge_definition(connection.provider)
        if not definition.template_path:
            raise NotImplementedError(
                f"A downloadable bridge artifact is not configured for '{connection.provider}'."
            )

        artifact = build_mql4_artifact(
            definition=definition,
            token=str(token),
            environment=connection.environment.value,
            template_path=definition.template_path,
        )
        safe_name = "".join(
            ch if ch.isalnum() or ch in {"-", "_"} else "_"
            for ch in connection.connection_name
        ).strip("_") or "connection"
        filename = f"TTLBridge_{safe_name}.mq4"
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
            return (
                provider_synchronization_orchestrator
                .synchronize_connection(
                    workspace_id=workspace_id,
                    connection_id=connection_id,
                    provider_source_context_id=psc_id,
                )
            )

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
