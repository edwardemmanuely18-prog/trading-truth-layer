"""Institutional Workspace Settings V2 API.

Commercial settings are deliberately excluded. Billing V2 and Entitlements V2
remain independent implementation boundaries.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability_and_optional_mapped_entitlement,
    require_v2_workspace_access,
)
from app.core.db import get_db
from app.services.artifact_integrity_v2.request_bootstrap import get_dg_archival_artifact_integrity_runtime
from app.schemas.workspace_settings_v2 import (
    WorkspaceIdentityUpdate,
    WorkspaceRegionalSettingsUpdate,
    WorkspaceInstitutionalProfileUpdate,
    WorkspacePublicTrustPreferencesUpdate,
    INSTITUTIONAL_PROFILE_FIELDS,
)
from app.services.authorization_v2.capabilities import (
    ADMIN_AUDIT_READ,
    IDENTITY_MANAGE,
    IDENTITY_READ,
    WORKSPACE_ADMIN_READ,
    WORKSPACE_SETTINGS_MANAGE,
    DATA_GOVERNANCE_READ,
    DATA_GOVERNANCE_CLASSIFICATION_MANAGE,
    DATA_GOVERNANCE_RETENTION_MANAGE,
    DATA_GOVERNANCE_DISPOSITION_REQUEST,
    DATA_GOVERNANCE_DISPOSITION_DECIDE,
    DATA_GOVERNANCE_DISPOSITION_EXECUTE,
)
from app.schemas.data_governance_v2 import (
    DataGovernanceClassificationUpdate,
    RetentionPolicyCreate,
    RetentionPolicyVersionCreate,
    RetentionPolicySubmissionCreate,
    RetentionPolicyDecisionCreate,
    RetentionPolicyActivationCreate,
    RetentionEvaluationRequest,
    RecordArchiveCreate,
    DispositionRequestCreate,
    DispositionDecisionCreate,
    DispositionCancelCreate,
)
from app.services.data_governance_v2 import (
    DataGovernanceConflict,
    DataGovernanceNotFound,
    get_data_governance_overview,
    update_record_classification,
    create_retention_policy,
    create_retention_policy_version,
    submit_retention_policy_version,
    decide_retention_policy_submission,
    activate_retention_policy_version,
    DataGovernanceSourceContextError,
    get_workspace_source_record_page,
    RetentionEvaluationConflict,
    RetentionEvaluationNotFound,
    evaluate_workspace_retention_records,
    get_workspace_retention_evaluation_page,
    get_workspace_retention_evaluation_history_page,
    ArchiveNotFound, ArchiveConflict, ArchiveNotReady,
    create_record_archive, get_record_archive, list_record_archives,
    DispositionNotFound, DispositionConflict, DispositionNotEligible,
    assess_disposition_eligibility, create_disposition_request,
    list_dispositions, get_disposition, decide_disposition_request,
    cancel_disposition_request, execute_disposition,
)
from app.services.data_governance_v2.support_acquisition import (
    get_workspace_source_support_record_page,
)

from app.services.workspace_settings_v2 import (
    WorkspaceSettingsConflict,
    WorkspaceSettingsNotFound,
    get_workspace_settings_overview,
    get_workspace_settings_audit_page,
    get_workspace_time_context,
    update_workspace_identity,
    update_workspace_regional_preferences,
    get_workspace_institutional_profile,
    update_workspace_institutional_profile,
    get_workspace_public_trust_preferences,
    update_workspace_public_trust_preferences,
    WorkspacePublicTrustSettingsConflict,
    WorkspacePublicTrustSettingsNotFound,
)

router = APIRouter(tags=["Institutional Workspace Settings V2"])



@router.get("/workspaces/{workspace_id}/settings/v2/overview")
def read_workspace_settings_overview(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            WORKSPACE_ADMIN_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return get_workspace_settings_overview(
            db,
            workspace_id=workspace_id,
            can_manage_identity=IDENTITY_MANAGE in access.effective_access.capabilities,
            can_manage_regional_reporting=WORKSPACE_SETTINGS_MANAGE in access.effective_access.capabilities,
            can_read_audit=ADMIN_AUDIT_READ in access.effective_access.capabilities,
            can_read_institutional_profile=IDENTITY_READ in access.effective_access.capabilities,
            can_manage_institutional_profile=IDENTITY_MANAGE in access.effective_access.capabilities,
        )
    except WorkspaceSettingsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/settings/v2/audit")
def read_workspace_settings_audit(
    workspace_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            ADMIN_AUDIT_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    """Return a page of workspace Settings events to authorized audit readers."""
    try:
        return get_workspace_settings_audit_page(
            db,
            workspace_id=workspace_id,
            page=page,
            page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/settings/v2/public-trust")
def read_workspace_public_trust_preferences(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            WORKSPACE_ADMIN_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return get_workspace_public_trust_preferences(
            db,
            workspace_id=workspace_id,
            can_manage=WORKSPACE_SETTINGS_MANAGE in access.effective_access.capabilities,
        )
    except WorkspacePublicTrustSettingsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/workspaces/{workspace_id}/settings/v2/public-trust")
def patch_workspace_public_trust_preferences(
    workspace_id: int,
    payload: WorkspacePublicTrustPreferencesUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            WORKSPACE_SETTINGS_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    supplied = payload.model_fields_set.intersection({
        "public_profile_publication",
        "public_reports_and_certificates",
        "registered_recipient_file_distribution",
        "public_artifact_verification",
    })
    updates = {field: getattr(payload, field) for field in supplied}
    try:
        return update_workspace_public_trust_preferences(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            expected_version=payload.expected_version,
            updates=updates,
            change_reason=payload.change_reason,
            can_manage=True,
        )
    except WorkspacePublicTrustSettingsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkspacePublicTrustSettingsConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "stale_public_trust_preferences", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch("/workspaces/{workspace_id}/settings/v2/identity")
def patch_workspace_settings_identity(
    workspace_id: int,
    payload: WorkspaceIdentityUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            IDENTITY_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    supplied = payload.model_fields_set
    try:
        return update_workspace_identity(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            expected_updated_at=payload.expected_updated_at,
            can_read_audit=ADMIN_AUDIT_READ in access.effective_access.capabilities,
            can_manage_regional_reporting=WORKSPACE_SETTINGS_MANAGE in access.effective_access.capabilities,
            can_read_institutional_profile=IDENTITY_READ in access.effective_access.capabilities,
            can_manage_institutional_profile=IDENTITY_MANAGE in access.effective_access.capabilities,
            change_reason=payload.change_reason,
            name=payload.name,
            description=payload.description,
            update_name="name" in supplied,
            update_description="description" in supplied,
        )
    except WorkspaceSettingsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkspaceSettingsConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "stale_workspace_settings",
                "message": str(exc),
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/settings/v2/context")
def read_workspace_time_context(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    """Read the minimal time context available to every active workspace member."""
    try:
        return get_workspace_time_context(db, workspace_id=workspace_id)
    except WorkspaceSettingsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/workspaces/{workspace_id}/settings/v2/regional")
def patch_workspace_settings_regional(
    workspace_id: int,
    payload: WorkspaceRegionalSettingsUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            WORKSPACE_SETTINGS_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return update_workspace_regional_preferences(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            expected_preferences_updated_at=payload.expected_preferences_updated_at,
            timezone_name=payload.timezone,
            language=payload.language,
            date_format=payload.date_format,
            currency=payload.currency,
            change_reason=payload.change_reason,
            can_read_audit=ADMIN_AUDIT_READ in access.effective_access.capabilities,
            can_manage_identity=IDENTITY_MANAGE in access.effective_access.capabilities,
            can_read_institutional_profile=IDENTITY_READ in access.effective_access.capabilities,
            can_manage_institutional_profile=IDENTITY_MANAGE in access.effective_access.capabilities,
        )
    except WorkspaceSettingsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkspaceSettingsConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "stale_workspace_regional_settings", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/settings/v2/institutional-profile")
def read_workspace_institutional_profile(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            IDENTITY_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    """Read legal, organizational and brand profile for the authorized workspace."""
    try:
        return get_workspace_institutional_profile(db, workspace_id=workspace_id)
    except WorkspaceSettingsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/workspaces/{workspace_id}/settings/v2/institutional-profile")
def patch_workspace_institutional_profile(
    workspace_id: int,
    payload: WorkspaceInstitutionalProfileUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            IDENTITY_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    supplied_fields = payload.model_fields_set.intersection(INSTITUTIONAL_PROFILE_FIELDS)
    updates = {field: getattr(payload, field) for field in supplied_fields}
    try:
        return update_workspace_institutional_profile(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            expected_version=payload.expected_version,
            updates=updates,
            change_reason=payload.change_reason,
        )
    except WorkspaceSettingsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkspaceSettingsConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "stale_institutional_profile", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# DATA GOVERNANCE DG-03 — registry and retention policy draft foundation.
@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/overview")
def read_workspace_data_governance_overview(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    return get_data_governance_overview(
        db,
        workspace_id=workspace_id,
        can_manage_classifications=DATA_GOVERNANCE_CLASSIFICATION_MANAGE in access.effective_access.capabilities,
        can_manage_retention=DATA_GOVERNANCE_RETENTION_MANAGE in access.effective_access.capabilities,
        can_request_disposition=DATA_GOVERNANCE_DISPOSITION_REQUEST in access.effective_access.capabilities,
        can_decide_disposition=DATA_GOVERNANCE_DISPOSITION_DECIDE in access.effective_access.capabilities,
        can_execute_disposition=DATA_GOVERNANCE_DISPOSITION_EXECUTE in access.effective_access.capabilities,
    )


@router.put("/workspaces/{workspace_id}/settings/v2/data-governance/classifications/{record_type_code}")
def put_workspace_data_governance_classification(
    workspace_id: int,
    record_type_code: str,
    payload: DataGovernanceClassificationUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_CLASSIFICATION_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return update_record_classification(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            record_type_code=record_type_code,
            expected_version=payload.expected_version,
            classification_level=payload.classification_level,
            sensitivity_level=payload.sensitivity_level,
            rationale=payload.rationale,
            legal_basis_reference=payload.legal_basis_reference,
            change_reason=payload.change_reason,
        )
    except DataGovernanceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DataGovernanceConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "data_governance_classification_conflict", "message": str(exc)}) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies")
def post_workspace_data_governance_retention_policy(
    workspace_id: int,
    payload: RetentionPolicyCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_RETENTION_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return create_retention_policy(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            payload=payload.model_dump(),
        )
    except DataGovernanceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DataGovernanceConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "data_governance_retention_policy_conflict", "message": str(exc)}) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/versions")
def post_workspace_data_governance_retention_policy_version(
    workspace_id: int,
    policy_id: UUID,
    payload: RetentionPolicyVersionCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_RETENTION_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return create_retention_policy_version(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            policy_id=str(policy_id),
            expected_latest_version=payload.expected_latest_version,
            payload=payload.model_dump(exclude={"expected_latest_version"}),
        )
    except DataGovernanceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DataGovernanceConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "data_governance_retention_version_conflict", "message": str(exc)}) from exc


# DATA GOVERNANCE DG-04A — bounded, read-only root-record metadata acquisition.
@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}")
def read_workspace_data_governance_source_records(
    workspace_id: int,
    record_type_code: str,
    page_size: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    """Read a bounded, allowlisted root metadata page after canonical V2 authorization."""
    try:
        return get_workspace_source_record_page(
            db,
            workspace_id=workspace_id,
            record_type_code=record_type_code,
            page_size=page_size,
            offset=offset,
        )
    except DataGovernanceSourceContextError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "data_governance_source_context_invalid", "message": str(exc)},
        ) from exc
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "data_governance_source_not_registered", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "data_governance_source_request_invalid", "message": str(exc)},
        ) from exc


# DATA GOVERNANCE DG-04B — bounded, read-only parent/composite-scoped support relation acquisition.
@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}/relations/{source_relation}")
def read_workspace_data_governance_support_records(
    workspace_id: int,
    record_type_code: str,
    source_relation: str,
    page_size: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    """Read a bounded support-relation page using its static workspace/parent scope."""
    try:
        return get_workspace_source_support_record_page(
            db,
            workspace_id=workspace_id,
            record_type_code=record_type_code,
            source_relation=source_relation,
            page_size=page_size,
            offset=offset,
        )
    except DataGovernanceSourceContextError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "data_governance_source_context_invalid", "message": str(exc)},
        ) from exc
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "data_governance_source_not_registered", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "data_governance_source_request_invalid", "message": str(exc)},
        ) from exc



# DATA GOVERNANCE DG-07 — bounded record-level evaluation and current results.
@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluations")
def read_workspace_data_governance_retention_evaluations(
    workspace_id: int,
    record_type_code: str | None = Query(default=None, min_length=3, max_length=64),
    record_status: str | None = Query(default=None, min_length=3, max_length=40),
    page_size: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return get_workspace_retention_evaluation_page(
            db,
            workspace_id=workspace_id,
            record_type_code=record_type_code,
            record_status=record_status,
            page_size=page_size,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluation-history")
def read_workspace_data_governance_retention_evaluation_history(
    workspace_id: int,
    record_type_code: str | None = Query(default=None, min_length=3, max_length=64),
    page_size: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return get_workspace_retention_evaluation_history_page(
            db,
            workspace_id=workspace_id,
            record_type_code=record_type_code,
            page_size=page_size,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluations/{record_type_code}/evaluate")
def post_workspace_data_governance_retention_evaluation(
    workspace_id: int,
    record_type_code: str,
    payload: RetentionEvaluationRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_RETENTION_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return evaluate_workspace_retention_records(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            record_type_code=record_type_code,
            page_size=payload.page_size,
            offset=payload.offset,
        )
    except RetentionEvaluationNotFound as exc:
        raise HTTPException(status_code=409, detail={"code": "retention_policy_not_active", "message": str(exc)}) from exc
    except RetentionEvaluationConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "retention_evaluation_conflict", "message": str(exc)}) from exc
    except DataGovernanceSourceContextError as exc:
        raise HTTPException(status_code=403, detail={"code": "data_governance_source_context_invalid", "message": str(exc)}) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "data_governance_source_not_registered", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



__all__ = ["router"]

# DATA GOVERNANCE DG-05 — controlled submission, independent decision and manual activation.
@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/versions/{policy_version_id}/submit")
def post_workspace_data_governance_retention_submission(
    workspace_id: int,
    policy_id: UUID,
    policy_version_id: UUID,
    payload: RetentionPolicySubmissionCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_RETENTION_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return submit_retention_policy_version(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            policy_id=str(policy_id),
            policy_version_id=str(policy_version_id),
            expected_latest_version=payload.expected_latest_version,
            submission_reason=payload.submission_reason,
        )
    except DataGovernanceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DataGovernanceConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "data_governance_retention_submission_conflict", "message": str(exc)}) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/retention-submissions/{submission_id}/decision")
def post_workspace_data_governance_retention_decision(
    workspace_id: int,
    submission_id: UUID,
    payload: RetentionPolicyDecisionCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_RETENTION_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return decide_retention_policy_submission(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            submission_id=str(submission_id),
            decision_code=payload.decision_code,
            decision_reason=payload.decision_reason,
        )
    except DataGovernanceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DataGovernanceConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "data_governance_retention_decision_conflict", "message": str(exc)}) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/activate")
def post_workspace_data_governance_retention_activation(
    workspace_id: int,
    policy_id: UUID,
    payload: RetentionPolicyActivationCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            DATA_GOVERNANCE_RETENTION_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    try:
        return activate_retention_policy_version(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            policy_id=str(policy_id),
            policy_version_id=str(payload.policy_version_id),
            activation_reason=payload.activation_reason,
        )
    except DataGovernanceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DataGovernanceConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "data_governance_retention_activation_conflict", "message": str(exc)}) from exc




# DATA GOVERNANCE DG-08 — authoritative legal hold register and lifecycle.
from app.schemas.data_governance_v2 import LegalHoldCreate, LegalHoldTransitionCreate, LegalHoldAcknowledgementCreate
from app.services.data_governance_v2 import (
    LegalHoldConflict, LegalHoldNotFound, create_legal_hold, list_legal_holds,
    get_legal_hold, transition_legal_hold, acknowledge_legal_hold,
)

@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds")
def read_workspace_legal_holds(
    workspace_id: int,
    status: str | None = Query(default=None, min_length=3, max_length=32),
    page_size: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_READ, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return list_legal_holds(db, workspace_id=workspace_id, status=status, page_size=page_size, offset=offset)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds")
def post_workspace_legal_hold(
    workspace_id: int, payload: LegalHoldCreate, db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_RETENTION_MANAGE, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return create_legal_hold(db, workspace_id=workspace_id, actor_user_id=access.user_id, payload=payload.model_dump())
    except LegalHoldConflict as exc:
        raise HTTPException(status_code=409, detail={"code":"legal_hold_conflict","message":str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}")
def read_workspace_legal_hold(
    workspace_id: int, hold_id: UUID, db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_READ, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try: return get_legal_hold(db, workspace_id=workspace_id, hold_id=str(hold_id))
    except LegalHoldNotFound as exc: raise HTTPException(status_code=404, detail=str(exc)) from exc

def _legal_hold_transition(workspace_id: int, hold_id: UUID, action: str, payload: LegalHoldTransitionCreate, db: Session, access: V2WorkspaceAuthorization):
    try:
        return transition_legal_hold(db, workspace_id=workspace_id, hold_id=str(hold_id), actor_user_id=access.user_id, action=action, reason=payload.reason)
    except LegalHoldNotFound as exc: raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LegalHoldConflict as exc: raise HTTPException(status_code=409, detail={"code":"legal_hold_lifecycle_conflict","message":str(exc)}) from exc
    except ValueError as exc: raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/submit")
def submit_workspace_legal_hold(workspace_id:int,hold_id:UUID,payload:LegalHoldTransitionCreate,db:Session=Depends(get_db),access:V2WorkspaceAuthorization=Depends(require_v2_capability_and_optional_mapped_entitlement(DATA_GOVERNANCE_RETENTION_MANAGE,"feature.administration.page.settings.access","subdomain","administration:settings"))):
    return _legal_hold_transition(workspace_id,hold_id,"submit",payload,db,access)

@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/approve")
def approve_workspace_legal_hold(workspace_id:int,hold_id:UUID,payload:LegalHoldTransitionCreate,db:Session=Depends(get_db),access:V2WorkspaceAuthorization=Depends(require_v2_capability_and_optional_mapped_entitlement(DATA_GOVERNANCE_RETENTION_MANAGE,"feature.administration.page.settings.access","subdomain","administration:settings"))):
    return _legal_hold_transition(workspace_id,hold_id,"approve",payload,db,access)

@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/activate")
def activate_workspace_legal_hold(workspace_id:int,hold_id:UUID,payload:LegalHoldTransitionCreate,db:Session=Depends(get_db),access:V2WorkspaceAuthorization=Depends(require_v2_capability_and_optional_mapped_entitlement(DATA_GOVERNANCE_RETENTION_MANAGE,"feature.administration.page.settings.access","subdomain","administration:settings"))):
    return _legal_hold_transition(workspace_id,hold_id,"activate",payload,db,access)

@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/request-release")
def request_workspace_legal_hold_release(workspace_id:int,hold_id:UUID,payload:LegalHoldTransitionCreate,db:Session=Depends(get_db),access:V2WorkspaceAuthorization=Depends(require_v2_capability_and_optional_mapped_entitlement(DATA_GOVERNANCE_RETENTION_MANAGE,"feature.administration.page.settings.access","subdomain","administration:settings"))):
    return _legal_hold_transition(workspace_id,hold_id,"request_release",payload,db,access)

@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/release")
def release_workspace_legal_hold(workspace_id:int,hold_id:UUID,payload:LegalHoldTransitionCreate,db:Session=Depends(get_db),access:V2WorkspaceAuthorization=Depends(require_v2_capability_and_optional_mapped_entitlement(DATA_GOVERNANCE_RETENTION_MANAGE,"feature.administration.page.settings.access","subdomain","administration:settings"))):
    return _legal_hold_transition(workspace_id,hold_id,"release",payload,db,access)

@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/acknowledgements")
def acknowledge_workspace_legal_hold(workspace_id:int,hold_id:UUID,payload:LegalHoldAcknowledgementCreate,db:Session=Depends(get_db),access:V2WorkspaceAuthorization=Depends(require_v2_capability_and_optional_mapped_entitlement(DATA_GOVERNANCE_RETENTION_MANAGE,"feature.administration.page.settings.access","subdomain","administration:settings"))):
    try:
        return acknowledge_legal_hold(db,workspace_id=workspace_id,hold_id=str(hold_id),actor_user_id=access.user_id,role=payload.acknowledgement_role,acknowledgement_text=payload.acknowledgement_text)
    except LegalHoldNotFound as exc: raise HTTPException(status_code=404,detail=str(exc)) from exc
    except LegalHoldConflict as exc: raise HTTPException(status_code=409,detail={"code":"legal_hold_acknowledgement_conflict","message":str(exc)}) from exc
    except ValueError as exc: raise HTTPException(status_code=422,detail=str(exc)) from exc



# DATA GOVERNANCE DG-09 — record-level archival and reconciliation.
@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/archives")
def read_workspace_record_archives(
    workspace_id: int,
    archive_status: str | None = Query(default=None, min_length=3, max_length=32),
    record_type_code: str | None = Query(default=None, min_length=3, max_length=64),
    page_size: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_READ, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return list_record_archives(
            db, workspace_id=workspace_id, archive_status=archive_status,
            record_type_code=record_type_code, page_size=page_size, offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/archives/{archive_id}")
def read_workspace_record_archive(
    workspace_id: int,
    archive_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_READ, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return get_record_archive(db, workspace_id=workspace_id, archive_id=archive_id)
    except ArchiveNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/archives")
def post_workspace_record_archive(
    workspace_id: int,
    payload: RecordArchiveCreate,
    db: Session = Depends(get_db),
    runtime=Depends(get_dg_archival_artifact_integrity_runtime),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_RETENTION_MANAGE, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return create_record_archive(
            db, runtime,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            record_type_code=payload.record_type_code,
            source_relation=payload.source_relation,
            source_record_key=payload.source_record_key,
            evaluation_id=payload.evaluation_id,
            source_artifact_id=payload.source_artifact_id,
            source_artifact_version=payload.source_artifact_version,
            binding_reason=payload.binding_reason,
        )
    except ArchiveNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ArchiveConflict, ArchiveNotReady) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



# DATA GOVERNANCE DG-10 — controlled disposition review and execution boundary.
@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/eligibility/{archive_id}")
def read_workspace_disposition_eligibility(
    workspace_id: int,
    archive_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_READ, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return assess_disposition_eligibility(db, workspace_id=workspace_id, archive_id=archive_id)
    except DispositionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DispositionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/dispositions")
def read_workspace_dispositions(
    workspace_id: int,
    status: str | None = Query(default=None, min_length=3, max_length=32),
    page_size: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_READ, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return list_dispositions(db, workspace_id=workspace_id, status=status, page_size=page_size, offset=offset)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}")
def read_workspace_disposition(
    workspace_id: int,
    disposition_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_READ, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return get_disposition(db, workspace_id=workspace_id, disposition_id=disposition_id)
    except DispositionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/dispositions")
def post_workspace_disposition_request(
    workspace_id: int,
    payload: DispositionRequestCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_DISPOSITION_REQUEST, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return create_disposition_request(
            db, workspace_id=workspace_id, actor_user_id=access.user_id,
            archive_id=payload.archive_id, idempotency_key=payload.idempotency_key,
            request_reason=payload.request_reason, legal_basis_type=payload.legal_basis_type,
            legal_basis_reference=payload.legal_basis_reference,
        )
    except DispositionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DispositionNotEligible as exc:
        raise HTTPException(status_code=409, detail={"code": "disposition_not_eligible", "message": str(exc)}) from exc
    except DispositionConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "disposition_conflict", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}/decision")
def post_workspace_disposition_decision(
    workspace_id: int,
    disposition_id: UUID,
    payload: DispositionDecisionCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_DISPOSITION_DECIDE, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return decide_disposition_request(
            db, workspace_id=workspace_id, disposition_id=disposition_id,
            actor_user_id=access.user_id, decision=payload.decision, reason=payload.reason,
        )
    except DispositionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DispositionNotEligible as exc:
        raise HTTPException(status_code=409, detail={"code": "disposition_not_eligible", "message": str(exc)}) from exc
    except DispositionConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "disposition_conflict", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}/cancel")
def post_workspace_disposition_cancel(
    workspace_id: int,
    disposition_id: UUID,
    payload: DispositionCancelCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_DISPOSITION_REQUEST, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return cancel_disposition_request(
            db, workspace_id=workspace_id, disposition_id=disposition_id,
            actor_user_id=access.user_id, reason=payload.reason,
        )
    except DispositionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DispositionConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "disposition_conflict", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}/execute")
def post_workspace_disposition_execute(
    workspace_id: int,
    disposition_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        DATA_GOVERNANCE_DISPOSITION_EXECUTE, "feature.administration.page.settings.access", "subdomain", "administration:settings")),
):
    try:
        return execute_disposition(
            db, workspace_id=workspace_id, disposition_id=disposition_id, actor_user_id=access.user_id,
        )
    except DispositionNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DispositionConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "disposition_conflict", "message": str(exc)}) from exc
