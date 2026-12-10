from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .analytical_observations import TIAnalyticalCoverage, TIAnalyticalObservation, TIAnalyticalSeries


@dataclass(frozen=True, slots=True)
class TIPillarState:
    pillar: str
    claim_id: int | None
    version_number: int | None
    lifecycle: str
    snapshot_id: str | None
    snapshot_generated_at: Any | None
    snapshot_state: str
    verification_state: str
    verification_band: str
    certificate_id: str | None
    verified_at: Any | None
    analytics_materialized: bool
    dependency_health: str
    pillar_posture: str
    limitations: tuple[str, ...] = ()
    source: str = "CANONICAL_UCS_CROSS_PILLAR_PROJECTION"
    intelligence: Mapping[str, Any] = field(default_factory=dict)
    analytics_state: str = "NOT_OBSERVED"
    freshness_state: str = "UNRESOLVED"
    dependency_state: str = "UNRESOLVED"
    coverage_state: str = "UNRESOLVED"
    authority_state: str = "NOT_REQUIRED"
    revalidation_state: str = "NOT_ESTABLISHED"
    provenance: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TIReadiness:
    state: str
    basis: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TIDiligenceDelta:
    """Explainable delta between the current TI state and latest retained history."""

    status: str
    prior_state: str | None
    current_state: str
    prior_confidence: str | None = None
    current_confidence: str | None = None
    prior_readiness: str | None = None
    current_readiness: str | None = None
    changed_dimensions: tuple[str, ...] = ()
    affected_pillars: tuple[str, ...] = ()
    revalidation_state: str = "NO_MATERIAL_TRIGGER_OBSERVED"
    limitations: tuple[str, ...] = ()
    basis: str = "CURRENT_STATE_VS_LATEST_TEMPORAL_STATE"


@dataclass(frozen=True, slots=True)
class TIDecisionContext:
    state_basis: tuple[str, ...] = ()
    primary_drivers: tuple[str, ...] = ()
    material_limitations: tuple[str, ...] = ()
    affected_pillars: tuple[str, ...] = ()
    revalidation_reasons: tuple[str, ...] = ()
    diligence_delta_status: str = "NO_PRIOR_STATE"


@dataclass(frozen=True, slots=True)
class TIStateDetermination:
    """Auditable explanation of the deterministic institutional-state selector."""

    rule_version: str = "1.0"
    rule_name: str = "CONSTRAINT_PRIORITY_INSTITUTIONAL_STATE_SYNTHESIS"
    rule_code: str = "UNRESOLVED"
    selected_state: str = "UNKNOWN"
    priority_order: tuple[str, ...] = (
        "INSUFFICIENT",
        "LIMITED",
        "DEVELOPING",
        "ESTABLISHED",
        "SUPPORTED",
    )
    blocking_pillars: tuple[str, ...] = ()
    limiting_pillars: tuple[str, ...] = ()
    stale_pillars: tuple[str, ...] = ()
    developing_pillars: tuple[str, ...] = ()
    established_pillars: tuple[str, ...] = ()
    supported_pillars: tuple[str, ...] = ()
    evaluated_pillar_count: int = 0
    current_dependency_count: int = 0
    selection_basis: tuple[str, ...] = ()
    interpretation: str = ""


@dataclass(frozen=True, slots=True)
class CanonicalTrustIntelligenceState:
    current_state: str
    confidence: str
    historical_state: str
    trend: str
    stability: str
    readiness: TIReadiness
    coverage: Mapping[str, Any]
    dependency_health: Mapping[str, Any]
    confidence_dimensions: Mapping[str, Any]
    pillar_states: tuple[TIPillarState, ...]
    pillar_intelligence: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    pillar_relationships: tuple[Mapping[str, Any], ...] = ()
    workspace_claim_monitoring: Mapping[str, Any] = field(default_factory=dict)
    drivers: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    decision_context: TIDecisionContext = field(default_factory=TIDecisionContext)
    state_determination: TIStateDetermination = field(default_factory=TIStateDetermination)
    diligence_delta: TIDiligenceDelta = field(default_factory=lambda: TIDiligenceDelta(
        status="NO_PRIOR_STATE",
        prior_state=None,
        current_state="UNKNOWN",
    ))
    revalidation_trigger_state: str = "NOT_ESTABLISHED"
    revalidation_triggers: tuple[str, ...] = ()
    # Diagnostic/contextual reconsideration signals are not formal Temporal Trust decisions.
    contextual_reconsideration_reasons: tuple[str, ...] = ()
    # Formal Temporal Trust trigger reasons are retained separately from diagnostic observations.
    formal_temporal_triggers: tuple[str, ...] = ()
    observations: tuple[Mapping[str, Any], ...] = ()
    methodology_version: str = "TI-ELITE-V2-STATE-1.0"
    basis: str = "CANONICAL_UCS_CROSS_PILLAR_PROJECTION"




@dataclass(frozen=True, slots=True)
class TICanonicalDependency:
    """One immutable lower-pillar dependency consumed by Trust Intelligence."""

    pillar: str
    claim_id: int | None
    version_number: int | None
    snapshot_id: str | None
    snapshot_state: str
    lifecycle: str
    verification_state: str
    verification_band: str
    certificate_id: str | None
    snapshot_generated_at: Any | None
    dependency_health: str
    source: str = "CANONICAL_UCS_TRUST_PROJECTION"


@dataclass(frozen=True, slots=True)
class TITemporalContext:
    current_state: str = "CURRENT"
    revalidation_required: bool | None = None
    stale_since: str | None = None
    last_event_id: str | None = None
    reasons: tuple[str, ...] = ()
    open_request_count: int = 0
    prior_state: str | None = None
    prior_generated_at: Any | None = None


@dataclass(frozen=True, slots=True)
class TICanonicalSnapshot:
    """Canonical TI point-in-time read model persisted inside the UCS snapshot."""

    snapshot_contract_version: str
    state_id: str
    workspace_id: int | None
    claim_id: int | None
    version_number: int | None
    generated_at: Any | None
    current_state: str
    confidence: str
    readiness_state: str
    stability: str
    trend: str
    historical_state: str
    coverage: Mapping[str, Any]
    dependency_health: Mapping[str, Any]
    confidence_dimensions: Mapping[str, Any]
    pillar_states: tuple[Mapping[str, Any], ...]
    pillar_intelligence: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    pillar_relationships: tuple[Mapping[str, Any], ...] = ()
    workspace_claim_monitoring: Mapping[str, Any] = field(default_factory=dict)
    dependency_manifest: tuple[Mapping[str, Any], ...] = ()
    temporal_context: Mapping[str, Any] = field(default_factory=dict)
    diligence_delta: Mapping[str, Any] = field(default_factory=dict)
    limitations: tuple[str, ...] = ()
    methodology_version: str = "TI-ELITE-V2-STATE-1.0"
    basis: str = "CANONICAL_UCS_CROSS_PILLAR_PROJECTION"
    owner: str = "TRUST_INTELLIGENCE"


@dataclass(frozen=True, slots=True)
class TIGraphProjection:
    """Typed backend-owned Elite TI graph projection."""

    graph_id: str
    graph_type: str
    semantic: str
    source_system: str
    owner: str
    contract_version: str
    methodology_version: str
    basis: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TIAnalyticalContext:
    """Typed TI boundary for analytics supplied by TPS/DAS and TVS."""

    coverage: TIAnalyticalCoverage = field(default_factory=TIAnalyticalCoverage)
    observations: tuple[TIAnalyticalObservation, ...] = ()
    series: tuple[TIAnalyticalSeries, ...] = ()
    verification_components: tuple[Mapping[str, Any], ...] = ()
    source: str = "CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION"

    def to_dict(self) -> dict[str, Any]:
        return {
            "coverage": self.coverage.to_dict(),
            "observations": tuple(item.to_dict() for item in self.observations),
            "series": tuple(item.to_dict() for item in self.series),
            "verification_components": tuple(dict(item) for item in self.verification_components),
            "source": self.source,
        }


@dataclass(frozen=True, slots=True)
class TISynthesisResult:
    state: CanonicalTrustIntelligenceState
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TIPillarInput:
    pillar: str
    raw: Mapping[str, Any]
