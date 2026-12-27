"""Governed TTL staff-access requests and lifecycle decisions.

This is platform access, not workspace membership. A verified user can only
request capabilities for their own account. Grants remain pending until an
independent reviewer approves them. The first access manager is bootstrapped
only by a separately configured reviewer account.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Literal

from sqlalchemy import or_, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rls_context import set_rls_feedback_context, set_rls_feedback_access_audit_context
from app.models.feedback_centre_v1 import FeedbackPlatformAccessGrantV1
from app.models.user import User
from app.services.audit_service import log_audit_event
from app.services.feedback_centre_v1.service import (
    FeedbackAccessDenied,
    FeedbackConflict,
    FeedbackNotFound,
    require_active_platform_feedback_grant,
)

STAFF_CAPABILITIES: dict[str, str] = {
    "feedback.triage": "View the incoming feedback queue",
    "feedback.assign": "Assign submissions to TTL staff",
    "feedback.investigate": "Investigate submissions and record internal notes",
    "feedback.respond": "Reply to customers",
    "feedback.decide": "Record decisions and resolve cases",
    "feedback.manage": "Manage engineering and roadmap relationships",
    "feedback.analytics.read": "Access feedback analytics",
    "feedback.security.read": "Read security-restricted feedback data",
    "feedback.security.manage": "Manage security-restricted feedback data",
    "feedback.access.manage": "Review and administer TTL staff access",
}
DUAL_CONTROL_CAPABILITIES = frozenset({
    "feedback.security.read",
    "feedback.security.manage",
    "feedback.access.manage",
})
MAX_GRANT_DAYS = 365
MAX_ACCESS_MANAGER_DAYS = 90


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _transaction_now(db: Session) -> datetime:
    """Return PostgreSQL's transaction timestamp used by database guard triggers."""
    value = db.execute(text("SELECT transaction_timestamp()")).scalar_one()
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@contextmanager
def _staff_access_audit_write(db: Session) -> Iterator[None]:
    """Permit one allow-listed staff-access audit INSERT, then clear the scope."""
    set_rls_feedback_access_audit_context(db, enabled=True)
    try:
        yield
    finally:
        # After a failed PostgreSQL flush, SQLAlchemy marks the transaction
        # inactive and rejects further SQL until rollback. In that case the
        # transaction-local GUC is cleared by rollback; on a healthy transaction
        # clear it explicitly before any subsequent statements/commit.
        if db.is_active:
            set_rls_feedback_access_audit_context(db, enabled=False)


def _require_verified_user(db: Session, user_id: int) -> User:
    user = db.query(User).filter(User.id == user_id).first()
    if user is None or user.email_verified is not True:
        raise FeedbackAccessDenied("TTL_STAFF_ACCESS_VERIFIED_ACCOUNT_REQUIRED")
    return user


def _active(row: FeedbackPlatformAccessGrantV1, now: datetime) -> bool:
    return (
        row.grant_status == "ACTIVE"
        and row.effective_from <= now
        and (row.expires_at is None or row.expires_at > now)
        and row.revoked_at is None
    )


def _grant_payload(row: FeedbackPlatformAccessGrantV1, *, now: datetime | None = None) -> dict[str, Any]:
    current = now or _utcnow()
    effective_status = (
        "EXPIRED"
        if row.grant_status == "ACTIVE" and row.expires_at is not None and row.expires_at <= current
        else row.grant_status
    )
    return {
        "grant_id": str(row.grant_id),
        "user_id": row.user_id,
        "capability_code": row.capability_code,
        "capability_description": STAFF_CAPABILITIES[row.capability_code],
        "grant_status": row.grant_status,
        "effective_status": effective_status,
        "requested_by_user_id": row.requested_by_user_id,
        "approved_by_user_id": row.approved_by_user_id,
        "decided_by_user_id": row.decided_by_user_id,
        "decided_at": row.decided_at.isoformat() if row.decided_at else None,
        "decision_reason": row.decision_reason,
        "reason": row.reason,
        "effective_from": row.effective_from.isoformat() if row.effective_from else None,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
        "revoked_by_user_id": row.revoked_by_user_id,
        "revocation_reason": row.revocation_reason,
        "row_version": row.row_version,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def get_my_staff_access(db: Session, *, user_id: int) -> dict[str, Any]:
    """Return only the authenticated user's own TTL platform-access history."""
    _require_verified_user(db, user_id)
    now = _utcnow()
    rows = (
        db.query(FeedbackPlatformAccessGrantV1)
        .filter(FeedbackPlatformAccessGrantV1.user_id == user_id)
        .order_by(FeedbackPlatformAccessGrantV1.created_at.desc())
        .all()
    )
    active = {row.capability_code for row in rows if _active(row, now)}
    return {
        "capabilities": [
            {
                "code": code,
                "description": description,
                "sensitive": code in DUAL_CONTROL_CAPABILITIES,
                "active": code in active,
            }
            for code, description in STAFF_CAPABILITIES.items()
        ],
        "grants": [_grant_payload(row, now=now) for row in rows],
    }


def request_staff_access(
    db: Session,
    *,
    user_id: int,
    capability_code: str,
    reason: str,
) -> dict[str, Any]:
    """Create a self-request only. This function never activates a grant."""
    _require_verified_user(db, user_id)
    capability = str(capability_code or "").strip()
    if capability not in STAFF_CAPABILITIES:
        raise ValueError("TTL_STAFF_ACCESS_CAPABILITY_INVALID")
    normalized_reason = str(reason or "").strip()
    if not 10 <= len(normalized_reason) <= 1000:
        raise ValueError("TTL_STAFF_ACCESS_REQUEST_REASON_INVALID")

    now = _utcnow()
    existing = (
        db.query(FeedbackPlatformAccessGrantV1)
        .filter(
            FeedbackPlatformAccessGrantV1.user_id == user_id,
            FeedbackPlatformAccessGrantV1.capability_code == capability,
            FeedbackPlatformAccessGrantV1.grant_status.in_(("PENDING", "ACTIVE")),
        )
        .order_by(FeedbackPlatformAccessGrantV1.created_at.desc())
        .with_for_update()
        .first()
    )
    if existing is not None and existing.grant_status == "PENDING":
        raise FeedbackConflict("TTL_STAFF_ACCESS_REQUEST_ALREADY_PENDING")
    if existing is not None and _active(existing, now):
        raise FeedbackConflict("TTL_STAFF_ACCESS_GRANT_ALREADY_ACTIVE")
    # Expired ACTIVE rows remain immutable history. The manager-only approval
    # trigger transitions an expired row before activating a replacement.
    row = FeedbackPlatformAccessGrantV1(
        user_id=user_id,
        capability_code=capability,
        requested_by_user_id=user_id,
        reason=normalized_reason,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise FeedbackConflict("TTL_STAFF_ACCESS_REQUEST_ALREADY_PENDING") from exc
    # Flush the grant before opening the narrowly scoped audit INSERT policy.
    # This keeps the grant transition/row-write path separate from its audit
    # record and ensures the audit scope is installed only after the row exists.
    with _staff_access_audit_write(db):
        log_audit_event(
            db,
            event_type="TTL_STAFF_ACCESS_REQUESTED",
            entity_type="ttl_feedback_platform_access_grant",
            entity_id=str(row.grant_id),
            actor_id=str(user_id),
            provenance_scope="PLATFORM",
            new_state={
                "user_id": user_id,
                "capability_code": capability,
                "grant_status": "PENDING",
            },
            metadata={"dual_control_required": capability in DUAL_CONTROL_CAPABILITIES},
            commit=False,
        )
    db.commit()
    db.refresh(row)
    return _grant_payload(row, now=now)


def prepare_staff_access_review_context(db: Session, *, user_id: int) -> Literal["MANAGER", "BOOTSTRAP"] | None:
    """Install manager or one-time bootstrap RLS only after independent checks.

    The bootstrap reviewer ID is an explicit deployment setting. It is not
    inferred from workspace ownership, a legacy User.role value, or email
    address. Bootstrap access is limited to the first manager request.
    """
    _require_verified_user(db, user_id)
    try:
        require_active_platform_feedback_grant(
            db, user_id=user_id, capability_code="feedback.access.manage"
        )
        set_rls_feedback_context(db, platform_access=True, access_manage=True)
        return "MANAGER"
    except FeedbackAccessDenied:
        pass

    configured_reviewer = getattr(settings, "TTL_FEEDBACK_ACCESS_BOOTSTRAP_REVIEWER_USER_ID", None)
    try:
        configured_reviewer_id = int(configured_reviewer) if configured_reviewer is not None else None
    except (TypeError, ValueError):
        configured_reviewer_id = None
    if configured_reviewer_id != int(user_id):
        return None

    set_rls_feedback_context(db, platform_access=True, access_bootstrap=True)
    now = _utcnow()
    active_manager = (
        db.query(FeedbackPlatformAccessGrantV1)
        .filter(
            FeedbackPlatformAccessGrantV1.capability_code == "feedback.access.manage",
            FeedbackPlatformAccessGrantV1.grant_status == "ACTIVE",
            FeedbackPlatformAccessGrantV1.effective_from <= now,
            or_(
                FeedbackPlatformAccessGrantV1.expires_at.is_(None),
                FeedbackPlatformAccessGrantV1.expires_at > now,
            ),
            FeedbackPlatformAccessGrantV1.revoked_at.is_(None),
        )
        .first()
    )
    if active_manager is not None:
        set_rls_feedback_context(db, platform_access=True)
        return None
    return "BOOTSTRAP"


def list_staff_access_requests(
    db: Session,
    *,
    reviewer_user_id: int,
    review_mode: Literal["MANAGER", "BOOTSTRAP"],
    status: str = "PENDING",
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Read the access queue after the route has installed the matching RLS scope."""
    _require_verified_user(db, reviewer_user_id)
    if review_mode == "MANAGER":
        require_active_platform_feedback_grant(
            db, user_id=reviewer_user_id, capability_code="feedback.access.manage"
        )
    elif review_mode != "BOOTSTRAP":
        raise FeedbackAccessDenied("TTL_STAFF_ACCESS_REVIEW_REQUIRED")

    normalized_status = str(status or "PENDING").strip().upper()
    if normalized_status not in {"PENDING", "ACTIVE", "REJECTED", "REVOKED", "EXPIRED"}:
        raise ValueError("TTL_STAFF_ACCESS_STATUS_INVALID")
    if not 1 <= int(limit) <= 200:
        raise ValueError("TTL_STAFF_ACCESS_LIMIT_INVALID")

    query = db.query(FeedbackPlatformAccessGrantV1).filter(
        FeedbackPlatformAccessGrantV1.grant_status == normalized_status,
        FeedbackPlatformAccessGrantV1.user_id != reviewer_user_id,
    )
    if review_mode == "BOOTSTRAP":
        query = query.filter(
            FeedbackPlatformAccessGrantV1.capability_code == "feedback.access.manage",
            FeedbackPlatformAccessGrantV1.grant_status == "PENDING",
        )
    rows = query.order_by(FeedbackPlatformAccessGrantV1.created_at.asc()).limit(int(limit)).all()
    now = _utcnow()
    return [_grant_payload(row, now=now) for row in rows]


def decide_staff_access_request(
    db: Session,
    *,
    reviewer_user_id: int,
    review_mode: Literal["MANAGER", "BOOTSTRAP"],
    grant_id: Any,
    decision: Literal["APPROVE", "REJECT"],
    decision_reason: str,
    expires_in_days: int | None = None,
) -> dict[str, Any]:
    """Approve or reject one pending request, with no self-approval path."""
    _require_verified_user(db, reviewer_user_id)
    # The database guard validates expiry against PostgreSQL now(), which is
    # transaction_timestamp(). Use the same clock to avoid a Python wall-clock
    # value landing milliseconds beyond the strict 90-day bootstrap ceiling.
    now = _transaction_now(db)
    if decision not in {"APPROVE", "REJECT"}:
        raise ValueError("TTL_STAFF_ACCESS_DECISION_INVALID")
    normalized_reason = str(decision_reason or "").strip()
    if not 10 <= len(normalized_reason) <= 1000:
        raise ValueError("TTL_STAFF_ACCESS_DECISION_REASON_INVALID")

    if review_mode == "MANAGER":
        require_active_platform_feedback_grant(
            db, user_id=reviewer_user_id, capability_code="feedback.access.manage"
        )
    elif review_mode == "BOOTSTRAP":
        configured = getattr(settings, "TTL_FEEDBACK_ACCESS_BOOTSTRAP_REVIEWER_USER_ID", None)
        try:
            configured_id = int(configured) if configured is not None else None
        except (TypeError, ValueError):
            configured_id = None
        if configured_id != int(reviewer_user_id):
            raise FeedbackAccessDenied("TTL_STAFF_ACCESS_BOOTSTRAP_REVIEWER_REQUIRED")
        another_manager = (
            db.query(FeedbackPlatformAccessGrantV1)
            .filter(
                FeedbackPlatformAccessGrantV1.capability_code == "feedback.access.manage",
                FeedbackPlatformAccessGrantV1.grant_status == "ACTIVE",
                FeedbackPlatformAccessGrantV1.effective_from <= now,
                or_(
                    FeedbackPlatformAccessGrantV1.expires_at.is_(None),
                    FeedbackPlatformAccessGrantV1.expires_at > now,
                ),
                FeedbackPlatformAccessGrantV1.revoked_at.is_(None),
            )
            .first()
        )
        if another_manager is not None:
            raise FeedbackAccessDenied("TTL_STAFF_ACCESS_BOOTSTRAP_ALREADY_CONSUMED")
    else:
        raise FeedbackAccessDenied("TTL_STAFF_ACCESS_REVIEW_REQUIRED")

    row = (
        db.query(FeedbackPlatformAccessGrantV1)
        .filter(FeedbackPlatformAccessGrantV1.grant_id == grant_id)
        .with_for_update()
        .first()
    )
    if row is None:
        raise FeedbackNotFound("TTL_STAFF_ACCESS_REQUEST_NOT_FOUND")
    if row.grant_status != "PENDING":
        raise FeedbackConflict("TTL_STAFF_ACCESS_REQUEST_NO_LONGER_PENDING")
    if row.user_id == reviewer_user_id or row.requested_by_user_id == reviewer_user_id:
        raise FeedbackAccessDenied("TTL_STAFF_ACCESS_SELF_APPROVAL_FORBIDDEN")
    if review_mode == "BOOTSTRAP" and row.capability_code != "feedback.access.manage":
        raise FeedbackAccessDenied("TTL_STAFF_ACCESS_BOOTSTRAP_SCOPE_RESTRICTED")

    if decision == "APPROVE":
        expired_query = db.query(FeedbackPlatformAccessGrantV1).filter(
            FeedbackPlatformAccessGrantV1.capability_code == row.capability_code,
            FeedbackPlatformAccessGrantV1.grant_status == "ACTIVE",
            FeedbackPlatformAccessGrantV1.expires_at.is_not(None),
            FeedbackPlatformAccessGrantV1.expires_at <= now,
        )
        if row.capability_code != "feedback.access.manage":
            expired_query = expired_query.filter(FeedbackPlatformAccessGrantV1.user_id == row.user_id)
        expired_rows = expired_query.with_for_update().all()
        for expired_row in expired_rows:
            expired_row.grant_status = "EXPIRED"
            expired_row.row_version += 1
            with _staff_access_audit_write(db):
                log_audit_event(
                    db,
                    event_type="TTL_STAFF_ACCESS_EXPIRED",
                    entity_type="ttl_feedback_platform_access_grant",
                    entity_id=str(expired_row.grant_id),
                    actor_id=str(reviewer_user_id),
                    provenance_scope="PLATFORM",
                    old_state={"grant_status": "ACTIVE", "expires_at": expired_row.expires_at.isoformat() if expired_row.expires_at else None},
                    new_state={"grant_status": "EXPIRED", "row_version": expired_row.row_version},
                    metadata={"transition_reason": "Expired grant released before replacement approval."},
                    commit=False,
                )
        if expired_rows:
            db.flush()
        days = int(expires_in_days) if expires_in_days is not None else (
            MAX_ACCESS_MANAGER_DAYS if row.capability_code == "feedback.access.manage" else 180
        )
        maximum = MAX_ACCESS_MANAGER_DAYS if row.capability_code == "feedback.access.manage" else MAX_GRANT_DAYS
        if not 1 <= days <= maximum:
            raise ValueError("TTL_STAFF_ACCESS_EXPIRY_OUT_OF_RANGE")
        row.grant_status = "ACTIVE"
        row.approved_by_user_id = reviewer_user_id
        row.expires_at = now + timedelta(days=days)
        audit_type = "TTL_STAFF_ACCESS_APPROVED"
    else:
        row.grant_status = "REJECTED"
        row.approved_by_user_id = None
        row.expires_at = None
        audit_type = "TTL_STAFF_ACCESS_REJECTED"

    row.decided_by_user_id = reviewer_user_id
    row.decided_at = now
    row.decision_reason = normalized_reason
    row.row_version += 1
    db.flush()
    with _staff_access_audit_write(db):
        log_audit_event(
            db,
            event_type=audit_type,
            entity_type="ttl_feedback_platform_access_grant",
            entity_id=str(row.grant_id),
            actor_id=str(reviewer_user_id),
            provenance_scope="PLATFORM",
            old_state={"grant_status": "PENDING"},
            new_state={
                "user_id": row.user_id,
                "capability_code": row.capability_code,
                "grant_status": row.grant_status,
                "approved_by_user_id": row.approved_by_user_id,
                "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            },
            metadata={"decision_reason": normalized_reason, "review_mode": review_mode},
            commit=False,
        )
    db.commit()
    db.refresh(row)
    return _grant_payload(row, now=now)


def revoke_staff_access(
    db: Session,
    *,
    reviewer_user_id: int,
    grant_id: Any,
    revocation_reason: str,
) -> dict[str, Any]:
    """Revoke an active grant. Bootstrap reviewers cannot perform revocations."""
    _require_verified_user(db, reviewer_user_id)
    require_active_platform_feedback_grant(
        db, user_id=reviewer_user_id, capability_code="feedback.access.manage"
    )
    reason = str(revocation_reason or "").strip()
    if not 10 <= len(reason) <= 1000:
        raise ValueError("TTL_STAFF_ACCESS_REVOCATION_REASON_INVALID")

    row = (
        db.query(FeedbackPlatformAccessGrantV1)
        .filter(FeedbackPlatformAccessGrantV1.grant_id == grant_id)
        .with_for_update()
        .first()
    )
    if row is None:
        raise FeedbackNotFound("TTL_STAFF_ACCESS_GRANT_NOT_FOUND")
    now = _utcnow()
    if not _active(row, now):
        raise FeedbackConflict("TTL_STAFF_ACCESS_GRANT_NOT_ACTIVE")
    if row.user_id == reviewer_user_id or row.requested_by_user_id == reviewer_user_id:
        raise FeedbackAccessDenied("TTL_STAFF_ACCESS_SELF_REVOCATION_FORBIDDEN")

    row.grant_status = "REVOKED"
    row.revoked_at = now
    row.revoked_by_user_id = reviewer_user_id
    row.revocation_reason = reason
    row.row_version += 1
    db.flush()
    with _staff_access_audit_write(db):
        log_audit_event(
            db,
            event_type="TTL_STAFF_ACCESS_REVOKED",
            entity_type="ttl_feedback_platform_access_grant",
            entity_id=str(row.grant_id),
            actor_id=str(reviewer_user_id),
            provenance_scope="PLATFORM",
            old_state={"grant_status": "ACTIVE"},
            new_state={
                "user_id": row.user_id,
                "capability_code": row.capability_code,
                "grant_status": "REVOKED",
                "revoked_by_user_id": reviewer_user_id,
            },
            metadata={"revocation_reason": reason},
            commit=False,
        )
    db.commit()
    db.refresh(row)
    return _grant_payload(row, now=now)
