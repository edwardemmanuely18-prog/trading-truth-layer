from __future__ import annotations

from datetime import date, datetime
from uuid import UUID
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.public_trust_layer_v2.domain.subject_rules import validate_website_url


SubjectType = Literal["INSTITUTION", "FUND", "STRATEGY"]
RelationshipType = Literal[
    "INSTITUTION_MANAGES_FUND",
    "INSTITUTION_MANAGES_STRATEGY",
    "FUND_HAS_STRATEGY",
]


class PTLSubjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    subject_type: SubjectType
    subject_code: str = Field(min_length=1, max_length=96)
    display_name: str = Field(min_length=1, max_length=200)
    legal_name: str | None = Field(default=None, max_length=200)
    jurisdiction: str | None = Field(default=None, max_length=120)
    website_url: str | None = Field(default=None, max_length=320)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("website_url")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        return validate_website_url(value)


class PTLLinkedInstitutionSubjectCreate(PTLSubjectCreate):
    """Create an institution subject linked to an existing IEC identity."""

    subject_type: Literal["INSTITUTION"] = "INSTITUTION"
    iec_institutional_profile_id: str = Field(min_length=1, max_length=128)


class PTLSubjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_version: int = Field(ge=1)
    display_name: str = Field(min_length=1, max_length=200)
    legal_name: str | None = Field(default=None, max_length=200)
    jurisdiction: str | None = Field(default=None, max_length=120)
    website_url: str | None = Field(default=None, max_length=320)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("website_url")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        return validate_website_url(value)


class PTLSubjectActivationRequest(BaseModel):
    """Explicit, reasoned DRAFT-to-ACTIVE profile-subject transition."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def validate_activation_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("An activation reason is required.")
        return normalized


class PTLRelationshipCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_subject_id: str = Field(min_length=32, max_length=36)
    relationship_type: RelationshipType
    effective_from: date


class PTLRelationshipEnd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_to: date


class PTLProfileConfigurationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=0)
    included_sections: list[str] = Field(max_length=24)
    section_order: list[str] = Field(max_length=24)

    @field_validator("included_sections", "section_order")
    @classmethod
    def strip_section_names(cls, values: list[str]) -> list[str]:
        return [str(value).strip() for value in values]

    @model_validator(mode="after")
    def reject_empty_codes(self):
        if any(not value for value in self.included_sections + self.section_order):
            raise ValueError("Profile section codes must not be empty.")
        return self


class PTLPublicationDraftCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation: Literal["CREATE_INTERNAL_DRAFT"]


class PTLDisclosureSnapshotCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_snapshot_id: UUID
    audience_class: Literal[
        "ALLOCATOR", "REGULATOR", "INDEPENDENT_AUDITOR",
        "MANAGEMENT_REPRESENTATIVE", "INTERNAL_USER",
    ]
    purpose_code: Literal[
        "ALLOCATOR_DUE_DILIGENCE", "REGULATORY_REQUEST", "INDEPENDENT_AUDIT",
        "LEGAL_PROCESS", "INTERNAL_OVERSIGHT", "MANAGEMENT_RESPONSE",
    ]
    permitted_fields: list[Literal["display_name", "legal_name", "jurisdiction", "website_url", "description"]] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def validate_unique_fields(self):
        if len(self.permitted_fields) != len(set(self.permitted_fields)):
            raise ValueError("Permitted disclosure fields must be unique.")
        if "display_name" not in self.permitted_fields:
            raise ValueError("display_name must be included in the disclosure projection.")
        return self


class PTLDisclosureSnapshotTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    disclosure_snapshot_id: UUID


class PTLApprovalDecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    disclosure_snapshot_id: UUID
    approval_stage: Literal["INSTITUTIONAL_ATTESTATION", "TTL_PUBLICATION_APPROVAL"]
    decision: Literal["APPROVED", "REJECTED"]
    decision_reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_rejection_reason(self):
        if self.decision == "REJECTED" and not (self.decision_reason or "").strip():
            raise ValueError("A decision reason is required when rejecting a publication.")
        return self


class PTLPublicationPublish(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    disclosure_snapshot_id: UUID
    valid_from: datetime
    valid_to: datetime | None = None
    reason: str = Field(min_length=6, max_length=2000)


class PTLPublicationReason(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=6, max_length=2000)


class PTLPublicationRevisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=6, max_length=2000)


class PTLRevalidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    outcome: Literal["PASS", "FAIL"]
    reason: str = Field(min_length=6, max_length=2000)


class PTLRecipientGrantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    disclosure_snapshot_id: UUID
    recipient_reference: str | None = Field(default=None, min_length=29, max_length=29)
    recipient_user_id: int | None = Field(default=None, ge=1)
    expires_at: datetime

    @field_validator("recipient_reference")
    @classmethod
    def validate_opaque_recipient_reference(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        import re
        if not re.fullmatch(r"PTLR-[A-F0-9]{24}", normalized):
            raise ValueError("Recipient reference must be an exact canonical PTLR registry reference.")
        return normalized

    @model_validator(mode="after")
    def validate_recipient_selector(self):
        if (self.recipient_reference is None) == (self.recipient_user_id is None):
            raise ValueError("Provide exactly one recipient_reference or recipient_user_id.")
        return self


class PTLRecipientGrantRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=6, max_length=2000)


class PTLRecipientRegistrationCreate(BaseModel):
    """Create a pending workspace registration for a canonical PTL recipient."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    audience_class: Literal[
        "ALLOCATOR", "REGULATOR", "INDEPENDENT_AUDITOR",
        "MANAGEMENT_REPRESENTATIVE",
    ]
    reason: str = Field(min_length=1, max_length=2000)
    recipient_reference: str | None = Field(default=None, min_length=29, max_length=29)
    legal_name: str | None = Field(default=None, min_length=1, max_length=512)
    institution_type: str | None = Field(default=None, min_length=1, max_length=128)
    jurisdiction: str | None = Field(default=None, max_length=128)
    registry_authority: str | None = Field(default=None, max_length=256)
    external_registry_reference: str | None = Field(default=None, max_length=256)

    @field_validator("recipient_reference")
    @classmethod
    def validate_recipient_reference(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        import re
        if not re.fullmatch(r"PTLR-[A-F0-9]{24}", normalized):
            raise ValueError("Recipient reference must be an exact canonical PTLR reference.")
        return normalized

    @model_validator(mode="after")
    def validate_identity_source(self):
        if self.recipient_reference:
            if any(value is not None for value in (
                self.legal_name, self.institution_type, self.jurisdiction,
                self.registry_authority, self.external_registry_reference,
            )):
                raise ValueError("Provide a canonical recipient reference or new identity fields, not both.")
        elif not (self.legal_name and self.institution_type):
            raise ValueError("A canonical recipient reference or both legal_name and institution_type are required.")
        return self


class PTLRecipientRegistrationVerify(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    identity_assurance_level: Literal["DOCUMENTED", "REGISTRY_CONFIRMED"]
    evidence_source_type: str = Field(min_length=2, max_length=48, pattern=r"^[A-Z][A-Z0-9_]{1,47}$")
    evidence_reference: str = Field(min_length=2, max_length=256, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,255}$")
    evidence_version: int = Field(ge=1)
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(min_length=1, max_length=2000)


class PTLRecipientRegistrationTransition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=1, max_length=2000)
