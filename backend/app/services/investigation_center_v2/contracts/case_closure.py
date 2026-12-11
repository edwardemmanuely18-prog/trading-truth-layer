from __future__ import annotations

import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ClosureDisposition = Literal["RESOLVED", "CLOSED_WITH_OUTSTANDING_ACTIONS", "REFERRED", "DEFERRED", "CANCELLED"]
Decision = Literal["APPROVE", "REJECT"]
ReopeningReason = Literal["MATERIAL_NEW_EVIDENCE", "CORRECTED_RECORDS", "CHANGED_SCOPE", "FAILED_ACTION", "OTHER_GOVERNED_TRIGGER"]

_CONTACT = re.compile(r"(?i)([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|https?://|mailto:)")


def _reason_text(value: str) -> str:
    if _CONTACT.search(value):
        raise ValueError("Rationale must not contain contact details or URLs")
    return value


class CaseClosureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    disposition: ClosureDisposition
    rationale: str = Field(min_length=24, max_length=4000)
    outstanding_action_treatment: Literal["NONE", "OWNED_WITH_DUE_DATES"] = "NONE"
    idempotency_key: str = Field(min_length=8, max_length=256)

    @field_validator("rationale")
    @classmethod
    def no_contact_data(cls, value):
        return _reason_text(value) if value is not None else value

    @model_validator(mode="after")
    def check_action_handling(self):
        if self.disposition == "CLOSED_WITH_OUTSTANDING_ACTIONS" and self.outstanding_action_treatment != "OWNED_WITH_DUE_DATES":
            raise ValueError("CLOSED_WITH_OUTSTANDING_ACTIONS requires OWNED_WITH_DUE_DATES treatment")
        if self.disposition != "CLOSED_WITH_OUTSTANDING_ACTIONS" and self.outstanding_action_treatment != "NONE":
            raise ValueError("Outstanding-action treatment is only valid for CLOSED_WITH_OUTSTANDING_ACTIONS")
        return self


class CaseClosureDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    decision: Decision
    rationale: str = Field(min_length=24, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=256)

    @field_validator("rationale")
    @classmethod
    def no_contact_data(cls, value):
        return _reason_text(value)


class ReopeningTriggerReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    source_domain: str = Field(min_length=2, max_length=64, pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    object_type: str = Field(min_length=2, max_length=64, pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    canonical_ref: str = Field(min_length=8, max_length=256)
    version_ref: str | None = Field(default=None, min_length=1, max_length=128)
    content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    relevance_statement: str = Field(min_length=16, max_length=1000)

    @field_validator("canonical_ref")
    @classmethod
    def opaque_ref_only(cls, value):
        if _CONTACT.search(value) or " " in value or "\\" in value:
            raise ValueError("Reopening source references must be opaque canonical identifiers")
        return value

    @field_validator("relevance_statement")
    @classmethod
    def no_contact_data(cls, value):
        return _reason_text(value)


class CaseReopeningRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    reason_code: ReopeningReason
    rationale: str = Field(min_length=24, max_length=4000)
    trigger_references: tuple[ReopeningTriggerReference, ...] = Field(min_length=1, max_length=50)
    idempotency_key: str = Field(min_length=8, max_length=256)

    @field_validator("rationale")
    @classmethod
    def no_contact_data(cls, value):
        return _reason_text(value)


class CaseReopeningDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    decision: Decision
    rationale: str = Field(min_length=24, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=256)

    @field_validator("rationale")
    @classmethod
    def no_contact_data(cls, value):
        return _reason_text(value)


__all__ = [
    "ClosureDisposition", "CaseClosureRequest", "CaseClosureDecision",
    "ReopeningTriggerReference", "CaseReopeningRequest", "CaseReopeningDecision",
]
