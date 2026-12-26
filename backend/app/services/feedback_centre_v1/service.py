"""Feedback Centre V1 domain services.

Customer writes are workspace/submitter scoped. Platform queue reads require a
separate, already-verified RLS context and are never enabled by a route flag.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.user import User
from app.models.feedback_centre_v1 import (
    FeedbackAssignmentV1,
    FeedbackAttachmentV1,
    FeedbackCategoryV1,
    FeedbackDecisionV1,
    FeedbackEventV1,
    FeedbackItemV1,
    FeedbackLinkV1,
    FeedbackMessageV1,
    FeedbackPlatformAccessGrantV1,
)
from app.services.audit_service import log_audit_event
from app.services.feedback_centre_v1.customer_projection import _customer_item, _customer_timeline_event
from app.services.feedback_centre_v1.operations_contracts import (
    customer_status_for_workflow,
    validate_feedback_target_uri,
    validate_feedback_workflow_transition,
)
from app.services.feedback_centre_v1.forms import (
    FORM_VERSION,
    get_feedback_form_catalogue,
    validate_active_feedback_selections as validate_active_feedback_category_values,
    validate_bug_report_fields,
    validate_context_route_key,
    validate_form_answers,
    validate_form_version,
    validate_release_identifier,
)


class FeedbackNotFound(LookupError):
    """The feedback item is not visible in the verified request scope."""


class FeedbackConflict(RuntimeError):
    """A duplicate idempotency key has a different payload or state is stale."""


class FeedbackAccessDenied(PermissionError):
    """The authenticated principal does not have the required feedback grant."""


class FeedbackAttachmentNotFound(FeedbackNotFound):
    """An attachment is not visible in the verified customer scope."""


class FeedbackAttachmentConflict(FeedbackConflict):
    """An attachment intent is expired or already consumed."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _public_reference(db: Session, now: datetime) -> str:
    sequence = int(db.execute(text("SELECT nextval('public.ttl_feedback_reference_seq_v1')")).scalar_one())
    return f"TTL-FB-{now.year}-{sequence:06d}"


def list_active_categories(db: Session) -> list[dict[str, Any]]:
    now = _utcnow()
    rows = (
        db.query(FeedbackCategoryV1)
        .filter(
            FeedbackCategoryV1.is_active.is_(True),
            FeedbackCategoryV1.effective_from <= now,
            or_(
                FeedbackCategoryV1.effective_to.is_(None),
                FeedbackCategoryV1.effective_to > now,
            ),
            or_(
                FeedbackCategoryV1.category_kind != "TYPE",
                FeedbackCategoryV1.code != "security_privacy",
            ),
        )
        .order_by(FeedbackCategoryV1.category_kind, FeedbackCategoryV1.sort_order, FeedbackCategoryV1.code)
        .all()
    )
    return [
        {
            "category_kind": row.category_kind,
            "code": row.code,
            "display_name": row.display_name,
            "description": row.description,
            "sort_order": row.sort_order,
        }
        for row in rows
    ]


def validate_active_feedback_selections(db: Session, payload: dict[str, Any]) -> None:
    validate_active_feedback_category_values(list_active_categories(db), payload)


def get_active_feedback_form_catalogue(db: Session) -> dict[str, Any]:
    categories = list_active_categories(db)
    by_kind = {
        kind: [
            {"code": row["code"], "display_name": row["display_name"]}
            for row in categories
            if row["category_kind"] == kind
        ]
        for kind in ("TYPE", "SENTIMENT", "PRODUCT_AREA", "FREQUENCY")
    }
    active_types = {row["code"] for row in by_kind["TYPE"]}
    catalogue = get_feedback_form_catalogue(active_type_codes=active_types)
    for field in catalogue["common_fields"]:
        key = field["key"]
        if key == "feedback_type_code":
            field["options"] = by_kind["TYPE"]
        elif key == "sentiment_code":
            field["options"] = by_kind["SENTIMENT"]
        elif key == "product_area_code":
            field["options"] = by_kind["PRODUCT_AREA"]
        elif key == "frequency_code":
            field["options"] = by_kind["FREQUENCY"]
    catalogue["categories"] = by_kind
    return catalogue


def create_feedback_item(
    db: Session,
    *,
    workspace_id: int,
    submitter_user_id: int,
    idempotency_key: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    payload = dict(payload)
    payload["form_version"] = validate_form_version(str(payload.get("form_version") or FORM_VERSION))
    payload["form_answers"] = validate_form_answers(
        payload["feedback_type_code"], payload.get("form_answers")
    )
    validate_bug_report_fields(
        payload["feedback_type_code"],
        expected_outcome=payload.get("expected_outcome"),
        actual_outcome=payload.get("actual_outcome"),
        reproduction_steps=payload.get("reproduction_steps"),
    )
    payload["route_key"] = validate_context_route_key(payload.get("route_key"))
    payload["release_identifier"] = validate_release_identifier(payload.get("release_identifier"))
    validate_active_feedback_selections(db, payload)
    now = _utcnow()
    try:
        with db.begin_nested():
            item = FeedbackItemV1(
                workspace_id=workspace_id,
                submitter_user_id=submitter_user_id,
                public_reference=_public_reference(db, now),
                idempotency_key=idempotency_key,
                feedback_type_code=payload["feedback_type_code"],
                sentiment_code=payload.get("sentiment_code", "unspecified"),
                product_area_code=payload["product_area_code"],
                title=payload["title"],
                description=payload["description"],
                form_version=payload.get("form_version", FORM_VERSION),
                form_answers_json=dict(payload.get("form_answers") or {}),
                expected_outcome=payload.get("expected_outcome"),
                actual_outcome=payload.get("actual_outcome"),
                reproduction_steps=payload.get("reproduction_steps"),
                frequency_code=payload.get("frequency_code"),
                user_impact=payload.get("user_impact"),
                visibility=payload.get("visibility", "PRIVATE"),
                workflow_status="RECEIVED",
                user_reported_impact=payload.get("user_reported_impact"),
                allow_contact=bool(payload.get("allow_contact", True)),
                contact_channel="IN_APP",
                route_key=payload.get("route_key"),
                release_identifier=payload.get("release_identifier"),
                safe_context_json={
                    "route_key": payload.get("route_key"),
                    "release_identifier": payload.get("release_identifier"),
                },
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            db.add(item)
            db.flush()

            db.add(FeedbackEventV1(
                feedback_id=item.feedback_id,
                workspace_id=workspace_id,
                event_code="SUBMITTED",
                actor_user_id=submitter_user_id,
                actor_kind="CUSTOMER",
                from_status=None,
                to_status="RECEIVED",
                visibility_class="CUSTOMER_VISIBLE",
                safe_metadata_json={"reference": item.public_reference},
                occurred_at=now,
            ))
            log_audit_event(
                db,
                event_type="FEEDBACK_SUBMITTED",
                entity_type="feedback_item",
                entity_id=str(item.feedback_id),
                actor_id=str(submitter_user_id),
                workspace_id=str(workspace_id),
                old_state=None,
                new_state={"status": "RECEIVED", "visibility": item.visibility, "row_version": 1},
                metadata={"feedback_reference": item.public_reference, "feedback_type": item.feedback_type_code, "product_area": item.product_area_code},
                commit=False,
            )
            db.flush()
        db.commit()
        db.refresh(item)
        return {
            "feedback_id": item.feedback_id,
            "public_reference": item.public_reference,
            "form_version": item.form_version,
            "workflow_status": item.workflow_status,
            "created_at": item.created_at,
            "duplicate_request": False,
        }
    except IntegrityError as exc:
        db.rollback()
        existing = (
            db.query(FeedbackItemV1)
            .filter(
                FeedbackItemV1.workspace_id == workspace_id,
                FeedbackItemV1.submitter_user_id == submitter_user_id,
                FeedbackItemV1.idempotency_key == idempotency_key,
            )
            .first()
        )
        if existing is None:
            raise
        comparable = {
            "feedback_type_code": existing.feedback_type_code,
            "form_version": existing.form_version,
            "form_answers": existing.form_answers_json or {},
            "sentiment_code": existing.sentiment_code,
            "product_area_code": existing.product_area_code,
            "title": existing.title,
            "description": existing.description,
            "expected_outcome": existing.expected_outcome,
            "actual_outcome": existing.actual_outcome,
            "reproduction_steps": existing.reproduction_steps,
            "frequency_code": existing.frequency_code,
            "user_impact": existing.user_impact,
            "user_reported_impact": existing.user_reported_impact,
            "visibility": existing.visibility,
            "allow_contact": existing.allow_contact,
            "contact_channel": existing.contact_channel,
            "route_key": existing.route_key,
            "release_identifier": existing.release_identifier,
        }
        requested = {key: payload.get(key) for key in comparable}
        requested["form_version"] = requested["form_version"] or FORM_VERSION
        requested["form_answers"] = requested["form_answers"] or {}
        # Defaults are normalized to their persisted values before comparison.
        requested["sentiment_code"] = requested["sentiment_code"] or "unspecified"
        requested["visibility"] = requested["visibility"] or "PRIVATE"
        requested["allow_contact"] = True if requested["allow_contact"] is None else requested["allow_contact"]
        requested["contact_channel"] = "IN_APP"
        if comparable != requested:
            raise FeedbackConflict("IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_PAYLOAD") from exc
        return {
            "feedback_id": existing.feedback_id,
            "public_reference": existing.public_reference,
            "form_version": existing.form_version,
            "workflow_status": existing.workflow_status,
            "created_at": existing.created_at,
            "duplicate_request": True,
        }
    except Exception:
        db.rollback()
        raise


def _decode_cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    if len(cursor) > 512:
        raise ValueError("FEEDBACK_CURSOR_INVALID")
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        data = json.loads(raw.decode("utf-8"))
        created_at = datetime.fromisoformat(data["created_at"])
        item_id = UUID(data["feedback_id"])
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise ValueError
        return created_at, item_id
    except (ValueError, KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("FEEDBACK_CURSOR_INVALID") from exc


def _encode_cursor(item: FeedbackItemV1) -> str:
    data = json.dumps(
        {"created_at": item.created_at.astimezone(timezone.utc).isoformat(), "feedback_id": str(item.feedback_id)},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def list_customer_feedback(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    limit: int = 25,
    cursor: str | None = None,
    include_shared: bool = False,
) -> dict[str, Any]:
    if not 1 <= int(limit) <= 100:
        raise ValueError("FEEDBACK_LIMIT_OUT_OF_RANGE")
    query = db.query(FeedbackItemV1).filter(FeedbackItemV1.workspace_id == workspace_id)
    if include_shared:
        query = query.filter(or_(
            FeedbackItemV1.submitter_user_id == user_id,
            FeedbackItemV1.visibility == "WORKSPACE_SHARED",
        ))
    else:
        query = query.filter(FeedbackItemV1.submitter_user_id == user_id)
    decoded = _decode_cursor(cursor)
    if decoded is not None:
        created_at, feedback_id = decoded
        query = query.filter(or_(
            FeedbackItemV1.created_at < created_at,
            and_(FeedbackItemV1.created_at == created_at, FeedbackItemV1.feedback_id < feedback_id),
        ))
    rows = query.order_by(FeedbackItemV1.created_at.desc(), FeedbackItemV1.feedback_id.desc()).limit(limit + 1).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    attachment_map: dict[UUID, list[dict[str, Any]]] = {row.feedback_id: [] for row in rows}
    if rows:
        visible_attachment_rows = (
            db.query(FeedbackAttachmentV1)
            .join(
                FeedbackItemV1,
                and_(
                    FeedbackItemV1.feedback_id == FeedbackAttachmentV1.feedback_id,
                    FeedbackItemV1.workspace_id == FeedbackAttachmentV1.workspace_id,
                ),
            )
            .filter(
                FeedbackAttachmentV1.feedback_id.in_([row.feedback_id for row in rows]),
                FeedbackAttachmentV1.workspace_id == workspace_id,
                FeedbackAttachmentV1.scan_status == "CLEAN",
                FeedbackAttachmentV1.visibility_class == "CUSTOMER_VISIBLE",
                FeedbackAttachmentV1.retention_state == "ACTIVE",
                or_(
                    FeedbackAttachmentV1.retention_expires_at.is_(None),
                    FeedbackAttachmentV1.retention_expires_at > _utcnow(),
                ),
                FeedbackItemV1.feedback_type_code != "security_privacy",
                or_(
                    FeedbackItemV1.submitter_user_id == user_id,
                    and_(
                        include_shared,
                        FeedbackItemV1.visibility == "WORKSPACE_SHARED",
                    ),
                ),
            )
            .order_by(FeedbackAttachmentV1.created_at.asc())
            .all()
        )
        for attachment in visible_attachment_rows:
            attachment_map[attachment.feedback_id].append({
                "attachment_id": attachment.attachment_id,
                "filename": attachment.original_filename,
                "media_type": attachment.media_type,
                "byte_length": attachment.byte_length,
                "scan_status": "CLEAN",
                "scanned_at": attachment.scanned_at,
                "retention_expires_at": attachment.retention_expires_at,
                "download_path": (
                    f"/api/workspaces/{workspace_id}/feedback/v1/items/{attachment.feedback_id}"
                    f"/attachments/{attachment.attachment_id}/content"
                ),
            })
    return {
        "items": [
            _customer_item(row, attachments=attachment_map.get(row.feedback_id, []))
            for row in rows
        ],
        "limit": limit,
        "next_cursor": _encode_cursor(rows[-1]) if has_more and rows else None,
    }


def get_customer_feedback_item(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    feedback_id: UUID,
    include_shared: bool = False,
) -> dict[str, Any]:
    query = db.query(FeedbackItemV1).filter(
        FeedbackItemV1.feedback_id == feedback_id,
        FeedbackItemV1.workspace_id == workspace_id,
    )
    if include_shared:
        query = query.filter(or_(
            FeedbackItemV1.submitter_user_id == user_id,
            FeedbackItemV1.visibility == "WORKSPACE_SHARED",
        ))
    else:
        query = query.filter(FeedbackItemV1.submitter_user_id == user_id)
    item = query.first()
    if item is None:
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
    messages = (
        db.query(FeedbackMessageV1)
        .filter(
            FeedbackMessageV1.feedback_id == feedback_id,
            FeedbackMessageV1.workspace_id == workspace_id,
            FeedbackMessageV1.visibility_class == "CUSTOMER_VISIBLE",
        )
        .order_by(FeedbackMessageV1.created_at.asc())
        .all()
    )
    timeline_events = (
        db.query(FeedbackEventV1)
        .filter(
            FeedbackEventV1.feedback_id == feedback_id,
            FeedbackEventV1.workspace_id == workspace_id,
            FeedbackEventV1.visibility_class == "CUSTOMER_VISIBLE",
            FeedbackEventV1.event_code.in_(("SUBMITTED", "WITHDRAWAL_REQUESTED")),
        )
        .order_by(FeedbackEventV1.occurred_at.asc())
        .all()
    )
    attachment_rows = (
        db.query(FeedbackAttachmentV1)
        .filter(
            FeedbackAttachmentV1.feedback_id == feedback_id,
            FeedbackAttachmentV1.workspace_id == workspace_id,
            FeedbackAttachmentV1.scan_status == "CLEAN",
            FeedbackAttachmentV1.visibility_class == "CUSTOMER_VISIBLE",
            FeedbackAttachmentV1.retention_state == "ACTIVE",
            or_(
                FeedbackAttachmentV1.retention_expires_at.is_(None),
                FeedbackAttachmentV1.retention_expires_at > _utcnow(),
            ),
        )
        .order_by(FeedbackAttachmentV1.created_at.asc())
        .all()
    )
    attachments = [
        {
            "attachment_id": attachment.attachment_id,
            "filename": attachment.original_filename,
            "media_type": attachment.media_type,
            "byte_length": attachment.byte_length,
            "scan_status": "CLEAN",
            "scanned_at": attachment.scanned_at,
            "retention_expires_at": attachment.retention_expires_at,
            "download_path": (
                f"/api/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}"
                f"/attachments/{attachment.attachment_id}/content"
            ),
        }
        for attachment in attachment_rows
    ]
    return _customer_item(item, messages, attachments, timeline_events)


def add_customer_feedback_message(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    feedback_id: UUID,
    body_text: str,
) -> dict[str, Any]:
    item = db.query(FeedbackItemV1).filter(
        FeedbackItemV1.feedback_id == feedback_id,
        FeedbackItemV1.workspace_id == workspace_id,
        FeedbackItemV1.submitter_user_id == user_id,
    ).with_for_update().first()
    if item is None:
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
    if item.workflow_status in {"RESOLVED", "CLOSED", "DUPLICATE"}:
        raise FeedbackConflict("FEEDBACK_REPLY_WINDOW_CLOSED")
    message = FeedbackMessageV1(
        feedback_id=feedback_id,
        workspace_id=workspace_id,
        author_user_id=user_id,
        author_kind="CUSTOMER",
        visibility_class="CUSTOMER_VISIBLE",
        body_text=body_text,
    )
    db.add(message)
    db.flush()
    log_audit_event(
        db,
        event_type="FEEDBACK_CUSTOMER_MESSAGE_ADDED",
        entity_type="feedback_item",
        entity_id=str(feedback_id),
        actor_id=str(user_id),
        workspace_id=str(workspace_id),
        metadata={"message_id": str(message.message_id)},
        commit=False,
    )
    db.commit()
    db.refresh(message)
    return {
        "message_id": message.message_id,
        "author_kind": message.author_kind,
        "body_text": message.body_text,
        "created_at": message.created_at,
    }


def request_customer_feedback_withdrawal(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    feedback_id: UUID,
) -> dict[str, Any]:
    item = (
        db.query(FeedbackItemV1)
        .filter(
            FeedbackItemV1.feedback_id == feedback_id,
            FeedbackItemV1.workspace_id == workspace_id,
            FeedbackItemV1.submitter_user_id == user_id,
        )
        .with_for_update()
        .first()
    )
    if item is None:
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
    existing = (
        db.query(FeedbackEventV1)
        .filter(
            FeedbackEventV1.feedback_id == feedback_id,
            FeedbackEventV1.workspace_id == workspace_id,
            FeedbackEventV1.actor_user_id == user_id,
            FeedbackEventV1.event_code == "WITHDRAWAL_REQUESTED",
        )
        .first()
    )
    if existing is not None:
        return {
            "feedback_id": feedback_id,
            "event_id": existing.event_id,
            "workflow_status": item.workflow_status,
            "withdrawal_requested": True,
            "duplicate_request": True,
            "requested_at": existing.occurred_at,
        }

    if item.workflow_status in {"CLOSED", "DUPLICATE"}:
        raise FeedbackConflict("FEEDBACK_WITHDRAWAL_NOT_AVAILABLE")

    now = _utcnow()
    event = FeedbackEventV1(
        feedback_id=feedback_id,
        workspace_id=workspace_id,
        event_code="WITHDRAWAL_REQUESTED",
        actor_user_id=user_id,
        actor_kind="CUSTOMER",
        from_status=item.workflow_status,
        to_status=item.workflow_status,
        visibility_class="CUSTOMER_VISIBLE",
        safe_metadata_json={"source": "CUSTOMER_REQUEST"},
        occurred_at=now,
    )
    db.add(event)
    db.flush()
    log_audit_event(
        db,
        event_type="FEEDBACK_WITHDRAWAL_REQUESTED",
        entity_type="feedback_item",
        entity_id=str(feedback_id),
        actor_id=str(user_id),
        workspace_id=str(workspace_id),
        old_state={"workflow_status": item.workflow_status},
        new_state={"workflow_status": item.workflow_status, "withdrawal_requested": True},
        metadata={"event_id": str(event.event_id)},
        commit=False,
    )
    db.commit()
    db.refresh(event)
    return {
        "feedback_id": feedback_id,
        "event_id": event.event_id,
        "workflow_status": item.workflow_status,
        "withdrawal_requested": True,
        "duplicate_request": False,
        "requested_at": event.occurred_at,
    }


def create_customer_feedback_attachment_intent(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    feedback_id: UUID,
    filename: str,
    media_type: str,
    byte_length: int,
    sha256_hex: str,
) -> dict[str, Any]:
    from uuid import uuid4

    from app.services.feedback_centre_v1.attachments import (
        MAX_ATTACHMENT_BYTES,
        MAX_ATTACHMENTS_PER_ITEM,
        MAX_ATTACHMENT_BYTES_PER_ITEM,
        UPLOAD_INTENT_TTL_SECONDS,
        validate_attachment_intent,
    )

    intent = validate_attachment_intent(
        filename=filename,
        media_type=media_type,
        byte_length=byte_length,
        sha256_hex=sha256_hex,
    )
    item = (
        db.query(FeedbackItemV1)
        .filter(
            FeedbackItemV1.feedback_id == feedback_id,
            FeedbackItemV1.workspace_id == workspace_id,
            FeedbackItemV1.submitter_user_id == user_id,
        )
        .with_for_update()
        .first()
    )
    if item is None or item.feedback_type_code == "security_privacy":
        raise FeedbackAttachmentNotFound("FEEDBACK_ATTACHMENT_PARENT_NOT_FOUND")
    if item.workflow_status in {"CLOSED", "DUPLICATE"}:
        raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_PARENT_CLOSED")

    now = _utcnow()
    current = (
        db.query(
            func.count(FeedbackAttachmentV1.attachment_id),
            func.coalesce(func.sum(FeedbackAttachmentV1.byte_length), 0),
        )
        .filter(
            FeedbackAttachmentV1.feedback_id == feedback_id,
            FeedbackAttachmentV1.workspace_id == workspace_id,
            FeedbackAttachmentV1.scan_status.notin_(("REJECTED", "ERROR", "EXPIRED", "PURGED")),
            or_(
                FeedbackAttachmentV1.scan_status != "PENDING",
                FeedbackAttachmentV1.upload_expires_at > now,
            ),
        )
        .one()
    )
    count = int(current[0] or 0)
    total = int(current[1] or 0)
    if count >= MAX_ATTACHMENTS_PER_ITEM:
        raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_COUNT_LIMIT_EXCEEDED")
    if total + intent.byte_length > MAX_ATTACHMENT_BYTES_PER_ITEM:
        raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_TOTAL_SIZE_LIMIT_EXCEEDED")
    if intent.byte_length > MAX_ATTACHMENT_BYTES:
        raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_SIZE_LIMIT_EXCEEDED")

    attachment_id = uuid4()
    now = _utcnow()
    upload_expires_at = now + timedelta(seconds=UPLOAD_INTENT_TTL_SECONDS)
    opaque_storage_key = (
        f"feedback/quarantine/{workspace_id}/{feedback_id}/{attachment_id}"
    )
    attachment = FeedbackAttachmentV1(
        attachment_id=attachment_id,
        feedback_id=feedback_id,
        workspace_id=workspace_id,
        uploaded_by_user_id=user_id,
        opaque_storage_key=opaque_storage_key,
        original_filename=intent.filename,
        media_type=intent.media_type,
        byte_length=intent.byte_length,
        sha256_hex=intent.sha256_hex,
        scan_status="PENDING",
        visibility_class="CUSTOMER_VISIBLE",
        created_at=now,
        upload_expires_at=upload_expires_at,
        retention_state="UNSET",
    )
    db.add(attachment)
    db.flush()
    log_audit_event(
        db,
        event_type="FEEDBACK_ATTACHMENT_INTENT_CREATED",
        entity_type="feedback_attachment",
        entity_id=str(attachment_id),
        actor_id=str(user_id),
        workspace_id=str(workspace_id),
        metadata={
            "feedback_id": str(feedback_id),
            "byte_length": intent.byte_length,
            "media_type": intent.media_type,
        },
        commit=False,
    )
    db.commit()
    return {
        "attachment_id": attachment_id,
        "feedback_id": feedback_id,
        "filename": intent.filename,
        "media_type": intent.media_type,
        "byte_length": intent.byte_length,
        "sha256_hex": intent.sha256_hex,
        "scan_status": "PENDING",
        "upload_expires_at": upload_expires_at,
        "upload_intent_ttl_seconds": UPLOAD_INTENT_TTL_SECONDS,
    }


def confirm_customer_feedback_attachment(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    feedback_id: UUID,
    attachment_id: UUID,
    content: bytes,
    storage: Any,
    scanner: Any,
    retention_policy_code: str,
    retention_days: int,
) -> dict[str, Any]:
    from app.core.rls_context import set_rls_feedback_context
    from app.services.feedback_centre_v1.attachments import (
        FeedbackAttachmentInfected,
        FeedbackAttachmentScanError,
        FeedbackAttachmentValidationError,
        ValidatedAttachment,
        validate_uploaded_attachment,
    )

    item = (
        db.query(FeedbackItemV1)
        .filter(
            FeedbackItemV1.feedback_id == feedback_id,
            FeedbackItemV1.workspace_id == workspace_id,
            FeedbackItemV1.submitter_user_id == user_id,
        )
        .with_for_update()
        .first()
    )
    if item is None or item.feedback_type_code == "security_privacy":
        raise FeedbackAttachmentNotFound("FEEDBACK_ATTACHMENT_PARENT_NOT_FOUND")
    if item.workflow_status in {"CLOSED", "DUPLICATE"}:
        raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_PARENT_CLOSED")
    attachment = (
        db.query(FeedbackAttachmentV1)
        .filter(
            FeedbackAttachmentV1.attachment_id == attachment_id,
            FeedbackAttachmentV1.feedback_id == feedback_id,
            FeedbackAttachmentV1.workspace_id == workspace_id,
            FeedbackAttachmentV1.uploaded_by_user_id == user_id,
        )
        .with_for_update()
        .first()
    )
    if attachment is None:
        raise FeedbackAttachmentNotFound("FEEDBACK_ATTACHMENT_NOT_FOUND")
    now = _utcnow()
    if attachment.scan_status != "PENDING" or attachment.uploaded_at is not None:
        raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_INTENT_ALREADY_USED")

    # Enable the narrowly scoped server transition only after the owned item
    # and pending intent have both been resolved under row locks.
    set_rls_feedback_context(db, attachment_scan_access=True)
    if attachment.upload_expires_at <= now:
        attachment.scan_status = "EXPIRED"
        db.commit()
        raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_INTENT_EXPIRED")

    validated = ValidatedAttachment(
        filename=attachment.original_filename,
        media_type=attachment.media_type,
        byte_length=attachment.byte_length,
        sha256_hex=attachment.sha256_hex,
    )
    try:
        validate_uploaded_attachment(validated, content)
    except FeedbackAttachmentValidationError:
        attachment.scan_status = "REJECTED"
        attachment.uploaded_at = now
        db.add(attachment)
        log_audit_event(
            db,
            event_type="FEEDBACK_ATTACHMENT_REJECTED",
            entity_type="feedback_attachment",
            entity_id=str(attachment_id),
            actor_id=str(user_id),
            workspace_id=str(workspace_id),
            metadata={"reason_code": "CONTENT_VALIDATION_FAILED"},
            commit=False,
        )
        db.commit()
        raise

    quarantine_key = attachment.opaque_storage_key
    clean_key = quarantine_key.replace("feedback/quarantine/", "feedback/clean/", 1)
    try:
        quarantine_version = storage.put_quarantine(
            quarantine_key, content, attachment.media_type, attachment.sha256_hex
        )
        attachment.storage_version_id = quarantine_version
        attachment.uploaded_at = now
        attachment.scan_status = "QUARANTINED"
        db.flush()

        scanner.scan(content)

        clean_version = storage.promote_clean(
            quarantine_key, quarantine_version, clean_key
        )
        attachment.opaque_storage_key = clean_key
        attachment.storage_version_id = clean_version
        attachment.scan_status = "CLEAN"
        attachment.scanned_at = _utcnow()
        attachment.retention_policy_code = retention_policy_code
        attachment.retention_duration_days = retention_days
        # Retention begins when the parent feedback item is formally closed.
        # Until then a clean attachment has no purge deadline.
        attachment.retention_expires_at = None
        attachment.retention_state = "ACTIVE"
        log_audit_event(
            db,
            event_type="FEEDBACK_ATTACHMENT_SCANNED_CLEAN",
            entity_type="feedback_attachment",
            entity_id=str(attachment_id),
            actor_id=str(user_id),
            workspace_id=str(workspace_id),
            metadata={
                "feedback_id": str(feedback_id),
                "sha256": attachment.sha256_hex,
                "byte_length": attachment.byte_length,
                "media_type": attachment.media_type,
                "retention_policy_code": retention_policy_code,
            },
            commit=False,
        )
        db.commit()
        return {
            "attachment_id": attachment_id,
            "feedback_id": feedback_id,
            "filename": attachment.original_filename,
            "media_type": attachment.media_type,
            "byte_length": attachment.byte_length,
            "scan_status": "CLEAN",
            "scanned_at": attachment.scanned_at,
            "retention_expires_at": attachment.retention_expires_at,
        }
    except FeedbackAttachmentInfected:
        try:
            storage.delete_all_versions(quarantine_key)
        finally:
            attachment.scan_status = "REJECTED"
            attachment.uploaded_at = now
            attachment.opaque_storage_key = quarantine_key
            attachment.storage_version_id = None
            attachment.retention_state = "UNSET"
            log_audit_event(
                db,
                event_type="FEEDBACK_ATTACHMENT_REJECTED",
                entity_type="feedback_attachment",
                entity_id=str(attachment_id),
                actor_id=str(user_id),
                workspace_id=str(workspace_id),
                metadata={"reason_code": "MALWARE_DETECTED"},
                commit=False,
            )
            db.commit()
        raise
    except (FeedbackAttachmentScanError, FeedbackAttachmentValidationError):
        try:
            storage.delete_all_versions(quarantine_key)
        finally:
            attachment.scan_status = "ERROR"
            attachment.uploaded_at = now
            attachment.storage_version_id = None
            attachment.retention_state = "UNSET"
            log_audit_event(
                db,
                event_type="FEEDBACK_ATTACHMENT_SCAN_FAILED",
                entity_type="feedback_attachment",
                entity_id=str(attachment_id),
                actor_id=str(user_id),
                workspace_id=str(workspace_id),
                metadata={"reason_code": "SCANNER_OR_VALIDATION_FAILED"},
                commit=False,
            )
            db.commit()
        raise
    except Exception:
        db.rollback()
        try:
            storage.delete_all_versions(quarantine_key)
            storage.delete_all_versions(clean_key)
        except Exception:
            pass
        raise


def get_customer_feedback_attachment(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    feedback_id: UUID,
    attachment_id: UUID,
    include_shared: bool = False,
) -> dict[str, Any]:
    now = _utcnow()
    item = db.query(FeedbackItemV1).filter(
        FeedbackItemV1.feedback_id == feedback_id,
        FeedbackItemV1.workspace_id == workspace_id,
        FeedbackItemV1.feedback_type_code != "security_privacy",
        or_(
            FeedbackItemV1.submitter_user_id == user_id,
            and_(
                include_shared is True,
                FeedbackItemV1.visibility == "WORKSPACE_SHARED",
            ),
        ),
    ).first()
    if item is None:
        raise FeedbackAttachmentNotFound("FEEDBACK_ATTACHMENT_NOT_FOUND")
    attachment_query = db.query(FeedbackAttachmentV1).filter(
        FeedbackAttachmentV1.attachment_id == attachment_id,
        FeedbackAttachmentV1.feedback_id == feedback_id,
        FeedbackAttachmentV1.workspace_id == workspace_id,
        FeedbackAttachmentV1.scan_status == "CLEAN",
        FeedbackAttachmentV1.visibility_class == "CUSTOMER_VISIBLE",
        FeedbackAttachmentV1.retention_state == "ACTIVE",
        or_(
            FeedbackAttachmentV1.retention_expires_at.is_(None),
            FeedbackAttachmentV1.retention_expires_at > now,
        ),
    )
    if item.submitter_user_id == user_id:
        attachment_query = attachment_query.filter(
            FeedbackAttachmentV1.uploaded_by_user_id == user_id
        )
    attachment = attachment_query.first()
    if attachment is None:
        raise FeedbackAttachmentNotFound("FEEDBACK_ATTACHMENT_NOT_FOUND")
    return {
        "attachment_id": attachment.attachment_id,
        "opaque_storage_key": attachment.opaque_storage_key,
        "storage_version_id": attachment.storage_version_id,
        "filename": attachment.original_filename,
        "media_type": attachment.media_type,
        "byte_length": attachment.byte_length,
        "sha256_hex": attachment.sha256_hex,
        "uploaded_by_user_id": attachment.uploaded_by_user_id,
    }


def record_customer_feedback_attachment_download(
    db: Session, *, workspace_id: int, user_id: int, attachment_id: UUID
) -> None:
    log_audit_event(
        db,
        event_type="FEEDBACK_ATTACHMENT_DOWNLOADED",
        entity_type="feedback_attachment",
        entity_id=str(attachment_id),
        actor_id=str(user_id),
        workspace_id=str(workspace_id),
        metadata={"access_class": "CUSTOMER_AUTHORIZED"},
        commit=False,
    )
    db.commit()


def start_feedback_attachment_retention_for_closed_item(
    db: Session,
    *,
    workspace_id: int,
    feedback_id: UUID,
) -> dict[str, Any]:
    """Start approved retention only after the governed parent reaches CLOSED/DUPLICATE.

    The caller must have verified the active platform record-manage grant and
    established the matching Feedback Centre RLS platform context first.
    """
    from app.core.rls_context import context_values

    context = context_values(db)
    if context.get("feedback_platform_access") != "true" or context.get("feedback_record_manage") != "true":
        raise FeedbackAccessDenied("FEEDBACK_ATTACHMENT_RETENTION_START_REQUIRES_MANAGE_GRANT")

    item = (
        db.query(FeedbackItemV1)
        .filter(
            FeedbackItemV1.feedback_id == feedback_id,
            FeedbackItemV1.workspace_id == workspace_id,
        )
        .with_for_update()
        .first()
    )
    if item is None:
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
    if item.workflow_status not in {"CLOSED", "DUPLICATE"} or item.closed_at is None:
        raise FeedbackConflict("FEEDBACK_ATTACHMENT_RETENTION_REQUIRES_CLOSED_PARENT")

    rows = (
        db.query(FeedbackAttachmentV1)
        .filter(
            FeedbackAttachmentV1.feedback_id == feedback_id,
            FeedbackAttachmentV1.workspace_id == workspace_id,
            FeedbackAttachmentV1.scan_status == "CLEAN",
            FeedbackAttachmentV1.retention_state == "ACTIVE",
            FeedbackAttachmentV1.retention_expires_at.is_(None),
            FeedbackAttachmentV1.retention_policy_code.is_not(None),
            FeedbackAttachmentV1.retention_duration_days.between(1, 36500),
        )
        .with_for_update()
        .all()
    )
    started = 0
    for attachment in rows:
        attachment.retention_expires_at = item.closed_at + timedelta(
            days=attachment.retention_duration_days
        )
        log_audit_event(
            db,
            event_type="FEEDBACK_ATTACHMENT_RETENTION_STARTED",
            entity_type="feedback_attachment",
            entity_id=str(attachment.attachment_id),
            actor_id=str(context.get("user_id")),
            workspace_id=str(workspace_id),
            metadata={
                "feedback_id": str(feedback_id),
                "retention_policy_code": attachment.retention_policy_code,
                "retention_duration_days": attachment.retention_duration_days,
                "retention_expires_at": attachment.retention_expires_at.isoformat(),
            },
            commit=False,
        )
        started += 1
    db.commit()
    return {"feedback_id": feedback_id, "started": started, "closed_at": item.closed_at}


def purge_expired_feedback_attachments(
    db: Session,
    *,
    storage: Any,
    limit: int = 50,
) -> dict[str, int]:
    from app.core.rls_context import context_values, set_rls_feedback_context

    context = context_values(db)
    if context.get("feedback_platform_access") != "true" or context.get("feedback_record_manage") != "true":
        raise FeedbackAccessDenied("FEEDBACK_ATTACHMENT_PURGE_REQUIRES_MANAGE_GRANT")
    set_rls_feedback_context(
        db,
        platform_access=True,
        record_manage=True,
        attachment_purge_access=True,
    )
    if not 1 <= int(limit) <= 200:
        raise ValueError("FEEDBACK_ATTACHMENT_PURGE_LIMIT_OUT_OF_RANGE")
    now = _utcnow()
    rows = (
        db.query(FeedbackAttachmentV1)
        .filter(
            FeedbackAttachmentV1.retention_state.in_(("ACTIVE", "PURGE_PENDING")),
            FeedbackAttachmentV1.retention_expires_at <= now,
            FeedbackAttachmentV1.scan_status == "CLEAN",
        )
        .order_by(FeedbackAttachmentV1.retention_expires_at.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
        .all()
    )
    purged = 0
    failed = 0
    for row in rows:
        if row.scan_status == "PURGED":
            # A prior storage delete completed, but the terminal database
            # transition may have failed. Do not repeat a destructive delete.
            row.retention_state = "PURGED"
            continue
        row.retention_state = "PURGE_PENDING"
        try:
            storage.delete_all_versions(row.opaque_storage_key)
            row.scan_status = "PURGED"
            row.retention_state = "PURGED"
            row.storage_version_id = None
            purged += 1
            log_audit_event(
                db,
                event_type="FEEDBACK_ATTACHMENT_PURGED",
                entity_type="feedback_attachment",
                entity_id=str(row.attachment_id),
                actor_id="SYSTEM",
                workspace_id=str(row.workspace_id),
                metadata={"retention_policy_code": row.retention_policy_code},
                commit=False,
            )
        except Exception:
            row.retention_state = "PURGE_PENDING"
            failed += 1
    db.commit()
    return {"purged": purged, "failed": failed}


def delete_expired_feedback_attachment_intents(
    db: Session, *, storage: Any, limit: int = 100
) -> dict[str, int]:
    from app.core.rls_context import context_values, set_rls_feedback_context

    context = context_values(db)
    if context.get("feedback_platform_access") != "true" or context.get("feedback_record_manage") != "true":
        raise FeedbackAccessDenied("FEEDBACK_ATTACHMENT_CLEANUP_REQUIRES_MANAGE_GRANT")
    set_rls_feedback_context(
        db,
        platform_access=True,
        record_manage=True,
        attachment_purge_access=True,
    )
    if not 1 <= int(limit) <= 500:
        raise ValueError("FEEDBACK_ATTACHMENT_CLEANUP_LIMIT_OUT_OF_RANGE")
    now = _utcnow()
    rows = (
        db.query(FeedbackAttachmentV1)
        .filter(
            FeedbackAttachmentV1.scan_status.in_(("PENDING", "QUARANTINED", "ERROR", "REJECTED")),
            FeedbackAttachmentV1.upload_expires_at <= now,
        )
        .order_by(FeedbackAttachmentV1.upload_expires_at.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
        .all()
    )
    cleaned = 0
    failed = 0
    for row in rows:
        try:
            if row.scan_status != "EXPIRED":
                storage.delete_all_versions(row.opaque_storage_key)
                if row.opaque_storage_key.startswith("feedback/quarantine/"):
                    clean_key = row.opaque_storage_key.replace(
                        "feedback/quarantine/", "feedback/clean/", 1
                    )
                    storage.delete_all_versions(clean_key)
                row.scan_status = "EXPIRED"
                row.storage_version_id = None
                row.retention_state = "UNSET"
                cleaned += 1
        except Exception:
            failed += 1
    db.commit()
    return {"cleaned": cleaned, "failed": failed}


def require_active_platform_feedback_grant(db: Session, *, user_id: int, capability_code: str) -> None:
    from app.models.feedback_centre_v1 import FeedbackPlatformAccessGrantV1

    now = _utcnow()
    grant = db.query(FeedbackPlatformAccessGrantV1).filter(
        FeedbackPlatformAccessGrantV1.user_id == user_id,
        FeedbackPlatformAccessGrantV1.capability_code == capability_code,
        FeedbackPlatformAccessGrantV1.grant_status == "ACTIVE",
        FeedbackPlatformAccessGrantV1.effective_from <= now,
        or_(FeedbackPlatformAccessGrantV1.expires_at.is_(None), FeedbackPlatformAccessGrantV1.expires_at > now),
        FeedbackPlatformAccessGrantV1.revoked_at.is_(None),
    ).first()
    if grant is None:
        raise FeedbackAccessDenied("FEEDBACK_PLATFORM_CAPABILITY_REQUIRED")




def has_active_platform_feedback_grant(
    db: Session,
    *,
    user_id: int,
    capability_code: str,
) -> bool:
    now = _utcnow()
    return db.query(FeedbackPlatformAccessGrantV1.grant_id).filter(
        FeedbackPlatformAccessGrantV1.user_id == user_id,
        FeedbackPlatformAccessGrantV1.capability_code == capability_code,
        FeedbackPlatformAccessGrantV1.grant_status == "ACTIVE",
        FeedbackPlatformAccessGrantV1.effective_from <= now,
        or_(
            FeedbackPlatformAccessGrantV1.expires_at.is_(None),
            FeedbackPlatformAccessGrantV1.expires_at > now,
        ),
        FeedbackPlatformAccessGrantV1.revoked_at.is_(None),
    ).first() is not None


def require_any_active_platform_feedback_grant(
    db: Session,
    *,
    user_id: int,
    capability_codes: tuple[str, ...],
) -> str:
    now = _utcnow()
    grant = db.query(FeedbackPlatformAccessGrantV1.capability_code).filter(
        FeedbackPlatformAccessGrantV1.user_id == user_id,
        FeedbackPlatformAccessGrantV1.capability_code.in_(capability_codes),
        FeedbackPlatformAccessGrantV1.grant_status == "ACTIVE",
        FeedbackPlatformAccessGrantV1.effective_from <= now,
        or_(
            FeedbackPlatformAccessGrantV1.expires_at.is_(None),
            FeedbackPlatformAccessGrantV1.expires_at > now,
        ),
        FeedbackPlatformAccessGrantV1.revoked_at.is_(None),
    ).order_by(FeedbackPlatformAccessGrantV1.capability_code.asc()).first()
    if grant is None:
        raise FeedbackAccessDenied("FEEDBACK_PLATFORM_CAPABILITY_REQUIRED")
    return str(grant[0])


def _platform_feedback_item_for_update(
    db: Session,
    *,
    feedback_id: UUID,
) -> FeedbackItemV1:
    item = (
        db.query(FeedbackItemV1)
        .filter(FeedbackItemV1.feedback_id == feedback_id)
        .with_for_update()
        .first()
    )
    if item is None:
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
    return item


def _check_expected_feedback_version(item: FeedbackItemV1, expected_row_version: int) -> None:
    if item.row_version != expected_row_version:
        raise FeedbackConflict("FEEDBACK_ROW_VERSION_CONFLICT")


def _add_platform_feedback_event(
    db: Session,
    *,
    item: FeedbackItemV1,
    user_id: int,
    event_code: str,
    from_status: str | None,
    to_status: str | None,
    safe_metadata: dict[str, Any] | None = None,
) -> FeedbackEventV1:
    event = FeedbackEventV1(
        feedback_id=item.feedback_id,
        workspace_id=item.workspace_id,
        event_code=event_code,
        actor_user_id=user_id,
        actor_kind="TTL_STAFF",
        from_status=from_status,
        to_status=to_status,
        visibility_class="INTERNAL_ONLY",
        safe_metadata_json=safe_metadata or {},
    )
    db.add(event)
    db.flush()
    return event


def _audit_feedback_operation(
    db: Session,
    *,
    event_type: str,
    item: FeedbackItemV1,
    user_id: int,
    old_state: dict[str, Any],
    new_state: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> None:
    log_audit_event(
        db,
        event_type=event_type,
        entity_type="feedback_item",
        entity_id=str(item.feedback_id),
        actor_id=str(user_id),
        workspace_id=str(item.workspace_id),
        old_state=old_state,
        new_state=new_state,
        metadata=metadata or {},
        commit=False,
    )


def get_platform_feedback_item(db: Session, *, feedback_id: UUID) -> dict[str, Any]:
    item = (
        db.query(FeedbackItemV1)
        .filter(FeedbackItemV1.feedback_id == feedback_id)
        .first()
    )
    if item is None:
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")

    messages = db.query(FeedbackMessageV1).filter(
        FeedbackMessageV1.feedback_id == feedback_id,
        FeedbackMessageV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackMessageV1.created_at.asc(), FeedbackMessageV1.message_id.asc()).all()
    events = db.query(FeedbackEventV1).filter(
        FeedbackEventV1.feedback_id == feedback_id,
        FeedbackEventV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackEventV1.occurred_at.asc(), FeedbackEventV1.event_id.asc()).all()
    assignments = db.query(FeedbackAssignmentV1).filter(
        FeedbackAssignmentV1.feedback_id == feedback_id,
        FeedbackAssignmentV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackAssignmentV1.effective_from.asc(), FeedbackAssignmentV1.assignment_id.asc()).all()
    decisions = db.query(FeedbackDecisionV1).filter(
        FeedbackDecisionV1.feedback_id == feedback_id,
        FeedbackDecisionV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackDecisionV1.decision_version.asc()).all()
    links = db.query(FeedbackLinkV1).filter(
        FeedbackLinkV1.feedback_id == feedback_id,
        FeedbackLinkV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackLinkV1.created_at.asc(), FeedbackLinkV1.link_id.asc()).all()

    return {
        "item": {
            "feedback_id": item.feedback_id,
            "workspace_id": item.workspace_id,
            "submitter_user_id": item.submitter_user_id,
            "public_reference": item.public_reference,
            "feedback_type_code": item.feedback_type_code,
            "sentiment_code": item.sentiment_code,
            "product_area_code": item.product_area_code,
            "title": item.title,
            "description": item.description,
            "expected_outcome": item.expected_outcome,
            "actual_outcome": item.actual_outcome,
            "reproduction_steps": item.reproduction_steps,
            "frequency_code": item.frequency_code,
            "user_impact": item.user_impact,
            "form_answers": item.form_answers_json or {},
            "visibility": item.visibility,
            "workflow_status": item.workflow_status,
            "user_reported_impact": item.user_reported_impact,
            "internal_severity": item.internal_severity,
            "internal_priority": item.internal_priority,
            "assigned_team_code": item.assigned_team_code,
            "customer_status_label": item.customer_status_label,
            "customer_status_summary": item.customer_status_summary,
            "customer_decision_code": item.customer_decision_code,
            "customer_decision_rationale": item.customer_decision_rationale,
            "decision_visibility": item.decision_visibility,
            "route_key": item.route_key,
            "release_identifier": item.release_identifier,
            "row_version": item.row_version,
            "created_at": item.created_at,
            "updated_at": item.updated_at,
            "resolved_at": item.resolved_at,
            "closed_at": item.closed_at,
        },
        "messages": [
            {
                "message_id": message.message_id,
                "author_user_id": message.author_user_id,
                "author_kind": message.author_kind,
                "visibility_class": message.visibility_class,
                "body_text": message.body_text,
                "created_at": message.created_at,
            }
            for message in messages
        ],
        "events": [
            {
                "event_id": event.event_id,
                "event_code": event.event_code,
                "actor_user_id": event.actor_user_id,
                "actor_kind": event.actor_kind,
                "from_status": event.from_status,
                "to_status": event.to_status,
                "visibility_class": event.visibility_class,
                "safe_metadata": event.safe_metadata_json or {},
                "occurred_at": event.occurred_at,
            }
            for event in events
        ],
        "assignments": [
            {
                "assignment_id": assignment.assignment_id,
                "assigned_user_id": assignment.assigned_user_id,
                "assigned_team_code": assignment.assigned_team_code,
                "assigned_by_user_id": assignment.assigned_by_user_id,
                "assignment_reason": assignment.assignment_reason,
                "effective_from": assignment.effective_from,
                "effective_to": assignment.effective_to,
            }
            for assignment in assignments
        ],
        "decisions": [
            {
                "decision_id": decision.decision_id,
                "decision_code": decision.decision_code,
                "internal_rationale": decision.internal_rationale,
                "customer_rationale": decision.customer_rationale,
                "customer_visible": decision.customer_visible,
                "decision_version": decision.decision_version,
                "decided_by_user_id": decision.decided_by_user_id,
                "created_at": decision.created_at,
            }
            for decision in decisions
        ],
        "links": [
            {
                "link_id": link.link_id,
                "link_kind": link.link_kind,
                "target_system": link.target_system,
                "target_reference": link.target_reference,
                "target_uri": link.target_uri,
                "link_status": link.link_status,
                "created_by_user_id": link.created_by_user_id,
                "created_at": link.created_at,
                "retired_at": link.retired_at,
            }
            for link in links
        ],
    }


def assign_platform_feedback_item(
    db: Session,
    *,
    feedback_id: UUID,
    user_id: int,
    expected_row_version: int,
    assigned_user_id: int | None,
    assigned_team_code: str | None,
    assignment_reason: str,
) -> dict[str, Any]:
    item = _platform_feedback_item_for_update(db, feedback_id=feedback_id)
    _check_expected_feedback_version(item, expected_row_version)
    if assigned_user_id is not None and db.query(User.id).filter(User.id == assigned_user_id).first() is None:
        raise ValueError("FEEDBACK_ASSIGNMENT_TARGET_NOT_FOUND")

    now = _utcnow()
    active = db.query(FeedbackAssignmentV1).filter(
        FeedbackAssignmentV1.feedback_id == feedback_id,
        FeedbackAssignmentV1.workspace_id == item.workspace_id,
        FeedbackAssignmentV1.effective_to.is_(None),
    ).with_for_update().first()
    if active is not None:
        active.effective_to = now

    assignment = FeedbackAssignmentV1(
        feedback_id=feedback_id,
        workspace_id=item.workspace_id,
        assigned_user_id=assigned_user_id,
        assigned_team_code=assigned_team_code,
        assigned_by_user_id=user_id,
        assignment_reason=assignment_reason,
        effective_from=now,
    )
    old_state = {"assigned_team_code": item.assigned_team_code}
    item.assigned_team_code = assigned_team_code
    item.row_version += 1
    item.updated_at = now
    db.add(assignment)
    db.flush()
    _add_platform_feedback_event(
        db,
        item=item,
        user_id=user_id,
        event_code="ASSIGNMENT_CHANGED",
        from_status=item.workflow_status,
        to_status=item.workflow_status,
        safe_metadata={"assignment_id": str(assignment.assignment_id), "assigned_user_id": assigned_user_id, "assigned_team_code": assigned_team_code},
    )
    _audit_feedback_operation(
        db,
        event_type="FEEDBACK_ASSIGNMENT_CHANGED",
        item=item,
        user_id=user_id,
        old_state=old_state,
        new_state={"assigned_user_id": assigned_user_id, "assigned_team_code": assigned_team_code, "row_version": item.row_version},
        metadata={"assignment_id": str(assignment.assignment_id)},
    )
    db.commit()
    db.refresh(assignment)
    return {"assignment_id": assignment.assignment_id, "row_version": item.row_version}


def update_platform_feedback_workflow(
    db: Session,
    *,
    feedback_id: UUID,
    user_id: int,
    expected_row_version: int,
    workflow_status: str,
    internal_severity: str | None,
    internal_priority: str | None,
    customer_status_summary: str | None,
) -> dict[str, Any]:
    item = _platform_feedback_item_for_update(db, feedback_id=feedback_id)
    _check_expected_feedback_version(item, expected_row_version)
    previous = item.workflow_status
    validate_feedback_workflow_transition(previous, workflow_status)
    label, default_summary = customer_status_for_workflow(workflow_status)
    now = _utcnow()
    old_state = {
        "workflow_status": previous,
        "internal_severity": item.internal_severity,
        "internal_priority": item.internal_priority,
        "customer_status_label": item.customer_status_label,
    }
    item.workflow_status = workflow_status
    if internal_severity is not None:
        item.internal_severity = internal_severity
    if internal_priority is not None:
        item.internal_priority = internal_priority
    item.customer_status_label = label
    item.customer_status_summary = customer_status_summary if customer_status_summary is not None else default_summary
    item.resolved_at = now if workflow_status == "RESOLVED" else (
        None if previous == "RESOLVED" and workflow_status not in {"CLOSED", "DUPLICATE"} else item.resolved_at
    )
    item.closed_at = now if workflow_status in {"CLOSED", "DUPLICATE"} else None
    item.row_version += 1
    item.updated_at = now
    _add_platform_feedback_event(
        db,
        item=item,
        user_id=user_id,
        event_code="WORKFLOW_STATUS_CHANGED",
        from_status=previous,
        to_status=workflow_status,
        safe_metadata={"row_version": item.row_version},
    )
    _audit_feedback_operation(
        db,
        event_type="FEEDBACK_WORKFLOW_STATUS_CHANGED",
        item=item,
        user_id=user_id,
        old_state=old_state,
        new_state={
            "workflow_status": workflow_status,
            "internal_severity": internal_severity,
            "internal_priority": internal_priority,
            "customer_status_label": label,
            "row_version": item.row_version,
        },
    )
    db.commit()
    return {
        "feedback_id": item.feedback_id,
        "workflow_status": item.workflow_status,
        "customer_status_label": item.customer_status_label,
        "customer_status_summary": item.customer_status_summary,
        "row_version": item.row_version,
    }


def add_platform_feedback_message(
    db: Session,
    *,
    feedback_id: UUID,
    user_id: int,
    body_text: str,
    visibility_class: str,
) -> dict[str, Any]:
    item = _platform_feedback_item_for_update(db, feedback_id=feedback_id)
    if visibility_class not in {"INTERNAL_ONLY", "CUSTOMER_VISIBLE"}:
        raise ValueError("FEEDBACK_MESSAGE_VISIBILITY_INVALID")
    if visibility_class == "CUSTOMER_VISIBLE" and item.workflow_status in {"RESOLVED", "CLOSED", "DUPLICATE"}:
        raise FeedbackConflict("FEEDBACK_REPLY_WINDOW_CLOSED")
    message = FeedbackMessageV1(
        feedback_id=feedback_id,
        workspace_id=item.workspace_id,
        author_user_id=user_id,
        author_kind="TTL_STAFF",
        visibility_class=visibility_class,
        body_text=body_text,
    )
    item.row_version += 1
    item.updated_at = _utcnow()
    db.add(message)
    db.flush()
    _add_platform_feedback_event(
        db,
        item=item,
        user_id=user_id,
        event_code="INTERNAL_NOTE_ADDED" if visibility_class == "INTERNAL_ONLY" else "CUSTOMER_RESPONSE_SENT",
        from_status=item.workflow_status,
        to_status=item.workflow_status,
        safe_metadata={"message_id": str(message.message_id), "visibility_class": visibility_class},
    )
    _audit_feedback_operation(
        db,
        event_type="FEEDBACK_INTERNAL_NOTE_ADDED" if visibility_class == "INTERNAL_ONLY" else "FEEDBACK_CUSTOMER_RESPONSE_SENT",
        item=item,
        user_id=user_id,
        old_state={},
        new_state={"message_id": str(message.message_id), "visibility_class": visibility_class},
    )
    db.commit()
    db.refresh(message)
    return {
        "message_id": message.message_id,
        "author_kind": message.author_kind,
        "visibility_class": message.visibility_class,
        "body_text": message.body_text,
        "created_at": message.created_at,
    }


def create_platform_feedback_decision(
    db: Session,
    *,
    feedback_id: UUID,
    user_id: int,
    expected_row_version: int,
    decision_code: str,
    internal_rationale: str,
    customer_visibility: str,
    customer_rationale: str | None,
) -> dict[str, Any]:
    item = _platform_feedback_item_for_update(db, feedback_id=feedback_id)
    _check_expected_feedback_version(item, expected_row_version)
    if item.workflow_status == "CLOSED":
        raise FeedbackConflict("FEEDBACK_DECISION_NOT_AVAILABLE")
    prior = db.query(FeedbackDecisionV1).filter(
        FeedbackDecisionV1.feedback_id == feedback_id,
        FeedbackDecisionV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackDecisionV1.decision_version.desc()).first()
    decision = FeedbackDecisionV1(
        feedback_id=feedback_id,
        workspace_id=item.workspace_id,
        decision_code=decision_code,
        internal_rationale=internal_rationale,
        customer_rationale=customer_rationale,
        customer_visible=customer_visibility != "HIDDEN",
        decided_by_user_id=user_id,
        supersedes_decision_id=prior.decision_id if prior is not None else None,
        decision_version=(prior.decision_version + 1) if prior is not None else 1,
    )
    item.customer_decision_code = decision_code if customer_visibility != "HIDDEN" else None
    item.customer_decision_rationale = customer_rationale if customer_visibility != "HIDDEN" else None
    item.decision_visibility = customer_visibility
    item.row_version += 1
    item.updated_at = _utcnow()
    db.add(decision)
    db.flush()
    _add_platform_feedback_event(
        db,
        item=item,
        user_id=user_id,
        event_code="DECISION_RECORDED",
        from_status=item.workflow_status,
        to_status=item.workflow_status,
        safe_metadata={"decision_id": str(decision.decision_id), "decision_version": decision.decision_version, "customer_visible": decision.customer_visible},
    )
    _audit_feedback_operation(
        db,
        event_type="FEEDBACK_DECISION_RECORDED",
        item=item,
        user_id=user_id,
        old_state={},
        new_state={"decision_code": decision_code, "decision_version": decision.decision_version, "decision_visibility": customer_visibility, "row_version": item.row_version},
        metadata={"decision_id": str(decision.decision_id)},
    )
    db.commit()
    db.refresh(decision)
    return {
        "decision_id": decision.decision_id,
        "feedback_id": feedback_id,
        "decision_code": decision.decision_code,
        "decision_version": decision.decision_version,
        "customer_visible": decision.customer_visible,
        "decision_visibility": customer_visibility,
        "row_version": item.row_version,
    }


def create_platform_feedback_link(
    db: Session,
    *,
    feedback_id: UUID,
    user_id: int,
    expected_row_version: int,
    link_kind: str,
    target_system: str,
    target_reference: str,
    target_uri: str | None,
) -> dict[str, Any]:
    item = _platform_feedback_item_for_update(db, feedback_id=feedback_id)
    _check_expected_feedback_version(item, expected_row_version)
    normalized_uri = validate_feedback_target_uri(target_uri)
    reference = target_reference.strip()
    if not reference:
        raise ValueError("FEEDBACK_LINK_REFERENCE_REQUIRED")
    duplicate = db.query(FeedbackLinkV1).filter(
        FeedbackLinkV1.feedback_id == feedback_id,
        FeedbackLinkV1.workspace_id == item.workspace_id,
        FeedbackLinkV1.link_kind == link_kind,
        FeedbackLinkV1.target_system == target_system,
        FeedbackLinkV1.target_reference == reference,
        FeedbackLinkV1.link_status == "ACTIVE",
    ).first()
    if duplicate is not None:
        raise FeedbackConflict("FEEDBACK_LINK_ALREADY_ACTIVE")
    link = FeedbackLinkV1(
        feedback_id=feedback_id,
        workspace_id=item.workspace_id,
        link_kind=link_kind,
        target_system=target_system,
        target_reference=reference,
        target_uri=normalized_uri,
        link_status="ACTIVE",
        created_by_user_id=user_id,
    )
    item.row_version += 1
    item.updated_at = _utcnow()
    db.add(link)
    db.flush()
    _add_platform_feedback_event(
        db,
        item=item,
        user_id=user_id,
        event_code="ENGINEERING_LINK_ADDED",
        from_status=item.workflow_status,
        to_status=item.workflow_status,
        safe_metadata={"link_id": str(link.link_id), "link_kind": link_kind, "target_system": target_system, "target_reference": reference},
    )
    _audit_feedback_operation(
        db,
        event_type="FEEDBACK_ENGINEERING_LINK_ADDED",
        item=item,
        user_id=user_id,
        old_state={},
        new_state={"link_kind": link_kind, "target_system": target_system, "target_reference": reference, "row_version": item.row_version},
        metadata={"link_id": str(link.link_id)},
    )
    db.commit()
    db.refresh(link)
    return {
        "link_id": link.link_id,
        "feedback_id": feedback_id,
        "link_kind": link.link_kind,
        "target_system": link.target_system,
        "target_reference": link.target_reference,
        "target_uri": link.target_uri,
        "link_status": link.link_status,
        "created_at": link.created_at,
        "row_version": item.row_version,
    }

def list_platform_feedback_queue(
    db: Session,
    *,
    status_code: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    if not 1 <= int(limit) <= 100:
        raise ValueError("FEEDBACK_LIMIT_OUT_OF_RANGE")
    query = db.query(FeedbackItemV1)
    if status_code:
        query = query.filter(FeedbackItemV1.workflow_status == status_code)
    rows = query.order_by(FeedbackItemV1.updated_at.desc(), FeedbackItemV1.feedback_id.desc()).limit(limit).all()
    return [{
        "feedback_id": row.feedback_id,
        "workspace_id": row.workspace_id,
        "public_reference": row.public_reference,
        "feedback_type_code": row.feedback_type_code,
        "sentiment_code": row.sentiment_code,
        "product_area_code": row.product_area_code,
        "title": row.title,
        "workflow_status": row.workflow_status,
        "user_reported_impact": row.user_reported_impact,
        "internal_severity": row.internal_severity,
        "internal_priority": row.internal_priority,
        "assigned_team_code": row.assigned_team_code,
        "row_version": row.row_version,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    } for row in rows]
