from __future__ import annotations

from datetime import datetime
import re

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError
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
from app.services.workspace_settings_v2.public_trust_preferences import workspace_public_trust_preference_enabled
from app.api.artifact_integrity_dependencies import get_artifact_integrity_db
from app.services.artifact_integrity_v2.request_bootstrap import get_ptl_artifact_integrity_runtime
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.services.public_report_verification_v2.report_publication_approval import (
    _require_workspace_owner_assignment,
)
from app.services.public_trust_layer_v2.commercial_entitlements import (
    PTL_REPORTS_PUBLISH_KEY,
    require_ptl_feature_entitlement,
)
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

from app.services.public_trust_layer_v2.services.recipient_registry_evidence_service import (
    MAX_RECIPIENT_IDENTITY_DOCUMENT_BYTES,
    register_recipient_identity_document,
    list_recipient_identity_documents,
    load_recipient_identity_document,
    reject_recipient_identity_document,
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
            recipient_identity_attested=payload.recipient_identity_attested,
            recipient_attestation_reason=payload.recipient_attestation_reason,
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

@router.post("/recipient-registry/registrations/{registration_id}/verify-documentary")
def post_ptl_recipient_registration_verify_documentary(
    workspace_id: int,
    registration_id: UUID,
    payload: PTLRecipientRegistrationVerify,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.verify")),
    integrity_runtime=Depends(get_ptl_artifact_integrity_runtime),
):
    if payload.evidence_source_type != "DOCUMENTARY_EVIDENCE":
        raise HTTPException(
            status_code=422,
            detail="This operation accepts only governed documentary identity evidence.",
        )
    if payload.identity_assurance_level != "DOCUMENTED":
        raise HTTPException(
            status_code=422,
            detail="Uploaded documentary evidence may establish DOCUMENTED assurance only.",
        )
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
            documentary_identity_attested=payload.documentary_identity_attested,
            integrity_runtime=integrity_runtime,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.post("/recipient-registry/registrations/{registration_id}/documents", status_code=201)
async def post_ptl_recipient_identity_document(
    workspace_id: int,
    registration_id: UUID,
    file: UploadFile = File(...),
    reason: str = Form(..., min_length=1, max_length=2000),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.create")),
    integrity_runtime=Depends(get_ptl_artifact_integrity_runtime),
):
    """Preserve one recipient identity document as immutable, hash-verified evidence."""
    try:
        content = await file.read(MAX_RECIPIENT_IDENTITY_DOCUMENT_BYTES + 1)
        if len(content) > MAX_RECIPIENT_IDENTITY_DOCUMENT_BYTES:
            raise PTLGovernanceValidationError("The identity document exceeds the 20 MiB upload limit.")
        return register_recipient_identity_document(
            db,
            workspace_id=workspace_id,
            registration_id=registration_id,
            actor_user_id=access.user_id,
            file_name=str(file.filename or ""),
            media_type=str(file.content_type or ""),
            content=content,
            reason=reason,
            integrity_runtime=integrity_runtime,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)
    finally:
        await file.close()


@router.get("/recipient-registry/registrations/{registration_id}/documents")
def get_ptl_recipient_identity_documents(
    workspace_id: int,
    registration_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.list")),
    _page_gate=Depends(_PTL_GOVERNANCE_PAGE),
):
    """List metadata only; never expose storage references or original bytes."""
    try:
        return list_recipient_identity_documents(
            db, workspace_id=workspace_id, registration_id=registration_id
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)


@router.get("/recipient-registry/registrations/{registration_id}/documents/{canonical_evidence_id}/download")
def download_ptl_recipient_identity_document(
    workspace_id: int,
    registration_id: UUID,
    canonical_evidence_id: str,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.verify")),
    integrity_runtime=Depends(get_ptl_artifact_integrity_runtime),
):
    """Reviewer-only document inspection; bytes are returned after signed-manifest and hash verification."""
    try:
        artifact = load_recipient_identity_document(
            db,
            workspace_id=workspace_id,
            registration_id=registration_id,
            canonical_evidence_id=canonical_evidence_id,
            integrity_runtime=integrity_runtime,
            actor_user_id=access.user_id,
        )
    except (PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_governance_error(exc)

    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", artifact["file_name"])[:160] or "identity-document"
    return Response(
        content=artifact["content"],
        media_type=artifact["media_type"],
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "Cache-Control": "private, no-store, max-age=0",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "X-PTL-Document-Integrity": "VERIFIED",
            "X-PTL-External-Access": "disabled",
        },
    )


@router.post("/recipient-registry/registrations/{registration_id}/documents/{canonical_evidence_id}/reject")
def post_ptl_recipient_identity_document_reject(
    workspace_id: int,
    registration_id: UUID,
    canonical_evidence_id: str,
    payload: PTLRecipientRegistrationTransition,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.recipient_registry.registrations.verify")),
):
    """Archive an unsuitable registry projection; preserved original bytes are never deleted."""
    try:
        return reject_recipient_identity_document(
            db,
            workspace_id=workspace_id,
            registration_id=registration_id,
            canonical_evidence_id=canonical_evidence_id,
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
        if not workspace_public_trust_preference_enabled(
            db, workspace_id=workspace_id, preference="public_artifact_verification_enabled"
        ):
            raise HTTPException(
                status_code=409,
                detail={"code":"ptl_public_trust_preference_disabled","message":"Workspace Public Trust preferences do not permit public artifact verification."},
            )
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

# Private distribution is downstream of the report-publication lifecycle.
# These endpoints never create a second report-review or approval queue.
from app.services.public_trust_layer_v2.services.recipient_file_access_service import (
    PTLFileAccessError,
    list_private_report_distribution_eligible_reports,
    list_private_report_distribution_grants,
    issue_private_report_distribution_grant,
    revoke_file_access_grant,
)
class PTLPrivateReportDistributionGrantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient_registration_id: UUID
    purpose: str = Field(min_length=1, max_length=1000)
    validity_minutes: int = Field(default=14, ge=1, le=60)


class PTLPrivateReportDistributionGrantRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)


def _require_private_report_distribution_publisher(
    db: Session,
    *,
    workspace_id: int,
    access: V2WorkspaceAuthorization,
) -> None:
    assignment = (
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
        assignment,
        workspace_id=workspace_id,
        membership_id=access.membership.id,
        assignment_id=access.effective_access.assignment_id,
    )
    require_ptl_feature_entitlement(
        db,
        workspace_id=workspace_id,
        entitlement_key=PTL_REPORTS_PUBLISH_KEY,
    )


def _is_private_distribution_database_conflict(exc: DBAPIError) -> bool:
    original = getattr(exc, "orig", None)
    diagnostic = getattr(original, "diag", None)
    primary = getattr(diagnostic, "message_primary", None)
    return primary in {
        "PTL_FILE_ACCESS_REQUEST_RECIPIENT_NOT_VERIFIED",
        "PTL_DISTRIBUTION_REQUIRES_EXACT_ACTIVE_PUBLISHED_REPORT",
    }


def _raise_private_distribution_error(exc: Exception) -> None:
    message = str(exc)
    if "not found" in message.lower() or "not currently cleared" in message.lower():
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_private_distribution_not_found", "message": message},
        ) from exc
    if isinstance(exc, PermissionError):
        raise HTTPException(
            status_code=403,
            detail={"code": "ptl_private_distribution_forbidden", "message": message},
        ) from exc
    if isinstance(exc, PTLFileAccessError):
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_private_distribution_conflict", "message": message},
        ) from exc
    raise exc


@router.get("/recipient-file-distribution/eligible-reports")
def get_ptl_private_distribution_eligible_reports(
    workspace_id: int,
    db: Session = Depends(get_db),
    integrity_db: Session = Depends(get_artifact_integrity_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.list")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    try:
        return list_private_report_distribution_eligible_reports(
            db, integrity_session=integrity_db, workspace_id=workspace_id
        )
    except PTLFileAccessError as exc:
        _raise_private_distribution_error(exc)


@router.get("/recipient-file-distribution/grants")
def get_ptl_private_report_distribution_grants(
    workspace_id: int,
    limit: int = 200,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.list")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    try:
        return list_private_report_distribution_grants(
            db, workspace_id=workspace_id, limit=limit
        )
    except PTLFileAccessError as exc:
        _raise_private_distribution_error(exc)


@router.post("/recipient-file-distribution/reports/{review_id}/grants", status_code=201)
def post_ptl_private_report_distribution_grant(
    workspace_id: int,
    review_id: UUID,
    payload: PTLPrivateReportDistributionGrantCreate,
    db: Session = Depends(get_db),
    integrity_db: Session = Depends(get_artifact_integrity_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.publications.publish")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    try:
        _require_private_report_distribution_publisher(
            db, workspace_id=workspace_id, access=access
        )
        if not workspace_public_trust_preference_enabled(
            db, workspace_id=workspace_id, preference="recipient_file_distribution_enabled"
        ):
            raise HTTPException(
                status_code=409,
                detail={"code":"ptl_public_trust_preference_disabled","message":"Workspace Public Trust preferences do not permit recipient file distribution."},
            )
        return issue_private_report_distribution_grant(
            db,
            integrity_session=integrity_db,
            workspace_id=workspace_id,
            review_id=review_id,
            registration_id=payload.recipient_registration_id,
            issuer_user_id=access.user_id,
            purpose=payload.purpose,
            validity_minutes=payload.validity_minutes,
        )
    except (PermissionError, PTLFileAccessError, PTLGovernanceNotFound, PTLGovernanceConflict, PTLGovernanceValidationError) as exc:
        _raise_private_distribution_error(exc)
    except DBAPIError as exc:
        if _is_private_distribution_database_conflict(exc):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "ptl_private_distribution_conflict",
                    "message": "The recipient or published report is no longer eligible for private distribution. Refresh the register and retry.",
                },
            ) from exc
        raise


@router.post("/recipient-file-distribution/grants/{grant_id}/revoke")
def post_ptl_private_report_distribution_grant_revoke(
    workspace_id: int,
    grant_id: UUID,
    payload: PTLPrivateReportDistributionGrantRevoke,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.governance.recipient_grants.revoke")),
):
    try:
        return revoke_file_access_grant(
            db,
            workspace_id=workspace_id,
            grant_id=grant_id,
            actor_user_id=access.user_id,
            reason=payload.reason,
        )
    except PTLFileAccessError as exc:
        _raise_private_distribution_error(exc)
