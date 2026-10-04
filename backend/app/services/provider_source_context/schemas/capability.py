from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..models.enums import AcquisitionEngine, CapabilityState


class CapabilityRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_key: str = Field(min_length=1, max_length=255)
    evidence_domain: str = Field(min_length=1, max_length=128)
    record_types: list[str] = Field(default_factory=list)
    fields: list[str] = Field(default_factory=list)
    acquisition_engines: list[AcquisitionEngine] = Field(default_factory=list)
    supported_operations: list[str] = Field(default_factory=list)
    historical_coverage: dict[str, Any] = Field(default_factory=dict)
    state: CapabilityState = CapabilityState.NOT_REQUESTED
    discovered_at: datetime | None = None
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    evidence_basis: str | None = None
    notes: str | None = None


__all__ = ["CapabilityRegistrationRequest"]
