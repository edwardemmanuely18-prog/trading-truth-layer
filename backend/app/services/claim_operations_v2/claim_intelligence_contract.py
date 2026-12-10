from __future__ import annotations

"""Typed deterministic Claim Intelligence contracts.

The CIL contract is a claim-level interpretation boundary. It transports
intent, decision-dimension assessments, analytical interpretations, findings,
relationships and bounded downstream signals without owning calculation,
verification, temporal monitoring, Trust Intelligence or IIS investigation.
"""

from dataclasses import dataclass, field
from typing import Any, Mapping


def _json(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "value") and not isinstance(value, Mapping):
        try:
            return value.value
        except Exception:
            pass
    if isinstance(value, Mapping):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json(v) for v in value]
    if hasattr(value, "__dict__"):
        return {str(k): _json(v) for k, v in vars(value).items()}
    return str(value)


@dataclass(frozen=True, slots=True)
class DecisionDimensionSpec:
    key: str
    title: str
    intent_terms: tuple[str, ...] = ()
    evidence_types: tuple[str, ...] = ()
    analytics_terms: tuple[str, ...] = ()
    analytics_keys: tuple[str, ...] = ()
    evidence_capabilities: tuple[str, ...] = ()
    core: bool = False
    requires_analytics: bool = False
    requires_evidence: bool = True
    full_support_requires_verification: bool = True
    materiality_weight: str = "MODERATE"
    description: str = ""


@dataclass(frozen=True, slots=True)
class ClaimIntent:
    claim_name: str
    claim_type: str
    institutional_question: str
    purpose: str
    decision_supported: str
    business_context: str | None
    intended_consumers: tuple[str, ...]
    reliance_class: str
    reliance_limitations: tuple[str, ...]
    permitted_use: tuple[str, ...]
    scope: Mapping[str, Any]
    scope_summary: str
    restrictions: tuple[str, ...]
    materiality_level: str
    materiality_dimensions: tuple[str, ...]
    freshness_policy: Mapping[str, Any]
    # The canonical TTL question, author-submitted question, and effective
    # decision question are separate versioned inputs. Defaults preserve old
    # constructors while making the linkage explicit in upgraded projections.
    canonical_question: str | None = None
    submitted_question: str | None = None
    effective_decision_question: str | None = None
    question_alignment_state: str = "CANONICAL_QUESTION_ONLY"
    canonical_question_source: str = "PLANE_A_CLAIM_TYPE_DEFINITION"
    submitted_question_source: str | None = None
    authoring_contract_status: str = "NOT_SUPPLIED"


@dataclass(frozen=True, slots=True)
class DecisionDimensionAssessment:
    dimension: str
    title: str
    description: str
    state: str
    support_state: str
    decision_impact: str
    reliance_impact: str
    materiality: str
    interpretation: str
    observation: str
    # ``evidence_refs`` remains a backward-compatible list of observed semantic
    # evidence classes. It is not a list of canonical Registry object IDs.
    evidence_refs: tuple[str, ...] = ()
    expected_evidence_refs: tuple[str, ...] = ()
    observed_evidence_refs: tuple[str, ...] = ()
    eligible_evidence_refs: tuple[str, ...] = ()
    excluded_evidence_refs: tuple[str, ...] = ()
    observed_evidence_class_counts: Mapping[str, int] = field(default_factory=dict)
    eligible_evidence_class_counts: Mapping[str, int] = field(default_factory=dict)
    evidence_eligibility_state: str = "NOT_ESTABLISHED"
    analytic_refs: tuple[str, ...] = ()
    # Distinguishes explicit profile bindings from legacy semantic-term matches.
    # A metric association based only on a term match is a candidate, not a
    # fully established analytical dependency.
    analytic_link_basis: str = "NOT_ESTABLISHED"
    reasoning_refs: tuple[str, ...] = ()
    verification_refs: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    recommendation: str | None = None
    applicable: bool = True
    generated_at: str | None = None

    def to_mapping(self) -> dict[str, Any]:
        expected = tuple(dict.fromkeys(str(v).strip().upper() for v in self.expected_evidence_refs if str(v).strip()))
        observed_refs = {str(v).strip().upper() for v in (self.observed_evidence_refs or self.evidence_refs) if str(v).strip()}
        eligible_refs = {str(v).strip().upper() for v in self.eligible_evidence_refs if str(v).strip()}
        excluded_refs = {str(v).strip().upper() for v in self.excluded_evidence_refs if str(v).strip()}
        observed_counts = {str(k).strip().upper(): v for k, v in self.observed_evidence_class_counts.items()}
        eligible_counts = {str(k).strip().upper(): v for k, v in self.eligible_evidence_class_counts.items()}
        eligibility_known = str(self.evidence_eligibility_state or "NOT_ESTABLISHED").upper() not in {
            "NOT_ESTABLISHED", "UNKNOWN", "UNAVAILABLE", "NOT_SUPPLIED", "NOT_EVALUATED"
        }
        class_details = []
        missing_observed = []
        missing_eligible = []
        eligible_class_count = 0
        observed_class_count = 0
        def positive_count(counts: Mapping[str, Any], evidence_class: str) -> bool:
            raw_count = counts.get(evidence_class)
            if raw_count is None:
                return False
            try:
                return float(raw_count) > 0
            except (TypeError, ValueError):
                return False

        for evidence_class in expected:
            observed_count = observed_counts.get(evidence_class)
            eligible_count = eligible_counts.get(evidence_class) if eligibility_known else None
            # Explicit class counts are first-class inputs to coverage; they must not
            # be discarded when the legacy class-reference tuple is absent/incomplete.
            is_observed = evidence_class in observed_refs or positive_count(observed_counts, evidence_class)
            is_eligible = eligibility_known and (
                evidence_class in eligible_refs or positive_count(eligible_counts, evidence_class)
            )
            is_excluded = eligibility_known and (
                evidence_class in excluded_refs or (is_observed and not is_eligible)
            )
            if is_observed:
                observed_class_count += 1
            else:
                missing_observed.append(evidence_class)
            if eligibility_known:
                if is_eligible:
                    eligible_class_count += 1
                else:
                    missing_eligible.append(evidence_class)
            if not is_observed:
                class_state = "NOT_REPRESENTED"
            elif not eligibility_known:
                class_state = "ELIGIBILITY_UNKNOWN"
            elif is_eligible:
                class_state = "ELIGIBLE"
            elif is_excluded:
                class_state = "OBSERVED_NOT_ELIGIBLE"
            else:
                class_state = "OBSERVED_NOT_ELIGIBLE"
            class_details.append({
                "class_name": evidence_class,
                "observed": is_observed,
                "eligible": is_eligible if eligibility_known else None,
                "excluded": is_excluded if eligibility_known else None,
                "observed_count": observed_count,
                "eligible_count": eligible_count,
                "state": class_state,
            })
        evidence_coverage = {
            "expected_class_count": len(expected),
            "observed_expected_class_count": observed_class_count,
            "eligible_expected_class_count": eligible_class_count if eligibility_known else None,
            "missing_observed_classes": missing_observed,
            "missing_eligible_classes": missing_eligible if eligibility_known else None,
            "expected_classes": list(expected),
            "observed_classes": [row["class_name"] for row in class_details if row["observed"]],
            "eligible_classes": [row["class_name"] for row in class_details if row["eligible"] is True] if eligibility_known else None,
            "excluded_classes": [row["class_name"] for row in class_details if row["excluded"] is True] if eligibility_known else None,
            "observed_coverage_ratio": (observed_class_count / len(expected)) if expected else None,
            "eligible_coverage_ratio": (eligible_class_count / len(expected)) if expected and eligibility_known else None,
            "eligibility_state": self.evidence_eligibility_state,
            "class_details": class_details,
            "interpretation_boundary": "CLASS_REPRESENTATION_IS_NOT_EVIDENCE_SUFFICIENCY",
        }
        return {
            "dimension": self.dimension,
            "id": self.dimension,
            "title": self.title,
            "description": self.description,
            "state": self.state,
            "support_state": self.support_state,
            "decision_impact": self.decision_impact,
            "reliance_impact": self.reliance_impact,
            "materiality": self.materiality,
            "interpretation": self.interpretation,
            "observation": self.observation,
            "evidence_refs": list(self.evidence_refs),
            "expected_evidence_refs": list(self.expected_evidence_refs),
            "observed_evidence_refs": list(self.observed_evidence_refs or self.evidence_refs),
            "eligible_evidence_refs": list(self.eligible_evidence_refs),
            "excluded_evidence_refs": list(self.excluded_evidence_refs),
            "observed_evidence_class_counts": _json(self.observed_evidence_class_counts),
            "eligible_evidence_class_counts": _json(self.eligible_evidence_class_counts),
            "evidence_eligibility_state": self.evidence_eligibility_state,
            "evidence_coverage": evidence_coverage,
            "analytic_refs": list(self.analytic_refs),
            "analytic_link_basis": self.analytic_link_basis,
            "reasoning_refs": list(self.reasoning_refs),
            "verification_refs": list(self.verification_refs),
            "limitations": list(self.limitations),
            "recommendation": self.recommendation,
            "applicable": self.applicable,
            "generated_at": self.generated_at,
        }


@dataclass(frozen=True, slots=True)
class AnalyticalInterpretation:
    metric: str
    title: str
    state: str
    value: Any = None
    unit: str | None = None
    population: Any = None
    scope: str | None = None
    source: str | None = None
    calculation_basis: str | None = None
    interpretation: str = ""
    limitations: tuple[str, ...] = ()
    decision_dimensions: tuple[str, ...] = ()
    # Per-dimension provenance of the relationship. Explicit bindings are
    # established; legacy term matches remain candidates; source-submitted
    # observations require an explicit source mapping before they are linked.
    decision_dimension_linkage: Mapping[str, str] = field(default_factory=dict)
    # Legacy evidence_refs are semantic classes used in analytical narrative.
    # They are not canonical Registry object references.
    evidence_refs: tuple[str, ...] = ()
    registry_evidence_refs: tuple[str, ...] = ()
    reasoning_refs: tuple[str, ...] = ()
    verification_refs: tuple[str, ...] = ()
    materiality: str = "MODERATE"
    decision_impact: str = "CONTEXTUAL"
    generated_at: str | None = None
    # Provenance fields make it explicit whether a value was produced by a
    # calculation owner (TPS/DAS) or submitted by an external source through IEC.
    provenance_type: str = "UNCLASSIFIED"
    owner_system: str | None = None
    source_evidence_refs: tuple[str, ...] = ()
    measurement_period: Mapping[str, Any] | None = None
    methodology: str | None = None
    methodology_version: str | None = None
    independently_verified: bool | None = None
    # Preserve declared calculation prerequisites and output-state diagnostics
    # supplied by TPS/DAS. These are descriptive metadata, not recalculated facts.
    output_domain: str | None = None
    required_inputs: tuple[str, ...] = ()
    missing_inputs: tuple[str, ...] = ()
    state_reason: str | None = None
    calculation_version: str | None = None

    def to_mapping(self) -> dict[str, Any]:
        return {
            "metric": self.metric,
            "title": self.title,
            "state": self.state,
            "value": _json(self.value),
            "unit": self.unit,
            "population": _json(self.population),
            "scope": self.scope,
            "source": self.source,
            "calculation_basis": self.calculation_basis,
            "interpretation": self.interpretation,
            "limitations": list(self.limitations),
            "decision_dimensions": list(self.decision_dimensions),
            "decision_dimension_linkage": _json(self.decision_dimension_linkage),
            "evidence_refs": list(self.evidence_refs),
            "registry_evidence_refs": list(self.registry_evidence_refs),
            "reasoning_refs": list(self.reasoning_refs),
            "verification_refs": list(self.verification_refs),
            "materiality": self.materiality,
            "decision_impact": self.decision_impact,
            "generated_at": self.generated_at,
            "provenance_type": self.provenance_type,
            "owner_system": self.owner_system,
            "source_evidence_refs": list(self.source_evidence_refs),
            "measurement_period": _json(self.measurement_period),
            "methodology": self.methodology,
            "methodology_version": self.methodology_version,
            "independently_verified": self.independently_verified,
            "output_domain": self.output_domain,
            "required_inputs": list(self.required_inputs),
            "missing_inputs": list(self.missing_inputs),
            "state_reason": self.state_reason,
            "calculation_version": self.calculation_version,
        }


@dataclass(frozen=True, slots=True)
class FindingLineage:
    rule_id: str
    claim_id: int | None
    version_number: int | None
    evidence_refs: tuple[str, ...] = ()
    analytic_refs: tuple[str, ...] = ()
    reasoning_refs: tuple[str, ...] = ()
    verification_refs: tuple[str, ...] = ()
    decision_dimension: str | None = None
    generated_at: str | None = None
    source_profile: str | None = None

    def to_mapping(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "claim_id": self.claim_id,
            "version_number": self.version_number,
            "evidence_refs": list(self.evidence_refs),
            "analytic_refs": list(self.analytic_refs),
            "reasoning_refs": list(self.reasoning_refs),
            "verification_refs": list(self.verification_refs),
            "decision_dimension": self.decision_dimension,
            "generated_at": self.generated_at,
            "source_profile": self.source_profile,
        }


# Backward-compatible export retained for older Claim Operations modules.
ClaimIntelligenceLineage = FindingLineage


@dataclass(frozen=True, slots=True)
class ReliancePosture:
    """Backward-compatible structured reliance posture contract.

    Claim Intelligence reports the posture implied by the authored consumer
    and reliance contract plus materialized limitations. It does not decide
    whether a party should invest, allocate capital, or take any other action.
    """

    reliance_class: str = "NOT_ESTABLISHED"
    intended_consumers: tuple[str, ...] = ()
    permitted_use: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    current_reliance_state: str = "NOT_ESTABLISHED"
    interpretation: str = ""

    def to_mapping(self) -> dict[str, Any]:
        return {
            "reliance_class": self.reliance_class,
            "intended_consumers": list(self.intended_consumers),
            "permitted_use": list(self.permitted_use),
            "limitations": list(self.limitations),
            "current_reliance_state": self.current_reliance_state,
            "interpretation": self.interpretation,
        }


@dataclass(frozen=True, slots=True)
class IISHandoffSignal:
    """Bounded Claim Intelligence -> IIS handoff signal.

    This is a transport contract only. It does not create an investigation,
    infer intent, determine misconduct, or adjudicate culpability. Claim
    Intelligence may emit a structured signal when the current materialized
    state warrants downstream IIS review.
    """

    signal_type: str
    materiality: str
    observation: str
    decision_dimension: str | None = None
    evidence_refs: tuple[str, ...] = ()
    analytic_refs: tuple[str, ...] = ()
    analytics_refs: tuple[str, ...] = ()
    reasoning_refs: tuple[str, ...] = ()
    verification_refs: tuple[str, ...] = ()
    boundary: str = "HANDOFF_ONLY"
    generated_at: str | None = None
    claim_id: int | None = None
    version_number: int | None = None

    def to_mapping(self) -> dict[str, Any]:
        analytics = tuple(dict.fromkeys((*self.analytic_refs, *self.analytics_refs)))
        return {
            "signal_type": self.signal_type,
            "materiality": self.materiality,
            "observation": self.observation,
            "decision_dimension": self.decision_dimension,
            "evidence_refs": list(self.evidence_refs),
            "analytic_refs": list(analytics),
            "analytics_refs": list(analytics),
            "reasoning_refs": list(self.reasoning_refs),
            "verification_refs": list(self.verification_refs),
            "boundary": self.boundary,
            "generated_at": self.generated_at,
            "claim_id": self.claim_id,
            "version_number": self.version_number,
        }


@dataclass(frozen=True, slots=True)
class ClaimFinding:
    finding_type: str
    title: str
    observation: str
    analytical_signal: str
    evidence_basis: tuple[str, ...]
    analytical_basis: tuple[str, ...]
    reasoning_basis: tuple[str, ...]
    affected_metrics: tuple[str, ...]
    affected_evidence: tuple[str, ...]
    materiality: str
    verification_impact: str
    trust_impact: str
    revalidation_impact: str
    confidence: str
    status: str
    recommendation: str | None
    decision_dimension: str | None
    decision_impact: str
    reliance_impact: str
    interpretation: str | None = None
    lineage: FindingLineage | None = None

    def to_mapping(self) -> dict[str, Any]:
        return {
            "finding_type": self.finding_type,
            "title": self.title,
            "observation": self.observation,
            "analytical_signal": self.analytical_signal,
            "evidence_basis": list(self.evidence_basis),
            "analytical_basis": list(self.analytical_basis),
            "reasoning_basis": list(self.reasoning_basis),
            "affected_metrics": list(self.affected_metrics),
            "affected_evidence": list(self.affected_evidence),
            "materiality": self.materiality,
            "verification_impact": self.verification_impact,
            "trust_impact": self.trust_impact,
            "revalidation_impact": self.revalidation_impact,
            "confidence": self.confidence,
            "status": self.status,
            "recommendation": self.recommendation,
            "decision_dimension": self.decision_dimension,
            "decision_impact": self.decision_impact,
            "reliance_impact": self.reliance_impact,
            "interpretation": self.interpretation,
            "lineage": self.lineage.to_mapping() if self.lineage else None,
        }


@dataclass(frozen=True, slots=True)
class ClaimIntelligenceState:
    engine: str
    version: str
    contract_version: str
    profile_version: str
    claim_type: str
    claim_id: int | None
    version_number: int | None
    context: Mapping[str, Any]
    intent: Mapping[str, Any]
    decision_dimensions: tuple[DecisionDimensionAssessment, ...]
    evidence_posture: Mapping[str, Any]
    analytical_posture: Mapping[str, Any]
    reasoning_posture: Mapping[str, Any]
    verification_posture: Mapping[str, Any]
    temporal_posture: Mapping[str, Any]
    materiality_posture: Mapping[str, Any]
    reliance_posture: Mapping[str, Any]
    findings: tuple[ClaimFinding, ...]
    analytical_interpretations: tuple[AnalyticalInterpretation, ...]
    relationships: tuple[Mapping[str, Any], ...]
    strengths: tuple[str, ...]
    limitations: tuple[str, ...]
    observed_risks: tuple[str, ...]
    observed_controls: tuple[str, ...]
    recommendations: tuple[str, ...]
    revalidation_implications: tuple[str, ...]
    trust_contribution: Mapping[str, Any]
    public_trust_posture: Mapping[str, Any]
    iis_handoff_signals: tuple[Mapping[str, Any], ...]
    confidence: str
    institutional_verdict: str
    intelligence_summary: str
    rule_ids: tuple[str, ...]
    lineage: Mapping[str, Any]
    status: str

    def to_mapping(self) -> dict[str, Any]:
        dims = [item.to_mapping() for item in self.decision_dimensions]
        findings = [item.to_mapping() for item in self.findings]
        analytics = [item.to_mapping() for item in self.analytical_interpretations]
        return {
            "engine": self.engine,
            "version": self.version,
            "contract_version": self.contract_version,
            "profile_version": self.profile_version,
            "claim_type": self.claim_type,
            "claim_id": self.claim_id,
            "version_number": self.version_number,
            "context": _json(self.context),
            "intent": _json(self.intent),
            "decision_dimensions": dims,
            "dimensions": dims,
            "evidence_posture": _json(self.evidence_posture),
            "analytical_posture": _json(self.analytical_posture),
            "reasoning_posture": _json(self.reasoning_posture),
            "verification_posture": _json(self.verification_posture),
            "temporal_posture": _json(self.temporal_posture),
            "materiality_posture": _json(self.materiality_posture),
            "reliance_posture": _json(self.reliance_posture),
            "findings": findings,
            "analytical_interpretations": analytics,
            "relationships": _json(self.relationships),
            "strengths": list(self.strengths),
            "limitations": list(self.limitations),
            "observed_risks": list(self.observed_risks),
            "observed_controls": list(self.observed_controls),
            "recommendations": list(self.recommendations),
            "revalidation_implications": list(self.revalidation_implications),
            "trust_contribution": _json(self.trust_contribution),
            "public_trust_posture": _json(self.public_trust_posture),
            "iis_handoff_signals": _json(self.iis_handoff_signals),
            "confidence": self.confidence,
            "institutional_verdict": self.institutional_verdict,
            "intelligence_summary": self.intelligence_summary,
            "rule_ids": list(self.rule_ids),
            "lineage": _json(self.lineage),
            "status": self.status,
            "claim_intelligence_status": self.status,
            "decision_model": {
                "dimensions": dims,
                "dimension_count": len(dims),
                "supported_count": sum(1 for d in dims if d.get("state") == "SUPPORTED"),
                "limited_count": sum(1 for d in dims if d.get("state") in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "CONFLICTED"}),
                "unsupported_count": sum(1 for d in dims if d.get("state") == "NOT_SUPPORTED"),
            },
            "institutional_intent": _json(self.intent),
            "population_context": _json(self.evidence_posture.get("population_context", {})),
        }


__all__ = [
    "DecisionDimensionSpec",
    "ClaimIntent",
    "DecisionDimensionAssessment",
    "AnalyticalInterpretation",
    "FindingLineage",
    "ClaimIntelligenceLineage",
    "IISHandoffSignal",
    "ReliancePosture",
    "ClaimFinding",
    "ClaimIntelligenceState",
]
