from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.services.trust_model_v2.enums import ChangeSensitivity, LifecycleStage, PillarCode, TemporalStatus, TrustLayer, TrustState


class TrustPillarOut(BaseModel):
    number: int
    code: PillarCode
    name: str
    institutional_question: str
    primary_layer: TrustLayer
    representative_concerns: list[str]
    affected_layers: list[TrustLayer]
    continuous_signals: list[str]
    primary_owners: list[str]


class TrustLayerOut(BaseModel):
    code: TrustLayer
    question: str
    primary_output: str
    pillars: list[PillarCode]


class CanonicalTrustCatalogOut(BaseModel):
    model: str
    dimensions: dict[str, Any]
    layers: dict[str, TrustLayerOut]
    pillars: list[TrustPillarOut]


class StateTransitionIn(BaseModel):
    entity_type: str = Field(min_length=1)
    entity_id: str = Field(min_length=1)
    to_state: TrustState
    lifecycle_stage: LifecycleStage
    reason: str = Field(min_length=1)
    pillar: PillarCode | None = None
    affected_pillars: list[PillarCode] = Field(default_factory=list)
    affected_layers: list[TrustLayer] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    trigger_event_type: str | None = None
    actor: str = "system"


class StateTransitionOut(BaseModel):
    entity_type: str
    entity_id: str
    from_state: TrustState
    to_state: TrustState
    lifecycle_stage: LifecycleStage
    occurred_at: datetime
    reason: str
    trigger_event_type: str | None
    evidence_ids: list[str]
    affected_pillars: list[str]
    affected_layers: list[str]
    actor: str
    metadata: dict[str, Any] | None


class TemporalEvaluationIn(BaseModel):
    trust_state: TrustState
    issued_at: datetime | None = None
    evaluated_at: datetime | None = None
    expected_freshness_seconds: int | None = Field(default=None, ge=0)
    change_sensitivity: ChangeSensitivity = ChangeSensitivity.MEDIUM
    material_event_after_issue: bool = False
    revalidation_required: bool = False


class TemporalEvaluationOut(BaseModel):
    status: TemporalStatus
    historical_validity: bool
    current_validity: bool
    revalidation_required: bool
    reason: str | None
