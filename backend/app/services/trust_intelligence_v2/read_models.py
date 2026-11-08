from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


PUBLIC_READ_MODEL_CONTRACT_VERSION = "2.0.0"
READ_MODEL_FAMILY = "TI-ELITE-READ-MODELS"


@dataclass(frozen=True, slots=True)
class TIAvailability:
    """Availability semantics for a governed TI read model."""

    status: str
    materialized: bool
    reason: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "materialized": self.materialized,
            "reason": self.reason,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class TIProvenance:
    """Explicit ownership/provenance contract attached to every read model."""

    source_system: str
    owner: str
    verification_owner: str
    analytics_owner: str
    performance_owner: str
    temporal_owner: str
    methodology_version: str | None
    snapshot_contract_version: str | None
    snapshot_id: str | None
    workspace_id: int | None
    claim_id: int | None
    version_number: int | None
    generated_at: Any | None
    basis: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_system": self.source_system,
            "owner": self.owner,
            "verification_owner": self.verification_owner,
            "analytics_owner": self.analytics_owner,
            "performance_owner": self.performance_owner,
            "temporal_owner": self.temporal_owner,
            "methodology_version": self.methodology_version,
            "snapshot_contract_version": self.snapshot_contract_version,
            "snapshot_id": self.snapshot_id,
            "workspace_id": self.workspace_id,
            "claim_id": self.claim_id,
            "version_number": self.version_number,
            "generated_at": self.generated_at,
            "basis": self.basis,
        }


@dataclass(frozen=True, slots=True)
class TISubdomainReadModel:
    """Public institutional read model for one semantic TI subdomain."""

    key: str
    name: str
    contract_version: str
    owner: str
    availability: TIAvailability
    provenance: TIProvenance
    data: Mapping[str, Any] = field(default_factory=dict)
    analytical_intelligence: Mapping[str, Any] = field(default_factory=dict)
    limitations: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = dict(self.data)
        # Keep the payload ergonomically consumable by existing institutional UI
        # while making the typed `data` boundary explicit.
        return {
            **data,
            "key": self.key,
            "name": self.name,
            "contract_version": self.contract_version,
            "owner": self.owner,
            "availability": self.availability.to_dict(),
            "provenance": self.provenance.to_dict(),
            "analytical_intelligence": dict(self.analytical_intelligence),
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class TIDomainReadModel:
    """Stable public domain contract over canonical TI state and projections."""

    domain: str
    contract_version: str
    workspace_id: int | None
    claim_id: int | None
    version_number: int | None
    availability: TIAvailability
    state: Mapping[str, Any]
    canonical_state: Mapping[str, Any]
    pillar_intelligence: Mapping[str, Mapping[str, Any]]
    pillar_relationships: tuple[Mapping[str, Any], ...]
    subdomains: Mapping[str, TISubdomainReadModel]
    graphs: Mapping[str, Any]
    temporal_context: Mapping[str, Any]
    limitations: tuple[str, ...]
    provenance: TIProvenance
    metadata: Mapping[str, Any]
    analytical_intelligence: Mapping[str, Any] = field(default_factory=dict)
    workspace_claim_monitoring: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "contract_version": self.contract_version,
            "workspace_id": self.workspace_id,
            "claim_id": self.claim_id,
            "version_number": self.version_number,
            "availability": self.availability.to_dict(),
            "state": dict(self.state),
            "canonical_state": dict(self.canonical_state),
            "pillar_intelligence": {key: dict(value) for key, value in self.pillar_intelligence.items()},
            "pillar_relationships": [dict(item) for item in self.pillar_relationships],
            "subdomains": {
                key: value.to_dict()
                for key, value in self.subdomains.items()
            },
            "graphs": dict(self.graphs),
            "temporal_context": dict(self.temporal_context),
            "limitations": list(self.limitations),
            "provenance": self.provenance.to_dict(),
            "metadata": dict(self.metadata),
            "analytical_intelligence": dict(self.analytical_intelligence),
            "workspace_claim_monitoring": dict(self.workspace_claim_monitoring),
        }
