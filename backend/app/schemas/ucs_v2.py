from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.services.trust_model_v2.enums import ChangeSensitivity, LifecycleStage, PillarCode, TrustLayer
from app.services.ucs_v2.enums import ClaimClassification, RelianceClass, SufficiencyMode, VerificationDepth, Visibility


class PurposeIn(BaseModel):
    institutional_question: str
    purpose: str
    business_context: str | None = None
    decision_supported: str | None = None
    consumers: list[str] = Field(default_factory=list)


class AuthorityIn(BaseModel):
    authority_model_id: str
    authority_type: str
    authority_vector: list[str] = Field(default_factory=list)
    source_authority_rules: list[str] = Field(default_factory=list)
    contractual_basis: list[str] = Field(default_factory=list)
    jurisdictions: list[str] = Field(default_factory=list)
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    scope: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class RequirementProfileIn(BaseModel):
    requirement_profile_id: str
    required_evidence_classes: list[str] = Field(default_factory=list)
    required_source_classes: list[str] = Field(default_factory=list)
    authority_requirements: list[str] = Field(default_factory=list)
    independence_requirements: list[str] = Field(default_factory=list)
    coverage_requirements: list[str] = Field(default_factory=list)
    freshness_requirements: list[str] = Field(default_factory=list)
    verification_depth: VerificationDepth = VerificationDepth.STANDARD
    sufficiency_mode: SufficiencyMode = SufficiencyMode.ALL_REQUIRED
    minimum_coverage_ratio: float | None = Field(default=None, ge=0, le=1)
    required_reconciliations: list[str] = Field(default_factory=list)
    representation_reality_required: bool = False
    notes: list[str] = Field(default_factory=list)


class ScopeIn(BaseModel):
    scope_id: str
    time_start: datetime | None = None
    time_end: datetime | None = None
    account_ids: list[str] = Field(default_factory=list)
    asset_ids: list[str] = Field(default_factory=list)
    member_ids: list[str] = Field(default_factory=list)
    strategy_ids: list[str] = Field(default_factory=list)
    jurisdictions: list[str] = Field(default_factory=list)
    currencies: list[str] = Field(default_factory=list)
    aggregation_level: str | None = None
    included_evidence_ids: list[str] = Field(default_factory=list)
    excluded_evidence_ids: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class VerificationMethodIn(BaseModel):
    verification_method_id: str
    rules: list[str] = Field(default_factory=list)
    checks: list[str] = Field(default_factory=list)
    engine_name: str | None = None
    engine_version: str | None = None
    required_reconciliations: list[str] = Field(default_factory=list)
    representation_reality_test: str | None = None
    limitations: list[str] = Field(default_factory=list)


class SufficiencyRulesIn(BaseModel):
    mode: SufficiencyMode = SufficiencyMode.ALL_REQUIRED
    required_conditions: list[str] = Field(default_factory=list)
    sufficient_conditions: list[str] = Field(default_factory=list)
    partial_conditions: list[str] = Field(default_factory=list)
    insufficient_conditions: list[str] = Field(default_factory=list)
    inconclusive_conditions: list[str] = Field(default_factory=list)
    conditional_conditions: list[str] = Field(default_factory=list)


class MaterialityIn(BaseModel):
    dimensions: list[str] = Field(default_factory=list)
    decision_effects: list[str] = Field(default_factory=list)
    qualitative_factors: list[str] = Field(default_factory=list)
    threshold_reference_ids: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class FreshnessIn(BaseModel):
    change_sensitivity: ChangeSensitivity = ChangeSensitivity.MEDIUM
    expected_freshness_seconds: int | None = Field(default=None, ge=0)
    revalidation_conditions: list[str] = Field(default_factory=list)
    event_triggers: list[str] = Field(default_factory=list)
    review_conditions: list[str] = Field(default_factory=list)
    adaptive_monitoring: bool = True


class DecisionContextIn(BaseModel):
    decision_supported: str | None = None
    decision_authority: str | None = None
    readiness_implications: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    escalation_conditions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ConsumerPolicyIn(BaseModel):
    authorized_consumers: list[str] = Field(default_factory=list)
    disclosure_class: str | None = None
    reliance_class: RelianceClass = RelianceClass.INTERNAL
    reliance_limitations: list[str] = Field(default_factory=list)
    portability_restrictions: list[str] = Field(default_factory=list)


class ClaimSpecificationCreate(BaseModel):
    workspace_id: int
    name: str
    claim_type: str
    classification: ClaimClassification = ClaimClassification.FACTUAL
    version: int = Field(default=1, ge=1)
    issuer: str | None = None
    visibility: Visibility = Visibility.PRIVATE
    lifecycle_stage: LifecycleStage = LifecycleStage.CLAIM
    pillar: PillarCode
    affected_pillars: list[PillarCode] = Field(default_factory=list)
    affected_layers: list[TrustLayer] = Field(default_factory=list)
    relationships: list[str] = Field(default_factory=list)
    purpose: PurposeIn
    evidence_requirements: RequirementProfileIn
    authority_model: AuthorityIn
    evidence_scope: ScopeIn
    verification_method: VerificationMethodIn
    sufficiency_rules: SufficiencyRulesIn = Field(default_factory=SufficiencyRulesIn)
    materiality: MaterialityIn = Field(default_factory=MaterialityIn)
    freshness: FreshnessIn = Field(default_factory=FreshnessIn)
    decision_context: DecisionContextIn = Field(default_factory=DecisionContextIn)
    consumer_policy: ConsumerPolicyIn = Field(default_factory=ConsumerPolicyIn)
    limitations: list[str] = Field(default_factory=list)
    parent_claim_id: str | None = None
    root_claim_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ValidationIssueOut(BaseModel):
    code: str
    message: str
    path: str
    severity: str


class ClaimSpecificationOut(BaseModel):
    claim_id: str
    name: str
    claim_type: str
    classification: ClaimClassification
    version: int
    workspace_id: int
    visibility: Visibility
    lifecycle_stage: LifecycleStage
    primary_pillar: PillarCode
    primary_layer: TrustLayer
    requirement_profile_id: str
    authority_model_id: str
    scope_id: str
    verification_method_id: str
    decision_supported: str | None
    consumer_scope: list[str]
    validation_valid: bool
    validation_issues: list[ValidationIssueOut]
