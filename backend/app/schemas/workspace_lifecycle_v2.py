from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

LifecycleRequestType = Literal["SUSPEND", "RESTORE", "QUARANTINE", "RELEASE_QUARANTINE", "DISPOSITION"]
LifecycleDecision = Literal["APPROVED", "REJECTED"]


class WorkspaceLifecycleRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_type: LifecycleRequestType
    expected_state_version: int = Field(ge=1)
    reason_code: str = Field(min_length=3, max_length=64, pattern=r"^[A-Z0-9_]+$")
    reason_text: str = Field(min_length=12, max_length=2000)
    idempotency_key: UUID
    security_alert_id: int | None = Field(default=None, ge=1)


class WorkspaceLifecycleAssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason_text: str = Field(default="Operational readiness assessment requested.", min_length=8, max_length=1000)


class WorkspaceLifecycleDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: LifecycleDecision
    reason_text: str = Field(min_length=12, max_length=2000)


class WorkspaceLifecycleExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason_text: str = Field(min_length=12, max_length=1000)
