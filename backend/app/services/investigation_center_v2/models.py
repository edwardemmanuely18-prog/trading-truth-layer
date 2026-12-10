from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class InvestigationStatus(str, Enum):
    OPEN = "OPEN"
    TRIAGE = "TRIAGE"
    IN_REVIEW = "IN_REVIEW"
    REMEDIATION = "REMEDIATION"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"


@dataclass(frozen=True, slots=True)
class InvestigationCase:
    investigation_id: str
    workspace_id: int
    claim_id: int | None
    version_number: int | None
    calculation_run_id: str | None
    case_type: str
    status: str
    materiality: str
    trigger_source: str
    trigger_key: str
    title: str
    summary: str
    detected_at: str
    actor_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class InvestigationFinding:
    finding_id: str
    investigation_id: str
    finding_type: str
    status: str
    materiality: str
    statement: str
    evidence_refs: tuple[str, ...] = ()
    root_cause: str | None = None
    decision_impact: str | None = None
    detected_at: str | None = None
    resolved_at: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class InvestigationRemediation:
    remediation_id: str
    investigation_id: str
    action_type: str
    status: str
    action: str
    owner: str | None = None
    due_at: str | None = None
    completed_at: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
