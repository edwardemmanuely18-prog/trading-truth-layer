from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.reporting_v2.contracts.report_sections import ReportSection
from .report_section_content import validate_iis_narrative_section_lengths


class ReportGenerationRequest(BaseModel):
    """One idempotent request to create a report or governed successor version."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    mode: Literal["CREATE", "NEW_VERSION"]
    report_id: str | None = Field(default=None, min_length=3, max_length=200)
    generation_reason: str = Field(min_length=16, max_length=2000)
    idempotency_key: str = Field(min_length=8, max_length=256)
    contract: dict[str, Any]
    sections: tuple[ReportSection, ...] = Field(min_length=1, max_length=79)
    verification_base_url: str = Field(min_length=8, max_length=500)

    @model_validator(mode="after")
    def validate_mode_identity(self):
        if self.mode == "CREATE" and self.report_id is not None:
            raise ValueError("report_id must be omitted when mode is CREATE")
        if self.mode == "NEW_VERSION" and not self.report_id:
            raise ValueError("report_id is required when mode is NEW_VERSION")
        if len(self.idempotency_key.strip()) < 8:
            raise ValueError("idempotency_key must contain at least eight characters")
        audience = str(self.contract.get("audience") or "").strip().upper()
        if audience not in {"INTERNAL_REVIEWER", "MANAGEMENT"}:
            raise ValueError("IIS-08-04 generation is limited to INTERNAL_REVIEWER and MANAGEMENT until separate disclosure gates are approved")
        validate_iis_narrative_section_lengths(self.sections)
        return self

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "ReportGenerationRequest":
        return cls.model_validate(value)


class ReportGenerationRecoveryRequest(BaseModel):
    """Reason for recovering an already assembled immutable report document."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    recovery_reason: str = Field(min_length=16, max_length=1988)
    verification_base_url: str = Field(min_length=8, max_length=500)


__all__ = ["ReportGenerationRequest", "ReportGenerationRecoveryRequest"]
