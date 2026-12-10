from __future__ import annotations

"""Versioned shared payload contracts for Claim Evidence Intelligence.

These are transport contracts, not evidence producers or approval engines. The
materializer and CIL projection must populate them only from authoritative
Registry, claim-profile, and Temporal Trust state.
"""

from typing import Any, Literal, TypedDict

TIMELINE_EVENT_CONTRACT_VERSION = "1.2.0"
RELATIONSHIP_GRAPH_CONTRACT_VERSION = "1.1.0"
ASSESSMENT_CONTRACT_VERSION = "1.1.0"
MATERIAL_FINDING_CONTRACT_VERSION = "1.1.0"
CEI_ACTION_PRIORITY_POLICY_VERSION = "1.0.0"
EVIDENCE_DISPOSITION_CONTRACT_VERSION = "1.0.0"
CEI_CONTINUOUS_ASSURANCE_CONTRACT_VERSION = "1.1.0"

TimelineTimezoneState = Literal[
    "EXPLICIT_TIMEZONE",
    "TIMEZONE_NOT_PROVIDED_BY_SOURCE",
    "DATE_ONLY_NO_INSTANT",
    "UNPARSEABLE_SOURCE_TIME",
    "NOT_SUPPLIED",
]

TimelineLineageState = Literal[
    "EXACT_REGISTRY_OBJECT_LINKED",
    "REGISTRY_OBJECT_ID_NOT_IN_ELIGIBLE_SCOPE",
    "EVENT_WITHOUT_MATCHED_REGISTRY_OBJECT_REFERENCE",
]

RelationshipEdgeState = Literal[
    "OBJECT_LEVEL_REFERENCE_MATCHED",
    "EXACT_OBJECT_LINEAGE",
    "OBJECT_LEVEL_EVIDENCE_LINKED_REQUIRES_SEMANTIC_REVIEW",
    "UNRESOLVED_CANDIDATE_NOT_ESTABLISHED",
    "DECLARED_CLAIM_CONTEXT",
    "PROFILE_REQUIREMENT_LINK",
    "EXPLICIT_REQUIREMENT_LINKAGE",
]


class MaterialFindingContract(TypedDict, total=False):
    """Versioned five-part finding contract shared across CEI sections."""

    contract_version: str
    finding_id: str
    finding_kind: str
    claim_ref: str
    effective_question_ref: str
    requirement_ids: list[str]
    requirement_linkage_state: str
    observation: dict[str, Any]
    evidence_basis: dict[str, Any]
    evaluation: dict[str, Any]
    limitation_and_uncertainty: dict[str, Any]
    consequence: dict[str, Any]
    next_action: dict[str, Any]
    revalidation: dict[str, Any]
    lineage: dict[str, Any]
    evidence_disposition: list[dict[str, Any]]
    source_finding_ids: list[str]
    unresolved_finding_reference_tokens: list[str]


class ClaimEvidenceAssessmentContract(TypedDict, total=False):
    """Shared question-to-evidence assessment envelope for all claim types."""

    contract_version: str
    assessment_id: str
    assessment_target: dict[str, Any]
    intended_reliance: dict[str, Any]
    subject_and_scope: dict[str, Any]
    assessment_criteria: dict[str, Any]
    evidence_contract: dict[str, Any]
    evaluation_summary: dict[str, Any]
    follow_up_action_count: int
    follow_up_action_linkage_summary: dict[str, Any]
    requirement_lineage_summary: dict[str, Any]
    continuous_assurance_contract_version: str
    boundaries: list[str]


class CEIRevalidationImpactContract(TypedDict, total=False):
    """Change impact is distinct from the configured trigger and the next action."""

    impact_state: Literal[
        "NO_MATERIAL_IMPACT_IDENTIFIED", "POTENTIAL_IMPACT", "CONFIRMED_IMPACT",
        "UNABLE_TO_DETERMINE", "NOT_EVALUATED",
    ]
    impact_basis: str
    baseline_snapshot_id: str | None
    detected_change_ref: str | None
    effective_at: Any
    detected_at: Any
    affected_period: Any
    affected_claim_refs: list[str]
    affected_finding_ids: list[str]
    affected_dependencies: Any
    observed_event_refs: list[str]
    historical_snapshot_mutated: bool
    impact_state_origin: str
    impact_evaluation_state: str
    impact_scope_state: str
    baseline_conclusion: Any
    current_conclusion: Any
    dependency_linkage_state: str


class CEIEvidenceDispositionContract(TypedDict, total=False):
    """Explicit evidence disposition; unknown states remain unknown."""

    contract_version: str
    requirement_id: str
    expected_classes: list[str]
    observed_classes: list[str]
    eligible_classes: list[str]
    not_represented_classes: list[str]
    observed_not_eligible_classes: list[str]
    eligibility_unknown_classes: list[str]
    conflicted_classes: list[str]
    stale_classes: list[str]
    insufficient_classes: list[str]
    mapping_state: str
    eligibility_state: str
    acquisition_state: str
    source_basis: str
    population_counts_are_sufficiency: bool


class CEIFollowUpActionContract(TypedDict, total=False):
    """Traceable recommendation/work item, not lifecycle authorization."""

    action_id: str
    action_category: str
    action_basis: str
    linkage_state: str
    requirement_ids: list[str]
    target_requirement_ids: list[str]
    action_target: Any
    rationale: str
    evidence_refs: list[str]
    expected_outcome: str
    acceptance_criteria: Any
    governed_priority: str
    priority_policy_version: str
    priority_state: str
    priority_factors: dict[str, Any]
    responsible_party: str
    assignment_state: str
    workflow_status: str
    workflow_status_state: str
    due_at: Any
    dependency_ids: list[str]
    source_finding_ids: list[str]
    unresolved_finding_reference_tokens: list[str]
    action_readiness: dict[str, Any]
    action_deduplication_key: str
    deduplication_scope: str
    prior_action_ids: list[str]
    closure_evidence_refs: list[str]
    reassessment_required_before_resolution: bool | None
    historical_snapshot_mutated: bool
    action_boundary: str


class TimelineEventRecord(TypedDict, total=False):
    composite_snapshot_id: str | None
    item_id: str
    event_id: str
    registry_object_id: str | None
    provided_registry_object_id: str | None
    title: str
    text: str
    display_summary: str
    status: str
    event_kind: str
    evidence_type: str
    source_system_id: str | None
    source_connection_id: str | None
    source_schema_version: str | None
    source_event_time: str | None
    source_event_time_utc: str | None
    source_event_timezone_state: TimelineTimezoneState
    source_observed_at: str | None
    source_observed_at_utc: str | None
    source_observation_timezone_state: TimelineTimezoneState
    evidence_period_start: str | None
    evidence_period_start_utc: str | None
    evidence_period_start_timezone_state: TimelineTimezoneState
    evidence_period_end: str | None
    evidence_period_end_utc: str | None
    evidence_period_end_timezone_state: TimelineTimezoneState
    ingested_at: str | None
    temporal_basis: str
    temporal_confidence: str
    eligibility_state: str
    source_metric: dict[str, Any] | None
    claim_period_start: Any
    claim_period_end: Any
    display_timezone: str | None
    question_refs: list[str]
    effective_question_ref: str
    requirement_ids: list[str]
    matched_registry_object_ids: list[str]
    lineage_state: TimelineLineageState | str
    qualification: str


class RelationshipNodeRecord(TypedDict, total=False):
    composite_snapshot_id: str | None
    node_id: str
    node_type: str
    label: str
    status: str
    claim_ref: str
    question_refs: list[str]
    registry_object_id: str
    detail: dict[str, Any]


class RelationshipEdgeRecord(TypedDict, total=False):
    composite_snapshot_id: str | None
    edge_id: str
    source_node_id: str
    target_node_id: str
    relationship_type: str
    status: RelationshipEdgeState | str
    basis: str
    matched_registry_object_ids: list[str]
    qualification: str | None
    claim_ref: str
    question_refs: list[str]


class RelationshipGraphSummary(TypedDict, total=False):
    node_count: int
    edge_count: int
    node_limit: int
    edge_limit: int
    omitted_nodes_by_projection_limit: int
    omitted_edges_by_projection_limit: int
    established_object_linked_edge_count: int
    unresolved_candidate_edge_count: int
    configured_profile_families_are_not_edges: bool
    unmatched_edges_rendered_as_established: bool


class RelationshipGraphRecord(TypedDict, total=False):
    composite_snapshot_id: str | None
    schema_version: str
    claim_ref: str
    version_number: int | None
    snapshot_context: str
    nodes: list[RelationshipNodeRecord]
    edges: list[RelationshipEdgeRecord]
    summary: RelationshipGraphSummary
    boundary: str


__all__ = [
    "TIMELINE_EVENT_CONTRACT_VERSION",
    "RELATIONSHIP_GRAPH_CONTRACT_VERSION",
    "ASSESSMENT_CONTRACT_VERSION",
    "MATERIAL_FINDING_CONTRACT_VERSION",
    "CEI_ACTION_PRIORITY_POLICY_VERSION",
    "EVIDENCE_DISPOSITION_CONTRACT_VERSION",
    "CEI_CONTINUOUS_ASSURANCE_CONTRACT_VERSION",
    "MaterialFindingContract",
    "CEIRevalidationImpactContract",
    "CEIEvidenceDispositionContract",
    "CEIFollowUpActionContract",
    "ClaimEvidenceAssessmentContract",
    "TimelineTimezoneState",
    "TimelineLineageState",
    "RelationshipEdgeState",
    "TimelineEventRecord",
    "RelationshipNodeRecord",
    "RelationshipEdgeRecord",
    "RelationshipGraphSummary",
    "RelationshipGraphRecord",
]
