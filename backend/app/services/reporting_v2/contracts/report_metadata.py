"""Portable metadata contracts shared by every TTL V2 report producer."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ReportClassification(str, Enum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    CONFIDENTIAL = "CONFIDENTIAL"
    RESTRICTED = "RESTRICTED"


class ReportAudience(str, Enum):
    INTERNAL_REVIEWER = "INTERNAL_REVIEWER"
    MANAGEMENT = "MANAGEMENT"
    ALLOCATOR = "ALLOCATOR"
    AUTHORIZED_EXTERNAL = "AUTHORIZED_EXTERNAL"
    PUBLIC = "PUBLIC"


class ReportMetadata(BaseModel):
    """Identity and descriptive metadata; this is not a publication approval."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    report_id: str = Field(min_length=3, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
    report_type: str = Field(min_length=2, max_length=96)
    domain: str = Field(min_length=2, max_length=96)
    title: str = Field(min_length=3, max_length=300)
    subtitle: Optional[str] = Field(default=None, max_length=500)
    version: str = Field(default="1.0.0", min_length=1, max_length=32, pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9._+-]{0,30}[A-Za-z0-9])?$")
    issuer: Optional[str] = Field(default=None, max_length=200)
    subject: Optional[str] = Field(default=None, max_length=300)
    workspace_ref: Optional[str] = Field(default=None, max_length=160)
    generated_by: Optional[str] = Field(default=None, max_length=160)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    effective_at: Optional[datetime] = None
    classification: ReportClassification = ReportClassification.INTERNAL
    intended_audience: ReportAudience = ReportAudience.INTERNAL_REVIEWER
    purpose: Optional[str] = Field(default=None, max_length=500)
    confidentiality_label: Optional[str] = Field(default=None, max_length=120)
    tags: tuple[str, ...] = Field(default_factory=tuple, max_length=32)


    @field_validator("report_id")
    @classmethod
    def reject_reserved_filesystem_names(cls, value: str) -> str:
        reserved = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
        if value.split(".", 1)[0].upper() in reserved:
            raise ValueError("report_id cannot be a reserved filesystem name")
        return value

    @field_validator("created_at", "effective_at")
    @classmethod
    def require_timezone_aware(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("timestamps must be timezone-aware")
        return value

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = tuple(value.strip() for value in values)
        if any(not value for value in cleaned):
            raise ValueError("tags cannot contain blank values")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("tags must be unique")
        return cleaned
