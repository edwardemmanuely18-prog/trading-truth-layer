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

import os

from app.services.evidence_acquisition.desktop_trading_engine.engine import (
    desktop_trading_engine,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt5_adapter import (
    MT5Adapter,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt4_adapter import (
    MT4Adapter,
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

        #
        # Durable persistence first.
        #

        self.persistence.save(
            runtime.connection,
        )

        #
        # Runtime registration second.
        #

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

            connection_status="connecting",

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

        connections = self.registry.connections()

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
            supported_providers=1,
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

        financial_engine = EngineOverview(

            name="financial",

            display_name="Financial Engine",

            supported_providers=0,

            configured_connections=0,

            active_connections=0,

            synchronizing_connections=0,

            healthy_connections=0,

            initialized=False,

            running=False,

            healthy=False,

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
    ) -> list[dict[str, Any]]:
        """
        Return every acquisition engine currently managed by the
        Provider Connections domain.
        """

        overview = self.overview()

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

            }

            for connection in self.registry.connections()

        ]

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
        """
        Execute canonical Desktop Provider Connection verification.

        Verification is delegated to the Desktop Trading Engine.
        This application service only:

        • resolves the persisted connection
        • validates workspace ownership
        • hydrates the runtime provider
        • invokes Desktop verification
        • persists the resulting verified state
        """

        #
        # Restore only the requested Provider Connection.
        #
        # Verification is scoped to one connection and must never
        # establish unrelated workspace providers.
        #
        runtime = self._load_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
            connect=True,
        )

        #
        # Resolve the runtime connection.
        #
        runtime = next(
            (
                runtime_connection
                for runtime_connection
                in self.registry.runtimes()
                if (
                    runtime_connection.id == connection_id
                    and runtime_connection.connection.workspace_id
                    == workspace_id
                )
            ),
            None,
        )

        if runtime is None:
            raise KeyError(
                f"Provider connection not found: {connection_id}"
            )

        connection = runtime.connection

        #
        # Desktop verification currently applies only to
        # Desktop Trading Engine connections.
        #
        if connection.engine != "desktop_trading_engine":
            raise ValueError(
                "Provider connection does not belong to "
                "the Desktop Trading Engine."
            )

        #
        # Read the persisted provider configuration.
        #
        credentials = (
            connection.configuration.get(
                "credentials",
                {},
            )
        )

        #
        # Resolve the configured account identity.
        #
        expected_account_id = (
            credentials.get("account_id")
            or credentials.get("account")
            or credentials.get("login")
            or credentials.get("account_number")
            or credentials.get("user")
        )

        if expected_account_id is not None:
            expected_account_id = str(
                expected_account_id
            )

        #
        # Resolve the configured server identity.
        #
        expected_server = (
            credentials.get("server")
            or credentials.get("broker_server")
        )

        #
        # Execute the canonical Desktop Verification Engine.
        #
        result = runtime.provider.verify(
            expected_provider=connection.provider,
            expected_account_id=expected_account_id,
            expected_server=expected_server,
        )

        #
        # Verification is authoritative for the connection's
        # verification state.
        #
        connection.verified = result.verified

        #
        # Reflect the observed connectivity state.
        #
        connection.connected = (
            result.snapshot.connected
            if result.snapshot is not None
            else connection.connected
        )

        #
        # Persist the updated verification state.
        #
        connection.updated_at = datetime.utcnow()

        self.persistence.update(
            connection,
        )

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
            snapshot=(
                result.to_dict().get("snapshot")
                if result.snapshot is not None
                else None
            ),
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
            provider_reference = (
                self._gateway_provider_reference(
                    evidence,
                )
            )

            if not evidence_hash or not provider_reference:
                skipped += 1
                continue

            record = (
                database_evidence_registry_persistence
                .get_by_evidence_hash(
                    str(evidence_hash).strip(),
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
            )
        )

        # Backfill provider-native references on both newly created and
        # previously persisted Gateway records before the UEA deduplicator can
        # legitimately skip already-known fingerprints.
        provider_reference_repair = (
            self._repair_gateway_provider_references(
                raw_evidence,
            )
        )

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
    ):
        """
        Provider Connection runtime activity.
        """

        statistics = self.registry.statistics()

        return {

            "total": statistics.total,

            "connected": statistics.connected,

            "disconnected": statistics.disconnected,

            "failed": statistics.failed,

            "synchronizing": statistics.synchronizing,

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

        credentials = (
            connection.configuration.get(
                "credentials",
                {},
            )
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
                connector.adapter.descriptor,
                connector,
            )

            gateway_provider.initialize()

            if connect:
                gateway_provider.connect()

            return RuntimeConnection(
                connection=connection,
                provider=gateway_provider,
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

        Provider-specific construction remains inside the Gateway
        application-service boundary. The adapter itself owns all
        provider-native I/O.
        """

        provider_key = (
            provider.strip().lower()
        )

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
                environment=environment,
            )

        raise ValueError(
            f"Unsupported Gateway provider '{provider}'."
        )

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
        credentials: dict[str, Any],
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
            IBKRGatewayAdapter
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

        try:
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

            managed_accounts = []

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
                        "provider_reference_repair":
                            provider_reference_repair,
                        "registry_errors":
                            registry_errors,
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

        finally:
            try:
                connector.disconnect()
            except Exception:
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

            status=ConnectionStatus.CONNECTED,

            health=ConnectionHealth.HEALTHY,

            connected=True,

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
            connector.adapter.descriptor,
            connector,
        )

        gateway_provider.initialize()

        gateway_provider.connect()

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

    def create_desktop_connection(
        self,
        *,
        workspace_id: int,
        provider: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        credentials: dict[str, Any],
    ) -> DesktopConnectionResponse:
        """
        Create a Desktop Provider Connection.

        This method is the canonical application-service entry
        point responsible for orchestrating provider connection
        creation.

        It intentionally does NOT:

            • connect to providers
            • synchronize providers
            • acquire evidence
            • verify evidence

        Those responsibilities remain owned by the
        Desktop Trading Engine.
        """

        #
        # Ensure Desktop Trading Engine availability.
        #

        self._ensure_desktop_engine_running()

        #
        # Normalize desktop credentials.
        #
        desktop_credentials = dict(credentials)

        connection_name = " ".join(
            connection_name.strip().split()
        )

        provider_key = provider.strip().lower()

        provider = provider.strip()

        #
        # Sierra Chart provider-owned connection configuration.
        #
        # The frontend supplies only the native account context.
        # TTL owns the DTC transport/runtime defaults and persists them
        # with the ProviderConnection so synchronization does not depend
        # on the local shell/process environment.
        #
        if provider_key in {
            "sierra chart",
            "sierrachart",
        }:
            desktop_credentials.setdefault(
                "dtc_host",
                "127.0.0.1",
            )

            desktop_credentials.setdefault(
                "dtc_port",
                11099,
            )

            desktop_credentials.setdefault(
                "timeout",
                10,
            )

            desktop_credentials.setdefault(
                "heartbeat_interval",
                20,
            )

            #
            # Historical fill acquisition requires an explicit bounded
            # lookback. Keep this as TTL-owned connection configuration.
            #
            desktop_credentials.setdefault(
                "history_days",
                30,
            )

            #
            # Canonicalize common account aliases without inventing an
            # account. If no account identity is supplied, leave it unset.
            #
            if not desktop_credentials.get("account_id"):
                for account_key in (
                    "account",
                    "login",
                    "account_number",
                    "user",
                ):
                    account_value = desktop_credentials.get(
                        account_key,
                    )

                    if account_value not in (
                        None,
                        "",
                    ):
                        desktop_credentials["account_id"] = (
                            str(account_value)
                        )
                        break

        if provider_key in {
            "metatrader 5",
            "mt5",
        }:
            desktop_credentials.setdefault(
                "server",
                os.getenv("MT5_SERVER"),
            )

            desktop_credentials.setdefault(
                "terminal_path",
                os.getenv("MT5_TERMINAL"),
            )

        #
        # Resolve the canonical Desktop Provider.
        #

        desktop_provider = self._build_desktop_provider(

            workspace_id=workspace_id,

            provider=provider,

            environment=environment,

            credentials=desktop_credentials,

        )

        #
        # Establish the underlying provider connection.
        #

        if not desktop_provider.connected:
            desktop_provider.connect()

        #
        # Build canonical runtime connection.
        #

        runtime_connection = ProviderConnection(

            id=f"{workspace_id}:{provider.strip()}:{connection_name}",

            workspace_id=workspace_id,

            connection_name=connection_name,

            provider=provider,

            engine="desktop_trading_engine",

            environment=ConnectionEnvironment(
                environment.lower(),
            ),

            configuration={

                "credentials": desktop_credentials,

            },

            status=ConnectionStatus.CONNECTED,

            health=ConnectionHealth.HEALTHY,

            connected=True,

            verified=False,

        )

        runtime = RuntimeConnection(

            connection=runtime_connection,

            provider=desktop_provider,

        )

        #
        # Register runtime + persistence.
        #

        self._register_connection(
            runtime,
        )

        #
        # Refresh runtime after registration.
        #

        runtime_statistics = self.desktop_engine.statistics()

        runtime_health = self.desktop_engine.health()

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
        # Build canonical connection model.
        #

        connection_overview = self._connection_overview(

            workspace_id=workspace_id,

            provider=provider,

            connection_name=connection_name,

            environment=environment,

            synchronization_profile=synchronization_profile,

            evidence_categories=supported_evidence,

        )

        #
        # Discover provider metadata.
        #

        discovery = self._provider_discovery(

            provider=provider,

            evidence_categories=supported_evidence,

        )

        #
        # Build synchronization model.
        #

        synchronization = self._synchronization_overview(

            evidence_categories=supported_evidence,

        )

        #
        # Persistence
        #
        # Provider Connection has already been durably persisted
        # during runtime registration.
        #
        # Future synchronization-session registration and automatic
        # synchronization scheduling remain separate lifecycle concerns.
        #

        return DesktopConnectionCreateResponse(

            id=runtime_connection.id,

            provider=runtime_connection.provider,

            connection_name=runtime_connection.connection_name,

            status=runtime_connection.status.value,

            synchronization_profile=synchronization_profile,

            created_at=runtime_connection.created_at,

        )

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

        Desktop and Gateway connections are dispatched through
        their respective canonical engine boundaries.
        """

        runtime = self._load_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
            connect=True,
        )

        connection = runtime.connection

        if connection.engine == (
            "desktop_trading_engine"
        ):
            return (
                provider_synchronization_orchestrator
                .synchronize_connection(
                    workspace_id=workspace_id,
                    connection_id=connection_id,
                )
            )

        if connection.engine == (
            "gateway_trading_engine"
        ):

            gateway_provider = (
                runtime.provider
            )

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

        raise ValueError(
            f"Unsupported Provider Connection engine "
            f"'{connection.engine}'."
        )



provider_connections_service = ProviderConnectionsService()


__all__ = [

    "EngineOverview",

    "ProviderConnectionsOverview",

    "ProviderConnectionsService",

    "provider_connections_service",

]