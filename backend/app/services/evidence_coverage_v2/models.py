from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class CoverageRow:
    workspace_id: int
    psc_id: str
    provider: str
    system_name: str
    environment: str
    source_role: str
    capability_key: str
    evidence_domain: str
    capability_state: str
    acquisition_availability: str
    registered_evidence_count: int
    registered_evidence_types: tuple[str, ...] = ()
    expected_record_types: tuple[str, ...] = ()
    expected_fields: tuple[str, ...] = ()
    claim_sufficiency: str = "NOT_REQUESTED"
    missing_detail: str | None = None
    acquisition_engine: tuple[str, ...] = ()
    historical_coverage: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": self.workspace_id,
            "psc_id": self.psc_id,
            "provider": self.provider,
            "system_name": self.system_name,
            "environment": self.environment,
            "source_role": self.source_role,
            "capability_key": self.capability_key,
            "evidence_domain": self.evidence_domain,
            "capability_state": self.capability_state,
            "acquisition_availability": self.acquisition_availability,
            "registered_evidence_count": self.registered_evidence_count,
            "registered_evidence_types": list(self.registered_evidence_types),
            "expected_record_types": list(self.expected_record_types),
            "expected_fields": list(self.expected_fields),
            "claim_sufficiency": self.claim_sufficiency,
            "missing_detail": self.missing_detail,
            "acquisition_engine": list(self.acquisition_engine),
            "historical_coverage": self.historical_coverage,
        }


@dataclass(frozen=True, slots=True)
class CoverageSnapshot:
    workspace_id: int
    generated_at: str
    sources: list[dict[str, Any]]
    rows: list[CoverageRow]
    totals: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": self.workspace_id,
            "generated_at": self.generated_at,
            "sources": self.sources,
            "rows": [row.as_dict() for row in self.rows],
            "totals": self.totals,
        }
