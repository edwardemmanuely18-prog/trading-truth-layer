from __future__ import annotations

from datetime import datetime
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.routes.claim_operations_v2 import (
    require_ucs_workspace_access,
)
from app.core.db import get_db
from app.models.user import User
from app.api.routes.claim_operations_v2 import get_current_user
from app.services.temporal_trust_v2 import TemporalTrustService, TemporalTrustError
from app.services.temporal_trust_v2.notifications import publish_temporal_revalidation_notification


router = APIRouter(tags=["Temporal Trust V2"])

_LOGGER = logging.getLogger(__name__)


def _publish_temporal_notification_best_effort(db, *, workspace_id: int, actor_user_id: int, result: Any) -> None:
    """Keep a notification failure from reversing a persisted temporal event."""
    try:
        published = publish_temporal_revalidation_notification(
            db, workspace_id=workspace_id, result=result, actor_user_id=actor_user_id,
        )
        if published is None:
            return
        db.commit()
        _LOGGER.info(
            "Temporal Trust notification processed: workspace_id=%s event_id=%s affected_versions=%s",
            int(workspace_id), str(result.event.event_id), published.affected_claim_version_count,
        )
    except Exception as exc:
        db.rollback()
        _LOGGER.warning(
            "Temporal Trust event persisted but Notifications V2 publication failed: "
            "workspace_id=%s event_id=%s error_type=%s",
            int(workspace_id), str(getattr(getattr(result, "event", None), "event_id", "unknown")), type(exc).__name__,
        )


class TemporalChangeEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_type: str = Field(..., min_length=2, max_length=128)
    source_type: str = Field(..., min_length=2, max_length=64)
    dependency_key: str = Field(..., min_length=2, max_length=512)
    materiality: str = Field(default="MATERIAL", min_length=3, max_length=32)
    effective_at: str | None = None
    source_reference: str | None = None
    before_state: dict[str, Any] = Field(default_factory=dict)
    after_state: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TemporalRevalidationCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor_id: str | None = None


@router.post(
    "/workspaces/{workspace_id}/temporal-trust/v2/events",
)
def record_temporal_change_event(
    workspace_id: int,
    payload: TemporalChangeEventRequest,
    current_user: User = Depends(get_current_user),
    _: Any = Depends(require_ucs_workspace_access),
    db=Depends(get_db),
):
    service = TemporalTrustService(db)
    try:
        result = service.record_event(
            workspace_id=workspace_id,
            event_type=payload.event_type,
            source_type=payload.source_type,
            dependency_key=payload.dependency_key,
            materiality=payload.materiality,
            effective_at=payload.effective_at,
            source_reference=payload.source_reference,
            actor_id=str(current_user.id),
            before_state=payload.before_state,
            after_state=payload.after_state,
            metadata=payload.metadata,
        )
    except TemporalTrustError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _publish_temporal_notification_best_effort(
        db, workspace_id=workspace_id, actor_user_id=current_user.id, result=result,
    )

    return {
        "event": {
            "event_id": result.event.event_id,
            "event_type": result.event.event_type,
            "source_type": result.event.source_type,
            "dependency_key": result.event.dependency_key,
            "materiality": result.event.materiality,
            "effective_at": result.event.effective_at,
            "observed_at": result.event.observed_at,
            "payload_hash": result.event.payload_hash,
        },
        "affected_claims": [
            {
                "request_id": item.request_id,
                "event_id": item.event_id,
                "claim_id": item.claim_id,
                "version_number": item.version_number,
                "scope": item.scope,
                "status": item.status,
                "reasons": list(item.reasons),
            }
            for item in result.affected_claims
        ],
        "materiality_requires_revalidation": result.materiality_requires_revalidation,
        "metadata": {
            "service_version": service.VERSION,
            "historical_state_preserved": True,
        },
    }


@router.get(
    "/workspaces/{workspace_id}/claims/{claim_id}/temporal-trust/v2",
)
def get_claim_temporal_trust(
    workspace_id: int,
    claim_id: int,
    version_number: int = Query(..., ge=1),
    _: Any = Depends(require_ucs_workspace_access),
    db=Depends(get_db),
):
    state = TemporalTrustService(db).get_claim_temporal_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    return {
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": version_number,
        "current_state": state.current_state,
        "revalidation_required": state.revalidation_required,
        "stale_since": state.stale_since,
        "last_event_id": state.last_event_id,
        "reasons": list(state.reasons),
        "open_requests": [
            {
                "request_id": item.request_id,
                "event_id": item.event_id,
                "scope": item.scope,
                "scope_key": item.scope_key,
                "status": item.status,
                "reasons": list(item.reasons),
                "created_at": item.created_at,
                "metadata": dict(item.metadata),
            }
            for item in state.open_requests
        ],
    }


@router.get(
    "/workspaces/{workspace_id}/temporal-trust/v2/revalidation-queue",
)
def get_revalidation_queue(
    workspace_id: int,
    limit: int = Query(default=100, ge=1, le=500),
    _: Any = Depends(require_ucs_workspace_access),
    db=Depends(get_db),
):
    requests = TemporalTrustService(db).list_open_revalidation_requests(
        workspace_id=workspace_id,
        limit=limit,
    )
    return {
        "workspace_id": workspace_id,
        "count": len(requests),
        "requests": [
            {
                "request_id": item.request_id,
                "event_id": item.event_id,
                "claim_id": item.claim_id,
                "version_number": item.version_number,
                "scope": item.scope,
                "scope_key": item.scope_key,
                "status": item.status,
                "reasons": list(item.reasons),
                "created_at": item.created_at,
                "metadata": dict(item.metadata),
            }
            for item in requests
        ],
    }


@router.post(
    "/workspaces/{workspace_id}/claims/{claim_id}/temporal-trust/v2/complete",
)
def complete_claim_revalidation(
    workspace_id: int,
    claim_id: int,
    version_number: int = Query(..., ge=1),
    payload: TemporalRevalidationCompletionRequest | None = None,
    current_user: User = Depends(get_current_user),
    _: Any = Depends(require_ucs_workspace_access),
    db=Depends(get_db),
):
    # The authenticated server identity is authoritative; caller-supplied
    # actor_id is ignored to prevent forged completion attribution.
    actor_id = str(current_user.id)
    try:
        state = TemporalTrustService(db).complete_revalidation(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            actor_id=actor_id,
        )
    except TemporalTrustError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": version_number,
        "current_state": state.current_state,
        "revalidation_required": state.revalidation_required,
        "stale_since": state.stale_since,
        "last_event_id": state.last_event_id,
        "reasons": list(state.reasons),
        "open_requests": [],
        "metadata": {
            "service_version": TemporalTrustService.VERSION,
            "historical_state_preserved": True,
            "completed_by": actor_id,
        },
    }
