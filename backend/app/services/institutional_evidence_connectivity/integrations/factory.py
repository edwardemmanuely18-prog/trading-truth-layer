"""Explicit composition for bounded IEC acquisition adapters.

Existing engine adapters remain bound to the four canonical engines. Institutional
HTTPS sources use a separate source-adapter dispatch family inside the shared IEC
orchestration; this is not a fifth engine and requires explicit RawEvidence and
canonical source-metric registration bindings.
"""
from __future__ import annotations

import os
from typing import Any, Callable

from ..services.acquisition_orchestrator import AcquisitionOrchestrator
from ..services.authorization_facade import AuthorizationFacade
from ..services.capability_resolver import CapabilityResolver
from ..services.coverage_service import CoverageService
from ..services.engine_dispatch import EngineDispatch, EvidenceRegistrationPort
from ..services.route_planner import RoutePlanner
from ..services.service import InstitutionalEvidenceConnectivityService
from ..pagination_checkpoint import (
    FernetCursorProtector,
    InstitutionalPaginationLimits,
    SQLAlchemyIECCheckpointRepository,
)
from .institutional_source_acquisition import InstitutionalSourceAcquisitionHandler
from .institutional_uea_adapter import InstitutionalRawEvidenceAdapter
from .uea_metric_registry import UEASourceMetricRegistry
from .uea_registration import UEARegistryRegistrationPort


def build_scoped_mt5_iec_service(
    *,
    topology,
    provider_connections_service: Any,
    adapter_ref: str | None = None,
    registration_port: EvidenceRegistrationPort | None = None,
    synchronizer_factory: Callable[[], Any] | None = None,
    registry_persistence: Any | None = None,
    raw_evidence_adapter: Any | None = None,
    institutional_system_resolver: Callable[[int, str, str], Any] | None = None,
    institutional_raw_evidence_adapter: Any | None = None,
    source_metric_registry: Any | None = None,
    clock=None,
    institutional_connection_test_max_age_seconds: int | None = None,
    institutional_checkpoint_repository: Any | None = None,
    institutional_pagination_limits: InstitutionalPaginationLimits | None = None,
    institutional_provider_dispatch_session_factory: Callable[[], Any] | None = None,
    institutional_provider_dispatch_metering_exempt: bool = False,
    source_metric_reader: Any | None = None,
) -> InstitutionalEvidenceConnectivityService:
    """Build an IEC service with explicit acquisition adapter bindings.

    The default validated slice binds MT5 DEALs to the existing desktop engine.
    An institutional source adapter is registered only when its exact connection
    resolver is supplied; the canonical institution-to-RawEvidence translator and
    source-metric registry then default to UEA-backed implementations over the same
    existing Evidence Registry. A custom registration port must own both raw and
    source-metric registration itself. This factory
    does not create a fifth engine, duplicate topology/Registry stores, or expose
    a public acquisition endpoint by itself.
    """
    # Import the legacy desktop-engine adapter only when the caller explicitly
    # composes the default MT5 route. Importing the IEC factory itself must not
    # initialize the desktop engine or its UEA/database runtime.
    from .scoped_mt5_deals import ScopedMT5DealAcquisitionHandler

    adapter_ref = adapter_ref or ScopedMT5DealAcquisitionHandler.DEFAULT_ADAPTER_REF
    authorization = AuthorizationFacade(clock=clock)
    capabilities = CapabilityResolver(clock=clock)
    planner = RoutePlanner(authorization, capabilities)
    dispatch = EngineDispatch()
    handler = ScopedMT5DealAcquisitionHandler.from_provider_connections_service(
        provider_connections_service,
        adapter_ref=adapter_ref,
        raw_evidence_adapter=raw_evidence_adapter,
        clock=clock,
    )
    dispatch.register_existing_adapter(
        ScopedMT5DealAcquisitionHandler.ENGINE_NAME,
        adapter_ref,
        handler,
    )
    if institutional_system_resolver is None and institutional_raw_evidence_adapter is not None:
        raise ValueError(
            "institutional_raw_evidence_adapter cannot be registered without an exact institutional_system_resolver"
        )
    if institutional_system_resolver is not None:
        # The default translator uses UEA's existing RawEvidence transport; callers
        # may inject a stricter translator where a source-specific contract needs it.
        if institutional_provider_dispatch_session_factory is not None and not callable(institutional_provider_dispatch_session_factory):
            raise TypeError("institutional_provider_dispatch_session_factory must be callable")
        if not isinstance(institutional_provider_dispatch_metering_exempt, bool):
            raise TypeError("institutional_provider_dispatch_metering_exempt must be a boolean")
        institutional_raw_evidence_adapter = institutional_raw_evidence_adapter or InstitutionalRawEvidenceAdapter()
        if registration_port is None:
            source_metric_registry = source_metric_registry or UEASourceMetricRegistry(
                synchronizer_factory=synchronizer_factory,
                registry_persistence=registry_persistence,
            )
        institutional_handler = InstitutionalSourceAcquisitionHandler(
            connection_resolver=institutional_system_resolver,
            raw_evidence_adapter=institutional_raw_evidence_adapter,
            clock=clock,
            max_connection_test_age_seconds=institutional_connection_test_max_age_seconds,
            provider_dispatch_session_factory=institutional_provider_dispatch_session_factory,
            provider_dispatch_metering_exempt=institutional_provider_dispatch_metering_exempt,
        )
        dispatch.register_institutional_source_adapter(
            InstitutionalSourceAcquisitionHandler.ADAPTER_REF,
            institutional_handler,
        )
        if institutional_checkpoint_repository is None and os.environ.get(FernetCursorProtector.ENV_NAME):
            # Checkpoint persistence is activated only when the deployment has
            # explicitly provisioned the cursor encryption key. Missing/malformed
            # configuration never falls back to plaintext or in-memory cursors.
            institutional_checkpoint_repository = SQLAlchemyIECCheckpointRepository(
                cursor_protector=FernetCursorProtector.from_environment(),
            )

    registration = registration_port or UEARegistryRegistrationPort(
        synchronizer_factory=synchronizer_factory,
        registry_persistence=registry_persistence,
        source_metric_registry=source_metric_registry,
    )
    orchestrator = AcquisitionOrchestrator(
        authorization=authorization,
        engine_dispatch=dispatch,
        registration_port=registration,
        clock=clock,
        checkpoint_repository=institutional_checkpoint_repository,
        checkpoint_limits=institutional_pagination_limits,
        source_metric_reader=(
            source_metric_reader
            or (source_metric_registry if callable(getattr(source_metric_registry, "read_source_metrics_by_canonical_refs", None)) else None)
        ),
    )
    return InstitutionalEvidenceConnectivityService(
        topology=topology,
        authorization=authorization,
        capability_resolver=capabilities,
        route_planner=planner,
        acquisition_orchestrator=orchestrator,
        coverage_service=CoverageService(),
    )


def build_institutional_source_iec_service(
    *,
    topology,
    registration_port: EvidenceRegistrationPort | None = None,
    synchronizer_factory: Callable[[], Any] | None = None,
    registry_persistence: Any | None = None,
    institutional_system_resolver: Callable[[int, str, str], Any],
    institutional_raw_evidence_adapter: Any | None = None,
    source_metric_registry: Any | None = None,
    clock=None,
    institutional_connection_test_max_age_seconds: int | None = None,
    institutional_checkpoint_repository: Any | None = None,
    institutional_pagination_limits: InstitutionalPaginationLimits | None = None,
    institutional_provider_dispatch_session_factory: Callable[[], Any] | None = None,
    institutional_provider_dispatch_metering_exempt: bool = False,
    source_metric_reader: Any | None = None,
) -> InstitutionalEvidenceConnectivityService:
    """Build an IEC-only acquisition service with no trading-provider engine.

    The institutional source adapter is an existing dispatch family inside IEC,
    not a fifth trading engine. This composition deliberately does not import,
    instantiate, or require MT4/MT5/cTrader/IBKR adapters or their provider
    connection service. Authorization, routing, UEA registration, source-metric
    persistence, and bounded pagination remain shared with the mixed runtime.
    """
    if not callable(institutional_system_resolver):
        raise TypeError("institutional_system_resolver must be an exact persisted connection resolver")
    if institutional_provider_dispatch_session_factory is not None and not callable(institutional_provider_dispatch_session_factory):
        raise TypeError("institutional_provider_dispatch_session_factory must be callable")
    if not isinstance(institutional_provider_dispatch_metering_exempt, bool):
        raise TypeError("institutional_provider_dispatch_metering_exempt must be a boolean")

    authorization = AuthorizationFacade(clock=clock)
    capabilities = CapabilityResolver(clock=clock)
    planner = RoutePlanner(authorization, capabilities)
    dispatch = EngineDispatch()

    institutional_raw_evidence_adapter = (
        institutional_raw_evidence_adapter or InstitutionalRawEvidenceAdapter()
    )
    if registration_port is None:
        source_metric_registry = source_metric_registry or UEASourceMetricRegistry(
            synchronizer_factory=synchronizer_factory,
            registry_persistence=registry_persistence,
        )
    institutional_handler = InstitutionalSourceAcquisitionHandler(
        connection_resolver=institutional_system_resolver,
        raw_evidence_adapter=institutional_raw_evidence_adapter,
        clock=clock,
        max_connection_test_age_seconds=institutional_connection_test_max_age_seconds,
        provider_dispatch_session_factory=institutional_provider_dispatch_session_factory,
        provider_dispatch_metering_exempt=institutional_provider_dispatch_metering_exempt,
    )
    dispatch.register_institutional_source_adapter(
        InstitutionalSourceAcquisitionHandler.ADAPTER_REF,
        institutional_handler,
    )

    if institutional_checkpoint_repository is None and os.environ.get(FernetCursorProtector.ENV_NAME):
        institutional_checkpoint_repository = SQLAlchemyIECCheckpointRepository(
            cursor_protector=FernetCursorProtector.from_environment(),
        )

    registration = registration_port or UEARegistryRegistrationPort(
        synchronizer_factory=synchronizer_factory,
        registry_persistence=registry_persistence,
        source_metric_registry=source_metric_registry,
    )
    orchestrator = AcquisitionOrchestrator(
        authorization=authorization,
        engine_dispatch=dispatch,
        registration_port=registration,
        clock=clock,
        checkpoint_repository=institutional_checkpoint_repository,
        checkpoint_limits=institutional_pagination_limits,
        source_metric_reader=(
            source_metric_reader
            or (
                source_metric_registry
                if callable(getattr(source_metric_registry, "read_source_metrics_by_canonical_refs", None))
                else None
            )
        ),
    )
    return InstitutionalEvidenceConnectivityService(
        topology=topology,
        authorization=authorization,
        capability_resolver=capabilities,
        route_planner=planner,
        acquisition_orchestrator=orchestrator,
        coverage_service=CoverageService(),
    )
