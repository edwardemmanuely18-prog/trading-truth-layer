from __future__ import annotations
from datetime import datetime, timezone
from typing import Literal
import re
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RecipientType = Literal["INTERNAL_USER", "MANAGEMENT_REPRESENTATIVE", "ALLOCATOR", "AUTHORIZED_EXTERNAL", "REGULATOR", "INDEPENDENT_AUDITOR", "PTL_PUBLICATION_AUTHORITY"]
DeliveryChannel = Literal["INTERNAL_PORTAL", "SECURE_EXTERNAL_ADAPTER", "PTL_PUBLICATION_HANDOFF"]
PurposeCode = Literal["INTERNAL_OVERSIGHT", "MANAGEMENT_RESPONSE", "ALLOCATOR_DUE_DILIGENCE", "REGULATORY_REQUEST", "INDEPENDENT_AUDIT", "LEGAL_PROCESS", "PUBLICATION_REVIEW"]
ApprovalDecision = Literal["APPROVE", "REJECT"]
HandoffResult = Literal["ACKNOWLEDGED", "ACCEPTED", "REJECTED"]

_FORBIDDEN_REF = re.compile(r"(?i)(@|https?://|mailto:|\\|\s)")
_CONTACT_VALUE = re.compile(r"(?i)([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|https?://|mailto:)")
def _no_contact_values(value: str) -> str:
    if _CONTACT_VALUE.search(value):
        raise ValueError("Distribution purpose and rationale fields must not contain contact details or URLs")
    return value
_EXTERNAL_RECIPIENTS = {"ALLOCATOR", "AUTHORIZED_EXTERNAL", "REGULATOR", "INDEPENDENT_AUDITOR"}
_EXTERNAL_CHANNELS = {"SECURE_EXTERNAL_ADAPTER", "PTL_PUBLICATION_HANDOFF"}

class ReportDistributionRequest(BaseModel):
    """One-time controlled distribution authorization request; no contact details."""
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    recipient_type: RecipientType
    recipient_ref: str = Field(min_length=8, max_length=256)
    recipient_organization_ref: str | None = Field(default=None, min_length=8, max_length=256)
    recipient_registry_ref: str | None = Field(default=None, min_length=8, max_length=256)
    purpose_code: PurposeCode
    purpose_statement: str = Field(min_length=16, max_length=2000)
    delivery_channel: DeliveryChannel
    expires_at: datetime
    rationale: str = Field(min_length=16, max_length=2000)
    idempotency_key: str = Field(min_length=8, max_length=256)

    @field_validator("recipient_ref", "recipient_organization_ref", "recipient_registry_ref")
    @classmethod
    def opaque_reference_only(cls, value):
        if value is not None and (_FORBIDDEN_REF.search(value) or value.lower() in {"unknown", "none", "null"}):
            raise ValueError("Recipient references must be opaque identifiers; names, contact values and URLs are prohibited")
        return value

    @field_validator("purpose_statement", "rationale")
    @classmethod
    def purpose_text_has_no_contact_values(cls, value):
        return _no_contact_values(value)

    @field_validator("expires_at")
    @classmethod
    def timezone_required(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must include a timezone")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def validate_channel_and_recipient(self):
        rt, ch, pc = self.recipient_type, self.delivery_channel, self.purpose_code
        if ch == "INTERNAL_PORTAL" and rt not in {"INTERNAL_USER", "MANAGEMENT_REPRESENTATIVE"}:
            raise ValueError("INTERNAL_PORTAL accepts only an internal user or management representative")
        if ch == "SECURE_EXTERNAL_ADAPTER" and rt not in _EXTERNAL_RECIPIENTS:
            raise ValueError("SECURE_EXTERNAL_ADAPTER requires a registered external recipient class")
        if ch == "PTL_PUBLICATION_HANDOFF" and rt != "PTL_PUBLICATION_AUTHORITY":
            raise ValueError("PTL hand-off must target PTL_PUBLICATION_AUTHORITY")
        if ch in _EXTERNAL_CHANNELS:
            if not self.recipient_organization_ref or not self.recipient_registry_ref:
                raise ValueError("External/PTL hand-off requires organization and canonical recipient registry references")
        if pc == "PUBLICATION_REVIEW" and ch != "PTL_PUBLICATION_HANDOFF":
            raise ValueError("PUBLICATION_REVIEW purpose is reserved for the PTL publication hand-off")
        if ch == "PTL_PUBLICATION_HANDOFF" and pc != "PUBLICATION_REVIEW":
            raise ValueError("PTL hand-off requires PUBLICATION_REVIEW purpose")
        if rt == "ALLOCATOR" and pc not in {"ALLOCATOR_DUE_DILIGENCE", "LEGAL_PROCESS"}:
            raise ValueError("Allocator recipient requires allocator due diligence or legal process purpose")
        if rt == "REGULATOR" and pc not in {"REGULATORY_REQUEST", "LEGAL_PROCESS"}:
            raise ValueError("Regulator recipient requires regulatory request or legal process purpose")
        if rt == "INDEPENDENT_AUDITOR" and pc not in {"INDEPENDENT_AUDIT", "LEGAL_PROCESS"}:
            raise ValueError("Independent auditor recipient requires independent audit or legal process purpose")
        if rt == "AUTHORIZED_EXTERNAL" and pc not in {"ALLOCATOR_DUE_DILIGENCE", "REGULATORY_REQUEST", "INDEPENDENT_AUDIT", "LEGAL_PROCESS"}:
            raise ValueError("Authorized external recipient requires a specifically governed institutional purpose")
        return self

class ReportDistributionApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    decision: ApprovalDecision
    rationale: str = Field(min_length=16, max_length=2000)
    recipient_identity_confirmed: bool = False
    purpose_scope_confirmed: bool = False
    projection_integrity_confirmed: bool = False
    idempotency_key: str = Field(min_length=8, max_length=256)

    @field_validator("rationale")
    @classmethod
    def approval_rationale_has_no_contact_values(cls, value):
        return _no_contact_values(value)

    @model_validator(mode="after")
    def approval_attestations(self):
        if self.decision == "APPROVE" and not all((self.recipient_identity_confirmed, self.purpose_scope_confirmed, self.projection_integrity_confirmed)):
            raise ValueError("Approval requires explicit recipient identity, purpose scope and projection integrity attestations")
        return self

class ReportDistributionHandoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    result: HandoffResult
    receipt_ref: str = Field(min_length=8, max_length=256)
    adapter_ref: str | None = Field(default=None, min_length=8, max_length=256)
    receipt_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    ptl_intake_ref: str | None = Field(default=None, min_length=8, max_length=256)
    rationale: str = Field(min_length=16, max_length=2000)
    idempotency_key: str = Field(min_length=8, max_length=256)

    @field_validator("rationale")
    @classmethod
    def handoff_rationale_has_no_contact_values(cls, value):
        return _no_contact_values(value)

    @field_validator("receipt_ref", "adapter_ref", "ptl_intake_ref")
    @classmethod
    def opaque_reference_only(cls, value):
        if value is not None and (_FORBIDDEN_REF.search(value) or value.lower() in {"unknown", "none", "null"}):
            raise ValueError("Handoff values must be opaque receipt references; contact data and URLs are prohibited")
        return value

class ReportDistributionRevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    rationale: str = Field(min_length=16, max_length=2000)
    idempotency_key: str = Field(min_length=8, max_length=256)

    @field_validator("rationale")
    @classmethod
    def revoke_rationale_has_no_contact_values(cls, value):
        return _no_contact_values(value)

__all__ = ["RecipientType", "DeliveryChannel", "PurposeCode", "ReportDistributionRequest", "ReportDistributionApprovalRequest", "ReportDistributionHandoffRequest", "ReportDistributionRevokeRequest"]
