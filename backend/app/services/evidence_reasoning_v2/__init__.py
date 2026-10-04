"""TTL V2 Evidence Reasoning / Reconciliation boundary.

This package explains source relationships and conflicts for a claim-scoped
evidence universe. It never mutates source evidence, never invents authority,
and never issues verification verdicts.
"""

from .models import (
    AdjudicationRecord,
    AuthorityAssessment,
    ConflictRecord,
    CoverageAssessment,
    DependencyAssessment,
    EvidenceGraph,
    EvidenceGraphEdge,
    EvidenceGraphNode,
    EvidenceReasoningContext,
    IndependenceAssessment,
    ReconciliationAssessment,
    ReconciliationMatch,
    RepresentationAssessment,
)
from .service import EvidenceReasoningService

__all__ = [
    "AdjudicationRecord",
    "AuthorityAssessment",
    "ConflictRecord",
    "CoverageAssessment",
    "DependencyAssessment",
    "EvidenceGraph",
    "EvidenceGraphEdge",
    "EvidenceGraphNode",
    "EvidenceReasoningContext",
    "EvidenceReasoningService",
    "IndependenceAssessment",
    "ReconciliationAssessment",
    "ReconciliationMatch",
    "RepresentationAssessment",
]
