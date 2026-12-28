from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.public_trust_layer_v2.domain.subject_rules import validate_website_url


SubjectType = Literal["INSTITUTION", "FUND", "STRATEGY", "ACCOUNT"]


class PTLAccountSubjectCreate(BaseModel):
    """Create an internal PTL account subject from a canonical workspace account."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    workspace_account_id: str = Field(min_length=1, max_length=255)

RelationshipType = Literal[
    "INSTITUTION_MANAGES_FUND",
    "INSTITUTION_MANAGES_STRATEGY",
    "FUND_HAS_STRATEGY",
]


class PTLSubjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    subject_type: Literal["INSTITUTION", "FUND", "STRATEGY"]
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


OwnershipEntityType = Literal["LEGAL_ENTITY", "NATURAL_PERSON", "TRUST", "OTHER"]
OwnershipRelationshipType = Literal[
    "SHAREHOLDER_OF", "BENEFICIAL_OWNER_OF", "CONTROLS", "PARENT_OF",
    "VOTING_RIGHTS_HOLDER_OF", "NOMINEE_FOR", "TRUSTEE_OF",
    "SETTLOR_OF", "BENEFICIARY_OF",
]
OwnershipPercentageBasis = Literal[
    "SHARE_CAPITAL", "VOTING_RIGHTS", "PROFIT_OR_ECONOMIC_INTEREST", "OTHER", "NOT_STATED",
]
OwnershipEvidenceRole = Literal[
    "SUPPORTS_IDENTITY", "SUPPORTS_OWNERSHIP", "SUPPORTS_CONTROL",
    "SUPPORTS_EFFECTIVE_PERIOD", "OTHER",
]


class PTLOwnershipEntityInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entity_ref: UUID
    entity_type: OwnershipEntityType
    display_name: str = Field(min_length=1, max_length=200)
    legal_name: str | None = Field(default=None, max_length=256)
    jurisdiction: str | None = Field(default=None, max_length=120)
    registration_authority: str | None = Field(default=None, max_length=160)
    registration_reference: str | None = Field(default=None, max_length=160)
    notes: str | None = Field(default=None, max_length=1000)


class PTLOwnershipRelationshipInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    relationship_ref: UUID
    source_kind: Literal["ENTITY", "SUBJECT"]
    source_entity_ref: UUID | None = None
    target_kind: Literal["ENTITY", "SUBJECT"]
    target_entity_ref: UUID | None = None
    relationship_type: OwnershipRelationshipType
    ownership_nature: Literal["DIRECT", "INDIRECT", "NOT_APPLICABLE", "UNKNOWN"] = "UNKNOWN"
    percentage_basis: OwnershipPercentageBasis = "NOT_STATED"
    percentage: Decimal | None = Field(default=None, gt=0, le=100, max_digits=7, decimal_places=4)
    effective_from: date | None = None
    effective_to: date | None = None
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_target_and_period(self):
        if self.source_kind == "ENTITY" and self.source_entity_ref is None:
            raise ValueError("source_entity_ref is required when source_kind is ENTITY.")
        if self.source_kind == "SUBJECT" and self.source_entity_ref is not None:
            raise ValueError("source_entity_ref must be omitted when source_kind is SUBJECT.")
        if self.target_kind == "ENTITY" and self.target_entity_ref is None:
            raise ValueError("target_entity_ref is required when target_kind is ENTITY.")
        if self.target_kind == "SUBJECT" and self.target_entity_ref is not None:
            raise ValueError("target_entity_ref must be omitted when target_kind is SUBJECT.")
        source_ref = str(self.source_entity_ref) if self.source_kind == "ENTITY" else "PTL_SUBJECT"
        target_ref = str(self.target_entity_ref) if self.target_kind == "ENTITY" else "PTL_SUBJECT"
        if source_ref == target_ref:
            raise ValueError("An ownership relationship cannot refer an entity or subject to itself.")
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to cannot precede effective_from.")
        if self.percentage is not None and self.percentage_basis == "NOT_STATED":
            raise ValueError("percentage_basis is required when a percentage is provided.")
        return self


class PTLOwnershipEvidenceReferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    canonical_evidence_id: str = Field(min_length=1, max_length=255)
    evidence_version: int = Field(ge=1)
    evidence_hash: str = Field(pattern=r"^[A-Fa-f0-9]{64}$")
    evidentiary_role: OwnershipEvidenceRole


class PTLOwnershipStructureUpsert(BaseModel):
    """A manager-declared structure draft; not a verified ownership result."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_version: int = Field(ge=0)
    as_of_date: date
    entities: list[PTLOwnershipEntityInput] = Field(max_length=100)
    relationships: list[PTLOwnershipRelationshipInput] = Field(max_length=250)
    evidence_references: list[PTLOwnershipEvidenceReferenceInput] = Field(default_factory=list, max_length=100)
    declaration_notes: str | None = Field(default=None, max_length=2000)


class PTLOwnershipStructureSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_version: int = Field(ge=1)
    attestation_confirmed: Literal[True]
    declarant_capacity: str = Field(min_length=2, max_length=160)
    declaration_statement: str = Field(min_length=10, max_length=2000)


class PTLOwnershipStructureReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_version: int = Field(ge=1)
    decision: Literal["ACCEPTED", "CONFLICTED"]
    review_reason: str = Field(min_length=10, max_length=2000)


class PTLOwnershipStructureWithdraw(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=6, max_length=2000)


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
    recipient_identity_attested: bool = False
    recipient_attestation_reason: str | None = Field(default=None, min_length=6, max_length=2000)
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
        if self.recipient_reference is not None:
            if self.recipient_identity_attested is not True or not self.recipient_attestation_reason:
                raise ValueError("External recipient grants require an explicit approver identity attestation and reason.")
        elif self.recipient_identity_attested or self.recipient_attestation_reason is not None:
            raise ValueError("Internal-user grants cannot carry external recipient identity attestation fields.")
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
    evidence_source_type: Literal["EVIDENCE_REGISTRY", "DOCUMENTARY_EVIDENCE"]
    evidence_reference: str = Field(min_length=2, max_length=256, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,255}$")
    evidence_version: int = Field(ge=1)
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    documentary_identity_attested: bool = False
    reason: str = Field(min_length=1, max_length=2000)


class PTLRecipientRegistrationTransition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=1, max_length=2000)
