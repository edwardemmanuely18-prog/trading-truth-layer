"""Universal Evidence Contract acquisition result and route/run result envelopes."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import (
    CONTRACT_NAME,
    CONTRACT_VERSION,
    assert_no_secret_material,
    AcquisitionDispatchFamily,
    RegistrationOutcome,
    TransportOutcome,
    require_non_empty,
    require_utc_aware,
    utc_now,
    validate_availability_state,
)
from .request import TimeScope
from .metrics import SourceMetric
from .provenance import EvidenceProvenance, RawArtifactRef, TransformationRecord


@dataclass(frozen=True, slots=True)
class RequirementOutcome:
    requirement_id: str
    availability_state: str
    requested: bool = True
    supported: bool | None = None
    authorized: bool | None = None
    returned: bool = False
    registered: bool = False
    records_returned: int = 0
    observed_fields: tuple[str, ...] = ()
    observed_record_types: tuple[str, ...] = ()
    source_metric_keys_returned: tuple[str, ...] = ()
    returned_period: TimeScope | None = None
    coverage_ratio: float | None = None
    limitations: tuple[str, ...] = ()
    reason_codes: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    registered_source_metric_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_non_empty(self.requirement_id, "requirement_id")
        validate_availability_state(self.availability_state)
        if self.records_returned < 0:
            raise ValueError("records_returned cannot be negative")
        if self.coverage_ratio is not None and not 0 <= self.coverage_ratio <= 1:
            raise ValueError("coverage_ratio must be between 0 and 1")


@dataclass(frozen=True, slots=True)
class RouteAcquisitionResult:
    route_id: str
    source_node_id: str
    psc_id: str
    engine_name: str | None
    adapter_ref: str
    transport_outcome: TransportOutcome
    registration_outcome: RegistrationOutcome
    canonical_availability_state: str
    requested_scope: dict[str, Any] = field(default_factory=dict)
    returned_scope: dict[str, Any] = field(default_factory=dict)
    requested_time_scope: TimeScope = field(default_factory=TimeScope)
    returned_time_scope: TimeScope | None = None
    coverage: tuple[RequirementOutcome, ...] = ()
    raw_artifacts: tuple[RawArtifactRef, ...] = ()
    source_metrics: tuple[SourceMetric, ...] = ()
    provenance: tuple[EvidenceProvenance, ...] = ()
    transformations: tuple[TransformationRecord, ...] = ()
    registered_evidence_refs: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    errors: tuple[dict[str, Any], ...] = ()
    retry_after_seconds: int | None = None
    started_at: datetime | None = None
    completed_at: datetime = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)
    registered_source_metric_refs: tuple[str, ...] = ()
    dispatch_family: AcquisitionDispatchFamily = AcquisitionDispatchFamily.EXISTING_ENGINE
    # Registry-backed raw payload readback for authorized internal callers.
    # HTTP acquisition routes can deliberately choose not to expose raw payloads.
    institutional_source_records: tuple[Any, ...] = field(
        default=(), repr=False, compare=False, metadata={"serialize": False},
    )

    def __post_init__(self) -> None:
        for name in ("route_id", "source_node_id", "psc_id", "adapter_ref", "canonical_availability_state"):
            require_non_empty(getattr(self, name), name)
        if self.dispatch_family == AcquisitionDispatchFamily.EXISTING_ENGINE:
            require_non_empty(self.engine_name or "", "engine_name")
        elif self.engine_name is not None:
            raise ValueError("institutional adapter result must not claim an acquisition engine")
        validate_availability_state(self.canonical_availability_state, "canonical_availability_state")
        require_utc_aware(self.started_at, "started_at")
        require_utc_aware(self.completed_at, "completed_at")
        if self.started_at and self.started_at > self.completed_at:
            raise ValueError("started_at cannot be after completed_at")
        if self.retry_after_seconds is not None and self.retry_after_seconds < 0:
            raise ValueError("retry_after_seconds cannot be negative")
        any_registered_refs = bool(self.registered_evidence_refs or self.registered_source_metric_refs)
        if self.registration_outcome == RegistrationOutcome.REGISTERED and not any_registered_refs:
            raise ValueError("REGISTERED outcome requires durable evidence or source-metric references")
        if self.registration_outcome == RegistrationOutcome.PARTIAL and not any_registered_refs:
            raise ValueError("PARTIAL registration outcome requires at least one durable reference")
        if self.registration_outcome == RegistrationOutcome.NOT_ATTEMPTED and any_registered_refs:
            raise ValueError("registered refs cannot be present when registration was not attempted")
        assert_no_secret_material(self.metadata, field_name="route_result.metadata")
        assert_no_secret_material(self.errors, field_name="route_result.errors")


@dataclass(frozen=True, slots=True)
class EvidenceAcquisitionResult:
    request_id: str
    result_id: str
    run_id: str
    correlation_id: str
    workspace_id: int
    institutional_profile_id: str
    transport_outcome: TransportOutcome
    registration_outcome: RegistrationOutcome
    requested_scope: dict[str, Any]
    returned_scope: dict[str, Any]
    canonical_availability_state: str
    route_results: tuple[RouteAcquisitionResult, ...] = ()
    raw_artifacts: tuple[RawArtifactRef, ...] = ()
    source_metrics: tuple[SourceMetric, ...] = ()
    provenance: tuple[EvidenceProvenance, ...] = ()
    transformations: tuple[TransformationRecord, ...] = ()
    registered_evidence_refs: tuple[str, ...] = ()
    requirement_outcomes: tuple[RequirementOutcome, ...] = ()
    limitations: tuple[str, ...] = ()
    errors: tuple[dict[str, Any], ...] = ()
    started_at: datetime | None = None
    completed_at: datetime = field(default_factory=utc_now)
    contract_name: str = CONTRACT_NAME
    contract_version: str = CONTRACT_VERSION
    metadata: dict[str, Any] = field(default_factory=dict)
    registered_source_metric_refs: tuple[str, ...] = ()
    institutional_source_records: tuple[Any, ...] = field(
        default=(), repr=False, compare=False, metadata={"serialize": False},
    )

    def __post_init__(self) -> None:
        for name in ("request_id", "result_id", "run_id", "correlation_id", "institutional_profile_id", "canonical_availability_state"):
            require_non_empty(getattr(self, name), name)
        if self.workspace_id <= 0:
            raise ValueError("workspace_id must be positive")
        validate_availability_state(self.canonical_availability_state, "canonical_availability_state")
        require_utc_aware(self.started_at, "started_at")
        require_utc_aware(self.completed_at, "completed_at")
        if self.started_at and self.started_at > self.completed_at:
            raise ValueError("started_at cannot be after completed_at")
        any_registered_refs = bool(self.registered_evidence_refs or self.registered_source_metric_refs)
        if self.registration_outcome == RegistrationOutcome.REGISTERED and not any_registered_refs:
            raise ValueError("REGISTERED outcome requires durable evidence or source-metric references")
        if self.registration_outcome == RegistrationOutcome.PARTIAL and not any_registered_refs:
            raise ValueError("PARTIAL registration outcome requires at least one durable reference")
        if self.contract_name != CONTRACT_NAME or self.contract_version != CONTRACT_VERSION:
            raise ValueError("unsupported Universal Evidence Contract version")
        assert_no_secret_material(self.metadata, field_name="evidence_result.metadata")
        assert_no_secret_material(self.errors, field_name="evidence_result.errors")
