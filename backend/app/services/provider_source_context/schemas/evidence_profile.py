from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EvidenceProfileRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_family: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=1)
    source_format: str | None = None
    expected_fields: list[str] = Field(default_factory=list)
    native_identifiers: list[str] = Field(default_factory=list)
    schema_identity: str | None = None
    fingerprints: dict[str, Any] = Field(default_factory=dict)
    coverage_rules: dict[str, Any] = Field(default_factory=dict)
    acquisition_methods: list[str] = Field(default_factory=list)
    active: bool = True
    effective_from: datetime | None = None
    effective_to: datetime | None = None


__all__ = ["EvidenceProfileRegistrationRequest"]
