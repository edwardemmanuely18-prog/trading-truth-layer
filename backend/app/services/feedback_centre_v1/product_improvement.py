"""FC-P06 product-improvement links and post-resolution satisfaction.

All mutations are bound to a locked feedback row and an optimistic row version.
Customer satisfaction is submitter-owned, one-shot and append-only.
"""
from __future__ import annotations

import ipaddress
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services.audit_service import log_audit_event
from app.services.feedback_centre_v1.service import (
    FeedbackConflict,
    FeedbackNotFound,
)

_LINK_KINDS = {
    "ENGINEERING", "INCIDENT", "ROADMAP", "RELEASE",
    "PULL_REQUEST", "DEPLOYMENT", "DOCUMENTATION",
}
_TARGET_SYSTEMS = {"github", "linear", "jira", "azure_devops", "internal", "other"}
_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9._:-]{16,128}$")


def _load_feedback_models():
    # Keep route-module import safe for tests and runtime paths that substitute
    # the Feedback Centre service. ORM models are loaded only when a new
    # product-improvement/satisfaction operation executes.
    from app.models.feedback_centre_v1 import (
        FeedbackItemV1,
        FeedbackLinkV1,
        FeedbackSatisfactionV1,
    )
    return FeedbackItemV1, FeedbackLinkV1, FeedbackSatisfactionV1


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def validate_feedback_link_target(
    *, link_kind: str, target_system: str, target_reference: str, target_uri: str | None
) -> tuple[str, str, str, str | None]:
    kind = str(link_kind or "").strip().upper()
    system = str(target_system or "").strip().lower()
    reference = str(target_reference or "").replace("\x00", "").strip()
    uri = str(target_uri).strip() if target_uri is not None else None
    if kind not in _LINK_KINDS:
        raise ValueError("FEEDBACK_LINK_KIND_INVALID")
    if system not in _TARGET_SYSTEMS:
        raise ValueError("FEEDBACK_LINK_SYSTEM_INVALID")
    if not reference or len(reference) > 256 or any(ord(char) < 32 for char in reference):
        raise ValueError("FEEDBACK_LINK_REFERENCE_INVALID")
    if uri:
        if len(uri) > 2048:
            raise ValueError("FEEDBACK_LINK_URI_INVALID")
        try:
            parsed = urlsplit(uri)
            hostname = (parsed.hostname or "").lower().rstrip(".")
            port = parsed.port
        except ValueError as exc:
            raise ValueError("FEEDBACK_LINK_URI_INVALID") from exc
        if (
            parsed.scheme.lower() != "https"
            or not parsed.netloc
            or not hostname
            or any(ord(char) <= 32 for char in uri)
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or (port is not None and port != 443)
            or hostname == "localhost"
            or hostname.endswith((".localhost", ".local", ".internal", ".test", ".invalid"))
            or "." not in hostname
        ):
            raise ValueError("FEEDBACK_LINK_URI_INVALID")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError("FEEDBACK_LINK_URI_INVALID")
    else:
        uri = None
    return kind, system, reference, uri


def _platform_item_locked(db: Session, feedback_id: UUID) -> FeedbackItemV1:
    FeedbackItemV1, _FeedbackLinkV1, _FeedbackSatisfactionV1 = _load_feedback_models()
    item = (
        db.query(FeedbackItemV1)
        .filter(
            FeedbackItemV1.feedback_id == feedback_id,
            FeedbackItemV1.feedback_type_code != "security_privacy",
        )
        .with_for_update()
        .first()
    )
    if item is None:
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
    return item


def _check_version(item: FeedbackItemV1, expected_row_version: int) -> None:
    if int(item.row_version) != int(expected_row_version):
        raise FeedbackConflict("FEEDBACK_STALE_VERSION")


def _link_projection(link: FeedbackLinkV1) -> dict:
    return {
        "link_id": link.link_id,
        "feedback_id": link.feedback_id,
        "link_kind": link.link_kind,
        "target_system": link.target_system,
        "target_reference": link.target_reference,
        "target_uri": link.target_uri,
        "link_status": link.link_status,
        "created_at": link.created_at,
        "retired_at": link.retired_at,
    }


def list_feedback_improvement_links(db: Session, *, feedback_id: UUID) -> dict:
    FeedbackItemV1, FeedbackLinkV1, _FeedbackSatisfactionV1 = _load_feedback_models()
    item = (
        db.query(FeedbackItemV1)
        .filter(
            FeedbackItemV1.feedback_id == feedback_id,
            FeedbackItemV1.feedback_type_code != "security_privacy",
        )
        .first()
    )
    if item is None:
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
    links = (
        db.query(FeedbackLinkV1)
        .filter(
            FeedbackLinkV1.feedback_id == item.feedback_id,
            FeedbackLinkV1.workspace_id == item.workspace_id,
        )
        .order_by(FeedbackLinkV1.created_at.desc(), FeedbackLinkV1.link_id.desc())
        .limit(100)
        .all()
    )
    return {"feedback_id": item.feedback_id, "links": [_link_projection(link) for link in links]}


def _record_link_activity(
    db: Session, *, item: FeedbackItemV1, actor_user_id: int,
    link: FeedbackLinkV1, event_code: str, audit_event_type: str,
) -> None:
    from app.services.feedback_centre_v1.service import (
        _add_platform_feedback_event,
        _audit_platform_feedback_action,
    )
    _add_platform_feedback_event(
        db,
        item=item,
        actor_user_id=actor_user_id,
        event_code=event_code,
        safe_metadata={
            "link_id": str(link.link_id),
            "link_kind": link.link_kind,
            "target_system": link.target_system,
        },
    )
    _audit_platform_feedback_action(
        db,
        actor_user_id=actor_user_id,
        item=item,
        event_type=audit_event_type,
        metadata={
            "link_id": str(link.link_id),
            "link_kind": link.link_kind,
            "target_system": link.target_system,
        },
    )


def create_feedback_improvement_link(
    db: Session, *, feedback_id: UUID, actor_user_id: int,
    expected_row_version: int, link_kind: str, target_system: str,
    target_reference: str, target_uri: str | None,
) -> dict:
    _FeedbackItemV1, FeedbackLinkV1, _FeedbackSatisfactionV1 = _load_feedback_models()
    item = _platform_item_locked(db, feedback_id)
    _check_version(item, expected_row_version)
    kind, system, reference, uri = validate_feedback_link_target(
        link_kind=link_kind, target_system=target_system,
        target_reference=target_reference, target_uri=target_uri,
    )
    duplicate = (
        db.query(FeedbackLinkV1)
        .filter(
            FeedbackLinkV1.feedback_id == item.feedback_id,
            FeedbackLinkV1.workspace_id == item.workspace_id,
            FeedbackLinkV1.link_kind == kind,
            FeedbackLinkV1.target_system == system,
            FeedbackLinkV1.target_reference == reference,
            FeedbackLinkV1.link_status == "ACTIVE",
        )
        .first()
    )
    if duplicate is not None:
        raise FeedbackConflict("FEEDBACK_LINK_ALREADY_ACTIVE")
    now = _utcnow()
    link = FeedbackLinkV1(
        feedback_id=item.feedback_id,
        workspace_id=item.workspace_id,
        link_kind=kind,
        target_system=system,
        target_reference=reference,
        target_uri=uri,
        link_status="ACTIVE",
        created_by_user_id=actor_user_id,
        created_at=now,
    )
    db.add(link)
    item.row_version += 1
    item.updated_at = now
    db.flush()
    _record_link_activity(
        db, item=item, actor_user_id=actor_user_id, link=link,
        event_code="IMPROVEMENT_LINK_CREATED",
        audit_event_type="FEEDBACK_IMPROVEMENT_LINK_CREATED",
    )
    db.commit()
    db.refresh(link)
    return _link_projection(link)


def retire_feedback_improvement_link(
    db: Session, *, feedback_id: UUID, link_id: UUID,
    actor_user_id: int, expected_row_version: int,
) -> dict:
    _FeedbackItemV1, FeedbackLinkV1, _FeedbackSatisfactionV1 = _load_feedback_models()
    item = _platform_item_locked(db, feedback_id)
    _check_version(item, expected_row_version)
    link = (
        db.query(FeedbackLinkV1)
        .filter(
            FeedbackLinkV1.link_id == link_id,
            FeedbackLinkV1.feedback_id == item.feedback_id,
            FeedbackLinkV1.workspace_id == item.workspace_id,
        )
        .with_for_update()
        .first()
    )
    if link is None:
        raise FeedbackNotFound("FEEDBACK_LINK_NOT_FOUND")
    if link.link_status != "ACTIVE":
        raise FeedbackConflict("FEEDBACK_LINK_NOT_ACTIVE")
    link.link_status = "RETIRED"
    link.retired_at = _utcnow()
    item.row_version += 1
    item.updated_at = link.retired_at
    _record_link_activity(
        db, item=item, actor_user_id=actor_user_id, link=link,
        event_code="IMPROVEMENT_LINK_RETIRED",
        audit_event_type="FEEDBACK_IMPROVEMENT_LINK_RETIRED",
    )
    db.commit()
    db.refresh(link)
    return _link_projection(link)


def _customer_item_locked(
    db: Session, *, workspace_id: int, user_id: int, feedback_id: UUID
) -> FeedbackItemV1:
    FeedbackItemV1, _FeedbackLinkV1, _FeedbackSatisfactionV1 = _load_feedback_models()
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
        raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
    return item


def _satisfaction_projection(feedback_id: UUID, item: FeedbackItemV1, response: FeedbackSatisfactionV1 | None) -> dict:
    eligible = item.workflow_status in {"RESOLVED", "CLOSED"} and item.resolved_at is not None
    return {
        "feedback_id": feedback_id,
        "eligible": eligible,
        "submitted": response is not None,
        "rating": response.rating if response else None,
        "is_helpful": response.is_helpful if response else None,
        "comment": response.comment if response else None,
        "submitted_at": response.submitted_at if response else None,
    }


def get_customer_feedback_satisfaction(
    db: Session, *, workspace_id: int, user_id: int, feedback_id: UUID
) -> dict:
    _FeedbackItemV1, _FeedbackLinkV1, FeedbackSatisfactionV1 = _load_feedback_models()
    item = _customer_item_locked(
        db, workspace_id=workspace_id, user_id=user_id, feedback_id=feedback_id
    )
    response = (
        db.query(FeedbackSatisfactionV1)
        .filter(
            FeedbackSatisfactionV1.feedback_id == feedback_id,
            FeedbackSatisfactionV1.workspace_id == workspace_id,
            FeedbackSatisfactionV1.submitter_user_id == user_id,
        )
        .first()
    )
    return _satisfaction_projection(feedback_id, item, response)


def _same_satisfaction_payload(
    response: FeedbackSatisfactionV1, *, idempotency_key: str,
    rating: int, is_helpful: bool | None, comment: str | None,
) -> bool:
    return (
        response.idempotency_key == idempotency_key
        and int(response.rating) == int(rating)
        and response.is_helpful == is_helpful
        and response.comment == comment
    )


def submit_customer_feedback_satisfaction(
    db: Session, *, workspace_id: int, user_id: int, feedback_id: UUID,
    idempotency_key: str, rating: int, is_helpful: bool | None, comment: str | None,
) -> dict:
    _FeedbackItemV1, _FeedbackLinkV1, FeedbackSatisfactionV1 = _load_feedback_models()
    key = str(idempotency_key or "").strip()
    if not _IDEMPOTENCY_RE.fullmatch(key):
        raise ValueError("FEEDBACK_SATISFACTION_IDEMPOTENCY_KEY_INVALID")
    if isinstance(rating, bool) or int(rating) < 1 or int(rating) > 5:
        raise ValueError("FEEDBACK_SATISFACTION_RATING_INVALID")
    clean_comment = (comment or "").replace("\x00", "").strip() or None
    if clean_comment is not None and len(clean_comment) > 2000:
        raise ValueError("FEEDBACK_SATISFACTION_COMMENT_TOO_LARGE")
    item = _customer_item_locked(
        db, workspace_id=workspace_id, user_id=user_id, feedback_id=feedback_id
    )
    if item.workflow_status not in {"RESOLVED", "CLOSED"} or item.resolved_at is None:
        raise FeedbackConflict("FEEDBACK_SATISFACTION_REQUIRES_RESOLUTION")
    existing = (
        db.query(FeedbackSatisfactionV1)
        .filter(
            FeedbackSatisfactionV1.feedback_id == feedback_id,
            FeedbackSatisfactionV1.workspace_id == workspace_id,
        )
        .first()
    )
    if existing is not None:
        if _same_satisfaction_payload(
            existing, idempotency_key=key, rating=rating,
            is_helpful=is_helpful, comment=clean_comment,
        ):
            return _satisfaction_projection(feedback_id, item, existing)
        raise FeedbackConflict("FEEDBACK_SATISFACTION_ALREADY_SUBMITTED")
    response = FeedbackSatisfactionV1(
        feedback_id=feedback_id,
        workspace_id=workspace_id,
        submitter_user_id=user_id,
        rating=int(rating),
        is_helpful=is_helpful,
        comment=clean_comment,
        idempotency_key=key,
    )
    db.add(response)
    log_audit_event(
        db,
        event_type="FEEDBACK_SATISFACTION_SUBMITTED",
        entity_type="feedback_item",
        entity_id=str(feedback_id),
        actor_id=str(user_id),
        workspace_id=str(workspace_id),
        metadata={"rating": int(rating), "is_helpful": is_helpful},
        commit=False,
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        concurrent = (
            db.query(FeedbackSatisfactionV1)
            .filter(
                FeedbackSatisfactionV1.feedback_id == feedback_id,
                FeedbackSatisfactionV1.workspace_id == workspace_id,
            )
            .first()
        )
        if concurrent is not None and _same_satisfaction_payload(
            concurrent, idempotency_key=key, rating=rating,
            is_helpful=is_helpful, comment=clean_comment,
        ):
            return _satisfaction_projection(feedback_id, item, concurrent)
        raise FeedbackConflict("FEEDBACK_SATISFACTION_ALREADY_SUBMITTED") from exc
    db.refresh(response)
    return _satisfaction_projection(feedback_id, item, response)
