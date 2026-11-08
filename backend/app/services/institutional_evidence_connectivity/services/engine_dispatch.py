"""Shared acquisition dispatch for the four engines and a separate institutional adapter family."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from ..contracts.common import (
    AcquisitionDispatchFamily,
    ContractValidationError,
    assert_no_secret_material,
    RegistrationOutcome,
    EXISTING_ACQUISITION_ENGINES,
    TransportOutcome,
    require_utc_aware,
    utc_now,
    validate_availability_state,
)
from ..contracts.metrics import SourceMetric
from ..contracts.provenance import EvidenceProvenance, RawArtifactRef, TransformationRecord
from ..contracts.result import RequirementOutcome
from ..contracts.request import EvidenceAcquisitionRequest, TimeScope
from ..contracts.route import AcquisitionRoute
from ..contracts.authorization import AuthorizationGrant

@dataclass(frozen=True, slots=True)
class InstitutionalAcquisitionPageContext:
    """Internal-only pagination input passed to the institutional source adapter.

    Cursor values are intentionally omitted from repr and are never copied into
    route/result metadata. The context is only constructed after source/grant
    authorization has been rechecked by the orchestrator.
    """
    page_number: int
    cursor: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.page_number, bool) or not isinstance(self.page_number, int) or self.page_number < 1:
            raise ValueError("institutional page_number must be a positive integer")
        if self.cursor is not None and (not isinstance(self.cursor, str) or not self.cursor or len(self.cursor) > 2048):
            raise ValueError("institutional cursor must be a non-empty string of at most 2048 characters")


@dataclass(frozen=True, slots=True)
class InstitutionalAcquisitionPageResult:
    """Internal page receipt needed to persist a cursor after canonical registration."""
    page_number: int
    consumed_cursor: str | None = field(default=None, repr=False)
    next_cursor: str | None = field(default=None, repr=False)
    pagination_complete: bool = False
    source_snapshot_id: str | None = None
    response_bytes: int = 0

    def __post_init__(self) -> None:
        if isinstance(self.page_number, bool) or not isinstance(self.page_number, int) or self.page_number < 1:
            raise ValueError("institutional page_number must be a positive integer")
        if self.next_cursor is not None and (not isinstance(self.next_cursor, str) or not self.next_cursor or len(self.next_cursor) > 2048):
            raise ValueError("institutional next_cursor must be a non-empty string of at most 2048 characters")
        if self.next_cursor is not None and self.pagination_complete:
            raise ValueError("institutional page with a next cursor cannot be complete")
        if isinstance(self.response_bytes, bool) or not isinstance(self.response_bytes, int) or self.response_bytes < 0:
            raise ValueError("institutional response_bytes must be a non-negative integer")
        if self.source_snapshot_id is not None and (not isinstance(self.source_snapshot_id, str) or not self.source_snapshot_id.strip() or len(self.source_snapshot_id) > 256):
            raise ValueError("institutional source_snapshot_id must be a non-empty string of at most 256 characters")


@dataclass(frozen=True, slots=True)
class EngineAcquisitionPayload:
    """Internal engine output. `registration_payload` is passed to the existing UEA bridge."""
    transport_outcome: TransportOutcome
    availability_state: str
    requested_scope: dict[str, Any]
    returned_scope: dict[str, Any]
    registration_payload: Any = None
    raw_artifacts: tuple[RawArtifactRef, ...] = ()
    source_metrics: tuple[SourceMetric, ...] = ()
    provenance: tuple[EvidenceProvenance, ...] = ()
    transformations: tuple[TransformationRecord, ...] = ()
    requirement_outcomes: tuple[RequirementOutcome, ...] = ()
    returned_time_scope: TimeScope | None = None
    limitations: tuple[str, ...] = ()
    errors: tuple[dict[str, Any], ...] = ()
    started_at: datetime | None = None
    completed_at: datetime = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)
    institutional_page: InstitutionalAcquisitionPageResult | None = field(default=None, repr=False)
    # Populated only when an already-committed checkpoint is rehydrated from
    # canonical Registry details. New-page records stay in registration_payload
    # and follow the ordinary registration path.
    rehydrated_institutional_source_records: tuple[Any, ...] = ()

    def __post_init__(self) -> None:
        validate_availability_state(self.availability_state)
        require_utc_aware(self.started_at, "started_at")
        require_utc_aware(self.completed_at, "completed_at")
        if self.started_at and self.started_at > self.completed_at:
            raise ValueError("engine payload started_at cannot be after completed_at")
        assert_no_secret_material(self.metadata, field_name="engine_acquisition_payload.metadata")
        assert_no_secret_material(self.errors, field_name="engine_acquisition_payload.errors")


@dataclass(frozen=True, slots=True)
class RegistrationReceipt:
    outcome: RegistrationOutcome
    registered_evidence_refs: tuple[str, ...] = ()
    errors: tuple[dict[str, Any], ...] = ()
    uea_synchronization_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    registered_source_metric_refs: tuple[str, ...] = ()
    source_metric_registration_outcome: RegistrationOutcome = RegistrationOutcome.NOT_ATTEMPTED
    registered_evidence_lineage: tuple[dict[str, Any], ...] = ()
    source_metric_registration_durable_verified: bool = False

    def __post_init__(self) -> None:
        all_refs = tuple(self.registered_evidence_refs) + tuple(self.registered_source_metric_refs)
        if self.outcome == RegistrationOutcome.REGISTERED and not all_refs:
            raise ValueError("registered receipt requires at least one durable evidence or source-metric reference")
        if self.outcome == RegistrationOutcome.PARTIAL and not all_refs:
            raise ValueError("partial receipt requires at least one durable evidence or source-metric reference")
        if self.outcome == RegistrationOutcome.NOT_ATTEMPTED and all_refs:
            raise ValueError("NOT_ATTEMPTED receipt cannot contain registered refs")
        for item in self.registered_evidence_lineage:
            if not isinstance(item, dict) or not item.get("source_native_id") or not item.get("canonical_evidence_id"):
                raise ValueError("registered evidence lineage rows require source_native_id and canonical_evidence_id")
        if self.source_metric_registration_outcome == RegistrationOutcome.REGISTERED and not self.registered_source_metric_refs:
            raise ValueError("registered source-metric outcome requires source-metric references")
        if self.registered_source_metric_refs and not self.source_metric_registration_durable_verified:
            raise ValueError("source-metric references require a durable workspace-scoped readback")
        if self.source_metric_registration_outcome in {RegistrationOutcome.REGISTERED, RegistrationOutcome.PARTIAL} and not self.source_metric_registration_durable_verified:
            raise ValueError("successful source-metric registration requires durable workspace-scoped readback")
        if self.source_metric_registration_durable_verified and not self.registered_source_metric_refs:
            raise ValueError("durable source-metric verification requires metric references")
        assert_no_secret_material(self.metadata, field_name="registration_receipt.metadata")
        assert_no_secret_material(self.errors, field_name="registration_receipt.errors")


@dataclass(frozen=True, slots=True)
class SourceMetricRegistrationReceipt:
    """Receipt returned by an adapter to the existing canonical metric store.

    ``durable_verified`` must be true only after workspace-scoped readback from
    the authoritative persistence layer; an in-memory ID or insert acknowledgement
    is not sufficient.
    """

    outcome: RegistrationOutcome
    registered_source_metric_refs: tuple[str, ...] = ()
    errors: tuple[dict[str, Any], ...] = ()
    durable_verified: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.outcome == RegistrationOutcome.REGISTERED and not self.registered_source_metric_refs:
            raise ValueError("registered metric receipt requires durable source-metric references")
        if self.outcome == RegistrationOutcome.PARTIAL and not self.registered_source_metric_refs:
            raise ValueError("partial metric receipt requires at least one durable reference")
        if self.outcome in {RegistrationOutcome.REGISTERED, RegistrationOutcome.PARTIAL} and not self.durable_verified:
            raise ValueError("successful source-metric registration receipts require durable workspace-scoped readback")
        if self.durable_verified and self.outcome not in {RegistrationOutcome.REGISTERED, RegistrationOutcome.PARTIAL}:
            raise ValueError("durable_verified requires at least one registered metric")
        assert_no_secret_material(self.metadata, field_name="source_metric_registration_receipt.metadata")
        assert_no_secret_material(self.errors, field_name="source_metric_registration_receipt.errors")


EngineHandler = Callable[[EvidenceAcquisitionRequest, AcquisitionRoute, AuthorizationGrant], EngineAcquisitionPayload]


class EngineDispatch:
    """A registry of bridges to existing engines. It does not own provider adapters."""

    def __init__(self) -> None:
        self._handlers: dict[tuple[str, str], EngineHandler] = {}
        self._institutional_source_handlers: dict[str, EngineHandler] = {}

    def register_existing_adapter(
        self, engine_name: str, adapter_ref: str, handler: EngineHandler
    ) -> None:
        """Bind an already-existing adapter to an existing acquisition engine.

        IEC does not create adapters. The explicit (engine, adapter_ref) key prevents
        a route from silently dispatching to an arbitrary adapter.
        """
        if engine_name not in EXISTING_ACQUISITION_ENGINES:
            raise ContractValidationError(
                f"IEC cannot register a new acquisition engine: {engine_name!r}"
            )
        if not isinstance(adapter_ref, str) or not adapter_ref.strip():
            raise ContractValidationError("an explicit existing adapter_ref is required")
        key = (engine_name, adapter_ref.strip())
        if key in self._handlers:
            raise ContractValidationError(f"an IEC adapter dispatch is already registered for {key!r}")
        self._handlers[key] = handler

    def register_institutional_source_adapter(
        self, adapter_ref: str, handler: EngineHandler
    ) -> None:
        """Bind a source-specific institutional adapter to shared orchestration.

        This is a dispatch family, not another acquisition engine. It shares the
        same request, authorization, result, registration and audit lifecycle.
        """
        if not isinstance(adapter_ref, str) or not adapter_ref.strip():
            raise ContractValidationError("an explicit institutional adapter_ref is required")
        key = adapter_ref.strip()
        if key in self._institutional_source_handlers:
            raise ContractValidationError(f"an institutional adapter dispatch is already registered for {key!r}")
        if not callable(handler):
            raise TypeError("institutional source handler must be callable")
        self._institutional_source_handlers[key] = handler

    def acquire(
        self,
        request: EvidenceAcquisitionRequest,
        route: AcquisitionRoute,
        grant: AuthorizationGrant,
        *,
        page_context: InstitutionalAcquisitionPageContext | None = None,
    ) -> EngineAcquisitionPayload:
        if route.dispatch_family == AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER:
            if route.engine_name is not None:
                raise ContractValidationError("institutional adapter routes must not declare an acquisition engine")
            handler = self._institutional_source_handlers.get(route.adapter_ref)
            if handler is None:
                raise RuntimeError(
                    f"institutional source adapter bridge is not configured for {route.adapter_ref!r}"
                )
            if page_context is not None:
                # Page-aware acquisition is opt-in and only the institutional
                # adapter contract receives the internal cursor context.
                return handler(request, route, grant, page_context=page_context)
            return handler(request, route, grant)
        if page_context is not None:
            raise ContractValidationError("pagination context is supported only by institutional source adapters")
        if route.engine_name not in EXISTING_ACQUISITION_ENGINES:
            raise ContractValidationError(f"route references unsupported engine {route.engine_name!r}")
        handler = self._handlers.get((route.engine_name, route.adapter_ref))
        if handler is None:
            raise RuntimeError(
                f"existing engine/adapter bridge is not configured for {(route.engine_name, route.adapter_ref)!r}"
            )
        return handler(request, route, grant)


class EvidenceRegistrationPort:
    """Adapter boundary to the existing RawEvidence -> UEA -> Evidence Registry path."""

    def register(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        route: AcquisitionRoute,
        payload: EngineAcquisitionPayload,
    ) -> RegistrationReceipt:
        raise NotImplementedError
