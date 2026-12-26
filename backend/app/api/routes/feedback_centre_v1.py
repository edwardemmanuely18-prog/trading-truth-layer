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
    FeedbackQueueItemResponse,
    FeedbackWithdrawalResponse,
)
from app.services.authorization_v2.capabilities import FEEDBACK_SHARED_READ
from app.services.feedback_centre_v1.forms import validate_form_version
from app.services.feedback_centre_v1.attachments import (
    MAX_ATTACHMENT_BYTES,
    FeedbackAttachmentError,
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
    list_platform_feedback_queue,
    require_active_platform_feedback_grant,
    request_customer_feedback_withdrawal,
)

def _require_feedback_centre_enabled() -> None:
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
    "/workspaces/{workspace_id}/feedback/v1/items",
    response_model=FeedbackPageResponse,
)
def read_my_feedback(
    workspace_id: int,
    limit: int = Query(25, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=512),
    include_shared: bool = Query(default=False),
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
    queue_key: Literal["all", "new", "under-review", "investigation"] = "new",
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    status_by_queue = {
        "all": None,
        "new": "RECEIVED",
        "under-review": "UNDER_REVIEW",
        "investigation": "INVESTIGATION",
    }
    try:
        require_active_platform_feedback_grant(
            db, user_id=current_user.id, capability_code="feedback.triage"
        )
        set_rls_feedback_context(db, platform_access=True)
        return list_platform_feedback_queue(
            db,
            status_code=status_by_queue[queue_key],
            limit=limit,
        )
    except FeedbackAccessDenied as exc:
        raise HTTPException(status_code=403, detail={"code": "FEEDBACK_PLATFORM_GRANT_REQUIRED"}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
