"""Feedback Centre V1 domain services.

Customer writes are workspace/submitter scoped. Platform queue reads require a
separate, already-verified RLS context and are never enabled by a route flag.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.feedback_centre_v1 import (
    FeedbackAttachmentV1,
    FeedbackAssignmentV1,
    FeedbackCategoryV1,
    FeedbackDecisionV1,
    FeedbackEventV1,
    FeedbackItemV1,
    FeedbackLinkV1,
    FeedbackMessageV1,
)
from app.services.audit_service import log_audit_event, log_audit_event_without_returning
from app.core.rls_context import set_rls_feedback_platform_audit_context
from app.services.feedback_centre_v1.customer_projection import _customer_item, _customer_timeline_event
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


def get_customer_feedback_overview(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
) -> dict[str, Any]:
    """Return customer-only lifecycle counts for the active workspace and submitter."""
    rows = (
        db.query(FeedbackItemV1.workflow_status, func.count(FeedbackItemV1.feedback_id))
        .filter(
            FeedbackItemV1.workspace_id == workspace_id,
            FeedbackItemV1.submitter_user_id == user_id,
        )
        .group_by(FeedbackItemV1.workflow_status)
        .all()
    )
    status_counts = {str(status): int(count) for status, count in rows}
    total = sum(status_counts.values())
    received = status_counts.get("RECEIVED", 0) + status_counts.get("TRIAGE", 0)
    under_review = status_counts.get("UNDER_REVIEW", 0) + status_counts.get("INVESTIGATION", 0)
    action_tracking = status_counts.get("ACTION_TRACKING", 0)
    return {
        "total_submissions": total,
        "received": received,
        "under_review": under_review,
        "action_tracking": action_tracking,
        "awaiting_customer": status_counts.get("AWAITING_SUBMITTER", 0),
        "resolved": status_counts.get("RESOLVED", 0),
        "closed": status_counts.get("CLOSED", 0) + status_counts.get("DUPLICATE", 0),
        "status_counts": status_counts,
    }


def _decode_cursor(
    cursor: str | None,
    *,
    sort_by: str = "created_at",
) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    if len(cursor) > 512:
        raise ValueError("FEEDBACK_CURSOR_INVALID")
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        data = json.loads(raw.decode("utf-8"))
        cursor_sort = data.get("sort_by", "created_at")
        if cursor_sort != sort_by:
            raise ValueError
        sort_at_value = data.get("sort_at") or data["created_at"]
        sort_at = datetime.fromisoformat(sort_at_value)
        item_id = UUID(data["feedback_id"])
        if sort_at.tzinfo is None or sort_at.utcoffset() is None:
            raise ValueError
        return sort_at, item_id
    except (ValueError, KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("FEEDBACK_CURSOR_INVALID") from exc


def _encode_cursor(item: FeedbackItemV1, *, sort_by: str = "created_at") -> str:
    sort_at = item.updated_at if sort_by == "updated_at" else item.created_at
    data = json.dumps(
        {
            "sort_by": sort_by,
            "sort_at": sort_at.astimezone(timezone.utc).isoformat(),
            "feedback_id": str(item.feedback_id),
        },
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
    status: str | None = None,
    feedback_type_code: str | None = None,
    product_area_code: str | None = None,
    search: str | None = None,
    sort_by: str = "created_at",
) -> dict[str, Any]:
    if not 1 <= int(limit) <= 100:
        raise ValueError("FEEDBACK_LIMIT_OUT_OF_RANGE")
    allowed_statuses = {
        "RECEIVED", "TRIAGE", "UNDER_REVIEW", "INVESTIGATION",
        "AWAITING_SUBMITTER", "ACTION_TRACKING", "RESOLVED", "DUPLICATE", "CLOSED",
    }
    status_filter = str(status or "").strip().upper() or None
    type_filter = str(feedback_type_code or "").strip().lower() or None
    area_filter = str(product_area_code or "").strip().lower() or None
    search_term = str(search or "").strip()
    if status_filter and status_filter not in allowed_statuses:
        raise ValueError("FEEDBACK_STATUS_FILTER_INVALID")
    for value, error_code in (
        (type_filter, "FEEDBACK_TYPE_FILTER_INVALID"),
        (area_filter, "FEEDBACK_PRODUCT_AREA_FILTER_INVALID"),
    ):
        if value and not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", value):
            raise ValueError(error_code)
    if len(search_term) > 100:
        raise ValueError("FEEDBACK_SEARCH_TOO_LONG")
    if sort_by not in {"created_at", "updated_at"}:
        raise ValueError("FEEDBACK_SORT_INVALID")

    query = db.query(FeedbackItemV1).filter(FeedbackItemV1.workspace_id == workspace_id)
    if include_shared:
        query = query.filter(or_(
            FeedbackItemV1.submitter_user_id == user_id,
            FeedbackItemV1.visibility == "WORKSPACE_SHARED",
        ))
    else:
        query = query.filter(FeedbackItemV1.submitter_user_id == user_id)
    if status_filter:
        query = query.filter(FeedbackItemV1.workflow_status == status_filter)
    if type_filter:
        query = query.filter(FeedbackItemV1.feedback_type_code == type_filter)
    if area_filter:
        query = query.filter(FeedbackItemV1.product_area_code == area_filter)
    if search_term:
        query = query.filter(or_(
            FeedbackItemV1.title.icontains(search_term, autoescape=True),
            FeedbackItemV1.public_reference.icontains(search_term, autoescape=True),
        ))

    total_count = int(query.order_by(None).count())
    sort_column = FeedbackItemV1.updated_at if sort_by == "updated_at" else FeedbackItemV1.created_at
    decoded = _decode_cursor(cursor, sort_by=sort_by)
    if decoded is not None:
        sort_at, feedback_id = decoded
        query = query.filter(or_(
            sort_column < sort_at,
            and_(sort_column == sort_at, FeedbackItemV1.feedback_id < feedback_id),
        ))
    rows = query.order_by(sort_column.desc(), FeedbackItemV1.feedback_id.desc()).limit(limit + 1).all()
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
        "total_count": total_count,
        "next_cursor": _encode_cursor(rows[-1], sort_by=sort_by) if has_more and rows else None,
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
    if item.workflow_status in {"RESOLVED", "CLOSED"}:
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

    # Reserve declared bytes before creating the upload intent. The intent's
    # stable UUID is also the quota idempotency identity, so retries cannot
    # reserve the same pending upload twice.
    from app.services.entitlements_v2.storage import reserve_storage_bytes

    storage_reservation = reserve_storage_bytes(
        db,
        workspace_id=workspace_id,
        byte_length=intent.byte_length,
        idempotency_key=f"feedback-attachment:{attachment_id}",
        operation_key="feedback.attachment.retained_upload",
        operation_reference=str(attachment_id),
        actor_user_id=user_id,
        ttl_seconds=1800,
    )
    if storage_reservation.get("reservation_status") != "reserved":
        raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_STORAGE_QUOTA_RESERVATION_NOT_OPEN")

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
        FeedbackAttachmentStorageError,
        FeedbackAttachmentValidationError,
        ValidatedAttachment,
        validate_uploaded_attachment,
    )
    from app.services.entitlements_v2.storage import (
        commit_storage_bytes,
        release_storage_bytes,
        reserve_storage_bytes,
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

    reservation_args = {
        "workspace_id": workspace_id,
        "byte_length": int(attachment.byte_length),
        "idempotency_key": f"feedback-attachment:{attachment_id}",
        "operation_key": "feedback.attachment.retained_upload",
        "operation_reference": str(attachment_id),
        "actor_user_id": user_id,
        "ttl_seconds": 1800,
    }
    storage_reservation = reserve_storage_bytes(db, **reservation_args)
    if storage_reservation.get("reservation_status") != "reserved":
        raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_STORAGE_QUOTA_RESERVATION_NOT_OPEN")

    if attachment.upload_expires_at <= now:
        attachment.scan_status = "EXPIRED"
        release_storage_bytes(
            db,
            workspace_id=workspace_id,
            byte_length=int(attachment.byte_length),
            idempotency_key=reservation_args["idempotency_key"],
            operation_key=reservation_args["operation_key"],
            operation_reference=reservation_args["operation_reference"],
            actor_user_id=user_id,
        )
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
        release_storage_bytes(
            db,
            workspace_id=workspace_id,
            byte_length=int(attachment.byte_length),
            idempotency_key=reservation_args["idempotency_key"],
            operation_key=reservation_args["operation_key"],
            operation_reference=reservation_args["operation_reference"],
            actor_user_id=user_id,
        )
        db.commit()
        raise

    quarantine_key = attachment.opaque_storage_key
    clean_key = quarantine_key.replace("feedback/quarantine/", "feedback/clean/", 1)
    quarantine_version: str | None = None
    clean_version: str | None = None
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
        committed_storage = commit_storage_bytes(
            db,
            workspace_id=workspace_id,
            reservation_id=str(storage_reservation["usage_reservation_id"]),
            byte_length=int(attachment.byte_length),
            actor_user_id=user_id,
        )
        if committed_storage.get("idempotent_replay") is True:
            raise FeedbackAttachmentConflict("FEEDBACK_ATTACHMENT_STORAGE_QUOTA_COMMIT_REPLAYED")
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
    except FeedbackAttachmentInfected as scan_exc:
        cleanup_errors: list[Exception] = []
        for cleanup_key in (quarantine_key, clean_key):
            try:
                storage.delete_all_versions(cleanup_key)
            except Exception as cleanup_exc:
                cleanup_errors.append(cleanup_exc)
        if cleanup_errors:
            # Keep the reservation open while either provider key may still
            # contain bytes. The durable QUARANTINED row remains the source
            # gauge, and the open reservation is a conservative cleanup hold.
            log_audit_event(
                db,
                event_type="FEEDBACK_ATTACHMENT_CLEANUP_PENDING",
                entity_type="feedback_attachment",
                entity_id=str(attachment_id),
                actor_id=str(user_id),
                workspace_id=str(workspace_id),
                metadata={
                    "reason_code": "MALWARE_REJECTION_STORAGE_DELETE_FAILED",
                    "failed_key_count": len(cleanup_errors),
                },
                commit=False,
            )
            db.commit()
            raise FeedbackAttachmentStorageError(
                "FEEDBACK_ATTACHMENT_CLEANUP_PENDING"
            ) from cleanup_errors[0]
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
        release_storage_bytes(
            db,
            workspace_id=workspace_id,
            byte_length=int(attachment.byte_length),
            idempotency_key=reservation_args["idempotency_key"],
            operation_key=reservation_args["operation_key"],
            operation_reference=reservation_args["operation_reference"],
            actor_user_id=user_id,
        )
        db.commit()
        raise
    except (FeedbackAttachmentScanError, FeedbackAttachmentValidationError) as scan_exc:
        cleanup_errors: list[Exception] = []
        for cleanup_key in (quarantine_key, clean_key):
            try:
                storage.delete_all_versions(cleanup_key)
            except Exception as cleanup_exc:
                cleanup_errors.append(cleanup_exc)
        if cleanup_errors:
            log_audit_event(
                db,
                event_type="FEEDBACK_ATTACHMENT_CLEANUP_PENDING",
                entity_type="feedback_attachment",
                entity_id=str(attachment_id),
                actor_id=str(user_id),
                workspace_id=str(workspace_id),
                metadata={
                    "reason_code": "SCANNER_FAILURE_STORAGE_DELETE_FAILED",
                    "failed_key_count": len(cleanup_errors),
                },
                commit=False,
            )
            db.commit()
            raise FeedbackAttachmentStorageError(
                "FEEDBACK_ATTACHMENT_CLEANUP_PENDING"
            ) from cleanup_errors[0]
        attachment.scan_status = "ERROR"
        attachment.uploaded_at = now
        attachment.storage_version_id = None
        attachment.opaque_storage_key = quarantine_key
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
        release_storage_bytes(
            db,
            workspace_id=workspace_id,
            byte_length=int(attachment.byte_length),
            idempotency_key=reservation_args["idempotency_key"],
            operation_key=reservation_args["operation_key"],
            operation_reference=reservation_args["operation_reference"],
            actor_user_id=user_id,
        )
        db.commit()
        raise
    except Exception:
        # Do not discard a reservation while either physical object may remain.
        # Successful deletion releases the reservation; uncertain deletion
        # preserves the on-disk object and the pending quota hold.
        db.rollback()
        cleanup_errors: list[Exception] = []
        for cleanup_key in (quarantine_key, clean_key):
            try:
                storage.delete_all_versions(cleanup_key)
            except Exception as cleanup_exc:
                cleanup_errors.append(cleanup_exc)
        if cleanup_errors:
            set_rls_feedback_context(db, attachment_scan_access=True)
            retained = (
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
            if retained is not None and retained.scan_status == "PENDING":
                # Complete the required PENDING -> QUARANTINED transition first.
                # UNKNOWN is a durable marker when the provider write did not
                # return a version id; cleanup lists every version by exact key.
                retained.scan_status = "QUARANTINED"
                retained.uploaded_at = now
                retained.opaque_storage_key = quarantine_key
                retained.storage_version_id = str(quarantine_version or "UNKNOWN")
                retained.retention_state = "UNSET"
                db.flush()

            if retained is not None and clean_version is not None:
                # Promotion completed before a later failure. Preserve the
                # verified clean object as the durable retained artifact.
                retained.opaque_storage_key = clean_key
                retained.storage_version_id = clean_version
                retained.scan_status = "CLEAN"
                retained.scanned_at = _utcnow()
                retained.retention_policy_code = retention_policy_code
                retained.retention_duration_days = retention_days
                retained.retention_expires_at = None
                retained.retention_state = "ACTIVE"

            if retained is not None:
                release_storage_bytes(
                    db,
                    workspace_id=workspace_id,
                    byte_length=int(retained.byte_length),
                    idempotency_key=reservation_args["idempotency_key"],
                    operation_key=reservation_args["operation_key"],
                    operation_reference=reservation_args["operation_reference"],
                    actor_user_id=user_id,
                )
                log_audit_event(
                    db,
                    event_type="FEEDBACK_ATTACHMENT_CLEANUP_PENDING",
                    entity_type="feedback_attachment",
                    entity_id=str(attachment_id),
                    actor_id=str(user_id),
                    workspace_id=str(workspace_id),
                    metadata={"reason_code": "STORAGE_DELETE_UNCONFIRMED"},
                    commit=False,
                )
                db.commit()
            raise FeedbackAttachmentStorageError(
                "FEEDBACK_ATTACHMENT_CLEANUP_PENDING"
            ) from cleanup_errors[0]

        set_rls_feedback_context(db, attachment_scan_access=True)
        failed = (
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
        if failed is not None and failed.scan_status == "PENDING":
            failed.scan_status = "ERROR"
            failed.uploaded_at = now
            db.add(failed)
        release_storage_bytes(
            db,
            workspace_id=workspace_id,
            byte_length=int(attachment.byte_length),
            idempotency_key=reservation_args["idempotency_key"],
            operation_key=reservation_args["operation_key"],
            operation_reference=reservation_args["operation_reference"],
            actor_user_id=user_id,
        )
        db.commit()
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
    from app.services.entitlements_v2.storage import release_storage_bytes

    for row in rows:
        # Quarantine and clean are separate provider keys. Attempt both even
        # when the first deletion fails; only mark EXPIRED after both succeed.
        if row.opaque_storage_key.startswith("feedback/quarantine/"):
            quarantine_key = row.opaque_storage_key
            clean_key = row.opaque_storage_key.replace(
                "feedback/quarantine/", "feedback/clean/", 1
            )
        elif row.opaque_storage_key.startswith("feedback/clean/"):
            clean_key = row.opaque_storage_key
            quarantine_key = row.opaque_storage_key.replace(
                "feedback/clean/", "feedback/quarantine/", 1
            )
        else:
            failed += 1
            continue

        cleanup_errors: list[Exception] = []
        for cleanup_key in (quarantine_key, clean_key):
            try:
                storage.delete_all_versions(cleanup_key)
            except Exception as cleanup_exc:
                cleanup_errors.append(cleanup_exc)

        if cleanup_errors:
            failed += 1
            log_audit_event(
                db,
                event_type="FEEDBACK_ATTACHMENT_CLEANUP_PENDING",
                entity_type="feedback_attachment",
                entity_id=str(row.attachment_id),
                actor_id="SYSTEM",
                workspace_id=str(row.workspace_id),
                metadata={
                    "reason_code": "EXPIRED_INTENT_STORAGE_DELETE_FAILED",
                    "failed_key_count": len(cleanup_errors),
                },
                commit=False,
            )
            continue

        row.scan_status = "EXPIRED"
        row.storage_version_id = None
        row.retention_state = "UNSET"
        cleaned += 1

        # A platform cleanup session may not carry a workspace scope and must
        # never manufacture one. Release only when the current transaction is
        # already bound to this exact verified workspace and an authenticated
        # user; otherwise the existing short reservation TTL remains the
        # bounded cleanup hold and expires naturally.
        current_scope = context_values(db)
        if (
            current_scope.get("workspace_id") == str(row.workspace_id)
            and current_scope.get("user_id")
        ):
            release_storage_bytes(
                db,
                workspace_id=row.workspace_id,
                byte_length=int(row.byte_length),
                idempotency_key=f"feedback-attachment:{row.attachment_id}",
                operation_key="feedback.attachment.retained_upload",
                operation_reference=str(row.attachment_id),
                actor_user_id=int(current_scope["user_id"]),
            )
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
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    } for row in rows]


# FC-P04 internal operations -------------------------------------------------

_FEEDBACK_ALLOWED_TRANSITIONS = {
    "RECEIVED": {"TRIAGE"},
    "TRIAGE": {"UNDER_REVIEW", "INVESTIGATION", "AWAITING_SUBMITTER", "RESOLVED", "DUPLICATE"},
    "UNDER_REVIEW": {"INVESTIGATION", "AWAITING_SUBMITTER", "ACTION_TRACKING", "RESOLVED", "DUPLICATE"},
    "INVESTIGATION": {"UNDER_REVIEW", "AWAITING_SUBMITTER", "ACTION_TRACKING", "RESOLVED", "DUPLICATE"},
    "AWAITING_SUBMITTER": {"UNDER_REVIEW", "INVESTIGATION", "ACTION_TRACKING", "RESOLVED"},
    "ACTION_TRACKING": {"INVESTIGATION", "AWAITING_SUBMITTER", "RESOLVED"},
    "RESOLVED": {"INVESTIGATION", "ACTION_TRACKING", "CLOSED"},
    "DUPLICATE": {"CLOSED"},
    "CLOSED": set(),
}
_FEEDBACK_CUSTOMER_STATUS_LABELS = {
    "RECEIVED": "Received",
    "TRIAGE": "In triage",
    "UNDER_REVIEW": "Under review",
    "INVESTIGATION": "Being investigated",
    "AWAITING_SUBMITTER": "Awaiting your response",
    "ACTION_TRACKING": "Action in progress",
    "RESOLVED": "Resolved",
    "DUPLICATE": "Reviewed as a duplicate",
    "CLOSED": "Closed",
}


def get_platform_feedback_overview(db: Session) -> dict[str, Any]:
    """Return counts only for rows visible in the verified platform RLS context."""
    grouped = db.query(
        FeedbackItemV1.workflow_status,
        func.count(FeedbackItemV1.feedback_id),
    ).group_by(FeedbackItemV1.workflow_status).all()
    status_counts = {str(status): int(count) for status, count in grouped}
    unassigned_query = db.query(FeedbackItemV1).outerjoin(
        FeedbackAssignmentV1,
        and_(
            FeedbackAssignmentV1.feedback_id == FeedbackItemV1.feedback_id,
            FeedbackAssignmentV1.effective_to.is_(None),
        ),
    ).filter(FeedbackAssignmentV1.assignment_id.is_(None))
    unassigned_count = unassigned_query.count()
    priority_open = db.query(FeedbackItemV1).filter(
        FeedbackItemV1.internal_priority.in_(("P0", "P1")),
        FeedbackItemV1.workflow_status.notin_(("RESOLVED", "DUPLICATE", "CLOSED")),
    ).count()
    return {
        "total": sum(status_counts.values()),
        "by_status": status_counts,
        "unassigned": int(unassigned_count),
        "priority_open": int(priority_open),
    }


def _platform_feedback_item_locked(db: Session, feedback_id: UUID) -> FeedbackItemV1:
    item = db.query(FeedbackItemV1).filter(
        FeedbackItemV1.feedback_id == feedback_id
    ).with_for_update().first()
    if item is None:
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
    return item


def _check_feedback_row_version(item: FeedbackItemV1, expected_row_version: int) -> None:
    if int(item.row_version) != int(expected_row_version):
        raise FeedbackConflict("FEEDBACK_STALE_VERSION")


def _add_platform_feedback_event(
    db: Session,
    *,
    item: FeedbackItemV1,
    actor_user_id: int,
    event_code: str,
    visibility_class: str = "INTERNAL_ONLY",
    from_status: str | None = None,
    to_status: str | None = None,
    safe_metadata: dict[str, Any] | None = None,
) -> FeedbackEventV1:
    event = FeedbackEventV1(
        feedback_id=item.feedback_id,
        workspace_id=item.workspace_id,
        event_code=event_code,
        actor_user_id=actor_user_id,
        actor_kind="TTL_STAFF",
        from_status=from_status,
        to_status=to_status,
        visibility_class=visibility_class,
        safe_metadata_json=safe_metadata or {},
    )
    db.add(event)
    return event


def _audit_platform_feedback_action(
    db: Session,
    *,
    actor_user_id: int,
    item: FeedbackItemV1,
    event_type: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    # The audit row is deliberately PLATFORM-scoped (workspace_id NULL).
    # Enable only the matching, allow-listed feedback audit INSERT after the
    # route has already verified the appropriate feedback capability.
    set_rls_feedback_platform_audit_context(db, event_type=event_type, enabled=True)
    try:
        log_audit_event_without_returning(
            db,
            event_type=event_type,
            entity_type="feedback_item",
            entity_id=str(item.feedback_id),
            actor_id=str(actor_user_id),
            provenance_scope="PLATFORM",
            metadata={"workspace_id": item.workspace_id, **(metadata or {})},
            commit=False,
        )
    finally:
        # A failed SQL statement leaves the transaction aborted; its rollback
        # clears transaction-local GUCs. Do not mask the original exception.
        try:
            set_rls_feedback_platform_audit_context(db, event_type=event_type, enabled=False)
        except Exception:
            pass


def get_platform_feedback_item(db: Session, *, feedback_id: UUID) -> dict[str, Any] | None:
    """Internal projection. Deliberately excludes security ciphertext and AI payloads."""
    from app.core.rls_context import context_values
    feedback_scope = context_values(db)
    can_read_improvement_links = feedback_scope.get("feedback_investigate_access") == "true"
    can_manage_improvement_links = (
        can_read_improvement_links
        and feedback_scope.get("feedback_record_manage") == "true"
    )

    item = db.query(FeedbackItemV1).filter(
        FeedbackItemV1.feedback_id == feedback_id
    ).first()
    if item is None:
        return None

    assignments = db.query(FeedbackAssignmentV1).filter(
        FeedbackAssignmentV1.feedback_id == feedback_id,
        FeedbackAssignmentV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackAssignmentV1.effective_from.desc()).limit(50).all()
    decisions = db.query(FeedbackDecisionV1).filter(
        FeedbackDecisionV1.feedback_id == feedback_id,
        FeedbackDecisionV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackDecisionV1.decision_version.desc()).limit(20).all()
    messages = db.query(FeedbackMessageV1).filter(
        FeedbackMessageV1.feedback_id == feedback_id,
        FeedbackMessageV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackMessageV1.created_at.asc()).limit(200).all()
    events = db.query(FeedbackEventV1).filter(
        FeedbackEventV1.feedback_id == feedback_id,
        FeedbackEventV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackEventV1.occurred_at.asc()).limit(300).all()
    attachments = db.query(FeedbackAttachmentV1).filter(
        FeedbackAttachmentV1.feedback_id == feedback_id,
        FeedbackAttachmentV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackAttachmentV1.created_at.asc()).limit(100).all()
    links = db.query(FeedbackLinkV1).filter(
        FeedbackLinkV1.feedback_id == feedback_id,
        FeedbackLinkV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackLinkV1.created_at.desc()).limit(100).all()
    active_assignment = next((a for a in assignments if a.effective_to is None), None)
    form_catalogue = get_feedback_form_catalogue(active_type_codes={item.feedback_type_code})
    form = next(
        (entry for entry in form_catalogue["forms"] if entry["type_code"] == item.feedback_type_code),
        None,
    )
    form_fields = form["fields"] if form else []
    return {
        "feedback_id": item.feedback_id,
        "workspace_id": item.workspace_id,
        "public_reference": item.public_reference,
        "submitter_user_id": item.submitter_user_id,
        "feedback_type_code": item.feedback_type_code,
        "sentiment_code": item.sentiment_code,
        "product_area_code": item.product_area_code,
        "title": item.title,
        "description": item.description,
        "form_display_name": form["display_name"] if form else None,
        "form_answers": dict(item.form_answers_json or {}),
        "form_answer_labels": {field["key"]: field["label"] for field in form_fields},
        "expected_outcome": item.expected_outcome,
        "actual_outcome": item.actual_outcome,
        "reproduction_steps": item.reproduction_steps,
        "frequency_code": item.frequency_code,
        "user_impact": item.user_impact,
        "user_reported_impact": item.user_reported_impact,
        "visibility": item.visibility,
        "workflow_status": item.workflow_status,
        "internal_severity": item.internal_severity,
        "internal_priority": item.internal_priority,
        "assigned_user_id": active_assignment.assigned_user_id if active_assignment else None,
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
        "assignments": [{
            "assignment_id": a.assignment_id,
            "assigned_user_id": a.assigned_user_id,
            "assigned_team_code": a.assigned_team_code,
            "assigned_by_user_id": a.assigned_by_user_id,
            "assignment_reason": a.assignment_reason,
            "effective_from": a.effective_from,
            "effective_to": a.effective_to,
        } for a in assignments],
        "decisions": [{
            "decision_id": d.decision_id,
            "decision_code": d.decision_code,
            "internal_rationale": d.internal_rationale,
            "customer_rationale": d.customer_rationale,
            "customer_visible": d.customer_visible,
            "decided_by_user_id": d.decided_by_user_id,
            "supersedes_decision_id": d.supersedes_decision_id,
            "decision_version": d.decision_version,
            "created_at": d.created_at,
        } for d in decisions],
        "messages": [{
            "message_id": m.message_id,
            "author_user_id": m.author_user_id,
            "author_kind": m.author_kind,
            "visibility_class": m.visibility_class,
            "body_text": m.body_text,
            "created_at": m.created_at,
        } for m in messages],
        "events": [{
            "event_id": e.event_id,
            "event_code": e.event_code,
            "actor_user_id": e.actor_user_id,
            "actor_kind": e.actor_kind,
            "from_status": e.from_status,
            "to_status": e.to_status,
            "visibility_class": e.visibility_class,
            "safe_metadata": e.safe_metadata_json or {},
            "occurred_at": e.occurred_at,
        } for e in events],
        "attachments": [{
            "attachment_id": a.attachment_id,
            "original_filename": a.original_filename,
            "media_type": a.media_type,
            "byte_length": a.byte_length,
            "scan_status": a.scan_status,
            "visibility_class": a.visibility_class,
            "uploaded_at": a.uploaded_at,
            "scanned_at": a.scanned_at,
            "retention_state": a.retention_state,
            "retention_expires_at": a.retention_expires_at,
        } for a in attachments],
        "can_read_improvement_links": can_read_improvement_links,
        "can_manage_improvement_links": can_manage_improvement_links,
        "improvement_links": [{
            "link_id": link.link_id,
            "link_kind": link.link_kind,
            "target_system": link.target_system,
            "target_reference": link.target_reference,
            "target_uri": link.target_uri,
            "link_status": link.link_status,
            "created_at": link.created_at,
            "retired_at": link.retired_at,
        } for link in links],
    }


def update_platform_feedback_triage(
    db: Session,
    *,
    feedback_id: UUID,
    actor_user_id: int,
    expected_row_version: int,
    internal_priority: str | None = None,
    internal_severity: str | None = None,
) -> dict[str, Any]:
    item = _platform_feedback_item_locked(db, feedback_id)
    _check_feedback_row_version(item, expected_row_version)
    changed: dict[str, Any] = {}
    if internal_priority is not None:
        if internal_priority not in {"P0", "P1", "P2", "P3"}:
            raise ValueError("FEEDBACK_PRIORITY_INVALID")
        item.internal_priority = internal_priority
        changed["internal_priority"] = internal_priority
    if internal_severity is not None:
        if internal_severity not in {"P0", "P1", "P2", "P3"}:
            raise ValueError("FEEDBACK_SEVERITY_INVALID")
        item.internal_severity = internal_severity
        changed["internal_severity"] = internal_severity
    if not changed:
        raise ValueError("FEEDBACK_TRIAGE_CHANGE_REQUIRED")
    item.row_version += 1
    item.updated_at = _utcnow()
    _add_platform_feedback_event(
        db, item=item, actor_user_id=actor_user_id,
        event_code="TRIAGED", safe_metadata=changed,
    )
    _audit_platform_feedback_action(
        db, actor_user_id=actor_user_id, item=item,
        event_type="FEEDBACK_TRIAGED", metadata=changed,
    )
    db.commit()
    db.refresh(item)
    return get_platform_feedback_item(db, feedback_id=feedback_id) or {}


def assign_platform_feedback_item(
    db: Session,
    *,
    feedback_id: UUID,
    actor_user_id: int,
    expected_row_version: int,
    assigned_user_id: int | None,
    assigned_team_code: str | None,
    assignment_reason: str,
) -> dict[str, Any]:
    item = _platform_feedback_item_locked(db, feedback_id)
    _check_feedback_row_version(item, expected_row_version)
    team_code = (assigned_team_code or "").strip().upper() or None
    reason = assignment_reason.strip()
    if assigned_user_id is None and team_code is None:
        raise ValueError("FEEDBACK_ASSIGNMENT_OWNER_REQUIRED")
    if not reason:
        raise ValueError("FEEDBACK_ASSIGNMENT_REASON_REQUIRED")
    now = _utcnow()
    active = db.query(FeedbackAssignmentV1).filter(
        FeedbackAssignmentV1.feedback_id == feedback_id,
        FeedbackAssignmentV1.workspace_id == item.workspace_id,
        FeedbackAssignmentV1.effective_to.is_(None),
    ).with_for_update().first()
    if active is not None:
        active.effective_to = now
    assignment = FeedbackAssignmentV1(
        feedback_id=item.feedback_id,
        workspace_id=item.workspace_id,
        assigned_user_id=assigned_user_id,
        assigned_team_code=team_code,
        assigned_by_user_id=actor_user_id,
        assignment_reason=reason,
        effective_from=now,
    )
    db.add(assignment)
    item.assigned_team_code = team_code
    item.row_version += 1
    item.updated_at = now
    _add_platform_feedback_event(
        db, item=item, actor_user_id=actor_user_id,
        event_code="ASSIGNED",
        safe_metadata={"assigned_user_id": assigned_user_id, "assigned_team_code": team_code},
    )
    _audit_platform_feedback_action(
        db, actor_user_id=actor_user_id, item=item,
        event_type="FEEDBACK_ASSIGNED",
        metadata={"assigned_user_id": assigned_user_id, "assigned_team_code": team_code},
    )
    db.commit()
    return get_platform_feedback_item(db, feedback_id=feedback_id) or {}


def add_platform_feedback_internal_note(
    db: Session,
    *,
    feedback_id: UUID,
    actor_user_id: int,
    expected_row_version: int,
    note: str,
) -> dict[str, Any]:
    item = _platform_feedback_item_locked(db, feedback_id)
    _check_feedback_row_version(item, expected_row_version)
    clean_note = note.strip()
    if not clean_note:
        raise ValueError("FEEDBACK_INTERNAL_NOTE_REQUIRED")
    if len(clean_note.encode("utf-8")) > 3500:
        raise ValueError("FEEDBACK_INTERNAL_NOTE_TOO_LARGE")
    item.row_version += 1
    item.updated_at = _utcnow()
    _add_platform_feedback_event(
        db, item=item, actor_user_id=actor_user_id,
        event_code="INTERNAL_NOTE_ADDED",
        visibility_class="INTERNAL_ONLY",
        safe_metadata={"note": clean_note},
    )
    _audit_platform_feedback_action(
        db, actor_user_id=actor_user_id, item=item,
        event_type="FEEDBACK_INTERNAL_NOTE_ADDED",
        metadata={"note_length": len(clean_note)},
    )
    db.commit()
    return get_platform_feedback_item(db, feedback_id=feedback_id) or {}


def add_platform_feedback_customer_response(
    db: Session,
    *,
    feedback_id: UUID,
    actor_user_id: int,
    expected_row_version: int,
    body_text: str,
) -> dict[str, Any]:
    item = _platform_feedback_item_locked(db, feedback_id)
    _check_feedback_row_version(item, expected_row_version)
    if item.workflow_status in {"RESOLVED", "DUPLICATE", "CLOSED"}:
        raise FeedbackConflict("FEEDBACK_REPLY_WINDOW_CLOSED")
    body = body_text.strip()
    if not body:
        raise ValueError("FEEDBACK_RESPONSE_REQUIRED")
    message = FeedbackMessageV1(
        feedback_id=item.feedback_id,
        workspace_id=item.workspace_id,
        author_user_id=actor_user_id,
        author_kind="TTL_STAFF",
        visibility_class="CUSTOMER_VISIBLE",
        body_text=body,
    )
    db.add(message)
    item.row_version += 1
    item.updated_at = _utcnow()
    _audit_platform_feedback_action(
        db, actor_user_id=actor_user_id, item=item,
        event_type="FEEDBACK_CUSTOMER_RESPONSE_SENT",
        metadata={"message_length": len(body)},
    )
    db.commit()
    db.refresh(message)
    return {
        "message_id": message.message_id,
        "author_kind": message.author_kind,
        "body_text": message.body_text,
        "created_at": message.created_at,
        "row_version": item.row_version,
    }


def record_platform_feedback_decision(
    db: Session,
    *,
    feedback_id: UUID,
    actor_user_id: int,
    expected_row_version: int,
    decision_code: str,
    internal_rationale: str,
    customer_visible: bool,
    customer_rationale: str | None = None,
) -> dict[str, Any]:
    item = _platform_feedback_item_locked(db, feedback_id)
    _check_feedback_row_version(item, expected_row_version)
    allowed = {"UNDECIDED", "ACCEPTED", "PLANNED", "DEFERRED", "DECLINED", "CANNOT_REPRODUCE", "OUT_OF_SCOPE", "DUPLICATE"}
    if decision_code not in allowed:
        raise ValueError("FEEDBACK_DECISION_CODE_INVALID")
    internal_text = internal_rationale.strip()
    customer_text = (customer_rationale or "").strip() or None
    if not internal_text:
        raise ValueError("FEEDBACK_DECISION_RATIONALE_REQUIRED")
    if customer_visible and not customer_text:
        raise ValueError("FEEDBACK_CUSTOMER_DECISION_RATIONALE_REQUIRED")
    previous = db.query(FeedbackDecisionV1).filter(
        FeedbackDecisionV1.feedback_id == feedback_id,
        FeedbackDecisionV1.workspace_id == item.workspace_id,
    ).order_by(FeedbackDecisionV1.decision_version.desc()).with_for_update().first()
    version = (previous.decision_version if previous else 0) + 1
    decision = FeedbackDecisionV1(
        feedback_id=item.feedback_id,
        workspace_id=item.workspace_id,
        decision_code=decision_code,
        internal_rationale=internal_text,
        customer_rationale=customer_text if customer_visible else None,
        customer_visible=bool(customer_visible),
        decided_by_user_id=actor_user_id,
        supersedes_decision_id=previous.decision_id if previous else None,
        decision_version=version,
    )
    db.add(decision)
    item.customer_decision_code = decision_code if customer_visible else None
    item.customer_decision_rationale = customer_text if customer_visible else None
    item.decision_visibility = "SUMMARY_ONLY" if customer_visible else "HIDDEN"
    item.row_version += 1
    item.updated_at = _utcnow()
    _add_platform_feedback_event(
        db, item=item, actor_user_id=actor_user_id,
        event_code="DECISION_PUBLISHED" if customer_visible else "DECISION_RECORDED",
        visibility_class="CUSTOMER_VISIBLE" if customer_visible else "INTERNAL_ONLY",
        safe_metadata={} if customer_visible else {"decision_code": decision_code, "decision_version": version},
    )
    _audit_platform_feedback_action(
        db, actor_user_id=actor_user_id, item=item,
        event_type="FEEDBACK_DECISION_RECORDED",
        metadata={"decision_code": decision_code, "customer_visible": bool(customer_visible), "decision_version": version},
    )
    db.commit()
    return get_platform_feedback_item(db, feedback_id=feedback_id) or {}


def transition_platform_feedback_item(
    db: Session,
    *,
    feedback_id: UUID,
    actor_user_id: int,
    expected_row_version: int,
    to_status: str,
    customer_visible: bool = True,
    customer_summary: str | None = None,
    internal_reason: str | None = None,
) -> dict[str, Any]:
    item = _platform_feedback_item_locked(db, feedback_id)
    _check_feedback_row_version(item, expected_row_version)
    from_status = str(item.workflow_status)
    if to_status not in _FEEDBACK_ALLOWED_TRANSITIONS.get(from_status, set()):
        raise FeedbackConflict("FEEDBACK_WORKFLOW_TRANSITION_INVALID")
    if not (internal_reason or "").strip():
        raise ValueError("FEEDBACK_STATUS_REASON_REQUIRED")
    if customer_visible and to_status in {"RESOLVED", "CLOSED"} and not (customer_summary or "").strip():
        summary = "This feedback item has been resolved." if to_status == "RESOLVED" else "This feedback item has been closed."
    else:
        summary = (customer_summary or "").strip() or _FEEDBACK_CUSTOMER_STATUS_LABELS[to_status]
    now = _utcnow()
    item.workflow_status = to_status
    item.row_version += 1
    item.updated_at = now
    if customer_visible:
        item.customer_status_label = _FEEDBACK_CUSTOMER_STATUS_LABELS[to_status]
        item.customer_status_summary = summary[:500]
    if to_status == "RESOLVED":
        item.resolved_at = now
    elif from_status == "RESOLVED" and to_status in {"INVESTIGATION", "ACTION_TRACKING"}:
        item.resolved_at = None
    if to_status == "CLOSED":
        item.closed_at = now
    event_code = to_status if to_status in {"RESOLVED", "CLOSED"} else "STATUS_UPDATED"
    _add_platform_feedback_event(
        db, item=item, actor_user_id=actor_user_id,
        event_code=event_code if customer_visible else "STATUS_CHANGED",
        visibility_class="CUSTOMER_VISIBLE" if customer_visible else "INTERNAL_ONLY",
        from_status=from_status,
        to_status=to_status,
        safe_metadata={},
    )
    if internal_reason and internal_reason.strip():
        _add_platform_feedback_event(
            db, item=item, actor_user_id=actor_user_id,
            event_code="STATUS_REASON_RECORDED",
            visibility_class="INTERNAL_ONLY",
            from_status=from_status,
            to_status=to_status,
            safe_metadata={"reason": internal_reason.strip()},
        )
    _audit_platform_feedback_action(
        db, actor_user_id=actor_user_id, item=item,
        event_type="FEEDBACK_STATUS_CHANGED",
        metadata={"from_status": from_status, "to_status": to_status, "customer_visible": bool(customer_visible)},
    )
    db.commit()
    return get_platform_feedback_item(db, feedback_id=feedback_id) or {}


def list_platform_feedback_operations_queue(
    db: Session,
    *,
    queue_key: str,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Internal queue projection. Caller must verify feedback.triage first."""
    if not 1 <= int(limit) <= 100:
        raise ValueError("FEEDBACK_LIMIT_OUT_OF_RANGE")
    allowed = {
        "all", "new", "triage", "under-review", "investigation",
        "awaiting-submitter", "action-tracking", "resolved", "unassigned", "priority",
    }
    if queue_key not in allowed:
        raise ValueError("FEEDBACK_QUEUE_INVALID")
    query = db.query(FeedbackItemV1)
    status_by_queue = {
        "new": "RECEIVED",
        "triage": "TRIAGE",
        "under-review": "UNDER_REVIEW",
        "investigation": "INVESTIGATION",
        "awaiting-submitter": "AWAITING_SUBMITTER",
        "action-tracking": "ACTION_TRACKING",
        "resolved": "RESOLVED",
    }
    if queue_key in status_by_queue:
        query = query.filter(FeedbackItemV1.workflow_status == status_by_queue[queue_key])
    elif queue_key == "priority":
        query = query.filter(
            FeedbackItemV1.internal_priority.in_(("P0", "P1")),
            FeedbackItemV1.workflow_status.notin_(("RESOLVED", "DUPLICATE", "CLOSED")),
        )
    elif queue_key == "unassigned":
        active_assignment_ids = db.query(FeedbackAssignmentV1.feedback_id).filter(
            FeedbackAssignmentV1.effective_to.is_(None)
        )
        query = query.filter(~FeedbackItemV1.feedback_id.in_(active_assignment_ids))
    rows = query.order_by(
        FeedbackItemV1.updated_at.desc(),
        FeedbackItemV1.feedback_id.desc(),
    ).limit(limit).all()
    if not rows:
        return []
    ids = [row.feedback_id for row in rows]
    active_assignments = db.query(FeedbackAssignmentV1).filter(
        FeedbackAssignmentV1.feedback_id.in_(ids),
        FeedbackAssignmentV1.effective_to.is_(None),
    ).all()
    assignment_by_feedback = {a.feedback_id: a for a in active_assignments}
    result = []
    for row in rows:
        assignment = assignment_by_feedback.get(row.feedback_id)
        result.append({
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
            "assigned_user_id": assignment.assigned_user_id if assignment else None,
            "assigned_team_code": assignment.assigned_team_code if assignment else None,
            "row_version": row.row_version,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        })
    return result


# FC-P05 Feedback Intelligence ------------------------------------------------

_FEEDBACK_INTELLIGENCE_MODEL = "ttl-lexicon-sentiment-v1"
_FEEDBACK_INTELLIGENCE_PROMPT_VERSION = "lexicon-v1"
_FEEDBACK_INTELLIGENCE_MAX_CANDIDATES = 500
_FEEDBACK_INTELLIGENCE_MIN_BUCKET_SIZE = 3
_FEEDBACK_INTELLIGENCE_POSITIVE = frozenset({
    "clear", "easy", "excellent", "fast", "helpful", "intuitive", "love", "reliable",
    "smooth", "stable", "useful", "great", "good", "accurate", "works", "worked",
    "improved", "improvement", "simple", "secure", "responsive", "efficient",
})
_FEEDBACK_INTELLIGENCE_NEGATIVE = frozenset({
    "bad", "broken", "confusing", "crash", "crashes", "difficult", "failed", "failure",
    "failing", "frustrating", "hard", "incorrect", "inaccurate", "missing", "poor",
    "slow", "unstable", "unusable", "wrong", "error", "errors", "bug", "bugs",
    "blocked", "unresponsive", "unreliable", "problem", "problems", "issue", "issues",
})
_FEEDBACK_INTELLIGENCE_NEGATIONS = frozenset({"not", "no", "never", "hardly", "without", "isnt", "wasnt", "doesnt", "cant", "cannot"})
_FEEDBACK_INTELLIGENCE_STOPWORDS = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "have", "has", "had", "was",
    "were", "are", "you", "your", "our", "their", "they", "them", "then", "when",
    "what", "which", "who", "where", "why", "how", "but", "not", "can", "could",
    "would", "should", "will", "just", "into", "about", "after", "before", "there",
    "here", "been", "being", "very", "more", "less", "also", "only", "some", "any",
    "all", "each", "one", "two", "use", "used", "using", "user", "users", "page",
})


def _feedback_intelligence_tokens(value: str) -> set[str]:
    """Return normalized, non-stopword tokens for similarity only; never expose them."""
    import re
    import unicodedata

    normalized = unicodedata.normalize("NFKC", value or "").casefold()
    tokens = re.findall(r"[a-z][a-z0-9']{2,31}", normalized)
    return {
        token.strip("'") for token in tokens
        if token not in _FEEDBACK_INTELLIGENCE_STOPWORDS
        and token not in _FEEDBACK_INTELLIGENCE_NEGATIONS
        and not token.isdigit()
    }


def score_feedback_sentiment(value: str) -> dict[str, Any]:
    """Deterministic, explainable baseline classifier; suggestions never overwrite reported sentiment."""
    import re

    tokens = re.findall(r"[a-z][a-z']{1,31}", (value or "").casefold())
    positive_hits = 0
    negative_hits = 0
    remaining_negation = 0
    for token in tokens:
        if token in _FEEDBACK_INTELLIGENCE_NEGATIONS:
            remaining_negation = 3
            continue
        positive = token in _FEEDBACK_INTELLIGENCE_POSITIVE
        negative = token in _FEEDBACK_INTELLIGENCE_NEGATIVE
        if positive:
            if remaining_negation:
                negative_hits += 1
            else:
                positive_hits += 1
        elif negative:
            if remaining_negation:
                positive_hits += 1
            else:
                negative_hits += 1
        if remaining_negation:
            remaining_negation -= 1

    matched = positive_hits + negative_hits
    net = positive_hits - negative_hits
    if positive_hits and negative_hits and abs(net) <= max(1, int(matched * 0.34)):
        sentiment = "mixed"
    elif net > 0:
        sentiment = "positive"
    elif net < 0:
        sentiment = "negative"
    elif matched == 0:
        sentiment = "unspecified"
    else:
        sentiment = "neutral"
    confidence = 0.35 if matched == 0 else min(0.95, 0.50 + (abs(net) / max(matched, 1)) * 0.45)
    if sentiment == "mixed":
        confidence = min(0.85, 0.50 + (min(positive_hits, negative_hits) / matched) * 0.35)
    return {
        "suggested_sentiment_code": sentiment,
        "confidence": round(float(confidence), 4),
        "assessment_payload": {
            "algorithm": _FEEDBACK_INTELLIGENCE_MODEL,
            "positive_lexicon_hits": positive_hits,
            "negative_lexicon_hits": negative_hits,
            "matched_lexicon_terms": matched,
            "reported_sentiment_was_overwritten": False,
        },
    }


def _feedback_intelligence_cutoff(days: int) -> datetime:
    if not 7 <= int(days) <= 365:
        raise ValueError("FEEDBACK_INTELLIGENCE_DAYS_OUT_OF_RANGE")
    return _utcnow() - timedelta(days=int(days))


def get_feedback_intelligence_overview(db: Session, *, days: int = 90) -> dict[str, Any]:
    """Aggregate non-security feedback only; never projects free text or identifiers."""
    cutoff = _feedback_intelligence_cutoff(days)
    base = db.query(FeedbackItemV1).filter(
        FeedbackItemV1.created_at >= cutoff,
        FeedbackItemV1.feedback_type_code != "security_privacy",
    )
    total = int(base.count())
    raw_status = base.with_entities(
        FeedbackItemV1.workflow_status, func.count(FeedbackItemV1.feedback_id)
    ).group_by(FeedbackItemV1.workflow_status).all()
    raw_type = base.with_entities(
        FeedbackItemV1.feedback_type_code, func.count(FeedbackItemV1.feedback_id)
    ).group_by(FeedbackItemV1.feedback_type_code).all()
    raw_sentiment = base.with_entities(
        FeedbackItemV1.sentiment_code, func.count(FeedbackItemV1.feedback_id)
    ).group_by(FeedbackItemV1.sentiment_code).all()
    raw_days = base.with_entities(
        func.date(FeedbackItemV1.created_at), func.count(FeedbackItemV1.feedback_id)
    ).group_by(func.date(FeedbackItemV1.created_at)).order_by(func.date(FeedbackItemV1.created_at)).all()
    threshold = _FEEDBACK_INTELLIGENCE_MIN_BUCKET_SIZE
    by_status = {str(code): int(count) for code, count in raw_status if int(count) >= threshold}
    by_type = {str(code): int(count) for code, count in raw_type if int(count) >= threshold}
    by_sentiment = {str(code): int(count) for code, count in raw_sentiment if int(count) >= threshold}
    daily_trend = [
        {"date": day.isoformat(), "count": int(count)}
        for day, count in raw_days if int(count) >= threshold
    ]
    suppressed = (
        sum(1 for _code, count in raw_status if int(count) < threshold)
        + sum(1 for _code, count in raw_type if int(count) < threshold)
        + sum(1 for _code, count in raw_sentiment if int(count) < threshold)
        + sum(1 for _day, count in raw_days if int(count) < threshold)
    )
    raw_unresolved = sum(int(count) for status, count in raw_status if status not in {"RESOLVED", "DUPLICATE", "CLOSED"})
    unresolved = raw_unresolved if raw_unresolved >= threshold else None
    return {
        "period_days": int(days),
        "total_feedback": total if total >= _FEEDBACK_INTELLIGENCE_MIN_BUCKET_SIZE and suppressed == 0 else None,
        "unresolved_feedback": int(unresolved) if unresolved is not None and suppressed == 0 else None,
        "by_status": by_status,
        "by_type": by_type,
        "reported_sentiment": by_sentiment,
        "daily_trend": daily_trend,
        "minimum_bucket_size": threshold,
        "small_buckets_suppressed": suppressed > 0,
        "excludes_security_privacy": True,
    }


def get_feedback_intelligence_product_areas(db: Session, *, days: int = 90) -> dict[str, Any]:
    """Return aggregate product-area reporting with taxonomy labels and no feedback text."""
    cutoff = _feedback_intelligence_cutoff(days)
    base_filters = (
        FeedbackItemV1.created_at >= cutoff,
        FeedbackItemV1.feedback_type_code != "security_privacy",
    )
    area_counts = db.query(
        FeedbackItemV1.product_area_code,
        func.count(FeedbackItemV1.feedback_id),
    ).filter(*base_filters).group_by(FeedbackItemV1.product_area_code).all()
    sentiment_rows = db.query(
        FeedbackItemV1.product_area_code,
        FeedbackItemV1.sentiment_code,
        func.count(FeedbackItemV1.feedback_id),
    ).filter(*base_filters).group_by(
        FeedbackItemV1.product_area_code, FeedbackItemV1.sentiment_code
    ).all()
    unresolved_rows = db.query(
        FeedbackItemV1.product_area_code,
        func.count(FeedbackItemV1.feedback_id),
    ).filter(
        *base_filters,
        FeedbackItemV1.workflow_status.notin_(("RESOLVED", "DUPLICATE", "CLOSED")),
    ).group_by(FeedbackItemV1.product_area_code).all()
    from app.models.feedback_centre_v1 import FeedbackCategoryV1
    labels = {
        row.code: row.display_name for row in db.query(FeedbackCategoryV1).filter(
            FeedbackCategoryV1.category_kind == "PRODUCT_AREA",
            FeedbackCategoryV1.is_active.is_(True),
        ).all()
    }
    sentiment_by_area: dict[str, dict[str, int]] = {}
    for area, sentiment, count in sentiment_rows:
        sentiment_by_area.setdefault(str(area), {})[str(sentiment)] = int(count)
    unresolved_by_area = {str(area): int(count) for area, count in unresolved_rows}
    areas = []
    threshold = _FEEDBACK_INTELLIGENCE_MIN_BUCKET_SIZE
    suppressed_areas = 0
    suppressed_sentiment_buckets = 0
    for area, count in area_counts:
        if int(count) < threshold:
            suppressed_areas += 1
            continue
        code = str(area)
        raw_sentiment = sentiment_by_area.get(code, {})
        has_small_sentiment_bucket = any(bucket_count < threshold for bucket_count in raw_sentiment.values())
        reported = {} if has_small_sentiment_bucket else dict(raw_sentiment)
        suppressed_sentiment_buckets += sum(
            1 for bucket_count in raw_sentiment.values() if bucket_count < threshold
        )
        unresolved_count = unresolved_by_area.get(code, 0)
        areas.append({
            "product_area_code": code,
            "product_area_label": labels.get(code, code.replace("_", " ").title()),
            "feedback_count": int(count),
            "unresolved_count": unresolved_count if unresolved_count >= threshold else None,
            "reported_sentiment": reported,
        })
    areas.sort(key=lambda row: (-row["feedback_count"], row["product_area_code"]))
    return {
        "period_days": int(days),
        "minimum_bucket_size": threshold,
        "small_areas_suppressed": suppressed_areas > 0,
        "small_sentiment_buckets_suppressed": suppressed_sentiment_buckets > 0,
        "areas": areas,
        "excludes_security_privacy": True,
    }


def get_feedback_recurring_clusters(
    db: Session, *, days: int = 90, min_cluster_size: int = 3, limit: int = 20
) -> dict[str, Any]:
    """Detect recurring text patterns on a bounded candidate set; return aggregates only."""
    cutoff = _feedback_intelligence_cutoff(days)
    if not 3 <= int(min_cluster_size) <= 10 or not 1 <= int(limit) <= 50:
        raise ValueError("FEEDBACK_INTELLIGENCE_CLUSTER_LIMIT_OUT_OF_RANGE")
    query = db.query(
        FeedbackItemV1.feedback_id,
        FeedbackItemV1.feedback_type_code,
        FeedbackItemV1.product_area_code,
        FeedbackItemV1.sentiment_code,
        FeedbackItemV1.created_at,
        FeedbackItemV1.title,
        FeedbackItemV1.description,
    ).filter(
        FeedbackItemV1.created_at >= cutoff,
        FeedbackItemV1.feedback_type_code != "security_privacy",
    ).order_by(FeedbackItemV1.created_at.desc(), FeedbackItemV1.feedback_id.desc())
    candidates = query.limit(_FEEDBACK_INTELLIGENCE_MAX_CANDIDATES + 1).all()
    truncated = len(candidates) > _FEEDBACK_INTELLIGENCE_MAX_CANDIDATES
    candidates = candidates[:_FEEDBACK_INTELLIGENCE_MAX_CANDIDATES]
    records = []
    for row in candidates:
        tokens = _feedback_intelligence_tokens(f"{row.title or ''} {row.description or ''}")
        if tokens:
            records.append({
                "id": row.feedback_id,
                "type": row.feedback_type_code,
                "area": row.product_area_code,
                "sentiment": row.sentiment_code,
                "created_at": row.created_at,
                "tokens": tokens,
            })
    groups: dict[tuple[str, str], list[int]] = {}
    for index, row in enumerate(records):
        groups.setdefault((str(row["area"]), str(row["type"])), []).append(index)
    clusters = []
    for (area, type_code), indices in groups.items():
        parent = {idx: idx for idx in indices}
        edge_scores: dict[tuple[int, int], float] = {}

        def find(idx: int) -> int:
            while parent[idx] != idx:
                parent[idx] = parent[parent[idx]]
                idx = parent[idx]
            return idx

        for offset, left_idx in enumerate(indices):
            left_tokens = records[left_idx]["tokens"]
            for right_idx in indices[offset + 1:]:
                right_tokens = records[right_idx]["tokens"]
                union = left_tokens | right_tokens
                if not union:
                    continue
                score = len(left_tokens & right_tokens) / len(union)
                if score >= 0.42:
                    root_left, root_right = find(left_idx), find(right_idx)
                    if root_left != root_right:
                        parent[root_right] = root_left
                    edge_scores[(left_idx, right_idx)] = score
        components: dict[int, list[int]] = {}
        for idx in indices:
            components.setdefault(find(idx), []).append(idx)
        for members in components.values():
            if len(members) < min_cluster_size:
                continue
            member_rows = [records[idx] for idx in members]
            raw_sentiment_counts: dict[str, int] = {}
            for member in member_rows:
                sentiment = str(member["sentiment"])
                raw_sentiment_counts[sentiment] = raw_sentiment_counts.get(sentiment, 0) + 1
            has_small_sentiment_bucket = any(
                count < _FEEDBACK_INTELLIGENCE_MIN_BUCKET_SIZE
                for count in raw_sentiment_counts.values()
            )
            sentiment_counts = {} if has_small_sentiment_bucket else raw_sentiment_counts
            similarities = [score for (left, right), score in edge_scores.items() if left in members and right in members]
            clusters.append({
                "product_area_code": area,
                "feedback_type_code": type_code,
                "item_count": len(member_rows),
                "first_seen": min(row["created_at"] for row in member_rows),
                "last_seen": max(row["created_at"] for row in member_rows),
                "reported_sentiment": sentiment_counts,
                "similarity_score": round(sum(similarities) / len(similarities), 4) if similarities else 0.0,
            })
    clusters.sort(key=lambda row: (-row["item_count"], -row["last_seen"].timestamp(), row["product_area_code"], row["feedback_type_code"]))
    for index, cluster in enumerate(clusters, start=1):
        cluster["cluster_reference"] = f"FC-THEME-{index:04d}"
    return {
        "period_days": int(days),
        "minimum_cluster_size": int(min_cluster_size),
        "minimum_bucket_size": _FEEDBACK_INTELLIGENCE_MIN_BUCKET_SIZE,
        "candidate_limit": _FEEDBACK_INTELLIGENCE_MAX_CANDIDATES,
        "scanned_items": len(candidates) if len(candidates) >= _FEEDBACK_INTELLIGENCE_MIN_BUCKET_SIZE else None,
        "small_sample_suppressed": len(candidates) < _FEEDBACK_INTELLIGENCE_MIN_BUCKET_SIZE,
        "truncated": truncated,
        "clusters": clusters[:limit],
        "excludes_security_privacy": True,
        "returns_item_text_or_ids": False,
    }


def run_feedback_sentiment_assessments(
    db: Session, *, actor_user_id: int, days: int = 90, limit: int = 50
) -> dict[str, Any]:
    """Create bounded, pending-human suggestions. Customer-reported sentiment is never overwritten."""
    if not 1 <= int(limit) <= 100:
        raise ValueError("FEEDBACK_INTELLIGENCE_ASSESSMENT_LIMIT_OUT_OF_RANGE")
    cutoff = _feedback_intelligence_cutoff(days)
    from app.models.feedback_centre_v1 import FeedbackAIAssessmentV1

    # Lock candidate parent items so concurrent assessment runs serialize
    # before checking the per-item/model/prompt uniqueness constraint.
    candidates = db.query(FeedbackItemV1).filter(
        FeedbackItemV1.created_at >= cutoff,
        FeedbackItemV1.feedback_type_code != "security_privacy",
    ).order_by(
        FeedbackItemV1.created_at.desc(), FeedbackItemV1.feedback_id.desc()
    ).with_for_update().limit(500).all()
    candidate_ids = [row.feedback_id for row in candidates]
    existing_ids = set()
    if candidate_ids:
        existing_ids = {
            row.feedback_id for row in db.query(FeedbackAIAssessmentV1.feedback_id).filter(
                FeedbackAIAssessmentV1.feedback_id.in_(candidate_ids),
                FeedbackAIAssessmentV1.model_identifier == _FEEDBACK_INTELLIGENCE_MODEL,
                FeedbackAIAssessmentV1.prompt_version == _FEEDBACK_INTELLIGENCE_PROMPT_VERSION,
            ).all()
        }
    selected = [row for row in candidates if row.feedback_id not in existing_ids][:limit]
    token_by_id = {
        row.feedback_id: _feedback_intelligence_tokens(f"{row.title or ''} {row.description or ''}")
        for row in candidates
    }
    created = []
    for item in selected:
        score = score_feedback_sentiment(f"{item.title or ''} {item.description or ''}")
        current_tokens = token_by_id.get(item.feedback_id, set())
        similarities = []
        for other in candidates:
            if other.feedback_id == item.feedback_id:
                continue
            if other.feedback_type_code != item.feedback_type_code or other.product_area_code != item.product_area_code:
                continue
            other_tokens = token_by_id.get(other.feedback_id, set())
            union = current_tokens | other_tokens
            similarity = len(current_tokens & other_tokens) / len(union) if union else 0.0
            if similarity >= 0.55:
                similarities.append((similarity, other.feedback_id))
        similar_ids = [feedback_id for _similarity, feedback_id in sorted(similarities, key=lambda pair: (-pair[0], str(pair[1])))[:3]]
        assessment = FeedbackAIAssessmentV1(
            feedback_id=item.feedback_id,
            workspace_id=item.workspace_id,
            model_identifier=_FEEDBACK_INTELLIGENCE_MODEL,
            prompt_version=_FEEDBACK_INTELLIGENCE_PROMPT_VERSION,
            created_by_user_id=actor_user_id,
            suggested_type_code=None,
            suggested_sentiment_code=score["suggested_sentiment_code"],
            suggested_product_area_code=item.product_area_code,
            confidence=score["confidence"],
            summary_text=None,
            similar_feedback_ids=similar_ids,
            assessment_payload_json=score["assessment_payload"],
            review_state="PENDING_HUMAN",
        )
        db.add(assessment)
        created.append({
            "feedback_id": str(item.feedback_id),
            "suggested_sentiment_code": score["suggested_sentiment_code"],
            "confidence": score["confidence"],
            "similar_feedback_count": len(similar_ids),
        })
    db.flush()
    for item in selected:
        _audit_platform_feedback_action(
            db, actor_user_id=actor_user_id, item=item,
            event_type="FEEDBACK_AI_ASSESSMENT_CREATED",
            metadata={"model_identifier": _FEEDBACK_INTELLIGENCE_MODEL, "prompt_version": _FEEDBACK_INTELLIGENCE_PROMPT_VERSION},
        )
    db.commit()
    return {
        "created_count": len(created),
        "skipped_existing_count": len(existing_ids),
        "model_identifier": _FEEDBACK_INTELLIGENCE_MODEL,
        "prompt_version": _FEEDBACK_INTELLIGENCE_PROMPT_VERSION,
        "review_state": "PENDING_HUMAN",
        "reported_sentiment_overwritten": False,
        "assessments": created,
    }


def list_pending_feedback_assessments(db: Session, *, limit: int = 50) -> list[dict[str, Any]]:
    from app.models.feedback_centre_v1 import FeedbackAIAssessmentV1

    if not 1 <= int(limit) <= 100:
        raise ValueError("FEEDBACK_INTELLIGENCE_ASSESSMENT_LIMIT_OUT_OF_RANGE")
    rows = db.query(
        FeedbackAIAssessmentV1,
        FeedbackItemV1.public_reference,
        FeedbackItemV1.feedback_type_code,
        FeedbackItemV1.product_area_code,
    ).join(
        FeedbackItemV1,
        and_(
            FeedbackItemV1.feedback_id == FeedbackAIAssessmentV1.feedback_id,
            FeedbackItemV1.workspace_id == FeedbackAIAssessmentV1.workspace_id,
        ),
    ).filter(
        FeedbackAIAssessmentV1.review_state == "PENDING_HUMAN",
        FeedbackItemV1.feedback_type_code != "security_privacy",
    ).order_by(FeedbackAIAssessmentV1.created_at.desc()).limit(limit).all()
    return [{
        "assessment_id": assessment.assessment_id,
        "feedback_id": assessment.feedback_id,
        "public_reference": public_reference,
        "feedback_type_code": type_code,
        "product_area_code": area_code,
        "suggested_sentiment_code": assessment.suggested_sentiment_code,
        "confidence": float(assessment.confidence) if assessment.confidence is not None else None,
        "review_state": assessment.review_state,
        "created_at": assessment.created_at,
    } for assessment, public_reference, type_code, area_code in rows]


def review_feedback_intelligence_assessment(
    db: Session, *, assessment_id: UUID, actor_user_id: int, review_state: str
) -> dict[str, Any]:
    from app.models.feedback_centre_v1 import FeedbackAIAssessmentV1

    if review_state not in {"CONFIRMED", "REJECTED"}:
        raise ValueError("FEEDBACK_INTELLIGENCE_REVIEW_STATE_INVALID")
    assessment = db.query(FeedbackAIAssessmentV1).filter(
        FeedbackAIAssessmentV1.assessment_id == assessment_id
    ).with_for_update().first()
    if assessment is None:
        raise FeedbackNotFound("FEEDBACK_INTELLIGENCE_ASSESSMENT_NOT_FOUND")
    if assessment.review_state != "PENDING_HUMAN":
        raise FeedbackConflict("FEEDBACK_INTELLIGENCE_ASSESSMENT_ALREADY_REVIEWED")
    item = db.query(FeedbackItemV1).filter(
        FeedbackItemV1.feedback_id == assessment.feedback_id,
        FeedbackItemV1.workspace_id == assessment.workspace_id,
        FeedbackItemV1.feedback_type_code != "security_privacy",
    ).first()
    if item is None:
        raise FeedbackNotFound("FEEDBACK_INTELLIGENCE_ASSESSMENT_NOT_FOUND")
    assessment.review_state = review_state
    assessment.reviewed_by_user_id = actor_user_id
    assessment.reviewed_at = _utcnow()
    _audit_platform_feedback_action(
        db, actor_user_id=actor_user_id, item=item,
        event_type="FEEDBACK_AI_ASSESSMENT_REVIEWED",
        metadata={"assessment_id": str(assessment_id), "review_state": review_state},
    )
    db.commit()
    return {
        "assessment_id": assessment.assessment_id,
        "feedback_id": assessment.feedback_id,
        "review_state": assessment.review_state,
        "reviewed_by_user_id": assessment.reviewed_by_user_id,
        "reviewed_at": assessment.reviewed_at,
        "reported_sentiment_overwritten": False,
    }
