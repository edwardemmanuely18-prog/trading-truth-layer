"""Workspace-scoped Event Intelligence V2 API."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_domain_access,
    require_v2_intelligence_access,
    require_v2_optional_mapped_entitlement,
)
from app.core.db import get_db
from app.services.event_intelligence_v2.service import (
    create_event_with_observation,
    create_identity_adjudication,
    create_relationship,
    get_event_detail,
    list_events,
    list_identity_adjudications,
    list_identity_candidates,
)

router = APIRouter(
    prefix="/workspaces/{workspace_id}/event-intelligence",
    tags=["Event Intelligence V2"],
)
_READ_DOMAIN = require_v2_domain_access("trust_intelligence", "read_only")
_WRITE_DOMAIN = require_v2_domain_access("trust_intelligence", "operating")
_MATERIAL_CHANGE_PAGE_ACCESS = require_v2_optional_mapped_entitlement(
    "feature.trust_intelligence.page.material_change.access",
    "subdomain",
    "trust_intelligence:material_change",
)


class EventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_type: str = Field(min_length=2, max_length=96)
    title: str = Field(min_length=1, max_length=512)
    description: str | None = Field(default=None, max_length=4000)
    occurrence_status: Literal["OBSERVED", "REPORTED", "ASSERTED", "INFERRED", "UNRESOLVED"] = "OBSERVED"
    identity_state: Literal["RESOLVED", "CANDIDATE", "DISPUTED"] = "RESOLVED"
    source_owner_domain: str = Field(min_length=2, max_length=96)
    source_object_type: str = Field(min_length=2, max_length=64)
    source_canonical_id: str = Field(min_length=1, max_length=512)
    source_event_id: str = Field(min_length=1, max_length=512)
    source_version: str | None = Field(default=None, max_length=256)
    source_snapshot_id: str | None = Field(default=None, max_length=256)
    time_precision: Literal["INSTANT", "DATE_ONLY", "INTERVAL", "UNKNOWN"] = "UNKNOWN"
    occurred_at: datetime | None = None
    occurrence_date: date | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    source_timezone: str | None = Field(default=None, max_length=128)
    epistemic_status: Literal[
        "OBSERVED_IN_SOURCE", "REPORTED_BY_SOURCE", "CORROBORATED",
        "CONFLICTED", "NOT_ESTABLISHED",
    ] = "OBSERVED_IN_SOURCE"
    observation_time_precision: Literal["INSTANT", "DATE_ONLY", "INTERVAL", "UNKNOWN"] | None = None
    source_event_time: datetime | None = None
    source_event_date: date | None = None
    source_period_start: datetime | None = None
    source_period_end: datetime | None = None
    source_published_at: datetime | None = None
    source_available_at: datetime | None = None
    source_observed_at: datetime | None = None
    source_vintage: str | None = Field(default=None, max_length=256)
    source_vintage_date: date | None = None
    acquired_at: datetime | None = None
    ingested_at: datetime | None = None
    source_hash: str | None = Field(default=None, min_length=64, max_length=64)
    limitations: list[str] = Field(default_factory=list)


class RelationshipCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    relationship_type: Literal[
        "INVOLVES_SUBJECT", "AFFECTS_SUBJECT", "CLAIM_ASSERTS_EVENT",
        "CLAIM_REFERENCES_EVENT", "CLASSIFIED_UNDER_PILLAR",
        "SUPPORTED_BY_EVIDENCE", "CONTRADICTED_BY_EVIDENCE",
        "CORROBORATED_BY_EVIDENCE", "EXAMINED_BY_IIS_CASE",
        "CONTEXTUALIZED_BY_MARKET", "RELATED_TO_EVENT",
    ]
    target_owner_domain: str = Field(min_length=2, max_length=96)
    target_object_type: str = Field(min_length=2, max_length=64)
    target_canonical_id: str = Field(min_length=1, max_length=512)
    target_version: str | None = Field(default=None, max_length=256)
    target_snapshot_id: str | None = Field(default=None, max_length=256)
    related_event_id: UUID | None = None
    relationship_state: Literal["ACTIVE", "ENDED", "REVOKED", "SUPERSEDED"] = "ACTIVE"
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    basis: Literal[
        "EXACT_CANONICAL_REFERENCE", "EXACT_CLAIM_SCOPE",
        "EXACT_SOURCE_LINEAGE", "GOVERNED_ADJUDICATION",
        "HUMAN_REVIEW", "SOURCE_REPORTED_LINK",
    ]
    source_owner_domain: str | None = Field(default=None, max_length=96)
    source_object_type: str | None = Field(default=None, max_length=64)
    source_canonical_id: str | None = Field(default=None, max_length=512)
    source_version: str | None = Field(default=None, max_length=256)
    source_snapshot_id: str | None = Field(default=None, max_length=256)
    supersedes_relationship_id: UUID | None = None
    limitations: list[str] = Field(default_factory=list)


class IdentityAdjudicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left_event_id: UUID
    right_event_id: UUID
    decision: Literal["SAME_OCCURRENCE", "DISTINCT_OCCURRENCES", "UNRESOLVED"]
    decision_state: Literal["PROPOSED", "APPROVED", "REJECTED", "REVOKED"] = "PROPOSED"
    canonical_event_id: UUID | None = None
    basis: Literal[
        "SOURCE_CROSSWALK", "AUTHORITATIVE_REFERENCE",
        "HUMAN_REVIEW", "INDEPENDENT_CORROBORATION",
    ]
    rationale: str = Field(min_length=12, max_length=4000)
    supersedes_adjudication_id: UUID | None = None


def _authorized_read(
    access: V2WorkspaceAuthorization = Depends(_READ_DOMAIN),
    _intelligence: V2WorkspaceAuthorization = Depends(require_v2_intelligence_access),
    _advanced: V2WorkspaceAuthorization = Depends(_MATERIAL_CHANGE_PAGE_ACCESS),
) -> V2WorkspaceAuthorization:
    return access


def _authorized_write(
    access: V2WorkspaceAuthorization = Depends(_WRITE_DOMAIN),
    _intelligence: V2WorkspaceAuthorization = Depends(require_v2_intelligence_access),
    _advanced: V2WorkspaceAuthorization = Depends(_MATERIAL_CHANGE_PAGE_ACCESS),
) -> V2WorkspaceAuthorization:
    return access


def _authenticated_adjudicator_reference(
    access: V2WorkspaceAuthorization,
) -> dict[str, str]:
    """Build the audit actor reference from the authenticated V2 principal."""
    principal = access.context.principal
    principal_kind = getattr(principal.kind, "value", principal.kind)
    if str(principal_kind).upper() != "INTERNAL_USER":
        raise HTTPException(
            status_code=403,
            detail={
                "code": "human_adjudicator_required",
                "message": "Final identity adjudications require an authenticated internal reviewer.",
            },
        )
    return {
        "adjudicator_owner_domain": "AUTHORIZATION_V2",
        "adjudicator_object_type": str(principal_kind).upper(),
        "adjudicator_canonical_id": str(principal.principal_id),
    }


def _raise_conflict(db: Session, exc: IntegrityError) -> None:
    db.rollback()
    raise HTTPException(
        status_code=409,
        detail={
            "code": "event_intelligence_integrity_conflict",
            "message": "The requested record conflicts with an existing immutable Event Intelligence record.",
        },
    ) from exc


def _raise_validation(exc: ValueError) -> None:
    raise HTTPException(
        status_code=422,
        detail={"code": "event_intelligence_validation_error", "message": str(exc)},
    ) from exc


@router.get("/events")
def read_events(
    workspace_id: int,
    event_type: str | None = Query(default=None, min_length=2, max_length=96),
    identity_state: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    access: V2WorkspaceAuthorization = Depends(_authorized_read),
    db: Session = Depends(get_db),
):
    try:
        return {
            "workspace_id": int(access.workspace_id),
            "items": list_events(
                db, workspace_id=workspace_id, event_type=event_type,
                identity_state=identity_state, limit=limit,
            ),
        }
    except ValueError as exc:
        _raise_validation(exc)


@router.post("/events", status_code=201)
def ingest_source_event(
    workspace_id: int,
    payload: EventCreate,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=256),
    access: V2WorkspaceAuthorization = Depends(_authorized_write),
    db: Session = Depends(get_db),
):
    try:
        result = create_event_with_observation(
            db, workspace_id=workspace_id, payload=payload.model_dump(),
            idempotency_key=idempotency_key,
        )
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        _raise_validation(exc)
    except IntegrityError as exc:
        _raise_conflict(db, exc)


@router.get("/events/{event_id}")
def read_event(
    workspace_id: int,
    event_id: UUID,
    access: V2WorkspaceAuthorization = Depends(_authorized_read),
    db: Session = Depends(get_db),
):
    result = get_event_detail(db, workspace_id=workspace_id, event_id=event_id)
    if result is None:
        raise HTTPException(status_code=404, detail={"code": "event_not_found"})
    return result


@router.post("/events/{event_id}/relationships", status_code=201)
def append_event_relationship(
    workspace_id: int,
    event_id: UUID,
    payload: RelationshipCreate,
    access: V2WorkspaceAuthorization = Depends(_authorized_write),
    db: Session = Depends(get_db),
):
    try:
        result = create_relationship(
            db, workspace_id=workspace_id, event_id=event_id,
            payload=payload.model_dump(),
        )
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        _raise_validation(exc)
    except IntegrityError as exc:
        _raise_conflict(db, exc)



@router.get("/identity-candidates")
def read_identity_candidates(
    workspace_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    access: V2WorkspaceAuthorization = Depends(_authorized_read),
    db: Session = Depends(get_db),
):
    try:
        return {
            "workspace_id": int(access.workspace_id),
            "items": list_identity_candidates(
                db,
                workspace_id=workspace_id,
                limit=limit,
            ),
        }
    except ValueError as exc:
        _raise_validation(exc)


@router.get("/identity-adjudications")
def read_identity_adjudications(
    workspace_id: int,
    decision_state: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    access: V2WorkspaceAuthorization = Depends(_authorized_read),
    db: Session = Depends(get_db),
):
    try:
        return {
            "workspace_id": int(access.workspace_id),
            "items": list_identity_adjudications(
                db,
                workspace_id=workspace_id,
                decision_state=decision_state,
                limit=limit,
            ),
        }
    except ValueError as exc:
        _raise_validation(exc)


@router.post("/identity-adjudications", status_code=201)
def append_identity_adjudication(
    workspace_id: int,
    payload: IdentityAdjudicationCreate,
    access: V2WorkspaceAuthorization = Depends(_authorized_write),
    db: Session = Depends(get_db),
):
    try:
        decision_payload = payload.model_dump()
        adjudicator_reference = (
            None
            if decision_payload["decision_state"] == "PROPOSED"
            else _authenticated_adjudicator_reference(access)
        )
        result = create_identity_adjudication(
            db,
            workspace_id=workspace_id,
            payload=decision_payload,
            adjudicator_reference=adjudicator_reference,
        )
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        _raise_validation(exc)
    except IntegrityError as exc:
        _raise_conflict(db, exc)
