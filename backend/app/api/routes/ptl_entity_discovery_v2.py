"""Workspace-scoped PTL Fund/Strategy discovery API (B2).

The endpoints operate only against canonical Evidence Registry records already
registered for the IEC institution linked to the selected PTL Institution.
They do not perform acquisition, alter IEC grants, create canonical subjects,
or create accepted PTL relationships.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability_and_optional_entitlement,
    require_v2_optional_mapped_entitlement,
)
from app.api.route_policy_dependencies import require_route_policy
from app.core.db import get_db
from app.services.public_trust_layer_v2.services.entity_discovery_worker import submit_entity_discovery_run
from app.services.authorization_v2.capabilities import EVIDENCE_ACQUISITION_READ
from app.services.entitlements_v2.resource_mappings import PTL_ENTITLEMENT_RESOURCE_MAPPINGS
from app.services.public_trust_layer_v2.services.entity_discovery_service import (
    PTLEntityDiscoveryConflict,
    PTLEntityDiscoveryNotFound,
    PTLEntityDiscoveryValidationError,
    PTLEntityDiscoveryUnavailable,
    get_discovery_candidate,
    get_discovery_run,
    list_discovery_candidates,
    list_discovery_runs,
    prepare_discovery_run_dispatch,
    queue_discovery_run,
)
from app.services.public_trust_layer_v2.services.entity_discovery_reconciliation_service import (
    list_candidate_decisions,
    submit_candidate_decision,
)

router = APIRouter(
    prefix="/workspaces/{workspace_id}/public-trust-layer",
    tags=["Public Trust Layer Entity Discovery"],
)

_PTL_PROFILE_PAGE = require_v2_optional_mapped_entitlement(
    "feature.public_trust.page.fund_institution_strategy_profile.access",
    *PTL_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.public_trust.page.fund_institution_strategy_profile.access"
    ],
)
_PTL_IEC_PROFILE_READ = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_READ,
    "feature.evidence.acquisition.institutional_connectivity.access",
)


class EntityDiscoveryRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_registry_records: int = Field(default=500, ge=1, le=2500)
    after_registered_at: datetime | None = None
    after_evidence_id: str | None = Field(default=None, max_length=255)
    discovery_run_id: UUID | None = None

    @model_validator(mode="after")
    def validate_cursor_pair(self) -> "EntityDiscoveryRunCreate":
        if (self.after_registered_at is None) != (self.after_evidence_id is None):
            raise ValueError("after_registered_at and after_evidence_id must be supplied together")
        if self.after_registered_at is not None and self.after_registered_at.tzinfo is None:
            raise ValueError("after_registered_at must include a timezone")
        if self.discovery_run_id is not None and (
            self.after_registered_at is not None or self.after_evidence_id is not None
        ):
            raise ValueError("A discovery_run_id dispatch cannot include a new scan cursor")
        return self


def _raise_discovery_error(exc: Exception) -> None:
    if isinstance(exc, PTLEntityDiscoveryNotFound):
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_entity_discovery_resource_not_found", "message": str(exc)},
        ) from exc
    if isinstance(exc, PTLEntityDiscoveryConflict):
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_entity_discovery_conflict", "message": str(exc)},
        ) from exc
    if isinstance(exc, PTLEntityDiscoveryValidationError):
        raise HTTPException(
            status_code=422,
            detail={"code": "ptl_entity_discovery_validation_error", "message": str(exc)},
        ) from exc
    if isinstance(exc, (PTLEntityDiscoveryUnavailable, SQLAlchemyError)):
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_entity_discovery_source_unavailable", "message": "The Registry discovery service is temporarily unavailable."},
        ) from exc
    raise exc


@router.post("/subjects/{subject_id}/entity-discovery-runs", status_code=201)
def post_ptl_entity_discovery_run(
    workspace_id: int,
    subject_id: UUID,
    payload: EntityDiscoveryRunCreate,
    response: Response,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("ptl.entity_discovery.runs.create")
    ),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
    iec_access: V2WorkspaceAuthorization = Depends(_PTL_IEC_PROFILE_READ),
):
    """Persist a bounded scan or dispatch an existing run through the same guarded route."""
    try:
        if payload.discovery_run_id is not None:
            response.status_code = 200
            run = prepare_discovery_run_dispatch(
                db,
                workspace_id=workspace_id,
                institution_subject_id=subject_id,
                discovery_run_id=payload.discovery_run_id,
            )
            discovery_run_id = payload.discovery_run_id
        else:
            run = queue_discovery_run(
                db,
                workspace_id=workspace_id,
                institution_subject_id=subject_id,
                actor_user_id=access.user_id,
                max_registry_records=payload.max_registry_records,
                after_registered_at=payload.after_registered_at,
                after_evidence_id=payload.after_evidence_id,
            )
            discovery_run_id = UUID(run["discovery_run_id"])

        # The worker receives only immutable scalar IDs and opens its own
        # workspace-scoped Session. Submission failure leaves the run QUEUED.
        submit_entity_discovery_run(
            workspace_id=workspace_id,
            institution_subject_id=subject_id,
            discovery_run_id=discovery_run_id,
            actor_user_id=access.user_id,
        )
        return run
    except (PTLEntityDiscoveryNotFound, PTLEntityDiscoveryConflict, PTLEntityDiscoveryValidationError, PTLEntityDiscoveryUnavailable, SQLAlchemyError) as exc:
        _raise_discovery_error(exc)


@router.get("/subjects/{subject_id}/entity-discovery-runs")
def get_ptl_entity_discovery_runs(
    workspace_id: int,
    subject_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("ptl.entity_discovery.runs.list")
    ),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
    iec_access: V2WorkspaceAuthorization = Depends(_PTL_IEC_PROFILE_READ),
):
    try:
        return list_discovery_runs(
            db,
            workspace_id=workspace_id,
            institution_subject_id=subject_id,
            page=page,
            page_size=page_size,
        )
    except (PTLEntityDiscoveryNotFound, PTLEntityDiscoveryUnavailable, SQLAlchemyError) as exc:
        _raise_discovery_error(exc)


@router.get("/subjects/{subject_id}/entity-discovery-runs/{discovery_run_id}")
def get_ptl_entity_discovery_run(
    workspace_id: int,
    subject_id: UUID,
    discovery_run_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("ptl.entity_discovery.runs.read")
    ),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
    iec_access: V2WorkspaceAuthorization = Depends(_PTL_IEC_PROFILE_READ),
):
    try:
        return get_discovery_run(
            db,
            workspace_id=workspace_id,
            institution_subject_id=subject_id,
            discovery_run_id=discovery_run_id,
        )
    except (PTLEntityDiscoveryNotFound, PTLEntityDiscoveryUnavailable, SQLAlchemyError) as exc:
        _raise_discovery_error(exc)


@router.get("/subjects/{subject_id}/entity-discovery-candidates")
def get_ptl_entity_discovery_candidates(
    workspace_id: int,
    subject_id: UUID,
    entity_kind: Literal["FUND", "STRATEGY"] | None = Query(default=None),
    candidate_status: Literal[
        "DISCOVERED", "NEEDS_REVIEW", "IDENTITY_CONFLICT", "MATCH_PROPOSED", "LINKED", "REJECTED", "SUPERSEDED"
    ] | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("ptl.entity_discovery.candidates.list")
    ),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
    iec_access: V2WorkspaceAuthorization = Depends(_PTL_IEC_PROFILE_READ),
):
    try:
        return list_discovery_candidates(
            db,
            workspace_id=workspace_id,
            institution_subject_id=subject_id,
            page=page,
            page_size=page_size,
            entity_kind=entity_kind,
            candidate_status=candidate_status,
            search=search,
        )
    except (PTLEntityDiscoveryNotFound, PTLEntityDiscoveryUnavailable, SQLAlchemyError) as exc:
        _raise_discovery_error(exc)


@router.get("/subjects/{subject_id}/entity-discovery-candidates/{candidate_id}")
def get_ptl_entity_discovery_candidate(
    workspace_id: int,
    subject_id: UUID,
    candidate_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("ptl.entity_discovery.candidates.read")
    ),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
    iec_access: V2WorkspaceAuthorization = Depends(_PTL_IEC_PROFILE_READ),
):
    try:
        return get_discovery_candidate(
            db,
            workspace_id=workspace_id,
            institution_subject_id=subject_id,
            candidate_id=candidate_id,
        )
    except (PTLEntityDiscoveryNotFound, PTLEntityDiscoveryUnavailable, SQLAlchemyError) as exc:
        _raise_discovery_error(exc)

class EntityDiscoveryDecisionCreate(BaseModel):
    """One explicit B3.1 identity decision; actor identity is server-derived."""

    model_config = ConfigDict(extra="forbid")

    decision_id: UUID
    expected_candidate_version: int = Field(ge=1)
    decision_type: Literal[
        "LINK_EXISTING_SUBJECT",
        "PROPOSE_SUBJECT_CREATION",
        "REJECT_CANDIDATE",
        "CONFIRM_SOURCE_IDENTIFIER",
        "REJECT_SOURCE_IDENTIFIER",
        "REQUEST_CANDIDATE_MERGE",
    ]
    rationale: str = Field(min_length=3, max_length=2000)
    target_subject_id: UUID | None = None
    target_candidate_id: UUID | None = None
    expected_target_candidate_version: int | None = Field(default=None, ge=1)
    source_identifier_id: UUID | None = None
    evidence_observation_id: UUID | None = None
    decision_context_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_decision_references(self) -> "EntityDiscoveryDecisionCreate":
        decision_type = self.decision_type
        if decision_type == "LINK_EXISTING_SUBJECT" and self.target_subject_id is None:
            raise ValueError("LINK_EXISTING_SUBJECT requires target_subject_id")
        if decision_type != "LINK_EXISTING_SUBJECT" and self.target_subject_id is not None:
            raise ValueError("target_subject_id is valid only for LINK_EXISTING_SUBJECT")
        if decision_type == "REQUEST_CANDIDATE_MERGE":
            if self.target_candidate_id is None or self.expected_target_candidate_version is None:
                raise ValueError("REQUEST_CANDIDATE_MERGE requires target_candidate_id and expected_target_candidate_version")
        elif self.target_candidate_id is not None or self.expected_target_candidate_version is not None:
            raise ValueError("target_candidate_id and expected_target_candidate_version are valid only for REQUEST_CANDIDATE_MERGE")
        if decision_type in {"CONFIRM_SOURCE_IDENTIFIER", "REJECT_SOURCE_IDENTIFIER"}:
            if self.source_identifier_id is None:
                raise ValueError(f"{decision_type} requires source_identifier_id")
        elif self.source_identifier_id is not None:
            raise ValueError("source_identifier_id is valid only for source-identifier decisions")
        return self


def _raise_reconciliation_error(exc: Exception) -> None:
    if isinstance(exc, PTLEntityDiscoveryNotFound):
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_entity_discovery_resource_not_found", "message": str(exc)},
        ) from exc
    if isinstance(exc, PTLEntityDiscoveryConflict):
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_entity_discovery_conflict", "message": str(exc)},
        ) from exc
    if isinstance(exc, PTLEntityDiscoveryValidationError):
        raise HTTPException(
            status_code=422,
            detail={"code": "ptl_entity_discovery_validation_error", "message": str(exc)},
        ) from exc
    if isinstance(exc, (PTLEntityDiscoveryUnavailable, SQLAlchemyError)):
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_entity_discovery_source_unavailable", "message": "The PTL reconciliation service is temporarily unavailable."},
        ) from exc
    raise exc


@router.get("/subjects/{subject_id}/entity-discovery-candidates/{candidate_id}/decisions")
def get_ptl_entity_discovery_candidate_decisions(
    workspace_id: int,
    subject_id: UUID,
    candidate_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("ptl.entity_discovery.candidates.read")
    ),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    """Read PTL decision history; IEC evidence-read authorization is not substituted for PTL read."""
    try:
        return list_candidate_decisions(
            db,
            workspace_id=workspace_id,
            institution_subject_id=subject_id,
            candidate_id=candidate_id,
            page=page,
            page_size=page_size,
        )
    except (PTLEntityDiscoveryNotFound, PTLEntityDiscoveryConflict, PTLEntityDiscoveryValidationError, PTLEntityDiscoveryUnavailable, SQLAlchemyError) as exc:
        _raise_reconciliation_error(exc)


@router.post("/subjects/{subject_id}/entity-discovery-candidates/{candidate_id}/decisions", status_code=201)
def post_ptl_entity_discovery_candidate_decision(
    workspace_id: int,
    subject_id: UUID,
    candidate_id: UUID,
    payload: EntityDiscoveryDecisionCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("ptl.entity_discovery.decisions.submit")
    ),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    """Submit one reviewer decision under PTL Operating plus elevated approve."""
    try:
        return submit_candidate_decision(
            db,
            workspace_id=workspace_id,
            institution_subject_id=subject_id,
            candidate_id=candidate_id,
            actor_user_id=access.user_id,
            decision_id=payload.decision_id,
            expected_candidate_version=payload.expected_candidate_version,
            decision_type=payload.decision_type,
            rationale=payload.rationale,
            target_subject_id=payload.target_subject_id,
            target_candidate_id=payload.target_candidate_id,
            expected_target_candidate_version=payload.expected_target_candidate_version,
            source_identifier_id=payload.source_identifier_id,
            evidence_observation_id=payload.evidence_observation_id,
            decision_context_json=payload.decision_context_json,
        )
    except (PTLEntityDiscoveryNotFound, PTLEntityDiscoveryConflict, PTLEntityDiscoveryValidationError, PTLEntityDiscoveryUnavailable, SQLAlchemyError) as exc:
        _raise_reconciliation_error(exc)

