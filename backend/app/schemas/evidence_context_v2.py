from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.services.trust_model_v2.enums import ChangeSensitivity, PillarCode
from app.services.evidence_context_v2.enums import AuthorityType, EvidenceDependencyType, EvidenceStatus, ReconciliationStatus


class AuthorityContextIn(BaseModel):
    authority_context_id: str
    source_id: str
    source_class: str
    authority_type: AuthorityType
    basis: list[str] = Field(default_factory=list)
    contract_reference: str | None = None
    jurisdiction: str | None = None
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    scope: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    applicable_claim_ids: list[str] = Field(default_factory=list)
    applicable_pillars: list[PillarCode] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvidenceItemIn(BaseModel):
    evidence_id: str
    evidence_class: str
    source_id: str
    source_class: str
    status: EvidenceStatus = EvidenceStatus.CANONICAL
    observed_at: datetime | None = None
    received_at: datetime | None = None
    authority_context_id: str | None = None
    scope_id: str | None = None
    dependency_ids: list[str] = Field(default_factory=list)
    reconciliation_ids: list[str] = Field(default_factory=list)
    immutable_hash: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DependencyIn(BaseModel):
    dependency_id: str
    evidence_id: str
    upstream_evidence_ids: list[str] = Field(default_factory=list)
    dependency_type: EvidenceDependencyType
    independent_for_claim: bool
    basis: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ReconciliationIn(BaseModel):
    reconciliation_id: str
    evidence_ids: list[str] = Field(default_factory=list)
    status: ReconciliationStatus
    compared_fields: list[str] = Field(default_factory=list)
    matched_fields: list[str] = Field(default_factory=list)
    conflicting_fields: list[str] = Field(default_factory=list)
    preserved_values: dict[str, Any] = Field(default_factory=dict)
    adjudication_id: str | None = None
    canonical_interpretation_id: str | None = None
    reasoning: str | None = None
    created_at: datetime | None = None


class EvidenceScopeIn(BaseModel):
    scope_id: str
    time_start: datetime | None = None
    time_end: datetime | None = None
    account_ids: list[str] = Field(default_factory=list)
    asset_ids: list[str] = Field(default_factory=list)
    member_ids: list[str] = Field(default_factory=list)
    strategy_ids: list[str] = Field(default_factory=list)
    jurisdictions: list[str] = Field(default_factory=list)
    currencies: list[str] = Field(default_factory=list)
    included_evidence_ids: list[str] = Field(default_factory=list)
    excluded_evidence_ids: list[str] = Field(default_factory=list)
    aggregation_level: str | None = None
    limitations: list[str] = Field(default_factory=list)


class EvidenceRequirementProfileIn(BaseModel):
    requirement_profile_id: str
    claim_id: str
    required_evidence_classes: list[str] = Field(default_factory=list)
    required_source_classes: list[str] = Field(default_factory=list)
    authority_requirements: list[str] = Field(default_factory=list)
    independence_requirements: list[str] = Field(default_factory=list)
    coverage_requirements: list[str] = Field(default_factory=list)
    freshness_requirements: list[str] = Field(default_factory=list)
    verification_depth: str | None = None
    materiality_dimensions: list[str] = Field(default_factory=list)
    decision_context: str | None = None
    consumer_scope: list[str] = Field(default_factory=list)


class EvidenceContextBuildIn(BaseModel):
    claim_id: str
    pillar: PillarCode
    requirement_profile: EvidenceRequirementProfileIn
    scope: EvidenceScopeIn
    evidence: list[EvidenceItemIn] = Field(default_factory=list)
    authorities: list[AuthorityContextIn] = Field(default_factory=list)
    dependencies: list[DependencyIn] = Field(default_factory=list)
    reconciliations: list[ReconciliationIn] = Field(default_factory=list)
    change_sensitivity: ChangeSensitivity = ChangeSensitivity.MEDIUM
    evaluated_at: datetime | None = None
    expected_freshness_seconds: int | None = Field(default=None, ge=0)
    material_event_evidence_ids: list[str] = Field(default_factory=list)
    conditional_allowed: bool = False


class EvidenceContextOut(BaseModel):
    context_id: str
    claim_id: str
    pillar: PillarCode
    primary_layer: str
    requirement_profile_id: str
    evidence_count: int
    authority_count: int
    dependency_count: int
    reconciliation_count: int
    coverage_state: str | None
    coverage_ratio: float | None
    sufficiency_status: str | None
    freshness_satisfied: bool | None
    independent_source_count: int
    limitations: list[str]
