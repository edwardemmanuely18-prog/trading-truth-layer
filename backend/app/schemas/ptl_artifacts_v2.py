from __future__ import annotations

from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator

ArtifactType = Literal[
    "VERIFICATION_CERTIFICATE",
    "ALLOCATOR_DUE_DILIGENCE_REPORT",
    "INSTITUTIONAL_CLAIM_REPORT",
    "EVIDENCE_BUNDLE",
    "INVESTIGATION_REPORT_PROJECTION",
]


class PTLArtifactClaimRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    claim_id: int = Field(ge=1)
    version_number: int = Field(ge=1)


class PTLArtifactRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact_id: UUID
    artifact_version: int = Field(ge=1)


class PTLArtifactCreate(BaseModel):
    """The client selects canonical references; it never submits report content."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    artifact_type: ArtifactType
    title: str | None = Field(default=None, min_length=3, max_length=240)
    claim: PTLArtifactClaimRef | None = None
    claims: list[PTLArtifactClaimRef] = Field(default_factory=list, max_length=25)
    subject_id: UUID | None = None
    handoff_id: str | None = Field(default=None, min_length=12, max_length=256)
    included_artifacts: list[PTLArtifactRef] = Field(default_factory=list, max_length=25)
    recipient_access_ready: bool = False
    artifact_id: UUID | None = None

    @model_validator(mode="after")
    def validate_type_inputs(self):
        if self.artifact_type != "EVIDENCE_BUNDLE" and self.recipient_access_ready:
            raise ValueError("recipient_access_ready is permitted only for an EVIDENCE_BUNDLE.")
        if self.artifact_type in {"VERIFICATION_CERTIFICATE", "INSTITUTIONAL_CLAIM_REPORT"}:
            if self.claim is None or self.claims or self.subject_id or self.handoff_id or self.included_artifacts:
                raise ValueError("Select exactly one canonical public claim version for this artifact type.")
        elif self.artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT":
            if self.subject_id is None or not self.claims or self.claim or self.handoff_id or self.included_artifacts:
                raise ValueError("Select one PTL subject and at least one exact canonical claim version.")
            identities = [(item.claim_id, item.version_number) for item in self.claims]
            if len(identities) != len(set(identities)):
                raise ValueError("Claim references must be unique.")
        elif self.artifact_type == "EVIDENCE_BUNDLE":
            if not self.included_artifacts or self.claim or self.claims or self.subject_id or self.handoff_id:
                raise ValueError("Select one or more existing PTL artifacts for the evidence bundle.")
            refs = [(item.artifact_id, item.artifact_version) for item in self.included_artifacts]
            if len(refs) != len(set(refs)):
                raise ValueError("Included artifact references must be unique.")
        elif self.artifact_type == "INVESTIGATION_REPORT_PROJECTION":
            if not self.handoff_id or self.claim or self.claims or self.subject_id or self.included_artifacts:
                raise ValueError("Select one accepted IIS-to-PTL disclosure handoff.")
            if not self.handoff_id.startswith("IIS-RPT-DIST-"):
                raise ValueError("The investigation handoff reference is invalid.")
        return self
