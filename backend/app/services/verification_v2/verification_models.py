from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Mapping, Sequence


TVS_SCHEMA_VERSION = "2.0"


class VerificationDataState(str, Enum):
    AVAILABLE = "available"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


@dataclass(slots=True, frozen=True)
class VerificationScope:
    """
    Claim-specific verification scope supplied by UCS.

    TVS verifies only what the supplied scope and evidence universe define.
    """

    claim_schema_id: int
    workspace_id: int

    purpose: str | None = None
    methodology: str | None = None

    period_start: datetime | None = None
    period_end: datetime | None = None

    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class EvidenceProfile:
    """
    Canonical description of the evidence universe available to TVS.

    The profile describes evidence state. It is not itself the verification
    verdict.
    """

    state: VerificationDataState = VerificationDataState.UNKNOWN

    total_objects: int = 0

    identity_objects: int = 0
    infrastructure_objects: int = 0
    trading_objects: int = 0
    financial_objects: int = 0
    risk_objects: int = 0
    governance_objects: int = 0

    providers: tuple[str, ...] = ()
    evidence_types: tuple[str, ...] = ()
    evidence_type_counts: Mapping[str, int] = field(default_factory=dict)
    observed_field_counts: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    semantic_catalog_version: str | None = None

    coverage_state: str = "unknown"
    freshness_state: str = "unknown"
    reconciliation_state: str = "unknown"

    limitations: tuple[str, ...] = ()

    registry_snapshot_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class EvidenceAssessment:
    """
    Descriptive V2 assessment of the evidence universe.

    These dimensions are deliberately separate from verification confidence.
    """

    provenance_observed: bool = False
    authority_context_available: bool = False
    independence_context_available: bool = False
    coverage_observed: bool = False
    freshness_observed: bool = False
    reconciliation_observed: bool = False
    sufficiency_context_available: bool = False
    dependency_context_available: bool = False

    source_count: int = 0
    evidence_count: int = 0
    evidence_type_count: int = 0

    limitations: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class ComponentResult:
    """
    Canonical component output.

    Batch 1 uses descriptive states for components not yet migrated from V1.
    Numeric scoring is introduced only when the V2 component contract is
    deliberately mapped to the existing V1 behavior.
    """

    name: str
    status: str

    earned_points: float = 0.0
    maximum_points: float = 0.0

    reason: str = ""
    details: Mapping[str, Any] = field(default_factory=dict)

    warnings: tuple[str, ...] = ()
    recommendations: tuple[str, ...] = ()

    @property
    def percentage(self) -> float:
        if self.maximum_points <= 0:
            return 0.0
        return round(
            self.earned_points / self.maximum_points * 100.0,
            2,
        )


@dataclass(slots=True, frozen=True)
class VerificationComponentSet:
    """
    V2 component collection.

    Batch 1 implements Evidence and provides explicit pending slots for the
    remaining canonical verification domains.
    """

    evidence: ComponentResult

    integrity: ComponentResult
    governance: ComponentResult
    transparency: ComponentResult
    stability: ComponentResult
    network: ComponentResult
    reviews: ComponentResult
    disputes: ComponentResult

    @property
    def total_score(self) -> float:
        components = (
            self.evidence,
            self.integrity,
            self.governance,
            self.transparency,
            self.stability,
            self.network,
            self.reviews,
            self.disputes,
        )

        return round(
            sum(component.earned_points for component in components),
            2,
        )

    @property
    def maximum_score(self) -> float:
        components = (
            self.evidence,
            self.integrity,
            self.governance,
            self.transparency,
            self.stability,
            self.network,
            self.reviews,
            self.disputes,
        )

        return round(
            sum(component.maximum_points for component in components),
            2,
        )

    @property
    def pending_components(self) -> tuple[str, ...]:
        components = (
            self.integrity,
            self.governance,
            self.transparency,
            self.stability,
            self.network,
            self.reviews,
            self.disputes,
        )

        return tuple(
            component.name
            for component in components
            if component.status == "PENDING_V2"
        )


@dataclass(slots=True, frozen=True)
class VerificationResult:
    """
    Canonical internal V2 verification result.

    `verification_state` remains explicit while the complete V1 score migration
    is still being implemented.
    """

    claim_schema_id: int
    workspace_id: int

    tvs_version: str

    verification_state: str

    verification_score: float | None
    verification_band: str | None

    evidence_profile: EvidenceProfile
    evidence_assessment: EvidenceAssessment

    components: VerificationComponentSet

    verification_maximum: float | None = None

    tps_performance: Any | None = None
    das_result: Any | None = None
    normalized_calculation_context: Any | None = None
    evidence_reasoning_context: Any | None = None

    warnings: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    lineage_summary: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    generated_at: datetime = field(
        default_factory=datetime.utcnow
    )


@dataclass(slots=True, frozen=True)
class VerificationCertificate:
    """
    V2 certificate envelope.

    Batch 1 keeps the certificate immutable in shape while the remaining
    verification components are migrated.
    """

    certificate_id: str

    claim_schema_id: int
    workspace_id: int

    tvs_version: str
    verification_state: str

    verification_score: float | None
    verification_band: str | None

    result: VerificationResult

    verification_maximum: float | None = None

    issued_at: datetime = field(
        default_factory=datetime.utcnow
    )

    metadata: Mapping[str, Any] = field(default_factory=dict)
