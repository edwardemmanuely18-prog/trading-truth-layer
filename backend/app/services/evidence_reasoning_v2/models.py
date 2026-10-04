from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class AuthorityAssessment:
    status: str = "UNKNOWN"
    basis: str | None = None
    source_type: str | None = None
    scope: Mapping[str, Any] = field(default_factory=dict)
    effective_period: Mapping[str, Any] = field(default_factory=dict)
    # Structured, source-specific authority bases are preserved so UCS can
    # materialize the authority evidence required by the lifecycle gate.
    # This collection contains only explicitly supplied basis records; it is
    # never synthesized from provider identity, claim scope, or requirement
    # flags.
    authority_bases: tuple[Mapping[str, Any], ...] = ()
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CoverageAssessment:
    status: str = "UNKNOWN"
    required_count: int = 0
    satisfied_count: int = 0
    missing_requirements: tuple[str, ...] = ()
    observed_records: int = 0
    observed_types: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class IndependenceAssessment:
    status: str = "UNKNOWN"
    source_anchor_count: int = 0
    independent_source_anchor_count: int = 0
    source_groups: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    dependency_groups: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DependencyAssessment:
    status: str = "UNKNOWN"
    upstream_source_ids: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    same_upstream_groups: tuple[tuple[str, ...], ...] = ()
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RepresentationAssessment:
    status: str = "UNKNOWN"
    claim_scope_fields: Mapping[str, Any] = field(default_factory=dict)
    evidence_values: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    mismatches: tuple[Mapping[str, Any], ...] = ()
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ReconciliationMatch:
    left_evidence_id: str
    right_evidence_id: str
    key_type: str
    key_value: str
    dimension: str
    status: str
    left_value: Any = None
    right_value: Any = None
    difference: Any = None


@dataclass(frozen=True, slots=True)
class ConflictRecord:
    conflict_id: str
    evidence_ids: tuple[str, ...]
    dimension: str
    status: str = "UNRESOLVED"
    materiality: str = "UNKNOWN"
    details: Mapping[str, Any] = field(default_factory=dict)
    adjudication_id: str | None = None


@dataclass(frozen=True, slots=True)
class AdjudicationRecord:
    adjudication_id: str
    conflict_id: str
    status: str = "UNRESOLVED"
    basis: str | None = None
    decision_maker: str | None = None
    decided_at: str | None = None
    evidence_considered: tuple[str, ...] = ()
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class EvidenceGraphNode:
    node_id: str
    node_type: str
    reference_id: str | None = None
    attributes: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EvidenceGraphEdge:
    source_node_id: str
    target_node_id: str
    relationship: str
    attributes: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EvidenceGraph:
    nodes: tuple[EvidenceGraphNode, ...] = ()
    edges: tuple[EvidenceGraphEdge, ...] = ()
    truncated: bool = False
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ReconciliationAssessment:
    status: str = "UNRECONCILED"
    matches: tuple[ReconciliationMatch, ...] = ()
    conflicts: tuple[ConflictRecord, ...] = ()
    unresolved_conflict_count: int = 0
    dimensions_checked: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EvidenceReasoningContext:
    workspace_id: int
    claim_id: int
    calculation_run_id: str | None
    registry_snapshot_id: str | None
    authority_context: AuthorityAssessment
    coverage_context: CoverageAssessment
    independence_context: IndependenceAssessment
    dependency_context: DependencyAssessment
    representation_context: RepresentationAssessment
    reconciliation_context: ReconciliationAssessment
    reasoning_status: str = "NOT_MATERIALIZED"
    reasoning_run_id: str | None = None
    conflicts: tuple[ConflictRecord, ...] = ()
    adjudications: tuple[AdjudicationRecord, ...] = ()
    evidence_graph: EvidenceGraph = field(default_factory=EvidenceGraph)
    limitations: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    generated_at: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
