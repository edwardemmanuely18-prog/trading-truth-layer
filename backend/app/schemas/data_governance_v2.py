"""Strict request contracts for Data Governance V2 registry and retention governance."""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ClassificationLevel = Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"]
SensitivityLevel = Literal["INTERNAL", "CONFIDENTIAL", "RESTRICTED"]
RetentionMode = Literal["FIXED_PERIOD", "INDEFINITE", "REVIEW_REQUIRED"]
RetentionStartEvent = Literal[
    "RECORD_CREATED", "RECORD_FINALIZED", "RELATIONSHIP_CLOSED", "CASE_CLOSED", "RECEIVED"
]
RetentionBasisType = Literal["LAW", "REGULATION", "CONTRACT", "INSTITUTIONAL_POLICY", "OPERATIONAL"]


class DataGovernanceClassificationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=0)
    classification_level: ClassificationLevel
    sensitivity_level: SensitivityLevel
    rationale: str = Field(min_length=5, max_length=1000)
    legal_basis_reference: str | None = Field(default=None, max_length=500)
    change_reason: str = Field(min_length=5, max_length=500)

    @field_validator("rationale", "change_reason", mode="before")
    @classmethod
    def normalize_required_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("legal_basis_reference", mode="before")
    @classmethod
    def normalize_optional_reference(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Legal basis reference must be text or null.")
        return value.strip() or None

    @model_validator(mode="after")
    def validate_nonblank(self):
        if len(self.rationale) < 5 or len(self.change_reason) < 5:
            raise ValueError("A substantive rationale and change reason are required.")
        return self


class RetentionPolicyDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_name: str = Field(min_length=2, max_length=160)
    policy_description: str | None = Field(default=None, max_length=2000)
    retention_mode: RetentionMode
    retention_period_days: int | None = Field(default=None, ge=1, le=36500)
    retention_start_event: RetentionStartEvent
    basis_type: RetentionBasisType
    basis_reference: str = Field(min_length=3, max_length=500)
    basis_description: str | None = Field(default=None, max_length=2000)
    effective_from: datetime | None = None
    change_reason: str = Field(min_length=5, max_length=500)

    @field_validator("policy_name", "basis_reference", "change_reason", mode="before")
    @classmethod
    def trim_required_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("effective_from")
    @classmethod
    def require_timezone_aware_effective_from(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Effective-from timestamps must include an explicit timezone offset.")
        return value

    @field_validator("policy_description", "basis_description", mode="before")
    @classmethod
    def trim_optional_text(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Optional descriptions must be strings or null.")
        return value.strip() or None

    @model_validator(mode="after")
    def validate_retention_mode(self):
        if self.retention_mode == "FIXED_PERIOD" and self.retention_period_days is None:
            raise ValueError("Fixed-period retention requires an explicit duration in days.")
        if self.retention_mode in {"INDEFINITE", "REVIEW_REQUIRED"} and self.retention_period_days is not None:
            raise ValueError("Indefinite and review-required policies must not specify a fixed duration.")
        if len(self.policy_name) < 2 or len(self.basis_reference) < 3 or len(self.change_reason) < 5:
            raise ValueError("Policy name, basis reference and change reason must be substantive.")
        return self


class RetentionPolicyCreate(RetentionPolicyDefinition):
    policy_key: str = Field(min_length=3, max_length=64)
    record_type_code: str = Field(min_length=3, max_length=64)

    @field_validator("policy_key", mode="before")
    @classmethod
    def normalize_policy_key(cls, value):
        if not isinstance(value, str):
            return value
        candidate = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,63}", candidate):
            raise ValueError("Policy key must use lowercase letters, numbers, dots, underscores or hyphens.")
        return candidate

    @field_validator("record_type_code", mode="before")
    @classmethod
    def normalize_record_type_code(cls, value):
        if not isinstance(value, str):
            return value
        candidate = value.strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", candidate):
            raise ValueError("Record type code is invalid.")
        return candidate


class RetentionPolicyVersionCreate(RetentionPolicyDefinition):
    expected_latest_version: int = Field(ge=1)


class RetentionPolicySubmissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_latest_version: int = Field(ge=1)
    submission_reason: str = Field(min_length=5, max_length=500)

    @field_validator("submission_reason", mode="before")
    @classmethod
    def normalize_submission_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class RetentionPolicyDecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_code: Literal["APPROVED", "REJECTED", "CHANGES_REQUESTED"]
    decision_reason: str = Field(min_length=5, max_length=1000)

    @field_validator("decision_reason", mode="before")
    @classmethod
    def normalize_decision_reason(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_decision_reason(self):
        if len(self.decision_reason) < 5:
            raise ValueError("A substantive independent decision reason is required.")
        return self


class RetentionPolicyActivationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_version_id: UUID
    activation_reason: str = Field(min_length=5, max_length=500)

    @field_validator("activation_reason", mode="before")
    @classmethod
    def normalize_activation_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class RetentionEvaluationRequest(BaseModel):
    """Bounded, explicitly invoked record-level retention evaluation."""
    model_config = ConfigDict(extra="forbid")

    page_size: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=100000)


