from __future__ import annotations

from datetime import date
from dataclasses import asdict
import json
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from app.api.authorization_v2_deps import (
    require_v2_optional_mapped_entitlement,
    V2WorkspaceAuthorization,
    require_v2_domain_access,
    require_v2_capability_and_optional_entitlement,
)
from app.api.route_policy_dependencies import require_route_policy
from app.services.dashboard_v2.diagnostics import timed_stage
from app.services.artifact_integrity_v2.request_bootstrap import get_ptl_artifact_integrity_runtime
from app.api.artifact_integrity_dependencies import get_artifact_integrity_db
from app.services.artifact_integrity_v2.verification import (
    ArtifactIntegrityVerificationError,
    verify_registered_artifact,
)
from app.services.entitlements_v2.resource_mappings import PTL_ENTITLEMENT_RESOURCE_MAPPINGS
from app.services.authorization_v2.capabilities import EVIDENCE_ACQUISITION_READ, CLAIMS_READ
from app.core.db import get_db
from app.api.deps import get_ucs_service
from app.services.claim_operations_v2 import ClaimOperationsService
from app.services.market_environment.api.dependencies import require_market_environment_page_access
from app.schemas.ptl_artifacts_v2 import PTLArtifactCreate
from app.schemas.public_trust_layer_v2 import (
    PTLProfileConfigurationUpdate,
    PTLPublicationDraftCreate,
    PTLRelationshipCreate,
    PTLRelationshipEnd,
    PTLSubjectCreate,
    PTLLinkedInstitutionSubjectCreate,
    PTLSubjectUpdate,
    PTLSubjectActivationRequest,
    PTLAccountSubjectCreate,
    PTLOwnershipStructureUpsert,
    PTLOwnershipStructureSubmit,
    PTLOwnershipStructureReview,
    PTLOwnershipStructureWithdraw,
)
from app.services.public_trust_layer_v2.services.ownership_structure_service import (
    get_ownership_structure,
    save_ownership_structure_draft,
    submit_ownership_structure,
    review_ownership_structure,
    withdraw_ownership_structure,
)
from app.services.public_trust_layer_v2.services.profile_service import activate_subject
from app.services.public_trust_layer_v2.services.artifact_errors import (
    PTLArtifactNotFound,
    PTLArtifactConflict,
    PTLArtifactValidationError,
    PTLArtifactSourceUnavailable,
)
from app.services.public_trust_layer_v2.services import (
    PTLConflict,
    PTLNotFound,
    PTLValidationError,
    PTLClaimSourceUnavailable,
    PTLEvidenceNotFound,
    PTLEvidenceSourceUnavailable,
    get_public_claim_evidence_transparency,
    PTLTrustIntelligenceNotFound,
    PTLTrustIntelligenceSourceUnavailable,
    get_public_claim_trust_intelligence_disclosure,
    PTLHistoricalIntelligenceNotFound,
    PTLHistoricalIntelligenceSourceUnavailable,
    get_public_claim_historical_profile_intelligence,
    PTLIISHandoffNotFound,
    PTLIISHandoffIntegrityNotEstablished,
    PTLIISHandoffSourceUnavailable,
    list_ptl_iis_disclosure_handoffs,
    get_ptl_iis_disclosure_handoff,
    create_draft_snapshot,
    create_publication_draft,
    create_relationship,
    create_subject,
    create_account_subject,
    list_account_subject_candidates,
    end_relationship,
    get_profile_configuration,
    get_relationship_graph,
    get_subject,
    list_publication_drafts,
    list_public_claim_records,
    get_public_claim_cei_detail,
    list_relationships,
    list_subjects,
    set_profile_configuration,
    update_subject,
)


router = APIRouter(
    prefix="/workspaces/{workspace_id}/public-trust-layer",
    tags=["Public Trust Layer"],
)

def _ptl_gate(key: str):
    return require_v2_optional_mapped_entitlement(key, *PTL_ENTITLEMENT_RESOURCE_MAPPINGS[key])

_PTL_PROFILE_PAGE = _ptl_gate("feature.public_trust.page.fund_institution_strategy_profile.access")
_PTL_CLAIMS_PAGE = _ptl_gate("feature.public_trust.page.public_claims_verification_records.access")
_PTL_EVIDENCE_PAGE = _ptl_gate("feature.public_trust.page.evidence_transparency_provenance.access")
_PTL_TRUST_PAGE = _ptl_gate("feature.public_trust.page.trust_intelligence_disclosure.access")
_PTL_REPORTS_PAGE = _ptl_gate("feature.public_trust.page.institutional_reports_certificates_evidence_packages.access")
_PTL_GOVERNANCE_PAGE = _ptl_gate("feature.public_trust.page.publication_sharing_disclosure_governance.access")
_PTL_PROVENANCE_READ = _ptl_gate("feature.public_trust.provenance.read")
_PTL_TRUST_DISCLOSURE_READ = _ptl_gate("feature.public_trust.trust_disclosure.read")
_PTL_PROFILE_PUBLISH = _ptl_gate("feature.public_trust.profile.publish")
_PTL_DISCLOSURE_MANAGE = _ptl_gate("feature.public_trust.disclosure.manage")
_PTL_ACCOUNT_SUBJECT_MANAGE = _ptl_gate("feature.public_trust.account_subject.manage")

# Linking a PTL institution to an IEC identity requires both PTL Operating
# access (the route policy) and the same IEC read capability/feature gate used
# by the institutional-identity register. This dependency is scoped only to
# the linked-creation operation; unlinked institutions, funds and strategies
# retain the existing PTL subject-creation contract.
_PTL_IEC_PROFILE_READ = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_READ,
    "feature.evidence.acquisition.institutional_connectivity.access",
)
_CLAIMS_READ = require_v2_capability_and_optional_entitlement(
    CLAIMS_READ,
    "feature.claim_operations.access",
)

def _raise_domain_error(exc: Exception) -> None:
    if isinstance(exc, PTLNotFound):
        raise HTTPException(status_code=404, detail={"code": "ptl_resource_not_found", "message": str(exc)}) from exc
    if isinstance(exc, PTLConflict):
        raise HTTPException(status_code=409, detail={"code": "ptl_state_conflict", "message": str(exc)}) from exc
    if isinstance(exc, PTLValidationError):
        raise HTTPException(status_code=422, detail={"code": "ptl_validation_error", "message": str(exc)}) from exc
    raise exc


@router.get("/subjects")
def get_ptl_subjects(
    workspace_id: int,
    subject_type: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.list")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    try:
        return list_subjects(
            db,
            workspace_id=workspace_id,
            subject_type=subject_type,
            page=page,
            page_size=page_size,
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/subjects", status_code=201)
def post_ptl_subject(
    workspace_id: int,
    payload: PTLSubjectCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.create")),
):
    try:
        return create_subject(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            **payload.model_dump(),
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/subjects/linked-institution", status_code=201)
def post_ptl_linked_institution_subject(
    workspace_id: int,
    payload: PTLLinkedInstitutionSubjectCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.create_linked_institution")),
    _iec_access=Depends(_PTL_IEC_PROFILE_READ),
):
    try:
        return create_subject(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            **payload.model_dump(),
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.get("/account-subject-candidates")
def get_ptl_account_subject_candidates(
    workspace_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.list")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    """List canonical workspace accounts that may receive an internal PTL profile."""
    try:
        return list_account_subject_candidates(
            db, workspace_id=workspace_id, page=page, page_size=page_size
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/subjects/account", status_code=201)
def post_ptl_account_subject(
    workspace_id: int,
    payload: PTLAccountSubjectCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.create")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
    commercial_entitlement_access_2: V2WorkspaceAuthorization = Depends(_PTL_ACCOUNT_SUBJECT_MANAGE),
):
    """Create a PTL ACCOUNT subject from a verified canonical workspace account."""
    try:
        return create_account_subject(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            workspace_account_id=payload.workspace_account_id,
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.get("/subjects/{subject_id}")
def get_ptl_subject(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    try:
        with timed_stage("ptl.profile.subject.service_read"):
            return get_subject(db, workspace_id=workspace_id, subject_id=subject_id)
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.patch("/subjects/{subject_id}")
def patch_ptl_subject(
    workspace_id: int,
    subject_id: UUID,
    payload: PTLSubjectUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.update")),
):
    try:
        return update_subject(
            db,
            workspace_id=workspace_id,
            subject_id=subject_id,
            actor_user_id=access.user_id,
            **payload.model_dump(),
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/subjects/{subject_id}/activate")
def post_ptl_subject_activate(
    workspace_id: int,
    subject_id: UUID,
    payload: PTLSubjectActivationRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.activate")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    try:
        return activate_subject(
            db,
            workspace_id=workspace_id,
            subject_id=subject_id,
            actor_user_id=access.user_id,
            **payload.model_dump(),
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.get("/subjects/{subject_id}/relationships")
def get_ptl_relationships(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.relationships.list")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
    include_related_subjects: bool = False,
):
    try:
        if include_related_subjects:
            with timed_stage("ptl.profile.relationships.graph_read"):
                return get_relationship_graph(
                    db,
                    workspace_id=workspace_id,
                    subject_id=subject_id,
                )
        with timed_stage("ptl.profile.relationships.list_read"):
            return {"items": list_relationships(db, workspace_id=workspace_id, subject_id=subject_id)}
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/subjects/{subject_id}/relationships", status_code=201)
def post_ptl_relationship(
    workspace_id: int,
    subject_id: UUID,
    payload: PTLRelationshipCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.relationships.create")),
):
    try:
        return create_relationship(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            source_subject_id=subject_id,
            **payload.model_dump(),
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/relationships/{relationship_id}/end")
def post_ptl_relationship_end(
    workspace_id: int,
    relationship_id: UUID,
    payload: PTLRelationshipEnd,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.relationships.end")),
):
    try:
        return end_relationship(
            db,
            workspace_id=workspace_id,
            relationship_id=relationship_id,
            actor_user_id=access.user_id,
            effective_to=payload.effective_to,
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.get("/subjects/{subject_id}/profile-configuration")
def get_ptl_profile_configuration(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.profile_configuration.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    try:
        return get_profile_configuration(db, workspace_id=workspace_id, subject_id=subject_id)
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.put("/subjects/{subject_id}/profile-configuration")
def put_ptl_profile_configuration(
    workspace_id: int,
    subject_id: UUID,
    payload: PTLProfileConfigurationUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.profile_configuration.update")),
):
    try:
        return set_profile_configuration(
            db,
            workspace_id=workspace_id,
            subject_id=subject_id,
            actor_user_id=access.user_id,
            **payload.model_dump(),
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.get("/subjects/{subject_id}/ownership-structure")
def get_ptl_ownership_structure(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.read")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    try:
        return get_ownership_structure(db, workspace_id=workspace_id, subject_id=subject_id)
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.put("/subjects/{subject_id}/ownership-structure")
def put_ptl_ownership_structure(
    workspace_id: int,
    subject_id: UUID,
    payload: PTLOwnershipStructureUpsert,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.update")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    try:
        return save_ownership_structure_draft(
            db,
            workspace_id=workspace_id,
            subject_id=subject_id,
            actor_user_id=access.user_id,
            payload=payload,
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/subjects/{subject_id}/ownership-structure/submit")
def post_ptl_ownership_structure_submit(
    workspace_id: int,
    subject_id: UUID,
    payload: PTLOwnershipStructureSubmit,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.update")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    try:
        return submit_ownership_structure(
            db,
            workspace_id=workspace_id,
            subject_id=subject_id,
            actor_user_id=access.user_id,
            payload=payload,
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/subjects/{subject_id}/ownership-structure/review")
def post_ptl_ownership_structure_review(
    workspace_id: int,
    subject_id: UUID,
    payload: PTLOwnershipStructureReview,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.update")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    try:
        return review_ownership_structure(
            db,
            workspace_id=workspace_id,
            subject_id=subject_id,
            actor_user_id=access.user_id,
            payload=payload,
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/subjects/{subject_id}/ownership-structure/withdraw")
def post_ptl_ownership_structure_withdraw(
    workspace_id: int,
    subject_id: UUID,
    payload: PTLOwnershipStructureWithdraw,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.subjects.update")),
    commercial_entitlement_access: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    try:
        return withdraw_ownership_structure(
            db,
            workspace_id=workspace_id,
            subject_id=subject_id,
            actor_user_id=access.user_id,
            payload=payload,
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.get("/publication-drafts")
def get_ptl_publication_drafts(
    workspace_id: int,
    subject_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.publication_drafts.list")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_GOVERNANCE_PAGE),
):
    try:
        with timed_stage("ptl.profile.publication_drafts.service_read"):
            items = list_publication_drafts(db, workspace_id=workspace_id, subject_id=subject_id)
        return {"items": items}
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/subjects/{subject_id}/publication-drafts", status_code=201)
def post_ptl_publication_draft(
    workspace_id: int,
    subject_id: UUID,
    payload: PTLPublicationDraftCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.publication_drafts.create")),
):
    # The explicit confirmation field prevents accidentally treating a subject
    # record as a published profile. This endpoint creates an internal draft only.
    try:
        return create_publication_draft(
            db,
            workspace_id=workspace_id,
            subject_id=subject_id,
            actor_user_id=access.user_id,
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.post("/publication-drafts/{publication_id}/snapshots", status_code=201)
def post_ptl_draft_snapshot(
    workspace_id: int,
    publication_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.publication_drafts.snapshot.create")),
):
    try:
        return create_draft_snapshot(
            db,
            workspace_id=workspace_id,
            publication_id=publication_id,
            actor_user_id=access.user_id,
        )
    except (PTLNotFound, PTLConflict, PTLValidationError) as exc:
        _raise_domain_error(exc)


@router.get("/public-claims")
def get_ptl_public_claim_records(
    workspace_id: int,
    search: str | None = Query(default=None, max_length=200),
    claim_type: str | None = Query(default=None, max_length=64),
    pillar_number: int | None = Query(default=None, ge=1, le=12),
    include_summary: bool = Query(default=False),
    include_cei_detail: bool = Query(default=False),
    claim_id: int | None = Query(default=None, gt=0),
    version_number: int | None = Query(default=None, gt=0),
    sort: str = Query(default="NEWEST", pattern="^(NEWEST|OLDEST)$"),
    page_size: int = Query(default=20, ge=1, le=50),
    cursor: str | None = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.public_claims.list")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_CLAIMS_PAGE),
    claims_read_access: V2WorkspaceAuthorization = Depends(_CLAIMS_READ),
):
    """Internal PTL claims directory and exact-version, bounded CEI inspection.

    LOCKED/PUBLIC is Claim Operations lifecycle/visibility, not PTL publication.
    CEI detail is protected by the Claims read capability and is not exposed by
    the external public verification route.
    """
    try:
        if include_cei_detail:
            if claim_id is None or version_number is None or cursor is not None or pillar_number is not None or search is not None or claim_type is not None or include_summary:
                raise ValueError("CEI detail requires exactly one claim_id and version_number without directory filters.")
            return get_public_claim_cei_detail(
                db,
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
        if claim_id is not None or version_number is not None:
            raise ValueError("claim_id and version_number are only accepted with include_cei_detail=true.")
        return list_public_claim_records(
            db,
            ucs=ucs,
            workspace_id=workspace_id,
            page_size=page_size,
            cursor=cursor,
            sort=sort,
            search=search,
            claim_type=claim_type,
            pillar_number=pillar_number,
            include_summary=include_summary,
        )
    except PTLClaimSourceUnavailable as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_canonical_claim_source_unavailable", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "ptl_public_claim_filter_invalid", "message": str(exc)},
        ) from exc
    except (RuntimeError, SQLAlchemyError) as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_canonical_claim_source_unavailable", "message": "The canonical Claim Operations source is temporarily unavailable."},
        ) from exc


@router.get("/public-claims/{claim_id}/versions/{version_number}/evidence-transparency")
def get_ptl_public_claim_evidence_transparency(
    workspace_id: int,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.public_claims.evidence_transparency.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_EVIDENCE_PAGE),
    commercial_entitlement_access_2: V2WorkspaceAuthorization = Depends(_PTL_PROVENANCE_READ),
):
    """Return a workspace-internal, read-only Level-1 evidence transparency preview."""
    try:
        return get_public_claim_evidence_transparency(
            db,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
    except PTLEvidenceNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_evidence_transparency_not_found", "message": str(exc)},
        ) from exc
    except PTLEvidenceSourceUnavailable as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_evidence_transparency_source_unavailable", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "ptl_evidence_transparency_filter_invalid", "message": str(exc)},
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_evidence_transparency_source_unavailable", "message": "The canonical evidence transparency sources are temporarily unavailable."},
        ) from exc


@router.get("/public-claims/{claim_id}/versions/{version_number}/trust-intelligence-disclosure")
def get_ptl_public_claim_trust_intelligence_disclosure(
    workspace_id: int,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.public_claims.trust_intelligence.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_TRUST_PAGE),
    commercial_entitlement_access_2: V2WorkspaceAuthorization = Depends(_PTL_TRUST_DISCLOSURE_READ),
):
    """Return an internal-only preview of the exact canonical TI claim snapshot."""
    try:
        return get_public_claim_trust_intelligence_disclosure(
            db,
            ucs=ucs,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
    except PTLTrustIntelligenceNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_trust_intelligence_not_found", "message": str(exc)},
        ) from exc
    except PTLTrustIntelligenceSourceUnavailable as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_trust_intelligence_source_unavailable", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "ptl_trust_intelligence_request_invalid", "message": str(exc)},
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_trust_intelligence_source_unavailable", "message": "The canonical Trust Intelligence source is temporarily unavailable."},
        ) from exc


@router.get("/public-claims/{claim_id}/versions/{version_number}/historical-profile-intelligence")
def get_ptl_public_claim_historical_profile_intelligence(
    workspace_id: int,
    claim_id: int,
    version_number: int,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    record_type: str | None = Query(default=None, max_length=64),
    search: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    claim_operations_access: V2WorkspaceAuthorization = Depends(
        require_v2_domain_access("claim_operations", "read_only")
    ),
    market_environment_access: V2WorkspaceAuthorization = Depends(
        require_market_environment_page_access(
            "claim_context",
            operation_entitlements=("feature.market_environment.claim_context.read",),
            requires_market_data=True,
            requires_advanced_mode=False,
        )
    ),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.public_claims.historical_intelligence.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_PROFILE_PAGE),
):
    """Return an internal historical preview for the exact public claim version.

    Reads exact UCS, Market Environment, DAS and Temporal Trust sources.
    Market Environment and Claim Operations access are enforced independently
    to match the canonical claim-context route.
    """
    try:
        return get_public_claim_historical_profile_intelligence(
            db,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            start_date=start_date,
            end_date=end_date,
            record_type=record_type,
            search=search,
            page=page,
            page_size=page_size,
        )
    except PTLHistoricalIntelligenceNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_historical_profile_not_found", "message": str(exc)},
        ) from exc
    except PTLHistoricalIntelligenceSourceUnavailable as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_historical_profile_source_unavailable", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "ptl_historical_profile_filter_invalid", "message": str(exc)},
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_historical_profile_source_unavailable", "message": "The canonical historical profile sources are temporarily unavailable."},
        ) from exc


@router.get("/investigation-disclosure-handoffs")
def get_ptl_investigation_disclosure_handoffs(
    workspace_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=50),
    db: Session = Depends(get_db),
    read_access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.iis_handoffs.list")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_REPORTS_PAGE),
):
    """Read-only review inbox for accepted, verified, unpublished IIS handoffs.

    Ordinary PTL read access is insufficient: the endpoint also requires the
    separate PUBLIC_TRUST_LAYER:PUBLISH elevated permission. No action here
    approves, publishes, distributes, revokes or generates a public URL.
    """
    try:
        return list_ptl_iis_disclosure_handoffs(
            db,
            workspace_id=workspace_id,
            page=page,
            page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "ptl_iis_handoff_filter_invalid", "message": str(exc)},
        ) from exc
    except (PTLIISHandoffIntegrityNotEstablished,) as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_iis_handoff_integrity_not_established", "message": str(exc)},
        ) from exc
    except PTLIISHandoffSourceUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_iis_handoff_source_unavailable", "message": str(exc)},
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_iis_handoff_source_unavailable", "message": "The canonical IIS disclosure handoff source is temporarily unavailable."},
        ) from exc


@router.get("/investigation-disclosure-handoffs/{handoff_id}")
def get_ptl_investigation_disclosure_handoff(
    workspace_id: int,
    handoff_id: str,
    db: Session = Depends(get_db),
    read_access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.iis_handoffs.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_REPORTS_PAGE),
):
    """Read one exactly verified IIS handoff; invalid records fail closed."""
    try:
        return get_ptl_iis_disclosure_handoff(
            db,
            workspace_id=workspace_id,
            handoff_id=handoff_id,
        )
    except PTLIISHandoffNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_iis_handoff_not_found", "message": "Investigation disclosure handoff not found."},
        ) from exc
    except PTLIISHandoffIntegrityNotEstablished as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_iis_handoff_integrity_not_established", "message": str(exc)},
        ) from exc
    except PTLIISHandoffSourceUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_iis_handoff_source_unavailable", "message": str(exc)},
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_iis_handoff_source_unavailable", "message": "The canonical IIS disclosure handoff source is temporarily unavailable."},
        ) from exc


# PTL-07 — private, workspace-scoped artifact generation and retrieval.
# Every artifact is an internal preview. PTL-08 owns publication/sharing controls.
def _raise_artifact_error(exc: Exception) -> None:
    if isinstance(exc, PTLArtifactNotFound):
        raise HTTPException(status_code=404, detail={"code": "ptl_artifact_not_found", "message": str(exc)}) from exc
    if isinstance(exc, PTLArtifactConflict):
        raise HTTPException(status_code=409, detail={"code": "ptl_artifact_conflict", "message": str(exc)}) from exc
    if isinstance(exc, PTLArtifactValidationError):
        raise HTTPException(status_code=422, detail={"code": "ptl_artifact_validation_error", "message": str(exc)}) from exc
    if isinstance(exc, PTLArtifactSourceUnavailable):
        raise HTTPException(status_code=503, detail={"code": "ptl_artifact_source_unavailable", "message": str(exc)}) from exc
    raise exc


@router.get("/artifacts")
def get_ptl_artifacts(
    workspace_id: int,
    artifact_type: str | None = Query(default=None, max_length=48),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.artifacts.list")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_REPORTS_PAGE),
):
    from app.services.public_trust_layer_v2.services.artifact_service import list_artifacts

    try:
        return list_artifacts(db, workspace_id=workspace_id, page=page, page_size=page_size, artifact_type=artifact_type)
    except (PTLArtifactNotFound, PTLArtifactConflict, PTLArtifactValidationError, PTLArtifactSourceUnavailable) as exc:
        _raise_artifact_error(exc)


@router.post("/artifacts", status_code=201)
def post_ptl_artifact(
    workspace_id: int,
    payload: PTLArtifactCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.artifacts.create")),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
    _artifact_integrity_runtime=Depends(get_ptl_artifact_integrity_runtime),
):
    from app.services.public_trust_layer_v2.services.artifact_service import create_artifact

    try:
        return create_artifact(db, ucs=ucs, workspace_id=workspace_id, actor_user_id=access.user_id, payload=payload)
    except (PTLArtifactNotFound, PTLArtifactConflict, PTLArtifactValidationError, PTLArtifactSourceUnavailable) as exc:
        _raise_artifact_error(exc)


@router.get("/artifacts/{artifact_id}")
def get_ptl_artifact(
    workspace_id: int,
    artifact_id: UUID,
    artifact_version: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.artifacts.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_REPORTS_PAGE),
    integrity_db: Session = Depends(get_artifact_integrity_db),
):
    from app.services.public_trust_layer_v2.services.artifact_service import get_artifact

    try:
        artifact = get_artifact(db, workspace_id=workspace_id, artifact_id=artifact_id, artifact_version=artifact_version)
        link = artifact.get("integrity")
        if not isinstance(link, dict):
            artifact["integrity_verification"] = {
                "verification_status": "NOT_REGISTERED",
                "signature_valid": False,
                "signing_key_trusted_at_issuance": False,
                "scope_notice": "No AIV2 registration link is recorded for this PTL artifact version.",
            }
            return artifact
        try:
            artifact["integrity_verification"] = verify_registered_artifact(
                integrity_db,
                workspace_id=workspace_id,
                artifact_id=str(link.get("artifact_id") or ""),
                artifact_version=int(link.get("artifact_version") or 0),
                expected_manifest_sha256=str(link.get("manifest_sha256") or ""),
                expected_fields={
                    "artifact_version": int(artifact.get("artifact_version") or 0),
                    "producer_domain": "PUBLIC_TRUST_LAYER",
                    "producer_kind": str(artifact.get("artifact_type") or "").upper(),
                    "producer_artifact_ref": str(artifact.get("artifact_id") or ""),
                    "producer_version": "PTL_ARTIFACT_SERVICE/1.0.0",
                    "artifact_role": "PTL_INTERNAL_ARTIFACT",
                    "classification": str(artifact.get("classification") or "").upper(),
                    "file_name": str(artifact.get("file_name") or ""),
                    "media_type": str(artifact.get("media_type") or "").lower(),
                    "byte_length": int(artifact.get("byte_length") or 0),
                    "content_sha256": str(artifact.get("content_sha256") or "").lower(),
                },
            )
        except ArtifactIntegrityVerificationError as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "ptl_artifact_integrity_verification_failed", "message": "The PTL artifact could not be reconciled to a trusted AIV2 signature."},
            ) from exc
        return artifact
    except (PTLArtifactNotFound, PTLArtifactConflict, PTLArtifactValidationError, PTLArtifactSourceUnavailable) as exc:
        _raise_artifact_error(exc)


@router.get("/internal-verification/artifacts/{artifact_id}")
def get_internal_artifact_verification(
    workspace_id: int,
    artifact_id: UUID,
    artifact_version: int = Query(ge=1),
    certificate_id: str | None = Query(default=None, max_length=40),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.artifacts.internal_verification.read")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_REPORTS_PAGE),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
    integrity_db: Session = Depends(get_artifact_integrity_db),
):
    """Verify one exact internal PTL PDF and optional bound TVS certificate.

    This is an authenticated workspace operation, not a public proof endpoint.
    It does not read public-trust preferences, issue an AIV2 public grant,
    publish the report, enable external access, or return PDF bytes.
    """
    from app.models.public_trust_layer_v2 import PTLArtifactV2
    from app.services.public_trust_layer_v2.services.artifact_service import get_artifact
    from app.services.claim_operations_v2.public_verification import (
        PublicClaimVerificationService,
        PublicVerificationNotFound,
        PublicVerificationUnavailable,
    )

    try:
        artifact = get_artifact(
            db,
            workspace_id=workspace_id,
            artifact_id=artifact_id,
            artifact_version=artifact_version,
        )
    except (PTLArtifactNotFound, PTLArtifactConflict, PTLArtifactValidationError, PTLArtifactSourceUnavailable) as exc:
        _raise_artifact_error(exc)

    row = db.query(PTLArtifactV2).filter(
        PTLArtifactV2.workspace_id == workspace_id,
        PTLArtifactV2.artifact_id == artifact_id,
        PTLArtifactV2.artifact_version == artifact_version,
    ).first()
    allowed_types = {"VERIFICATION_CERTIFICATE", "INSTITUTIONAL_CLAIM_REPORT", "ALLOCATOR_DUE_DILIGENCE_REPORT"}
    if (
        row is None
        or row.artifact_type not in allowed_types
        or row.artifact_status != "GENERATED_INTERNAL_PREVIEW"
        or row.publication_authorized is not False
        or row.external_access_enabled is not False
        or row.media_type != "application/pdf"
        or not str(row.file_name or "").lower().endswith(".pdf")
    ):
        raise HTTPException(status_code=404, detail={"code": "internal_verification_artifact_not_found"})

    if certificate_id is not None:
        certificate_id = certificate_id.strip()
        lineage = row.source_lineage_json or {}
        if isinstance(lineage, str):
            try:
                lineage = json.loads(lineage)
            except (TypeError, ValueError):
                lineage = {}
        internal_refs = lineage.get("internal_source_refs", {}) if isinstance(lineage, dict) else {}
        if (
            row.artifact_type not in {"VERIFICATION_CERTIFICATE", "INSTITUTIONAL_CLAIM_REPORT"}
            or not isinstance(internal_refs, dict)
            or str(internal_refs.get("verification_certificate_id") or "").strip() != certificate_id
        ):
            raise HTTPException(status_code=404, detail={"code": "certificate_artifact_binding_not_found"})

    link = artifact.get("integrity")
    if not isinstance(link, dict):
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_artifact_integrity_not_registered", "message": "This exact PDF version has no AIV2 integrity registration."},
        )
    try:
        artifact_integrity = verify_registered_artifact(
            integrity_db,
            workspace_id=workspace_id,
            artifact_id=str(link.get("artifact_id") or ""),
            artifact_version=int(link.get("artifact_version") or 0),
            expected_manifest_sha256=str(link.get("manifest_sha256") or ""),
            expected_fields={
                "artifact_version": int(artifact.get("artifact_version") or 0),
                "producer_domain": "PUBLIC_TRUST_LAYER",
                "producer_kind": str(artifact.get("artifact_type") or "").upper(),
                "producer_artifact_ref": str(artifact.get("artifact_id") or ""),
                "producer_version": "PTL_ARTIFACT_SERVICE/1.0.0",
                "artifact_role": "PTL_INTERNAL_ARTIFACT",
                "classification": str(artifact.get("classification") or "").upper(),
                "file_name": str(artifact.get("file_name") or ""),
                "media_type": str(artifact.get("media_type") or "").lower(),
                "byte_length": int(artifact.get("byte_length") or 0),
                "content_sha256": str(artifact.get("content_sha256") or "").lower(),
            },
        )
    except ArtifactIntegrityVerificationError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ptl_artifact_integrity_verification_failed", "message": "The PTL artifact could not be reconciled to a trusted AIV2 signature."},
        ) from exc

    claim_record = None
    if certificate_id is not None:
        verifier = PublicClaimVerificationService(
            db=db,
            ucs=ucs,
            authorized_workspace_id=workspace_id,
        )
        try:
            claim_record = asdict(verifier.resolve(certificate_id))
        except PublicVerificationNotFound as exc:
            raise HTTPException(status_code=404, detail={"code": "internal_claim_verification_not_found", "message": str(exc)}) from exc
        except PublicVerificationUnavailable as exc:
            raise HTTPException(status_code=409, detail={"code": "internal_claim_verification_unavailable", "message": str(exc)}) from exc

    return JSONResponse(
        content=jsonable_encoder({
            "workspace_id": workspace_id,
            "artifact": {
                "artifact_id": str(artifact_id),
                "artifact_version": artifact_version,
                "artifact_type": artifact.get("artifact_type"),
                "title": artifact.get("title"),
                "file_name": artifact.get("file_name"),
                "content_sha256": artifact.get("content_sha256"),
                "byte_length": artifact.get("byte_length"),
                "publication_authorized": False,
                "external_access_enabled": False,
            },
            "artifact_integrity": artifact_integrity,
            "claim_verification": claim_record,
            "verification_mode": "AUTHENTICATED_WORKSPACE_INTERNAL_PREVIEW",
            "document_access": "NOT_AUTHORIZED",
        }),
        headers={
            "Cache-Control": "private, no-store, max-age=0",
            "X-Content-Type-Options": "nosniff",
            "X-PTL-Publication-Authorized": "false",
            "X-PTL-External-Access": "disabled",
            "X-TTL-Document-Access": "NOT_AUTHORIZED",
        },
    )


@router.get("/artifacts/{artifact_id}/download")
def download_ptl_artifact(
    workspace_id: int,
    artifact_id: UUID,
    artifact_version: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("ptl.artifacts.download")),
    commercial_entitlement_access_1: V2WorkspaceAuthorization = Depends(_PTL_REPORTS_PAGE),
    _artifact_integrity_runtime=Depends(get_ptl_artifact_integrity_runtime),
):
    from app.services.public_trust_layer_v2.services.artifact_service import load_artifact_bytes

    try:
        metadata, content = load_artifact_bytes(db, workspace_id=workspace_id, artifact_id=artifact_id, artifact_version=artifact_version, actor_user_id=access.user_id)
    except (PTLArtifactNotFound, PTLArtifactConflict, PTLArtifactValidationError, PTLArtifactSourceUnavailable) as exc:
        _raise_artifact_error(exc)
    filename = re.sub(r"[^A-Za-z0-9._-]", "_", str(metadata.get("file_name") or "ptl-artifact.bin"))[:180]
    return Response(
        content=content,
        media_type=str(metadata.get("media_type") or "application/octet-stream"),
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store, max-age=0",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "X-PTL-Publication-Authorized": "false",
            "X-PTL-External-Access": "disabled",
        },
    )
