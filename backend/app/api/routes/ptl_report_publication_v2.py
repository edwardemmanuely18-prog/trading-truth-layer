from __future__ import annotations

import os
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import V2WorkspaceAuthorization, require_v2_optional_mapped_entitlement
from app.api.route_policy_dependencies import require_route_policy
from app.api.artifact_integrity_dependencies import get_artifact_integrity_db
from app.core.db import get_db
from app.services.workspace_settings_v2.public_trust_preferences import workspace_public_trust_preference_enabled
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.services.entitlements_v2.resource_mappings import PTL_ENTITLEMENT_RESOURCE_MAPPINGS
from app.services.public_trust_layer_v2.commercial_entitlements import (
    PTL_REPORTS_PUBLISH_KEY,
    require_ptl_feature_entitlement,
)
from app.services.public_report_verification_v2.publication_authorization import PublicReportAuthorizationError
from app.services.public_report_verification_v2.report_publication_approval import (
    PTLReportReviewConflict,
    PTLReportReviewError,
    PTLReportReviewNotFound,
    PTLReportReviewValidationError,
    _require_workspace_owner_assignment,
    create_report_publication_review_v2,
    get_report_publication_review_v2,
    list_report_publication_reviews_v2,
    publish_report_from_approved_review_v2,
    record_report_publication_review_decision_v2,
)
from app.services.public_report_verification_v2.service import public_report_verification_enabled
from app.services.public_report_verification_v2.verification_urls import configured_public_report_verification_origin
from app.services.public_report_verification_v2.source_adapters import (
    IISReportHandoffAdapter,
    PTLNonClaimReportAdapter,
    PublicReportSourceAdapterError,
    PublicReportSourceIntegrityError,
    PublicReportSourceNotFound,
    PublicReportSourceUnavailable,
)

router = APIRouter(tags=["PTL Report Publication Review V2"])

_GOVERNANCE_PAGE_KEY = "feature.public_trust.page.publication_sharing_disclosure_governance.access"
_GOVERNANCE_PAGE = require_v2_optional_mapped_entitlement(
    _GOVERNANCE_PAGE_KEY, *PTL_ENTITLEMENT_RESOURCE_MAPPINGS[_GOVERNANCE_PAGE_KEY]
)


class PTLReportPublicationReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_kind: Literal["PTL_ARTIFACT", "IIS_HANDOFF"]
    ptl_artifact_id: UUID
    ptl_artifact_version: int = Field(ge=1)
    handoff_id: str | None = Field(default=None, min_length=1, max_length=240)
    report_title: str = Field(min_length=1, max_length=240)
    public_summary: str = Field(min_length=1, max_length=4000)
    disclosure_mode: Literal["SUMMARY_ONLY", "REDACTED_SUMMARY"] = "SUMMARY_ONLY"
    report_series_id: UUID | None = None
    report_version: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _source_binding(self):
        if self.source_kind == "PTL_ARTIFACT" and self.handoff_id is not None:
            raise ValueError("handoff_id is permitted only for IIS_HANDOFF source_kind")
        if self.source_kind == "IIS_HANDOFF" and not self.handoff_id:
            raise ValueError("IIS_HANDOFF requires an exact handoff_id")
        if self.report_series_id is not None and self.report_series_id.version != 4:
            raise ValueError("report_series_id must be a UUIDv4")
        return self


class PTLReportPublicationReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_stage: Literal["DISCLOSURE_REVIEW", "PUBLICATION_AUTHORIZATION"]
    decision: Literal["APPROVED", "REJECTED"]
    reason: str = Field(min_length=1, max_length=1000)


class PTLReportPublicationReviewPublish(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


def _raise_review_error(exc: Exception) -> None:
    if isinstance(exc, PTLReportReviewNotFound) or isinstance(exc, PublicReportSourceNotFound):
        raise HTTPException(status_code=404, detail={"code": "ptl_report_review_not_found", "message": str(exc)}) from exc
    if isinstance(exc, (PTLReportReviewConflict, PublicReportSourceIntegrityError, PublicReportAuthorizationError)):
        raise HTTPException(status_code=409, detail={"code": "ptl_report_review_conflict", "message": str(exc)}) from exc
    if isinstance(exc, (PTLReportReviewValidationError, ValueError)):
        raise HTTPException(status_code=422, detail={"code": "ptl_report_review_validation", "message": str(exc)}) from exc
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=403, detail={"code": "ptl_report_review_forbidden", "message": str(exc)}) from exc
    if isinstance(exc, (PublicReportSourceUnavailable, SQLAlchemyError, PTLReportReviewError)):
        raise HTTPException(status_code=503, detail={"code": "ptl_report_review_unavailable", "message": "The report-publication review service is temporarily unavailable."}) from exc
    if isinstance(exc, PublicReportSourceAdapterError):
        raise HTTPException(status_code=409, detail={"code": "ptl_report_source_rejected", "message": str(exc)}) from exc
    raise exc


@router.post(
    "/report-publication-reviews",
    status_code=201,
)
def create_ptl_report_publication_review(
    workspace_id: int,
    payload: PTLReportPublicationReviewCreate,
    db: Session = Depends(get_db),
    integrity_db: Session = Depends(get_artifact_integrity_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.submit_review")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_GOVERNANCE_PAGE),
):
    try:
        if payload.source_kind == "PTL_ARTIFACT":
            assessment = PTLNonClaimReportAdapter().inspect(
                db, integrity_db, workspace_id=workspace_id,
                artifact_id=payload.ptl_artifact_id,
                artifact_version=payload.ptl_artifact_version,
            )
        else:
            assessment = IISReportHandoffAdapter().inspect(
                db, integrity_db, workspace_id=workspace_id,
                handoff_id=str(payload.handoff_id),
                ptl_artifact_id=payload.ptl_artifact_id,
                artifact_version=payload.ptl_artifact_version,
            )
        return create_report_publication_review_v2(
            db,
            assessment=assessment,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            ptl_artifact_id=payload.ptl_artifact_id,
            ptl_artifact_version=payload.ptl_artifact_version,
            report_title=payload.report_title,
            public_summary=payload.public_summary,
            disclosure_mode=payload.disclosure_mode,
            report_series_id=payload.report_series_id,
            report_version=payload.report_version,
        )
    except Exception as exc:
        _raise_review_error(exc)


@router.get("/report-publication-reviews")
def list_ptl_report_publication_reviews(
    workspace_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.read")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_GOVERNANCE_PAGE),
):
    try:
        return list_report_publication_reviews_v2(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
    except Exception as exc:
        _raise_review_error(exc)


@router.get("/report-publication-reviews/{review_id}")
def read_ptl_report_publication_review(
    workspace_id: int,
    review_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.read")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_GOVERNANCE_PAGE),
):
    try:
        return get_report_publication_review_v2(
            db, workspace_id=workspace_id, review_id=review_id, actor_user_id=access.user_id,
        )
    except Exception as exc:
        _raise_review_error(exc)


@router.post("/report-publication-reviews/{review_id}/decisions", status_code=201)
def decide_ptl_report_publication_review(
    workspace_id: int,
    review_id: UUID,
    payload: PTLReportPublicationReviewDecision,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.approve")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_GOVERNANCE_PAGE),
):
    try:
        return record_report_publication_review_decision_v2(
            db,
            workspace_id=workspace_id,
            review_id=review_id,
            approval_stage=payload.approval_stage,
            decision=payload.decision,
            reason=payload.reason,
            actor_user_id=access.user_id,
        )
    except Exception as exc:
        _raise_review_error(exc)


@router.post("/report-publication-reviews/{review_id}/publish")
def publish_ptl_report_publication_review(
    workspace_id: int,
    review_id: UUID,
    payload: PTLReportPublicationReviewPublish,
    db: Session = Depends(get_db),
    integrity_db: Session = Depends(get_artifact_integrity_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.publish")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_GOVERNANCE_PAGE),
):
    try:
        # Final publication is reserved for the explicitly designated Workspace Owner.
        # Workspace Owner domain access does not implicitly grant elevated publish actions;
        # the route policy above and the report-specific entitlement below remain mandatory.
        owner_assignment = (
            db.query(WorkspaceMemberAccessAssignment)
            .filter(
                WorkspaceMemberAccessAssignment.id == access.effective_access.assignment_id,
                WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
                WorkspaceMemberAccessAssignment.membership_id == access.membership.id,
                WorkspaceMemberAccessAssignment.status == "active",
            )
            .one_or_none()
        )
        _require_workspace_owner_assignment(
            owner_assignment,
            workspace_id=workspace_id,
            membership_id=access.membership.id,
            assignment_id=access.effective_access.assignment_id,
        )

        # A report-specific commercial entitlement; never reuse profile publication entitlement.
        require_ptl_feature_entitlement(
            db, workspace_id=workspace_id,
            entitlement_key=PTL_REPORTS_PUBLISH_KEY,
        )
        if not public_report_verification_enabled():
            raise PTLReportReviewConflict("V2 public report verification is disabled; publication is not available")
        if not workspace_public_trust_preference_enabled(
            db, workspace_id=workspace_id, preference="public_report_publication_enabled"
        ):
            raise PTLReportReviewConflict("Workspace Public Trust preferences do not permit public report publication.")
        review = get_report_publication_review_v2(
            db, workspace_id=workspace_id, review_id=review_id, actor_user_id=access.user_id,
        )
        artifact_id = UUID(str(review["ptl_artifact_id"]))
        artifact_version = int(review["ptl_artifact_version"])
        if review["source_type"] == "ALLOCATOR_DUE_DILIGENCE_REPORT":
            assessment = PTLNonClaimReportAdapter().inspect(
                db, integrity_db, workspace_id=workspace_id,
                artifact_id=artifact_id, artifact_version=artifact_version,
            )
        elif review["source_type"] == "INVESTIGATION_REPORT_PROJECTION":
            source_reference = str(review["source_reference"])
            prefix = "PTL_IIS_HANDOFF:"
            if not source_reference.startswith(prefix):
                raise PublicReportSourceIntegrityError("The review does not retain its exact IIS handoff reference")
            handoff_id = source_reference[len(prefix):]
            assessment = IISReportHandoffAdapter().inspect(
                db, integrity_db, workspace_id=workspace_id,
                handoff_id=handoff_id,
                ptl_artifact_id=artifact_id, artifact_version=artifact_version,
            )
        else:
            raise PublicReportSourceIntegrityError("The report source type is not eligible for PTL report publication")

        public_origin = configured_public_report_verification_origin()
        if not public_origin:
            raise PTLReportReviewConflict("TTL_PUBLIC_REPORT_VERIFICATION_ORIGIN is not configured for this local acceptance runtime")
        result = publish_report_from_approved_review_v2(
            integrity_db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            authorization_session=db,
            review_id=review_id,
            assessment=assessment,
            public_origin=public_origin,
            reason=payload.reason,
        )
        integrity_db.commit()
        return result
    except Exception as exc:
        integrity_db.rollback()
        _raise_review_error(exc)


__all__ = ["router"]
