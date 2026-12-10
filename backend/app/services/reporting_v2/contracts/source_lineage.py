"""Immutable references to canonical sources; report payloads never copy evidence."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

_SHA256_RE = re.compile(r"^[a-fA-F0-9]{64}$")


class SourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    source_ref: str = Field(min_length=2, max_length=300)
    source_domain: str = Field(min_length=2, max_length=96)
    object_type: str = Field(min_length=2, max_length=96)
    source_version: str = Field(min_length=1, max_length=96)
    source_snapshot_ref: Optional[str] = Field(default=None, max_length=300)
    content_sha256: Optional[str] = None
    scope: Optional[str] = Field(default=None, max_length=500)
    relationship: str = Field(default="SUPPORTS", max_length=48)
    captured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("content_sha256")
    @classmethod
    def validate_sha256(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not _SHA256_RE.fullmatch(value):
            raise ValueError("content_sha256 must be a 64-character hexadecimal SHA-256")
        return value.lower() if value else None

    @field_validator("captured_at")
    @classmethod
    def require_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("captured_at must be timezone-aware")
        return value


class MethodReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    method_ref: str = Field(min_length=2, max_length=300)
    method_name: str = Field(min_length=2, max_length=200)
    method_version: str = Field(min_length=1, max_length=96)
    description: Optional[str] = Field(default=None, max_length=1000)


class SourceLineage(BaseModel):
    """The exact source snapshot and methods declared by a report composer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot_ref: str = Field(min_length=2, max_length=300)
    snapshot_sha256: Optional[str] = None
    captured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    sources: tuple[SourceReference, ...] = Field(default_factory=tuple, max_length=500)
    methods: tuple[MethodReference, ...] = Field(default_factory=tuple, max_length=100)
    scope_statement: Optional[str] = Field(default=None, max_length=1000)
    limitations: tuple[str, ...] = Field(default_factory=tuple, max_length=100)

    @field_validator("snapshot_sha256")
    @classmethod
    def validate_snapshot_hash(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not _SHA256_RE.fullmatch(value):
            raise ValueError("snapshot_sha256 must be a 64-character hexadecimal SHA-256")
        return value.lower() if value else None

    @field_validator("captured_at")
    @classmethod
    def require_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("captured_at must be timezone-aware")
        return value

    @field_validator("limitations")
    @classmethod
    def validate_limitations(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = tuple(value.strip() for value in values)
        if any(not value for value in cleaned):
            raise ValueError("limitations cannot contain blank values")
        return cleaned
