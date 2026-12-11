from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DisclosureLayer = Literal["EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT", "DETAILED_WORKPAPERS"]
RecipientClass = Literal["INTERNAL_REVIEWER", "MANAGEMENT", "ALLOCATOR"]
RedactionReason = Literal[
    "PERSONAL_DATA", "ACCOUNT_IDENTIFIER", "CONFIDENTIAL_POSITION", "COUNTERPARTY_PROVIDER",
    "SENSITIVE_SOURCE_METADATA", "INTERNAL_HYPOTHESIS", "REMEDIATION_COMMENTARY", "RESTRICTED_FIELD", "OTHER",
]

class DisclosureRedactionRequest(BaseModel):
    """Additive RFC 6901 redaction against the final projection (never the source)."""
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    pointer: str = Field(min_length=2, max_length=512)
    reason_code: RedactionReason
    rationale: str = Field(min_length=8, max_length=500)

    @field_validator("pointer")
    @classmethod
    def validate_pointer(cls, value: str) -> str:
        if not value.startswith("/") or value == "/":
            raise ValueError("pointer must be a non-root RFC 6901 JSON Pointer")
        i = 0
        while i < len(value):
            if value[i] == "~":
                if i + 1 >= len(value) or value[i + 1] not in {"0", "1"}:
                    raise ValueError("pointer contains an invalid RFC 6901 escape")
                i += 2
            else:
                i += 1
        return value

class ReportDisclosureRequest(BaseModel):
    """Immutable audience projection request for an approved report version."""
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    disclosure_layer: DisclosureLayer
    recipient_class: RecipientClass
    rationale: str = Field(min_length=16, max_length=2000)
    idempotency_key: str = Field(min_length=8, max_length=256)
    section_ids: tuple[str, ...] | None = Field(default=None, max_length=80)
    additional_redactions: tuple[DisclosureRedactionRequest, ...] = Field(default=(), max_length=250)

    @field_validator("section_ids")
    @classmethod
    def validate_section_ids(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if value is None:
            return None
        cleaned = tuple(str(x).strip() for x in value)
        if not cleaned or any(not x or len(x) > 128 for x in cleaned):
            raise ValueError("section_ids must contain non-empty identifiers up to 128 characters")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("section_ids must be unique")
        return cleaned

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, value: str) -> str:
        value = value.strip()
        if not 8 <= len(value) <= 256:
            raise ValueError("idempotency_key must contain 8 to 256 characters")
        return value

    @model_validator(mode="after")
    def validate_audience_layer_pair(self):
        if self.disclosure_layer == "DETAILED_WORKPAPERS" and self.recipient_class != "INTERNAL_REVIEWER":
            raise ValueError("Detailed workpapers are restricted to INTERNAL_REVIEWER projections")
        return self

__all__ = ["DisclosureLayer", "RecipientClass", "RedactionReason", "DisclosureRedactionRequest", "ReportDisclosureRequest"]
