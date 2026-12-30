"""Feedback Centre V1 API.

Customer routes require verified Administration V2 workspace membership.
The platform queue route requires a separate active TTL feedback grant and
sets the feedback-platform RLS context only after that grant is verified.
"""
from __future__ import annotations

import hashlib
import io
import re
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_workspace_access,
)
from app.api.deps import get_current_user
from app.core.config import settings
from app.core.db import get_db
from app.core.rls_context import set_rls_feedback_context
from app.services.audit_service import log_audit_event
from app.models.user import User
from app.schemas.feedback_centre_v1 import (
    FeedbackAttachmentCustomerResponse,
    FeedbackAttachmentIntentCreate,
    FeedbackAttachmentIntentResponse,
    FeedbackCategoryResponse,
    FeedbackCreateRequest,
    FeedbackCreateResponse,
    FeedbackItemCustomerResponse,
    FeedbackMessageCreate,
    FeedbackMessageCustomerResponse,
    FeedbackPageResponse,
    FeedbackOverviewResponse,
    FeedbackQueueItemResponse,
    FeedbackWithdrawalResponse,
    FeedbackOperationsTriageUpdate,
    FeedbackOperationsAssignmentCreate,
    FeedbackOperationsInternalNoteCreate,
    FeedbackOperationsDecisionCreate,
    FeedbackOperationsCustomerResponseCreate,
    FeedbackOperationsTransitionCreate,
    FeedbackOperationsOverviewResponse,
    FeedbackOperationsItemResponse,
    FeedbackOperationsResponseMessage,
    FeedbackIntelligenceOverviewResponse,
    FeedbackIntelligenceProductAreasResponse,
    FeedbackIntelligenceRecurringResponse,
    FeedbackIntelligenceAssessmentRunRequest,
    FeedbackIntelligenceAssessmentRunResponse,
    FeedbackIntelligenceAssessmentListResponse,
    FeedbackIntelligenceAssessmentReviewRequest,
    FeedbackIntelligenceAssessmentReviewResponse,
    FeedbackProductImprovementLinkCreate,
    FeedbackProductImprovementLinkListResponse,
    FeedbackProductImprovementLinkResponse,
    FeedbackSatisfactionCreate,
    FeedbackSatisfactionResponse,
    FeedbackStaffAccessRequestCreate,
    FeedbackStaffAccessDecision,
    FeedbackStaffAccessRevocation,
    PlatformFeedbackNotificationItemResponse,
    PlatformFeedbackNotificationListResponse,
    PlatformFeedbackNotificationStateUpdate,
)
from app.services.authorization_v2.capabilities import FEEDBACK_SHARED_READ
from app.services.feedback_centre_v1.forms import validate_form_version
from app.services.feedback_centre_v1.attachments import (
    MAX_ATTACHMENT_BYTES,
    FeedbackAttachmentError,
    FeedbackAttachmentStorageError,
    FeedbackAttachmentUnavailable,
)
from app.services.feedback_centre_v1.attachment_storage import (
    build_feedback_attachment_runtime,
    build_feedback_attachment_storage,
    preflight_feedback_attachment_runtime,
)
from app.services.feedback_centre_v1.service import (
    FeedbackAccessDenied,
    FeedbackConflict,
    FeedbackNotFound,
    FeedbackAttachmentConflict,
    FeedbackAttachmentNotFound,
    add_customer_feedback_message,
    confirm_customer_feedback_attachment,
    create_customer_feedback_attachment_intent,
    get_customer_feedback_attachment,
    record_customer_feedback_attachment_download,
    create_feedback_item,
    get_customer_feedback_item,
    list_active_categories,
    get_active_feedback_form_catalogue,
    list_customer_feedback,
    get_customer_feedback_overview,
    list_platform_feedback_queue,
    get_platform_feedback_overview,
    get_platform_feedback_item,
    list_platform_feedback_operations_queue,
    update_platform_feedback_triage,
    assign_platform_feedback_item,
    add_platform_feedback_internal_note,
    add_platform_feedback_customer_response,
    record_platform_feedback_decision,
    transition_platform_feedback_item,
    require_active_platform_feedback_grant,
    request_customer_feedback_withdrawal,
    get_feedback_intelligence_overview,
    get_feedback_intelligence_product_areas,
    get_feedback_recurring_clusters,
    run_feedback_sentiment_assessments,
    list_pending_feedback_assessments,
    review_feedback_intelligence_assessment,
)

from app.services.feedback_centre_v1.notifications import (
    PlatformFeedbackNotificationConflict,
    PlatformFeedbackNotificationNotFound,
    list_platform_feedback_notifications,
    update_platform_feedback_notification_state,
)

from app.services.feedback_centre_v1.staff_access import (
    get_my_staff_access,
    request_staff_access,
    prepare_staff_access_review_context,
    list_staff_access_requests,
    decide_staff_access_request,
    revoke_staff_access,
)

from app.services.feedback_centre_v1.product_improvement import (
    create_feedback_improvement_link,
    get_customer_feedback_satisfaction,
    list_feedback_improvement_links,
    retire_feedback_improvement_link,
    submit_customer_feedback_satisfaction,
)

def _require_feedback_centre_enabled(request: Request) -> None:
    # Platform staff-access onboarding must remain available while the wider
    # Feedback Centre feature is disabled, so verified users can request the
    # grants required to open the internal operations workbench.
    if request.url.path.startswith("/api/platform/feedback/v1/access/"):
        return
    if not getattr(settings, "TTL_FEEDBACK_CENTRE_V1_ENABLED", False):
        raise HTTPException(
            status_code=404,
            detail={"code": "FEEDBACK_CENTRE_UNAVAILABLE"},
        )


router = APIRouter(
    tags=["Feedback Centre V1"],
    dependencies=[Depends(_require_feedback_centre_enabled)],
    include_in_schema=getattr(settings, "TTL_FEEDBACK_CENTRE_V1_ENABLED", False),
)


def _require_matching_workspace(workspace_id: int, access: V2WorkspaceAuthorization) -> None:
    if access.workspace_id != workspace_id or access.user_id != access.user.id:
        raise HTTPException(status_code=403, detail={"code": "FEEDBACK_WORKSPACE_CONTEXT_MISMATCH"})


def _require_feedback_platform_context(db: Session, *, user_id: int, capability_code: str, record_manage: bool = False, investigate_access: bool = False, respond_access: bool = False, manage_access: bool = False) -> None:
    require_active_platform_feedback_grant(db, user_id=user_id, capability_code=capability_code)
    if manage_access:
        require_active_platform_feedback_grant(
            db, user_id=user_id, capability_code="feedback.manage"
        )
    security_access = False
    security_capability = "feedback.security.manage" if record_manage else "feedback.security.read"
    try:
        require_active_platform_feedback_grant(db, user_id=user_id, capability_code=security_capability)
        security_access = True
    except FeedbackAccessDenied:
        pass
    set_rls_feedback_context(db, platform_access=True, record_manage=record_manage, investigate_access=investigate_access, respond_access=respond_access, security_access=security_access)


def _require_feedback_platform_detail_context(db: Session, *, user_id: int) -> None:
    capabilities = ("feedback.triage", "feedback.assign", "feedback.investigate", "feedback.decide", "feedback.respond", "feedback.security.read")
    readable = False
    investigate_access = False
    security_access = False
    for capability in capabilities:
        try:
            require_active_platform_feedback_grant(db, user_id=user_id, capability_code=capability)
            readable = True
            if capability == "feedback.investigate":
                investigate_access = True
            if capability == "feedback.security.read":
                security_access = True
        except FeedbackAccessDenied:
            continue
    try:
        require_active_platform_feedback_grant(db, user_id=user_id, capability_code="feedback.security.manage")
        security_access = True
    except FeedbackAccessDenied:
        pass
    if not readable:
        raise FeedbackAccessDenied("FEEDBACK_PLATFORM_CAPABILITY_REQUIRED")
    set_rls_feedback_context(
        db, platform_access=True, investigate_access=investigate_access, security_access=security_access
    )

def _platform_feedback_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, FeedbackNotFound):
        return HTTPException(status_code=404, detail={"code": "FEEDBACK_NOT_FOUND"})
    if isinstance(exc, FeedbackConflict):
        return HTTPException(status_code=409, detail={"code": str(exc)})
    if isinstance(exc, FeedbackAccessDenied):
        return HTTPException(status_code=403, detail={"code": "FEEDBACK_PLATFORM_GRANT_REQUIRED"})
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail={"code": str(exc)})
    raise exc


def _require_shared_access(access: V2WorkspaceAuthorization) -> None:
    if FEEDBACK_SHARED_READ not in access.effective_access.capabilities:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "FEEDBACK_SHARED_READ_REQUIRED",
                "capability": FEEDBACK_SHARED_READ,
                "message": "Explicit workspace shared-feedback read access is required.",
            },
        )


@router.get(
    "/workspaces/{workspace_id}/feedback/v1/forms",
)
def feedback_forms(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    try:
        return get_active_feedback_form_catalogue(db)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc


@router.get(
    "/workspaces/{workspace_id}/feedback/v1/categories",
    response_model=list[FeedbackCategoryResponse],
)
def feedback_categories(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    return list_active_categories(db)


@router.post(
    "/workspaces/{workspace_id}/feedback/v1/items",
    response_model=FeedbackCreateResponse,
    status_code=201,
)
def submit_feedback(
    workspace_id: int,
    payload: FeedbackCreateRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
    form_version: str = Header(alias="Feedback-Form-Version", min_length=1, max_length=16),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    normalized_idempotency_key = idempotency_key.strip()
    if not re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", normalized_idempotency_key):
        raise HTTPException(
            status_code=422,
            detail={"code": "FEEDBACK_IDEMPOTENCY_KEY_INVALID"},
        )
    if payload.visibility == "WORKSPACE_SHARED":
        _require_shared_access(access)
        set_rls_feedback_context(db, shared_read=True)
    try:
        validated_form_version = validate_form_version(form_version)
        submission = payload.model_dump()
        submission["form_version"] = validated_form_version
        return create_feedback_item(
            db,
            workspace_id=access.workspace_id,
            submitter_user_id=access.user_id,
            idempotency_key=normalized_idempotency_key,
            payload=submission,
        )
    except FeedbackConflict as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc
    except (LookupError, ValueError) as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc


@router.get(
    "/workspaces/{workspace_id}/feedback/v1/overview",
    response_model=FeedbackOverviewResponse,
)
def read_customer_feedback_overview(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    return get_customer_feedback_overview(
        db,
        workspace_id=access.workspace_id,
        user_id=access.user_id,
    )


@router.get(
    "/workspaces/{workspace_id}/feedback/v1/items",
    response_model=FeedbackPageResponse,
)
def read_my_feedback(
    workspace_id: int,
    limit: int = Query(25, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=512),
    include_shared: bool = Query(default=False),
    status: str | None = Query(default=None, max_length=32),
    feedback_type_code: str | None = Query(default=None, max_length=64),
    product_area_code: str | None = Query(default=None, max_length=64),
    search: str | None = Query(default=None, max_length=100),
    sort_by: Literal["created_at", "updated_at"] = Query(default="created_at"),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    if include_shared:
        _require_shared_access(access)
        set_rls_feedback_context(db, shared_read=True)
    try:
        return list_customer_feedback(
            db,
            workspace_id=access.workspace_id,
            user_id=access.user_id,
            limit=limit,
            cursor=cursor,
            include_shared=include_shared,
            status=status,
            feedback_type_code=feedback_type_code,
            product_area_code=product_area_code,
            search=search,
            sort_by=sort_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc


@router.get(
    "/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}",
    response_model=FeedbackItemCustomerResponse,
)
def read_feedback_item(
    workspace_id: int,
    feedback_id: UUID,
    include_shared: bool = Query(default=False),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    if include_shared:
        _require_shared_access(access)
        set_rls_feedback_context(db, shared_read=True)
    try:
        return get_customer_feedback_item(
            db,
            workspace_id=access.workspace_id,
            user_id=access.user_id,
            feedback_id=feedback_id,
            include_shared=include_shared,
        )
    except FeedbackNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": "FEEDBACK_NOT_FOUND"}) from exc


@router.post(
    "/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}/messages",
    response_model=FeedbackMessageCustomerResponse,
    status_code=201,
)
def reply_to_feedback(
    workspace_id: int,
    feedback_id: UUID,
    payload: FeedbackMessageCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    try:
        return add_customer_feedback_message(
            db,
            workspace_id=access.workspace_id,
            user_id=access.user_id,
            feedback_id=feedback_id,
            body_text=payload.body_text,
        )
    except FeedbackNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": "FEEDBACK_NOT_FOUND"}) from exc
    except FeedbackConflict as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc


@router.post(
    "/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}/withdraw",
    response_model=FeedbackWithdrawalResponse,
)
def withdraw_feedback(
    workspace_id: int,
    feedback_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    try:
        return request_customer_feedback_withdrawal(
            db,
            workspace_id=access.workspace_id,
            user_id=access.user_id,
            feedback_id=feedback_id,
        )
    except FeedbackNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": "FEEDBACK_NOT_FOUND"}) from exc
    except FeedbackConflict as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc


@router.post(
    "/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}/attachments/intents",
    response_model=FeedbackAttachmentIntentResponse,
    status_code=201,
)
def create_feedback_attachment_intent(
    workspace_id: int,
    feedback_id: UUID,
    payload: FeedbackAttachmentIntentCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    try:
        storage, scanner, _retention_policy, _retention_days = build_feedback_attachment_runtime(settings)
        scanner.health_check()
        result = create_customer_feedback_attachment_intent(
            db,
            workspace_id=access.workspace_id,
            user_id=access.user_id,
            feedback_id=feedback_id,
            filename=payload.filename,
            media_type=payload.media_type,
            byte_length=payload.byte_length,
            sha256_hex=payload.sha256_hex,
        )
        result["upload_path"] = (
            f"/api/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}"
            f"/attachments/{result['attachment_id']}/content"
        )
        return result
    except FeedbackAttachmentNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": str(exc)}) from exc
    except FeedbackAttachmentConflict as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc
    except FeedbackAttachmentUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": str(exc)}) from exc
    except FeedbackAttachmentError as exc:
        raise HTTPException(status_code=503, detail={"code": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc


@router.put(
    "/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}/attachments/{attachment_id}/content",
    response_model=FeedbackAttachmentCustomerResponse,
)
async def upload_feedback_attachment_content(
    workspace_id: int,
    feedback_id: UUID,
    attachment_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    if not settings.TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED:
        raise HTTPException(status_code=503, detail={"code": "FEEDBACK_ATTACHMENT_UPLOAD_DISABLED"})
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/octet-stream":
        raise HTTPException(status_code=415, detail={"code": "FEEDBACK_ATTACHMENT_RAW_BYTES_REQUIRED"})

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_ATTACHMENT_BYTES:
            raise HTTPException(status_code=413, detail={"code": "FEEDBACK_ATTACHMENT_SIZE_LIMIT_EXCEEDED"})
        if chunk:
            chunks.append(chunk)
    content = b"".join(chunks)

    try:
        storage, scanner, retention_policy, retention_days = build_feedback_attachment_runtime(settings)
        scanner.health_check()
        result = confirm_customer_feedback_attachment(
            db,
            workspace_id=access.workspace_id,
            user_id=access.user_id,
            feedback_id=feedback_id,
            attachment_id=attachment_id,
            content=content,
            storage=storage,
            scanner=scanner,
            retention_policy_code=retention_policy,
            retention_days=retention_days,
        )
        result["download_path"] = (
            f"/api/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}"
            f"/attachments/{attachment_id}/content"
        )
        return result
    except FeedbackAttachmentNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": str(exc)}) from exc
    except FeedbackAttachmentConflict as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc
    except FeedbackAttachmentUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": str(exc)}) from exc
    except FeedbackAttachmentStorageError as exc:
        raise HTTPException(status_code=503, detail={"code": str(exc)}) from exc
    except FeedbackAttachmentError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc


@router.get(
    "/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}/attachments/{attachment_id}/content",
)
def download_feedback_attachment_content(
    workspace_id: int,
    feedback_id: UUID,
    attachment_id: UUID,
    include_shared: bool = Query(default=False),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_matching_workspace(workspace_id, access)
    if include_shared:
        _require_shared_access(access)
        set_rls_feedback_context(db, shared_read=True)
    try:
        metadata = get_customer_feedback_attachment(
            db,
            workspace_id=access.workspace_id,
            user_id=access.user_id,
            feedback_id=feedback_id,
            attachment_id=attachment_id,
            include_shared=include_shared,
        )
        storage = build_feedback_attachment_storage(settings)
        content = storage.get(metadata["opaque_storage_key"], metadata.get("storage_version_id"))
        if len(content) != metadata["byte_length"] or hashlib.sha256(content).hexdigest() != metadata["sha256_hex"]:
            raise FeedbackAttachmentError("FEEDBACK_ATTACHMENT_STORED_CONTENT_INTEGRITY_FAILED")
        record_customer_feedback_attachment_download(
            db,
            workspace_id=access.workspace_id,
            user_id=access.user_id,
            attachment_id=attachment_id,
        )
        safe_filename = quote(metadata["filename"], safe="")
        disposition = f"attachment; filename=\"attachment\"; filename*=UTF-8''{safe_filename}"
        return StreamingResponse(
            io.BytesIO(content),
            media_type=metadata["media_type"],
            headers={
                "Content-Disposition": disposition,
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except FeedbackAttachmentNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": "FEEDBACK_ATTACHMENT_NOT_FOUND"}) from exc
    except FeedbackAttachmentUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": str(exc)}) from exc
    except FeedbackAttachmentError as exc:
        raise HTTPException(status_code=503, detail={"code": str(exc)}) from exc


@router.get(
    "/platform/feedback/v1/attachments/runtime-preflight",
)
def feedback_attachment_runtime_preflight(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Run a protected, non-secret diagnostic of private storage and ClamAV.

    It writes and deletes one disposable object in the dedicated feedback
    attachment prefix. It never enables customer uploads.
    """
    try:
        require_active_platform_feedback_grant(
            db,
            user_id=current_user.id,
            capability_code="feedback.manage",
        )
        set_rls_feedback_context(
            db,
            platform_access=True,
            record_manage=True,
        )
        result = preflight_feedback_attachment_runtime(settings)
        log_audit_event(
            db,
            event_type="FEEDBACK_ATTACHMENT_RUNTIME_PREFLIGHT_EXECUTED",
            entity_type="feedback_attachment_runtime",
            entity_id="GLOBAL",
            actor_id=str(current_user.id),
            provenance_scope="PLATFORM",
            metadata={
                "runtime_ready": result.get("runtime_ready"),
                "storage": result.get("storage"),
                "scanner": result.get("scanner"),
                "retention_policy": result.get("retention_policy"),
                "upload_feature_flag": result.get("upload_feature_flag"),
            },
            commit=True,
        )
        return {
            "runtime_ready": result.get("runtime_ready", "BLOCKED"),
            "upload_feature_flag": result.get("upload_feature_flag", "DISABLED"),
            "checks": result,
            "uploads_enabled": False,
        }
    except FeedbackAccessDenied as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "FEEDBACK_PLATFORM_GRANT_REQUIRED", "capability": "feedback.manage"},
        ) from exc


@router.get(
    "/platform/feedback/v1/queues/{queue_key}",
    response_model=list[FeedbackQueueItemResponse],
)
def read_platform_feedback_queue(
    queue_key: Literal["all", "new", "triage", "under-review", "investigation", "awaiting-submitter", "action-tracking", "resolved", "unassigned", "priority"] = "new",
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        _require_feedback_platform_context(db, user_id=current_user.id, capability_code="feedback.triage")
        return list_platform_feedback_operations_queue(db, queue_key=queue_key, limit=limit)
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.get("/platform/feedback/v1/overview", response_model=FeedbackOperationsOverviewResponse)
def read_platform_feedback_overview(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    try:
        _require_feedback_platform_context(db, user_id=current_user.id, capability_code="feedback.triage")
        return get_platform_feedback_overview(db)
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.get("/platform/feedback/v1/items/{feedback_id}", response_model=FeedbackOperationsItemResponse)
def read_platform_feedback_item(
    feedback_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    try:
        _require_feedback_platform_detail_context(db, user_id=current_user.id)
        item = get_platform_feedback_item(db, feedback_id=feedback_id)
        if item is None:
            raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
        item["can_read_improvement_links"] = False
        item["can_manage_improvement_links"] = False
        try:
            require_active_platform_feedback_grant(
                db, user_id=current_user.id, capability_code="feedback.investigate"
            )
            item["can_read_improvement_links"] = True
            try:
                require_active_platform_feedback_grant(
                    db, user_id=current_user.id, capability_code="feedback.manage"
                )
                item["can_manage_improvement_links"] = True
            except FeedbackAccessDenied:
                pass
        except FeedbackAccessDenied:
            pass
        return item
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.patch("/platform/feedback/v1/items/{feedback_id}/triage", response_model=FeedbackOperationsItemResponse)
def update_platform_feedback_triage_route(
    feedback_id: UUID, payload: FeedbackOperationsTriageUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    try:
        _require_feedback_platform_context(db, user_id=current_user.id, capability_code="feedback.triage", record_manage=True)
        return update_platform_feedback_triage(
            db, feedback_id=feedback_id, actor_user_id=current_user.id,
            expected_row_version=payload.expected_row_version,
            internal_priority=payload.internal_priority, internal_severity=payload.internal_severity
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.put("/platform/feedback/v1/items/{feedback_id}/assignment", response_model=FeedbackOperationsItemResponse)
def assign_platform_feedback_item_route(
    feedback_id: UUID, payload: FeedbackOperationsAssignmentCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    try:
        _require_feedback_platform_context(db, user_id=current_user.id, capability_code="feedback.assign", record_manage=True)
        return assign_platform_feedback_item(
            db, feedback_id=feedback_id, actor_user_id=current_user.id,
            expected_row_version=payload.expected_row_version, assigned_user_id=payload.assigned_user_id,
            assigned_team_code=payload.assigned_team_code, assignment_reason=payload.assignment_reason
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.post("/platform/feedback/v1/items/{feedback_id}/internal-notes", response_model=FeedbackOperationsItemResponse)
def create_platform_feedback_internal_note_route(
    feedback_id: UUID, payload: FeedbackOperationsInternalNoteCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    try:
        _require_feedback_platform_context(db, user_id=current_user.id, capability_code="feedback.investigate", record_manage=True, investigate_access=True)
        return add_platform_feedback_internal_note(
            db, feedback_id=feedback_id, actor_user_id=current_user.id,
            expected_row_version=payload.expected_row_version, note=payload.note
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.post("/platform/feedback/v1/items/{feedback_id}/responses", response_model=FeedbackOperationsResponseMessage)
def create_platform_feedback_response_route(
    feedback_id: UUID, payload: FeedbackOperationsCustomerResponseCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    try:
        _require_feedback_platform_context(
            db, user_id=current_user.id, capability_code="feedback.respond", record_manage=True, respond_access=True
        )
        return add_platform_feedback_customer_response(
            db, feedback_id=feedback_id, actor_user_id=current_user.id,
            expected_row_version=payload.expected_row_version, body_text=payload.body_text
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.post("/platform/feedback/v1/items/{feedback_id}/decisions", response_model=FeedbackOperationsItemResponse)
def record_platform_feedback_decision_route(
    feedback_id: UUID, payload: FeedbackOperationsDecisionCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    try:
        if payload.customer_visible:
            require_active_platform_feedback_grant(db, user_id=current_user.id, capability_code="feedback.respond")
        _require_feedback_platform_context(
            db, user_id=current_user.id, capability_code="feedback.decide",
            record_manage=True, respond_access=payload.customer_visible
        )
        return record_platform_feedback_decision(
            db, feedback_id=feedback_id, actor_user_id=current_user.id,
            expected_row_version=payload.expected_row_version, decision_code=payload.decision_code,
            internal_rationale=payload.internal_rationale, customer_visible=payload.customer_visible,
            customer_rationale=payload.customer_rationale
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.post("/platform/feedback/v1/items/{feedback_id}/transitions", response_model=FeedbackOperationsItemResponse)
def transition_platform_feedback_item_route(
    feedback_id: UUID, payload: FeedbackOperationsTransitionCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    required_grant = (
        "feedback.triage" if payload.to_status in {"TRIAGE", "UNDER_REVIEW"}
        else "feedback.decide" if payload.to_status in {"RESOLVED", "DUPLICATE", "CLOSED"}
        else "feedback.investigate"
    )
    try:
        if payload.customer_visible:
            require_active_platform_feedback_grant(db, user_id=current_user.id, capability_code="feedback.respond")
        _require_feedback_platform_context(
            db, user_id=current_user.id, capability_code=required_grant,
            record_manage=True, respond_access=payload.customer_visible
        )
        return transition_platform_feedback_item(
            db, feedback_id=feedback_id, actor_user_id=current_user.id,
            expected_row_version=payload.expected_row_version, to_status=payload.to_status,
            customer_visible=payload.customer_visible, customer_summary=payload.customer_summary,
            internal_reason=payload.internal_reason
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc



# TTL Staff Access Management --------------------------------------------------

@router.get("/platform/feedback/v1/access/me")
def read_my_ttl_staff_access(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return get_my_staff_access(db, user_id=current_user.id)
    except (FeedbackAccessDenied, FeedbackConflict, ValueError) as exc:
        raise HTTPException(status_code=403, detail={"code": str(exc)}) from exc


@router.post("/platform/feedback/v1/access/requests", status_code=201)
def create_ttl_staff_access_request(
    payload: FeedbackStaffAccessRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return request_staff_access(
            db,
            user_id=current_user.id,
            capability_code=payload.capability_code,
            reason=payload.reason,
        )
    except FeedbackConflict as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc
    except (FeedbackAccessDenied, ValueError) as exc:
        raise HTTPException(status_code=403, detail={"code": str(exc)}) from exc


@router.get("/platform/feedback/v1/access/requests")
def read_ttl_staff_access_requests(
    status: str = Query(default="PENDING", max_length=16),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        review_mode = prepare_staff_access_review_context(db, user_id=current_user.id)
        if review_mode is None:
            raise HTTPException(status_code=403, detail={"code": "TTL_STAFF_ACCESS_REVIEW_REQUIRED"})
        return {
            "review_mode": review_mode,
            "requests": list_staff_access_requests(
                db,
                reviewer_user_id=current_user.id,
                review_mode=review_mode,
                status=status,
                limit=limit,
            ),
        }
    except HTTPException:
        raise
    except (FeedbackAccessDenied, FeedbackConflict, ValueError) as exc:
        raise HTTPException(status_code=403, detail={"code": str(exc)}) from exc


@router.post("/platform/feedback/v1/access/requests/{grant_id}/decision")
def decide_ttl_staff_access_request(
    grant_id: UUID,
    payload: FeedbackStaffAccessDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        review_mode = prepare_staff_access_review_context(db, user_id=current_user.id)
        if review_mode is None:
            raise HTTPException(status_code=403, detail={"code": "TTL_STAFF_ACCESS_REVIEW_REQUIRED"})
        return decide_staff_access_request(
            db,
            reviewer_user_id=current_user.id,
            review_mode=review_mode,
            grant_id=grant_id,
            decision=payload.decision,
            decision_reason=payload.decision_reason,
            expires_in_days=payload.expires_in_days,
        )
    except HTTPException:
        raise
    except FeedbackNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": str(exc)}) from exc
    except FeedbackConflict as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc
    except (FeedbackAccessDenied, ValueError) as exc:
        raise HTTPException(status_code=403, detail={"code": str(exc)}) from exc


@router.post("/platform/feedback/v1/access/grants/{grant_id}/revoke")
def revoke_ttl_staff_access_grant(
    grant_id: UUID,
    payload: FeedbackStaffAccessRevocation,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        review_mode = prepare_staff_access_review_context(db, user_id=current_user.id)
        if review_mode != "MANAGER":
            raise HTTPException(status_code=403, detail={"code": "TTL_STAFF_ACCESS_MANAGER_REQUIRED_FOR_REVOCATION"})
        return revoke_staff_access(
            db,
            reviewer_user_id=current_user.id,
            grant_id=grant_id,
            revocation_reason=payload.revocation_reason,
        )
    except HTTPException:
        raise
    except FeedbackNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": str(exc)}) from exc
    except FeedbackConflict as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc
    except (FeedbackAccessDenied, ValueError) as exc:
        raise HTTPException(status_code=403, detail={"code": str(exc)}) from exc


# FC-P05 — Feedback Intelligence ----------------------------------------------

@router.get(
    "/platform/feedback/v1/intelligence/overview",
    response_model=FeedbackIntelligenceOverviewResponse,
)
def read_feedback_intelligence_overview(
    days: int = Query(90, ge=7, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        _require_feedback_platform_context(
            db, user_id=current_user.id, capability_code="feedback.analytics.read"
        )
        return get_feedback_intelligence_overview(db, days=days)
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.get(
    "/platform/feedback/v1/intelligence/product-areas",
    response_model=FeedbackIntelligenceProductAreasResponse,
)
def read_feedback_intelligence_product_areas(
    days: int = Query(90, ge=7, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        _require_feedback_platform_context(
            db, user_id=current_user.id, capability_code="feedback.analytics.read"
        )
        return get_feedback_intelligence_product_areas(db, days=days)
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.get(
    "/platform/feedback/v1/intelligence/recurring",
    response_model=FeedbackIntelligenceRecurringResponse,
)
def read_feedback_intelligence_recurring(
    days: int = Query(90, ge=7, le=365),
    min_cluster_size: int = Query(3, ge=3, le=10),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        _require_feedback_platform_context(
            db, user_id=current_user.id, capability_code="feedback.investigate", investigate_access=True
        )
        return get_feedback_recurring_clusters(
            db, days=days, min_cluster_size=min_cluster_size, limit=limit
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.post(
    "/platform/feedback/v1/intelligence/assessments/run",
    response_model=FeedbackIntelligenceAssessmentRunResponse,
)
def run_feedback_intelligence_assessments_route(
    payload: FeedbackIntelligenceAssessmentRunRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        _require_feedback_platform_context(
            db,
            user_id=current_user.id,
            capability_code="feedback.investigate",
            investigate_access=True,
        )
        return run_feedback_sentiment_assessments(
            db, actor_user_id=current_user.id, days=payload.period_days, limit=payload.limit
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.get(
    "/platform/feedback/v1/intelligence/assessments/pending",
    response_model=FeedbackIntelligenceAssessmentListResponse,
)
def list_feedback_intelligence_assessments_route(
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        _require_feedback_platform_context(
            db,
            user_id=current_user.id,
            capability_code="feedback.investigate",
            investigate_access=True,
        )
        return {"assessments": list_pending_feedback_assessments(db, limit=limit)}
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.post(
    "/platform/feedback/v1/intelligence/assessments/{assessment_id}/review",
    response_model=FeedbackIntelligenceAssessmentReviewResponse,
)
def review_feedback_intelligence_assessment_route(
    assessment_id: UUID,
    payload: FeedbackIntelligenceAssessmentReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        _require_feedback_platform_context(
            db,
            user_id=current_user.id,
            capability_code="feedback.investigate",
            record_manage=True,
            investigate_access=True,
            manage_access=True,
        )
        return review_feedback_intelligence_assessment(
            db,
            assessment_id=assessment_id,
            actor_user_id=current_user.id,
            review_state=payload.review_state,
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc

# FC-P06 — Product Improvement Integration ------------------------------------

@router.get(
    "/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}/satisfaction",
    response_model=FeedbackSatisfactionResponse,
)
def read_customer_feedback_satisfaction_route(
    workspace_id: int,
    feedback_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_feedback_centre_enabled()
    _require_matching_workspace(workspace_id, access)
    try:
        return get_customer_feedback_satisfaction(
            db, workspace_id=access.workspace_id, user_id=access.user_id,
            feedback_id=feedback_id,
        )
    except FeedbackNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": "FEEDBACK_NOT_FOUND"}) from exc


@router.post(
    "/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}/satisfaction",
    response_model=FeedbackSatisfactionResponse,
    status_code=201,
)
def submit_customer_feedback_satisfaction_route(
    workspace_id: int,
    feedback_id: UUID,
    payload: FeedbackSatisfactionCreate,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    _require_feedback_centre_enabled()
    _require_matching_workspace(workspace_id, access)
    try:
        return submit_customer_feedback_satisfaction(
            db,
            workspace_id=access.workspace_id,
            user_id=access.user_id,
            feedback_id=feedback_id,
            idempotency_key=idempotency_key,
            rating=payload.rating,
            is_helpful=payload.is_helpful,
            comment=payload.comment,
        )
    except FeedbackNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": "FEEDBACK_NOT_FOUND"}) from exc
    except FeedbackConflict as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc


@router.get(
    "/platform/feedback/v1/items/{feedback_id}/improvement-links",
    response_model=FeedbackProductImprovementLinkListResponse,
)
def list_feedback_improvement_links_route(
    feedback_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_feedback_centre_enabled()
    try:
        _require_feedback_platform_context(
            db, user_id=current_user.id, capability_code="feedback.investigate",
            investigate_access=True,
        )
        return list_feedback_improvement_links(db, feedback_id=feedback_id)
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.post(
    "/platform/feedback/v1/items/{feedback_id}/improvement-links",
    response_model=FeedbackProductImprovementLinkResponse,
    status_code=201,
)
def create_feedback_improvement_link_route(
    feedback_id: UUID,
    payload: FeedbackProductImprovementLinkCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_feedback_centre_enabled()
    try:
        _require_feedback_platform_context(
            db, user_id=current_user.id, capability_code="feedback.investigate",
            record_manage=True, investigate_access=True, manage_access=True,
        )
        return create_feedback_improvement_link(
            db,
            feedback_id=feedback_id,
            actor_user_id=current_user.id,
            expected_row_version=payload.expected_row_version,
            link_kind=payload.link_kind,
            target_system=payload.target_system,
            target_reference=payload.target_reference,
            target_uri=payload.target_uri,
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.post(
    "/platform/feedback/v1/items/{feedback_id}/improvement-links/{link_id}/retire",
    response_model=FeedbackProductImprovementLinkResponse,
)
def retire_feedback_improvement_link_route(
    feedback_id: UUID,
    link_id: UUID,
    expected_row_version: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_feedback_centre_enabled()
    try:
        _require_feedback_platform_context(
            db, user_id=current_user.id, capability_code="feedback.investigate",
            record_manage=True, investigate_access=True, manage_access=True,
        )
        return retire_feedback_improvement_link(
            db,
            feedback_id=feedback_id,
            link_id=link_id,
            actor_user_id=current_user.id,
            expected_row_version=expected_row_version,
        )
    except (FeedbackAccessDenied, FeedbackNotFound, FeedbackConflict, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.get(
    "/platform/feedback/v1/notifications",
    response_model=PlatformFeedbackNotificationListResponse,
)
def read_platform_feedback_notifications_route(
    limit: int = Query(8, ge=1, le=25),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Read the authenticated TTL staff member's platform feedback alerts."""
    try:
        require_active_platform_feedback_grant(
            db, user_id=current_user.id, capability_code="feedback.triage"
        )
        set_rls_feedback_context(db, platform_access=True)
        return list_platform_feedback_notifications(
            db, recipient_user_id=current_user.id, limit=limit
        )
    except (FeedbackAccessDenied, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc


@router.patch(
    "/platform/feedback/v1/notifications/{notification_id}",
    response_model=PlatformFeedbackNotificationItemResponse,
)
def update_platform_feedback_notification_route(
    notification_id: UUID,
    payload: PlatformFeedbackNotificationStateUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change only the authenticated recipient's copy of a platform alert."""
    try:
        require_active_platform_feedback_grant(
            db, user_id=current_user.id, capability_code="feedback.triage"
        )
        set_rls_feedback_context(db, platform_access=True)
        return update_platform_feedback_notification_state(
            db,
            recipient_user_id=current_user.id,
            notification_id=notification_id,
            expected_updated_at=payload.expected_updated_at,
            recipient_state=payload.recipient_state,
        )
    except PlatformFeedbackNotificationNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": str(exc)}) from exc
    except PlatformFeedbackNotificationConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "platform_feedback_notification_conflict", "message": str(exc)},
        ) from exc
    except (FeedbackAccessDenied, ValueError) as exc:
        raise _platform_feedback_http_error(exc) from exc
