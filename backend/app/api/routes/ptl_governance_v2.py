from __future__ import annotations

from datetime import datetime

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import V2WorkspaceAuthorization, require_v2_optional_mapped_entitlement
from app.api.route_policy_dependencies import require_route_policy
from app.services.entitlements_v2.resource_mappings import PTL_ENTITLEMENT_RESOURCE_MAPPINGS
from app.services.artifact_integrity_v2.public_verification import (
    PublicArtifactVerificationConflict,
    PublicArtifactVerificationNotFound,
    PublicArtifactVerificationValidationError,
    PublicArtifactVerificationUnavailable,
    issue_public_artifact_verification,
    revoke_public_artifact_verification,
)
from app.core.db import get_db
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.api.artifact_integrity_dependencies import get_artifact_integrity_db
from app.schemas.public_trust_layer_v2 import (
    PTLApprovalDecisionCreate,
    PTLDisclosureSnapshotCreate,
    PTLDisclosureSnapshotTransition,
    PTLPublicationPublish,
    PTLPublicationReason,
    PTLPublicationRevisionCreate,
    PTLRecipientGrantCreate,
    PTLRecipientGrantRevoke,
    PTLRecipientRegistrationCreate,
    PTLRecipientRegistrationVerify,
    PTLRecipientRegistrationTransition,
    PTLRevalidationResult,
)
from app.services.public_trust_layer_v2.services.publication_governance_service import (
    PTLGovernanceConflict,
    PTLGovernanceNotFound,
    PTLGovernanceValidationError,
    begin_revalidation,
    complete_revalidation,
    create_disclosure_snapshot,
    create_publication_revision,
    evaluate_eligibility,
    expire_publication,
    get_publication_governance,
    issue_recipient_grant,
    list_governance_publications,
    publish_publication,
    record_approval,
    request_approval,
    revoke_recipient_grant,
    submit_for_review,
    suspend_publication,
    withdraw_publication,
)
from app.services.public_trust_layer_v2.services.recipient_registry_service import (
    list_recipient_registrations,
    create_recipient_registration,
    verify_recipient_registration,
    suspend_recipient_registration,
    revoke_recipient_registration,
)
from app.models.public_trust_layer_v2 import PTLArtifactV2
from app.services.public_report_verification_v2.report_publication_approval import (
    PTLReportReviewError,
    PTLReportReviewConflict,
    get_report_publication_review_v2,
    _require_workspace_owner_assignment,
    _require_independent_workspace_owner_publisher,
    list_report_publication_reviews_v2,
)
from app.services.public_report_verification_v2.source_adapters import (
    PTLNonClaimReportAdapter,
    PublicReportSourceAdapterError,
    PublicReportSourceUnavailable,
)
from app.services.public_report_verification_v2.service import public_report_verification_enabled
from app.services.public_trust_layer_v2.commercial_entitlements import (
    PTL_REPORTS_PUBLISH_KEY,
    require_ptl_feature_entitlement,
)
from app.services.public_trust_layer_v2.services.recipient_file_access_service import (
    PTLFileAccessError,
    issue_published_report_file_grant,
    list_file_access_requests,
    revoke_file_access_grant,
)


router = APIRouter(prefix="/workspaces/{workspace_id}/public-trust-layer", tags=["Public Trust Layer Governance"])

def _ptl_gate(key: str):
    return require_v2_optional_mapped_entitlement(key, *PTL_ENTITLEMENT_RESOURCE_MAPPINGS[key])

_PTL_GOVERNANCE_PAGE = _ptl_gate("feature.public_trust.page.publication_sharing_disclosure_governance.access")
_PTL_DISCLOSURE_MANAGE = _ptl_gate("feature.public_trust.disclosure.manage")
_PTL_PROFILE_PUBLISH = _ptl_gate("feature.public_trust.profile.publish")


def _raise_governance_error(exc: Exception) -> None:
    if isinstance(exc, PTLGovernanceNotFound):
        raise HTTPException(status_code=404, detail={"code": "ptl_governance_not_found", "message": str(exc)}) from exc
    if isinstance(exc, PTLGovernanceConflict):
        raise HTTPException(status_code=409, detail={"code": "ptl_governance_conflict", "message": str(exc)}) from exc
    if isinstance(exc, PTLGovernanceValidationError):
        raise HTTPException(status_code=422, detail={"code": "ptl_governance_validation", "message": str(exc)}) from exc
    raise exc


@router.get("/governance/publications")
def get_ptl_governance_publications(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.list")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    try:
        return list_governance_publications(db, workspace_id=workspace_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.get("/governance/publications/{publication_id}")
def get_ptl_governance_publication(
    workspace_id: int,
    publication_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    try:
        return get_publication_governance(db, workspace_id=workspace_id, publication_id=publication_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.get("/governance/publications/{publication_id}/eligibility")
def get_ptl_publication_eligibility(
    workspace_id: int,
    publication_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.eligibility.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    try:
        return evaluate_eligibility(db, workspace_id=workspace_id, publication_id=publication_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/disclosure-snapshots", status_code=201)
def post_ptl_disclosure_snapshot(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLDisclosureSnapshotCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.disclosure_snapshots.create")),
):
    try:
        return create_disclosure_snapshot(
            db,
            workspace_id=workspace_id,
            publication_id=publication_id,
            source_snapshot_id=payload.source_snapshot_id,
            audience_class=payload.audience_class,
            purpose_code=payload.purpose_code,
            permitted_fields=list(payload.permitted_fields),
            actor_user_id=access.user_id,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/submit-review")
def post_ptl_publication_submit_review(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLDisclosureSnapshotTransition,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.submit_review")),
):
    try:
        return submit_for_review(
            db,
            workspace_id=workspace_id,
            publication_id=publication_id,
            snapshot_id=payload.disclosure_snapshot_id,
            actor_user_id=access.user_id,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/request-approval")
def post_ptl_publication_request_approval(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLDisclosureSnapshotTransition,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.request_approval")),
):
    try:
        return request_approval(
            db,
            workspace_id=workspace_id,
            publication_id=publication_id,
            snapshot_id=payload.disclosure_snapshot_id,
            actor_user_id=access.user_id,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/approvals", status_code=201)
def post_ptl_publication_approval(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLApprovalDecisionCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.approve")),
):
    try:
        return record_approval(
            db,
            workspace_id=workspace_id,
            publication_id=publication_id,
            disclosure_snapshot_id=payload.disclosure_snapshot_id,
            approval_stage=payload.approval_stage,
            decision=payload.decision,
            decision_reason=payload.decision_reason,
            actor_user_id=access.user_id,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/publish")
def post_ptl_publication_publish(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLPublicationPublish,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.publish")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_DISCLOSURE_MANAGE),
    commercial_entitlement_access_2: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PUBLISH),
):
    try:
        return publish_publication(
            db,
            workspace_id=workspace_id,
            publication_id=publication_id,
            snapshot_id=payload.disclosure_snapshot_id,
            valid_from=payload.valid_from,
            valid_to=payload.valid_to,
            reason=payload.reason,
            actor_user_id=access.user_id,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/suspend")
def post_ptl_publication_suspend(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLPublicationReason,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.suspend")),
):
    try:
        return suspend_publication(db, workspace_id=workspace_id, publication_id=publication_id, reason=payload.reason, actor_user_id=access.user_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/withdraw")
def post_ptl_publication_withdraw(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLPublicationReason,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.withdraw")),
):
    try:
        return withdraw_publication(db, workspace_id=workspace_id, publication_id=publication_id, reason=payload.reason, actor_user_id=access.user_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/revalidate")
def post_ptl_publication_revalidate(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLPublicationReason,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.revalidate")),
):
    try:
        return begin_revalidation(db, workspace_id=workspace_id, publication_id=publication_id, reason=payload.reason, actor_user_id=access.user_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/revalidation-result")
def post_ptl_publication_revalidation_result(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLRevalidationResult,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.revalidation_result")),
):
    try:
        return complete_revalidation(db, workspace_id=workspace_id, publication_id=publication_id, outcome=payload.outcome, reason=payload.reason, actor_user_id=access.user_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/expire")
def post_ptl_publication_expire(
    workspace_id: int,
    publication_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.expire")),
):
    try:
        return expire_publication(db, workspace_id=workspace_id, publication_id=publication_id, actor_user_id=access.user_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/revisions", status_code=201)
def post_ptl_publication_revision(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLPublicationRevisionCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.revisions.create")),
):
    try:
        return create_publication_revision(db, workspace_id=workspace_id, publication_id=publication_id, reason=payload.reason, actor_user_id=access.user_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/publications/{publication_id}/recipient-grants", status_code=201)
def post_ptl_recipient_grant(
    workspace_id: int,
    publication_id: UUID,
    payload: PTLRecipientGrantCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.recipient_grants.create")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_DISCLOSURE_MANAGE),
):
    try:
        return issue_recipient_grant(
            db,
            workspace_id=workspace_id,
            publication_id=publication_id,
            disclosure_snapshot_id=payload.disclosure_snapshot_id,
            recipient_reference=payload.recipient_reference,
            recipient_user_id=payload.recipient_user_id,
            expires_at=payload.expires_at,
            actor_user_id=access.user_id,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/governance/recipient-grants/{grant_id}/revoke")
def post_ptl_recipient_grant_revoke(
    workspace_id: int,
    grant_id: UUID,
    payload: PTLRecipientGrantRevoke,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.recipient_grants.revoke")),
):
    try:
        return revoke_recipient_grant(db, workspace_id=workspace_id, grant_id=grant_id, reason=payload.reason, actor_user_id=access.user_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.get("/recipient-registry/registrations")
def get_ptl_recipient_registrations(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.list")),
):
    try:
        return list_recipient_registrations(db, workspace_id=workspace_id)
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/recipient-registry/registrations", status_code=201)
def post_ptl_recipient_registration(
    workspace_id: int,
    payload: PTLRecipientRegistrationCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.create")),
):
    try:
        return create_recipient_registration(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            audience_class=payload.audience_class,
            reason=payload.reason,
            recipient_reference=payload.recipient_reference,
            legal_name=payload.legal_name,
            institution_type=payload.institution_type,
            jurisdiction=payload.jurisdiction,
            registry_authority=payload.registry_authority,
            external_registry_reference=payload.external_registry_reference,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/recipient-registry/registrations/{registration_id}/verify")
def post_ptl_recipient_registration_verify(
    workspace_id: int,
    registration_id: UUID,
    payload: PTLRecipientRegistrationVerify,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.verify")),
):
    try:
        return verify_recipient_registration(
            db,
            workspace_id=workspace_id,
            registration_id=registration_id,
            actor_user_id=access.user_id,
            identity_assurance_level=payload.identity_assurance_level,
            evidence_source_type=payload.evidence_source_type,
            evidence_reference=payload.evidence_reference,
            evidence_version=payload.evidence_version,
            evidence_sha256=payload.evidence_sha256,
            reason=payload.reason,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/recipient-registry/registrations/{registration_id}/suspend")
def post_ptl_recipient_registration_suspend(
    workspace_id: int,
    registration_id: UUID,
    payload: PTLRecipientRegistrationTransition,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.suspend")),
):
    try:
        return suspend_recipient_registration(
            db,
            workspace_id=workspace_id,
            registration_id=registration_id,
            actor_user_id=access.user_id,
            reason=payload.reason,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/recipient-registry/registrations/{registration_id}/revoke")
def post_ptl_recipient_registration_revoke(
    workspace_id: int,
    registration_id: UUID,
    payload: PTLRecipientRegistrationTransition,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.revoke")),
):
    try:
        return revoke_recipient_registration(
            db,
            workspace_id=workspace_id,
            registration_id=registration_id,
            actor_user_id=access.user_id,
            reason=payload.reason,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)

class PTLArtifactPublicVerificationIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)
    expires_at: datetime | None = None


class PTLArtifactPublicVerificationRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


def _raise_public_artifact_verification_error(exc: Exception) -> None:
    if isinstance(exc, PublicArtifactVerificationNotFound):
        raise HTTPException(status_code=404, detail={"code": "ptl_artifact_public_verification_not_found", "message": str(exc)}) from exc
    if isinstance(exc, PublicArtifactVerificationConflict):
        raise HTTPException(status_code=409, detail={"code": "ptl_artifact_public_verification_conflict", "message": str(exc)}) from exc
    if isinstance(exc, PublicArtifactVerificationValidationError):
        raise HTTPException(status_code=422, detail={"code": "ptl_artifact_public_verification_validation", "message": str(exc)}) from exc
    if isinstance(exc, PublicArtifactVerificationUnavailable):
        raise HTTPException(status_code=503, detail={"code": "ptl_artifact_public_verification_disabled", "message": "Public artifact verification is not enabled."}) from exc
    raise exc


@router.post("/artifacts/{artifact_id}/public-verification", status_code=201)
def post_ptl_artifact_public_verification(
    workspace_id: int,
    artifact_id: UUID,
    payload: PTLArtifactPublicVerificationIssue,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.artifacts.public_verification.manage")),
    integrity_db: Session = Depends(get_artifact_integrity_db),
):
    try:
        return issue_public_artifact_verification(
            db,
            integrity_session=integrity_db,
            workspace_id=workspace_id,
            ptl_artifact_id=artifact_id,
            ptl_artifact_version=payload.artifact_version,
            actor_user_id=access.user_id,
            reason=payload.reason,
            expires_at=payload.expires_at,
        )
    except (PublicArtifactVerificationNotFound, PublicArtifactVerificationConflict, PublicArtifactVerificationValidationError, PublicArtifactVerificationUnavailable) as exc:
        _raise_public_artifact_verification_error(exc)


@router.delete("/artifacts/{artifact_id}/public-verification/{verification_id}")
def delete_ptl_artifact_public_verification(
    workspace_id: int,
    artifact_id: UUID,
    verification_id: UUID,
    payload: PTLArtifactPublicVerificationRevoke,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.artifacts.public_verification.manage")),
    integrity_db: Session = Depends(get_artifact_integrity_db),
):
    try:
        return revoke_public_artifact_verification(
            db,
            integrity_session=integrity_db,
            workspace_id=workspace_id,
            ptl_artifact_id=artifact_id,
            verification_id=verification_id,
            actor_user_id=access.user_id,
            reason=payload.reason,
        )
    except (PublicArtifactVerificationNotFound, PublicArtifactVerificationConflict, PublicArtifactVerificationValidationError, PublicArtifactVerificationUnavailable) as exc:
        _raise_public_artifact_verification_error(exc)


# TTL_PRV2_SLICE3_REPORT_PUBLICATION_REVIEW_ROUTER
# Separate report-level approval workflow; existing PTL profile publication
# routes and their underlying tables/services remain unchanged.
from app.api.routes.ptl_report_publication_v2 import router as ptl_report_publication_v2_router
router.include_router(ptl_report_publication_v2_router)

# Private report distribution uses the completed report-publication lifecycle.
# There is no second request/approval queue. Only exact published report versions
# with a currently verified AIV2 link are presented for direct recipient grants.

class PTLPublishedReportDistributionGrantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient_registration_id: UUID
    purpose: str = Field(min_length=1, max_length=1000)
    validity_minutes: int = Field(default=15, ge=1, le=15)


class PTLArtifactFileAccessGrantRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)


def _raise_file_access_error(exc: PTLFileAccessError) -> None:
    message = str(exc)
    if "not found" in message.lower():
        raise HTTPException(status_code=404, detail={"code": "ptl_file_access_not_found", "message": message}) from exc
    raise HTTPException(status_code=409, detail={"code": "ptl_file_access_conflict", "message": message}) from exc


@router.get("/recipient-file-distribution/eligible-reports")
def get_ptl_private_distribution_eligible_reports(
    workspace_id: int,
    db: Session = Depends(get_db),
    integrity_db: Session = Depends(get_artifact_integrity_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    """Return only exact PTL allocator report versions with completed publication gates and fresh AIV2 verification."""
    try:
        review_items = []
        offset = 0
        while True:
            review_page = list_report_publication_reviews_v2(
                db, workspace_id=workspace_id, actor_user_id=access.user_id,
                limit=100, offset=offset,
            )
            page_items = review_page.get("items", [])
            review_items.extend(page_items)
            offset += len(page_items)
            if not review_page.get("has_more") or not page_items:
                break

        candidates = []
        adapter = PTLNonClaimReportAdapter()
        for review in review_items:
            if (
                review.get("review_status") != "APPROVED_FOR_PUBLICATION"
                or review.get("publication_status") != "PUBLISHED"
                or review.get("publication_authorized") is not True
                or review.get("source_type") != "ALLOCATOR_DUE_DILIGENCE_REPORT"
                or review.get("report_type") != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            ):
                continue
            artifact_id = UUID(str(review["ptl_artifact_id"]))
            artifact_version = int(review["ptl_artifact_version"])
            assessment = adapter.inspect(
                db, integrity_db, workspace_id=workspace_id,
                artifact_id=artifact_id, artifact_version=artifact_version,
            )
            if (
                assessment.review_eligible is not True
                or assessment.aiv2_verification_status != "VERIFIED"
                or str(assessment.source_reference) != f"PTL_ARTIFACT:{artifact_id}"
                or str(assessment.source_version) != str(artifact_version)
                or str(assessment.artifact_id) != str(review["integrity_artifact_id"])
                or int(assessment.artifact_version) != int(review["integrity_artifact_version"])
                or str(assessment.manifest_sha256).lower() != str(review["integrity_manifest_sha256"]).lower()
            ):
                continue
            artifact = (
                db.query(PTLArtifactV2)
                .filter_by(
                    workspace_id=workspace_id,
                    artifact_id=artifact_id,
                    artifact_version=artifact_version,
                )
                .one_or_none()
            )
            if artifact is None:
                continue
            if (
                artifact.artifact_type != "ALLOCATOR_DUE_DILIGENCE_REPORT"
                or artifact.intended_audience != "ALLOCATOR"
                or artifact.purpose_code != "ALLOCATOR_DUE_DILIGENCE"
                or artifact.classification not in {"CONFIDENTIAL", "RESTRICTED"}
                or artifact.artifact_status != "GENERATED_INTERNAL_PREVIEW"
                or artifact.publication_authorized is not False
                or artifact.external_access_enabled is not False
                or artifact.media_type != "application/pdf"
                or not str(artifact.file_name or "").lower().endswith(".pdf")
            ):
                continue
            candidates.append({
                "publication_review_id": review["review_id"],
                "public_report_id": review["public_report_id"],
                "report_title": review["report_title"],
                "report_version": int(review["report_version"]),
                "report_type": review["report_type"],
                "review_status": review["review_status"],
                "publication_status": review["publication_status"],
                "artifact_id": str(artifact.artifact_id),
                "artifact_version": int(artifact.artifact_version),
                "artifact_type": artifact.artifact_type,
                "classification": artifact.classification,
                "file_name": artifact.file_name,
                "media_type": artifact.media_type,
                "byte_length": int(artifact.byte_length),
                "content_sha256": str(artifact.content_sha256),
                "integrity_artifact_id": str(artifact.integrity_artifact_id),
                "integrity_artifact_version": int(artifact.integrity_artifact_version),
                "integrity_manifest_sha256": str(artifact.integrity_manifest_sha256),
                "aiv2_verification_status": "VERIFIED",
                "approval_stages": [
                    {
                        "stage": event["approval_stage"],
                        "decision": event["decision"],
                        "actor_user_id": event["actor_user_id"],
                        "created_at": event["created_at"],
                    }
                    for event in review.get("events", [])
                    if event.get("event_type") == "DECISION_RECORDED"
                ],
            })
        return {
            "items": candidates,
            "count": len(candidates),
            "workspace_id": workspace_id,
            "eligibility_basis": "THREE_GATE_REPORT_PUBLICATION_AND_CURRENT_AIV2_VERIFICATION",
        }
    except PTLReportReviewError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_distribution_review_unavailable", "message": "The report-publication approval ledger is temporarily unavailable."},
        ) from exc
    except PublicReportSourceUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_distribution_aiv2_unavailable", "message": "The exact AIV2 record could not be verified at this time."},
        ) from exc
    except PublicReportSourceAdapterError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_distribution_source_rejected", "message": str(exc)},
        ) from exc


@router.get("/recipient-file-distribution/grants")
def get_ptl_private_report_distribution_grants(
    workspace_id: int,
    limit: int = 200,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    try:
        # Keep legacy request/approval rows visible as retired audit history.
        # Only DIRECT_AUTHORIZED records are valid under the post-cutover consumer.
        return list_file_access_requests(
            db, workspace_id=workspace_id, limit=limit,
        )
    except PTLFileAccessError as exc:
        _raise_file_access_error(exc)


@router.post("/recipient-file-distribution/reports/{review_id}/grants", status_code=201)
def post_ptl_private_report_distribution_grant(
    workspace_id: int,
    review_id: UUID,
    payload: PTLPublishedReportDistributionGrantCreate,
    db: Session = Depends(get_db),
    integrity_db: Session = Depends(get_artifact_integrity_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.publish")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    try:
        # Private distribution uses the same designated Workspace Owner and
        # report-publication entitlement as final report publication. It does
        # not repeat or bypass either independent review stage.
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
        require_ptl_feature_entitlement(
            db, workspace_id=workspace_id,
            entitlement_key=PTL_REPORTS_PUBLISH_KEY,
        )
        if not public_report_verification_enabled():
            raise PTLGovernanceConflict("V2 public report verification is disabled; private report distribution is unavailable.")

        review = get_report_publication_review_v2(
            db, workspace_id=workspace_id,
            review_id=review_id, actor_user_id=access.user_id,
        )
        if (
            review.get("review_status") != "APPROVED_FOR_PUBLICATION"
            or review.get("publication_status") != "PUBLISHED"
            or review.get("publication_authorized") is not True
        ):
            raise PTLGovernanceConflict("Only an actively published report with both approved publication gates can be distributed.")
        # Reuse the existing final Workspace Owner publisher-independence rule.
        # The distribution action is not a new approval stage or a new actor.
        _require_independent_workspace_owner_publisher(
            review, review.get("events", []), actor_user_id=access.user_id,
        )
        assessment = PTLNonClaimReportAdapter().inspect(
            db, integrity_db, workspace_id=workspace_id,
            artifact_id=UUID(str(review["ptl_artifact_id"])),
            artifact_version=int(review["ptl_artifact_version"]),
        )
        result = issue_published_report_file_grant(
            db,
            workspace_id=workspace_id,
            publication_review_id=review_id,
            registration_id=payload.recipient_registration_id,
            issuer_user_id=access.user_id,
            purpose=payload.purpose,
            assessment=assessment,
            validity_minutes=payload.validity_minutes,
        )
        return result
    except PTLFileAccessError as exc:
        _raise_file_access_error(exc)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "ptl_distribution_forbidden", "message": str(exc)}) from exc
    except PTLReportReviewConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "ptl_distribution_publication_conflict", "message": str(exc)}) from exc
    except PTLReportReviewError as exc:
        raise HTTPException(status_code=503, detail={"code": "ptl_distribution_review_unavailable", "message": "The published-report authorization ledger is temporarily unavailable."}) from exc
    except PublicReportSourceUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "ptl_distribution_aiv2_unavailable", "message": "The exact AIV2 record could not be verified at this time."}) from exc
    except PublicReportSourceAdapterError as exc:
        raise HTTPException(status_code=409, detail={"code": "ptl_distribution_source_rejected", "message": str(exc)}) from exc
    except PTLGovernanceConflict as exc:
        _raise_governance_error(exc)
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"code": "ptl_distribution_unavailable", "message": "Private report distribution is temporarily unavailable."}) from exc


@router.post("/recipient-file-distribution/grants/{grant_id}/revoke")
def post_ptl_private_report_distribution_grant_revoke(
    workspace_id: int,
    grant_id: UUID,
    payload: PTLArtifactFileAccessGrantRevoke,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.recipient_grants.revoke")),
):
    try:
        return revoke_file_access_grant(
            db, workspace_id=workspace_id, grant_id=grant_id,
            actor_user_id=access.user_id, reason=payload.reason,
        )
    except PTLFileAccessError as exc:
        _raise_file_access_error(exc)
