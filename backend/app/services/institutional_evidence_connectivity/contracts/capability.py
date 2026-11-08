"""Source capability profile contracts, including declared-vs-observed evidence."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import AcquisitionDispatchFamily, CapabilityEvidenceBasis, ContractValidationError, HistoryCoverageState, assert_no_secret_material, require_non_empty, require_utc_aware


@dataclass(frozen=True, slots=True)
class SourceMetricCapability:
    metric_key: str
    unit: str | None = None
    methodology_name: str | None = None
    methodology_version: str | None = None
    granularity: str | None = None
    history_start: datetime | None = None
    history_end: datetime | None = None
    history_coverage_state: HistoryCoverageState = HistoryCoverageState.UNKNOWN
    input_basis: str | None = None

    def __post_init__(self) -> None:
        require_non_empty(self.metric_key, "metric_key")
        require_utc_aware(self.history_start, "history_start")
        require_utc_aware(self.history_end, "history_end")
        if self.history_start and self.history_end and self.history_start > self.history_end:
            raise ContractValidationError("source metric history_start cannot be after history_end")
        state = self.history_coverage_state
        if not isinstance(state, HistoryCoverageState):
            try:
                state = HistoryCoverageState(str(getattr(state, "value", state)).upper())
            except ValueError as exc:
                raise ContractValidationError("unsupported source metric history_coverage_state") from exc
            object.__setattr__(self, "history_coverage_state", state)
        if state == HistoryCoverageState.UNKNOWN and (self.history_start or self.history_end):
            object.__setattr__(self, "history_coverage_state", HistoryCoverageState.BOUNDED)
        elif state == HistoryCoverageState.BOUNDED and not (self.history_start or self.history_end):
            raise ContractValidationError("BOUNDED metric history requires at least one bound")


@dataclass(frozen=True, slots=True)
class CapabilityProfile:
    capability_id: str
    workspace_id: int
    institutional_profile_id: str
    source_node_id: str
    psc_id: str
    evidence_families: tuple[str, ...]
    record_types: tuple[str, ...] = ()
    fields: tuple[str, ...] = ()
    granularities: tuple[str, ...] = ()
    historical_start: datetime | None = None
    historical_end: datetime | None = None
    history_coverage_state: HistoryCoverageState = HistoryCoverageState.UNKNOWN
    source_metrics: tuple[SourceMetricCapability, ...] = ()
    acquisition_engines: tuple[str, ...] = ()
    transport_methods: tuple[str, ...] = ()
    authentication_methods: tuple[str, ...] = ()
    license_state: str = "UNKNOWN"
    license_reference: str | None = None
    requires_license: bool = False
    state: str = "UNKNOWN"
    evidence_basis: CapabilityEvidenceBasis = CapabilityEvidenceBasis.UNKNOWN
    discovered_at: datetime | None = None
    last_tested_at: datetime | None = None
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    limitations: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    dispatch_family: AcquisitionDispatchFamily = AcquisitionDispatchFamily.EXISTING_ENGINE

    def __post_init__(self) -> None:
        for name in ("capability_id", "institutional_profile_id", "source_node_id", "psc_id"):
            require_non_empty(getattr(self, name), name)
        if self.workspace_id <= 0:
            raise ContractValidationError("workspace_id must be positive")
        if not self.evidence_families:
            raise ContractValidationError("evidence_families cannot be empty")
        for name in ("historical_start", "historical_end", "discovered_at", "last_tested_at", "effective_from", "effective_to"):
            require_utc_aware(getattr(self, name), name)
        if self.historical_start and self.historical_end and self.historical_start > self.historical_end:
            raise ContractValidationError("historical_start cannot be after historical_end")
        history_state = self.history_coverage_state
        if not isinstance(history_state, HistoryCoverageState):
            try:
                history_state = HistoryCoverageState(str(getattr(history_state, "value", history_state)).upper())
            except ValueError as exc:
                raise ContractValidationError("unsupported capability history_coverage_state") from exc
            object.__setattr__(self, "history_coverage_state", history_state)
        if history_state == HistoryCoverageState.UNKNOWN and (self.historical_start or self.historical_end):
            object.__setattr__(self, "history_coverage_state", HistoryCoverageState.BOUNDED)
        elif history_state == HistoryCoverageState.BOUNDED and not (self.historical_start or self.historical_end):
            raise ContractValidationError("BOUNDED capability history requires at least one bound")
        dispatch_family = self.dispatch_family
        if not isinstance(dispatch_family, AcquisitionDispatchFamily):
            try:
                dispatch_family = AcquisitionDispatchFamily(str(getattr(dispatch_family, "value", dispatch_family)).upper())
            except ValueError as exc:
                raise ContractValidationError("unsupported capability dispatch_family") from exc
            object.__setattr__(self, "dispatch_family", dispatch_family)
        if dispatch_family == AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER:
            if self.acquisition_engines:
                raise ContractValidationError(
                    "institutional source adapter bindings must not be declared as a fifth acquisition engine"
                )
            if not str(self.metadata.get("adapter_ref") or "").strip():
                raise ContractValidationError("institutional source capability requires an explicit adapter_ref")
        elif not self.acquisition_engines:
            # Engine-free capability facts remain useful for discovery; route planning
            # will reject them until a genuine acquisition binding is supplied.
            pass
        assert_no_secret_material(self.metadata, field_name="capability.metadata")
        if self.effective_from and self.effective_to and self.effective_from > self.effective_to:
            raise ContractValidationError("effective_from cannot be after effective_to")

    def metric_keys(self) -> frozenset[str]:
        return frozenset(metric.metric_key for metric in self.source_metrics)
