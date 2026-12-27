"""Recipient-specific, one-time PTL private artifact file access."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.ptl_recipient_file_access_v2 import (
    PTLArtifactAccessEventV2, PTLArtifactAccessGrantV2, PTLArtifactAccessRequestV2,
)
from app.models.ptl_recipient_registry_v2 import PTLWorkspaceRecipientRegistrationV2
from app.models.public_trust_layer_v2 import PTLArtifactV2
from app.services.public_trust_layer_v2.services.publication_governance_service import normalize_recipient_reference


class PTLFileAccessError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _event(db: Session, *, workspace_id: int, request_id: UUID, event_type: str,
           actor_user_id: int | None, grant_id: UUID | None = None,
           payload: dict[str, Any] | None = None) -> None:
    """Append event; PostgreSQL trigger assigns sequence and canonical hash."""
    db.add(PTLArtifactAccessEventV2(
        event_id=uuid4(), workspace_id=workspace_id, request_id=request_id,
        grant_id=grant_id, event_sequence=1, event_type=event_type,
        actor_user_id=actor_user_id, event_payload=payload or {},
        previous_event_sha256=None, event_sha256="0" * 64,
    ))
    db.flush()


def create_file_access_request(db: Session, *, workspace_id: int, artifact_id: UUID,
                               artifact_version: int, registration_id: UUID,
                               requester_user_id: int, purpose: str) -> dict[str, Any]:
    purpose = str(purpose or "").strip()
    if not purpose or len(purpose) > 1000:
        raise PTLFileAccessError("A request purpose of 1–1,000 characters is required.")
    try:
        artifact = (db.query(PTLArtifactV2).filter_by(
            workspace_id=workspace_id, artifact_id=artifact_id, artifact_version=artifact_version
        ).with_for_update().first())
        if artifact is None:
            raise PTLFileAccessError("Exact artifact version was not found in this workspace.")
        if artifact.artifact_type not in {"ALLOCATOR_DUE_DILIGENCE_REPORT", "EVIDENCE_BUNDLE"}:
            raise PTLFileAccessError("Only eligible report PDFs and Evidence Bundles can be requested.")
        registration = (db.query(PTLWorkspaceRecipientRegistrationV2).filter_by(
            workspace_id=workspace_id, registration_id=registration_id
        ).with_for_update().first())
        if registration is None or registration.lifecycle_state != "VERIFIED" or registration.suspended_at or registration.revoked_at:
            raise PTLFileAccessError("Recipient registration must be currently verified and active.")
        if registration.identity_assurance_level not in {"DOCUMENTED", "REGISTRY_CONFIRMED"}:
            raise PTLFileAccessError("Recipient identity assurance is insufficient.")
        row = PTLArtifactAccessRequestV2(
            request_id=uuid4(), workspace_id=workspace_id, artifact_id=artifact_id,
            artifact_version=artifact_version, artifact_type=artifact.artifact_type,
            recipient_registration_id=registration_id, requester_user_id=requester_user_id,
            request_status="PENDING_APPROVAL", purpose=purpose,
        )
        db.add(row)
        db.flush()
        _event(db, workspace_id=workspace_id, request_id=row.request_id,
               event_type="REQUESTED", actor_user_id=requester_user_id)
        db.commit()
        return {"request_id": str(row.request_id), "request_status": row.request_status,
                "artifact_id": str(artifact_id), "artifact_version": artifact_version}
    except Exception:
        db.rollback()
        raise


def decide_file_access_request(db: Session, *, workspace_id: int, request_id: UUID,
                               approver_user_id: int, decision: str, reason: str) -> dict[str, Any]:
    decision, reason = str(decision).upper(), str(reason or "").strip()
    if decision not in {"APPROVED", "REJECTED"} or not reason or len(reason) > 2000:
        raise PTLFileAccessError("A valid approval decision and reason are required.")
    try:
        row = (db.query(PTLArtifactAccessRequestV2).filter_by(
            workspace_id=workspace_id, request_id=request_id
        ).with_for_update().first())
        if row is None:
            raise PTLFileAccessError("File access request was not found.")
        if row.request_status != "PENDING_APPROVAL":
            raise PTLFileAccessError("Request is no longer pending approval.")
        if row.requester_user_id == approver_user_id:
            raise PTLFileAccessError("The requester cannot approve their own file-access request.")
        registration = (db.query(PTLWorkspaceRecipientRegistrationV2).filter_by(
            workspace_id=workspace_id, registration_id=row.recipient_registration_id
        ).with_for_update().first())
        if registration is None or registration.lifecycle_state != "VERIFIED" or registration.suspended_at or registration.revoked_at:
            raise PTLFileAccessError("Recipient registration is no longer verified and active.")
        row.request_status, row.approver_user_id = decision, approver_user_id
        row.decision_reason, row.decided_at = reason, _now()
        _event(db, workspace_id=workspace_id, request_id=request_id,
               event_type=decision, actor_user_id=approver_user_id, payload={"reason": reason})
        token = None
        if decision == "APPROVED":
            token = secrets.token_urlsafe(48)
            digest = hashlib.sha256(token.encode()).hexdigest()
            expires = _now() + timedelta(minutes=15)
            grant = PTLArtifactAccessGrantV2(
                grant_id=uuid4(), workspace_id=workspace_id, request_id=request_id,
                token_sha256=digest, expires_at=expires,
            )
            db.add(grant)
            db.flush()
            _event(db, workspace_id=workspace_id, request_id=request_id,
                   event_type="GRANT_ISSUED", actor_user_id=approver_user_id,
                   grant_id=grant.grant_id, payload={"expires_at": expires.isoformat()})
        grant_id = grant.grant_id if decision == "APPROVED" else None
        db.commit()
        result = {"request_id": str(request_id), "request_status": decision}
        if token:
            result.update({"grant_id": str(grant_id), "recipient_file_token": token,
                           "token_expires_in_seconds": 900,
                           "delivery_notice": "Transmit this token and the registered PTLR recipient reference through an approved out-of-band channel. It is shown only once."})
        return result
    except Exception:
        db.rollback()
        raise


def revoke_file_access_grant(db: Session, *, workspace_id: int, grant_id: UUID,
                             actor_user_id: int, reason: str) -> dict[str, Any]:
    reason = str(reason or "").strip()
    if not reason or len(reason) > 2000:
        raise PTLFileAccessError("A revocation reason is required.")
    try:
        # The database function locks the request before the grant, updates
        # only an unused capability, and appends the immutable audit event.
        result = db.execute(
            text("SELECT public.ttl_ptl_revoke_recipient_file_grant_v2(:workspace_id,:grant_id,:actor_user_id,:reason)"),
            {"workspace_id": workspace_id, "grant_id": str(grant_id),
             "actor_user_id": actor_user_id, "reason": reason},
        ).scalar_one_or_none()
        if result is None:
            raise PTLFileAccessError("File access grant was not found or is already terminal.")
        db.commit()
        return {"grant_id": str(grant_id), "revoked": True}
    except Exception:
        db.rollback()
        raise


def consume_file_access_token(
    db: Session, *, token: str, recipient_reference: str
) -> dict[str, Any] | None:
    raw = str(token or "").strip()
    if len(raw) < 40 or len(raw) > 256:
        return None
    try:
        normalized_reference = normalize_recipient_reference(
            recipient_reference, audience_class="ALLOCATOR"
        )
    except Exception:
        return None
    token_digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    reference_digest = hashlib.sha256(normalized_reference.encode("utf-8")).hexdigest()
    try:
        value = db.execute(
            text("SELECT public.ttl_ptl_consume_recipient_file_grant_v2(:token_sha256,:recipient_reference_sha256)"),
            {"token_sha256": token_digest, "recipient_reference_sha256": reference_digest},
        ).scalar_one_or_none()
        if value is None:
            db.rollback()
            return None
        row = value if isinstance(value, dict) else json.loads(value)
        if not isinstance(row, dict):
            db.rollback()
            return None
        # Deliberately leave this transaction open. The caller must establish
        # workspace RLS scope, read and hash-check the exact file, then commit.
        return row
    except Exception:
        db.rollback()
        raise
