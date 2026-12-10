from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class RegistryEvidenceIdentity:
    canonical_evidence_id: str
    workspace_id: int
    evidence_type: str
    evidence_version: int
    evidence_hash: str
    lifecycle: str
    registered_at: str | None
    provider: Mapping[str, Any]
    source_context: Mapping[str, Any]
    provenance_reference: Mapping[str, Any]

    def snapshot(self) -> dict[str, Any]:
        """Minimal identity/provenance reference; never embeds the source artifact payload."""
        return {
            "canonical_evidence_id": self.canonical_evidence_id,
            "workspace_id": self.workspace_id,
            "evidence_type": self.evidence_type,
            "evidence_version": self.evidence_version,
            "evidence_hash": self.evidence_hash,
            "lifecycle": self.lifecycle,
            "registered_at": self.registered_at,
            "provider": dict(self.provider),
            "source_context": dict(self.source_context),
            "provenance_reference": dict(self.provenance_reference),
        }


@dataclass(frozen=True, slots=True)
class IECGeneralAcquisitionIntent:
    method: str
    endpoint_path: str
    request_body: Mapping[str, str]
    execution_owner: str = "INSTITUTIONAL_EVIDENCE_CONNECTIVITY"
    dispatch_performed_by_iis: bool = False


__all__ = ["RegistryEvidenceIdentity", "IECGeneralAcquisitionIntent"]
