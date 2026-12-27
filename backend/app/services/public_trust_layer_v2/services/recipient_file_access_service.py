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


class PTLFileAccessError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _event(db: Session, *, workspace_id: int, request_id: UUID, event_type: str,
           actor_user_id: int | None, grant_id: UUID | None = None,
           payload: dict[str, Any] | None = None) -> None:
    previous = (db.query(PTLArtifactAccessEventV2)
        .filter_by(workspace_id=workspace_id, request_id=request_id)
        .order_by(PTLArtifactAccessEventV2.event_sequence.desc()).with_for_update().first())
    sequence = int(previous.event_sequence) + 1 if previous else 1
    previous_hash = previous.event_sha256 if previous else None
    event_id, created_at = uuid4(), _now()
    document = {"event_id": str(event_id), "workspace_id": workspace_id,
                "request_id": str(request_id), "grant_id": str(grant_id) if grant_id else None,
                "event_sequence": sequence, "event_type": event_type,
                "actor_user_id": actor_user_id, "event_payload": payload or {},
                "previous_event_sha256": previous_hash, "created_at": created_at.isoformat()}
    digest = hashlib.sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    db.add(PTLArtifactAccessEventV2(
        event_id=event_id, workspace_id=workspace_id, request_id=request_id, grant_id=grant_id,
        event_sequence=sequence, event_type=event_type, actor_user_id=actor_user_id,
        event_payload=payload or {}, previous_event_sha256=previous_hash,
        event_sha256=digest, created_at=created_at,
    ))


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
        db.commit()
        result = {"request_id": str(request_id), "request_status": decision}
        if token:
            result.update({"recipient_file_token": token, "token_expires_in_seconds": 900,
                           "delivery_notice": "Transmit this token to the verified recipient through an approved out-of-band channel. It is shown only once."})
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
        grant = (db.query(PTLArtifactAccessGrantV2).filter_by(
            workspace_id=workspace_id, grant_id=grant_id
        ).with_for_update().first())
        if grant is None:
            raise PTLFileAccessError("File access grant was not found.")
        if grant.consumed_at or grant.revoked_at:
            raise PTLFileAccessError("File access grant is already consumed or revoked.")
        grant.revoked_at = _now()
        _event(db, workspace_id=workspace_id, request_id=grant.request_id,
               event_type="GRANT_REVOKED", actor_user_id=actor_user_id,
               grant_id=grant_id, payload={"reason": reason})
        db.commit()
        return {"grant_id": str(grant_id), "revoked": True}
    except Exception:
        db.rollback()
        raise


def consume_file_access_token(db: Session, *, token: str) -> dict[str, Any] | None:
    raw = str(token or "").strip()
    if len(raw) < 40 or len(raw) > 256:
        return None
    digest = hashlib.sha256(raw.encode()).hexdigest()
    try:
        # The conditional UPDATE is the single-use serialization point. A
        # concurrent replay can never also receive a row.
        row = db.execute(text("""
            UPDATE public.ttl_ptl_artifact_access_grants_v2 g
               SET consumed_at = clock_timestamp()
              FROM public.ttl_ptl_artifact_access_requests_v2 r,
                   public.ttl_ptl_workspace_recipient_registrations_v2 rr
             WHERE g.request_id=r.request_id AND g.workspace_id=r.workspace_id
               AND rr.registration_id=r.recipient_registration_id AND rr.workspace_id=r.workspace_id
               AND g.token_sha256=:token_sha256
               AND g.consumed_at IS NULL AND g.revoked_at IS NULL
               AND g.expires_at > statement_timestamp()
               AND r.request_status='APPROVED'
               AND rr.lifecycle_state='VERIFIED' AND rr.suspended_at IS NULL AND rr.revoked_at IS NULL
               AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
            RETURNING g.workspace_id, g.request_id, g.grant_id, r.artifact_id,
                      r.artifact_version, r.artifact_type, r.recipient_registration_id
        """), {"token_sha256": digest}).mappings().first()
        if row is None:
            db.rollback()
            return None
        _event(db, workspace_id=int(row["workspace_id"]), request_id=row["request_id"],
               event_type="DOWNLOAD_CONSUMED", actor_user_id=None, grant_id=row["grant_id"])
        db.commit()
        return dict(row)
    except Exception:
        db.rollback()
        raise
