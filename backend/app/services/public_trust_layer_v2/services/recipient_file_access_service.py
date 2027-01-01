"""Recipient-specific, one-time PTL private artifact file access."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.ptl_recipient_file_access_v2 import (
    PTLArtifactAccessEventV2, PTLArtifactAccessGrantV2, PTLArtifactAccessRequestV2,
)
from app.models.ptl_recipient_registry_v2 import (
    PTLRecipientEntityV2,
    PTLWorkspaceRecipientEventV2,
    PTLWorkspaceRecipientRegistrationV2,
)
from app.models.public_trust_layer_v2 import PTLArtifactV2
from app.services.public_trust_layer_v2.services.publication_governance_service import normalize_recipient_reference
from app.services.workspace_settings_v2.public_trust_preferences import require_workspace_public_trust_preference
from app.services.artifact_integrity_v2.verification import (
    ArtifactIntegrityVerificationError,
    verify_registered_artifact,
)
from app.services.public_report_verification_v2.report_publication_approval import (
    PTLReportReviewConflict,
    PTLReportReviewNotFound,
    _load_review,
    _status_from_events,
)


logger = logging.getLogger(__name__)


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
    require_workspace_public_trust_preference(db, workspace_id=workspace_id, preference="registered_recipient_file_distribution")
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
            raise PTLFileAccessError("Only eligible due-diligence reports and Evidence Bundles can be requested.")
        if (
            artifact.intended_audience != "ALLOCATOR"
            or artifact.purpose_code != "ALLOCATOR_DUE_DILIGENCE"
            or artifact.classification not in {"CONFIDENTIAL", "RESTRICTED"}
            or artifact.publication_authorized is not False
            or artifact.external_access_enabled is not False
            or artifact.artifact_status != "GENERATED_INTERNAL_PREVIEW"
            or artifact.integrity_artifact_id is None
            or not re.fullmatch(r"[0-9a-f]{64}", str(artifact.integrity_manifest_sha256 or "").lower())
        ):
            raise PTLFileAccessError("The exact artifact version is not allocator-scoped or AIV2-linked.")
        if artifact.artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT" and (artifact.media_type != "application/pdf" or not str(artifact.file_name or "").lower().endswith(".pdf")):
            raise PTLFileAccessError("The requested due-diligence report is not a PDF artifact.")
        if artifact.artifact_type == "EVIDENCE_BUNDLE":
            metadata = artifact.artifact_metadata_json if isinstance(artifact.artifact_metadata_json, dict) else {}
            if metadata.get("recipient_access_ready") is not True:
                raise PTLFileAccessError("This Evidence Bundle was not generated as an allocator recipient-ready package.")
            if artifact.media_type != "application/zip" or not str(artifact.file_name or "").lower().endswith(".zip"):
                raise PTLFileAccessError("The requested Evidence Bundle is not a ZIP package.")
        registration = (db.query(PTLWorkspaceRecipientRegistrationV2).filter_by(
            workspace_id=workspace_id, registration_id=registration_id
        ).with_for_update().first())
        if registration is None or registration.lifecycle_state != "VERIFIED" or registration.suspended_at or registration.revoked_at:
            raise PTLFileAccessError("Recipient registration must be currently verified and active.")
        if registration.audience_class != "ALLOCATOR":
            raise PTLFileAccessError("File access requests require an ALLOCATOR recipient registration.")
        if (
            registration.identity_assurance_level not in {"DOCUMENTED", "REGISTRY_CONFIRMED"}
            or registration.verified_by_user_id is None
            or registration.verified_by_user_id == registration.created_by_user_id
            or registration.verified_at is None
            or not registration.evidence_source_type
            or not registration.evidence_reference
            or not re.fullmatch(r"[0-9a-f]{64}", str(registration.evidence_sha256 or "").lower())
        ):
            raise PTLFileAccessError("Recipient identity assurance evidence is insufficient.")
        entity = db.query(PTLRecipientEntityV2).filter(
            PTLRecipientEntityV2.recipient_entity_id == registration.recipient_entity_id
        ).first()
        if entity is None:
            raise PTLFileAccessError("Canonical recipient identity was not found.")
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



def list_file_access_requests(
    db: Session, *, workspace_id: int, request_status: str | None = None, limit: int = 100
) -> dict[str, Any]:
    status = str(request_status or "").strip().upper() or None
    if status is not None and status not in {"PENDING_APPROVAL", "APPROVED", "REJECTED", "CANCELLED", "DIRECT_AUTHORIZED"}:
        raise PTLFileAccessError("Unsupported file-access request status.")
    bounded_limit = max(1, min(int(limit), 200))
    query = (
        db.query(PTLArtifactAccessRequestV2, PTLWorkspaceRecipientRegistrationV2,
                 PTLRecipientEntityV2, PTLArtifactV2)
        .join(
            PTLWorkspaceRecipientRegistrationV2,
            (PTLWorkspaceRecipientRegistrationV2.workspace_id == PTLArtifactAccessRequestV2.workspace_id)
            & (PTLWorkspaceRecipientRegistrationV2.registration_id == PTLArtifactAccessRequestV2.recipient_registration_id),
        )
        .join(
            PTLRecipientEntityV2,
            PTLRecipientEntityV2.recipient_entity_id == PTLWorkspaceRecipientRegistrationV2.recipient_entity_id,
        )
        .join(
            PTLArtifactV2,
            (PTLArtifactV2.workspace_id == PTLArtifactAccessRequestV2.workspace_id)
            & (PTLArtifactV2.artifact_id == PTLArtifactAccessRequestV2.artifact_id)
            & (PTLArtifactV2.artifact_version == PTLArtifactAccessRequestV2.artifact_version),
        )
        .filter(PTLArtifactAccessRequestV2.workspace_id == workspace_id)
    )
    if status:
        query = query.filter(PTLArtifactAccessRequestV2.request_status == status)
    rows = query.order_by(PTLArtifactAccessRequestV2.created_at.desc()).limit(bounded_limit).all()
    request_ids = [req.request_id for req, _registration, _entity, _artifact in rows]
    for request_id in request_ids:
        chain_valid = db.execute(
            text("SELECT public.ttl_ptl_verify_recipient_file_access_event_chain_v2(:workspace_id,:request_id)"),
            {"workspace_id": workspace_id, "request_id": str(request_id)},
        ).scalar_one()
        if chain_valid is not True:
            raise PTLFileAccessError("Recipient file-access audit-chain verification failed.")
    event_rows = (
        db.query(PTLArtifactAccessEventV2)
        .filter(
            PTLArtifactAccessEventV2.workspace_id == workspace_id,
            PTLArtifactAccessEventV2.request_id.in_(request_ids),
        )
        .order_by(
            PTLArtifactAccessEventV2.request_id,
            PTLArtifactAccessEventV2.event_sequence,
        )
        .all()
    ) if request_ids else []
    events_by_request: dict[UUID, list[dict[str, Any]]] = {}
    for event in event_rows:
        events_by_request.setdefault(event.request_id, []).append({
            "event_id": str(event.event_id),
            "event_sequence": int(event.event_sequence),
            "event_type": event.event_type,
            "actor_user_id": int(event.actor_user_id) if event.actor_user_id is not None else None,
            "grant_id": str(event.grant_id) if event.grant_id else None,
            "event_payload": event.event_payload or {},
            "previous_event_sha256": event.previous_event_sha256,
            "event_sha256": event.event_sha256,
            "created_at": event.created_at.isoformat() if event.created_at else None,
        })
    items = []
    for req, registration, entity, artifact in rows:
        safe_grant = db.execute(
            text("SELECT public.ttl_ptl_get_recipient_file_grant_status_v2(:workspace_id,:request_id)"),
            {"workspace_id": workspace_id, "request_id": str(req.request_id)},
        ).scalar_one_or_none()
        if isinstance(safe_grant, str):
            safe_grant = json.loads(safe_grant)
        if not isinstance(safe_grant, dict):
            safe_grant = None
        items.append({
            "request_id": str(req.request_id),
            "workspace_id": int(req.workspace_id),
            "artifact_id": str(req.artifact_id),
            "artifact_version": int(req.artifact_version),
            "artifact_type": req.artifact_type,
            "artifact_title": artifact.title,
            "classification": artifact.classification,
            "publication_review_id": str(req.publication_review_id) if req.publication_review_id else None,
            "publication_review": ({"review_id": str(req.publication_review_id)} if req.publication_review_id else None),
            "recipient_registration_id": str(registration.registration_id),
            "recipient_reference": entity.recipient_reference,
            "recipient_legal_name": entity.legal_name,
            "recipient_audience_class": registration.audience_class,
            "recipient_lifecycle_state": registration.lifecycle_state,
            "requester_user_id": int(req.requester_user_id),
            "request_status": req.request_status,
            "purpose": req.purpose,
            "approver_user_id": int(req.approver_user_id) if req.approver_user_id is not None else None,
            "decision_reason": req.decision_reason,
            "decided_at": req.decided_at.isoformat() if req.decided_at else None,
            "created_at": req.created_at.isoformat() if req.created_at else None,
            "grant": None if safe_grant is None else {
                "grant_id": str(safe_grant["grant_id"]),
                "expires_at": str(safe_grant["expires_at"]),
                "consumed": bool(safe_grant["consumed"]),
                "revoked": bool(safe_grant["revoked"]),
            },
            "audit_events": events_by_request.get(req.request_id, []),
        })
    return {"items": items, "count": len(items), "workspace_id": int(workspace_id)}



def decide_file_access_request(db: Session, *, workspace_id: int, request_id: UUID,
                               approver_user_id: int, decision: str, reason: str) -> dict[str, Any]:
    decision, reason = str(decision).upper(), str(reason or "").strip()
    if decision not in {"APPROVED", "REJECTED"} or not reason or len(reason) > 2000:
        raise PTLFileAccessError("A valid approval decision and reason are required.")
    if decision == "APPROVED":
        require_workspace_public_trust_preference(db, workspace_id=workspace_id, preference="registered_recipient_file_distribution")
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
        if (
            registration.audience_class != "ALLOCATOR"
            or registration.identity_assurance_level not in {"DOCUMENTED", "REGISTRY_CONFIRMED"}
            or registration.verified_by_user_id is None
            or registration.verified_by_user_id == registration.created_by_user_id
            or registration.verified_at is None
            or not registration.evidence_source_type
            or not registration.evidence_reference
            or not re.fullmatch(r"[0-9a-f]{64}", str(registration.evidence_sha256 or "").lower())
        ):
            raise PTLFileAccessError("Recipient is no longer eligible for allocator file access.")
        entity = db.query(PTLRecipientEntityV2).filter(PTLRecipientEntityV2.recipient_entity_id == registration.recipient_entity_id).first()
        if entity is None:
            raise PTLFileAccessError("Canonical recipient identity was not found.")
        row.request_status, row.approver_user_id = decision, approver_user_id
        row.decision_reason, row.decided_at = reason, _now()
        # Flush the decision before event/grant insert triggers inspect request state.
        db.flush()
        _event(db, workspace_id=workspace_id, request_id=request_id,
               event_type=decision, actor_user_id=approver_user_id, payload={"reason": reason})
        token = None
        if decision == "APPROVED":
            token = secrets.token_urlsafe(48)
            digest = hashlib.sha256(token.encode()).hexdigest()
            expires = _now() + timedelta(minutes=14)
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
                           "recipient_reference": entity.recipient_reference,
                           "token_expires_in_seconds": 840,
                           "delivery_notice": "Transmit this token and exact recipient reference through an approved out-of-band channel. The token is shown only once."})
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
        if result is not True and str(result).lower() not in {"true", "1"}:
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
    try:
        # The database hashes both raw values inside SECURITY DEFINER code.
        # The runtime role never submits a stored token hash as a bearer.
        value = db.execute(
            text("SELECT public.ttl_ptl_consume_recipient_file_grant_v2(:recipient_file_token,:recipient_reference)"),
            {"recipient_file_token": raw, "recipient_reference": normalized_reference},
        ).scalar_one_or_none()
        if value is None:
            db.rollback()
            return None
        row = value if isinstance(value, dict) else json.loads(value)
        if not isinstance(row, dict):
            db.rollback()
            return None
        denial_code = row.get("_ptl_denial_code")
        if denial_code:
            # Internal, non-sensitive reason only. Never log the token or its digest.
            logger.warning("PTL recipient redemption rejected: reason=%s", str(denial_code))
            db.rollback()
            return None
        # Deliberately leave this transaction open. The caller must establish
        # workspace RLS scope, read and hash-check the exact file, then commit.
        return row
    except Exception:
        db.rollback()
        raise

_PRIVATE_REPORT_DISTRIBUTION_ELIGIBILITY_SQL = text("""
SELECT
    r.review_id,
    r.public_report_id,
    r.ptl_artifact_id,
    r.ptl_artifact_version,
    r.source_classification,
    r.integrity_artifact_id,
    r.integrity_artifact_version,
    r.integrity_manifest_sha256,
    a.artifact_type,
    a.title,
    a.classification,
    a.file_name,
    a.media_type,
    a.content_sha256,
    a.byte_length
FROM public.ttl_ptl_report_publication_reviews_v2 r
JOIN public.ttl_ptl_report_publication_review_events_v2 e1
  ON e1.workspace_id=r.workspace_id AND e1.review_id=r.review_id AND e1.event_sequence=1
JOIN public.ttl_ptl_report_publication_review_events_v2 e2
  ON e2.workspace_id=r.workspace_id AND e2.review_id=r.review_id AND e2.event_sequence=2
JOIN public.ttl_ptl_report_publication_review_events_v2 e3
  ON e3.workspace_id=r.workspace_id AND e3.review_id=r.review_id AND e3.event_sequence=3
JOIN public.ttl_ptl_artifacts_v2 a
  ON a.workspace_id=r.workspace_id
 AND a.artifact_id=r.ptl_artifact_id
 AND a.artifact_version=r.ptl_artifact_version
WHERE r.workspace_id=:workspace_id
  AND r.source_type='ALLOCATOR_DUE_DILIGENCE_REPORT'
  AND r.report_type='ALLOCATOR_DUE_DILIGENCE_REPORT'
  AND r.ptl_artifact_id IS NOT NULL
  AND r.ptl_artifact_version IS NOT NULL
  AND r.source_classification=a.classification
  AND r.integrity_artifact_id=a.integrity_artifact_id
  AND r.integrity_artifact_version=a.integrity_artifact_version
  AND r.integrity_manifest_sha256=a.integrity_manifest_sha256
  AND e1.event_type='SUBMITTED'
  AND e1.actor_user_id=r.submitted_by_user_id
  AND e2.event_type='DECISION_RECORDED'
  AND e2.approval_stage='DISCLOSURE_REVIEW'
  AND e2.decision='APPROVED'
  AND e3.event_type='DECISION_RECORDED'
  AND e3.approval_stage='PUBLICATION_AUTHORIZATION'
  AND e3.decision='APPROVED'
  AND e2.actor_user_id<>r.submitted_by_user_id
  AND e3.actor_user_id<>r.submitted_by_user_id
  AND e3.actor_user_id<>e2.actor_user_id
  AND (
      SELECT count(*)
      FROM public.ttl_ptl_report_publication_review_events_v2 ev
      WHERE ev.workspace_id=r.workspace_id AND ev.review_id=r.review_id
  )=3
  AND EXISTS (
      SELECT 1
      FROM public.ttl_public_report_registry_events_v2 p
      WHERE p.workspace_id=r.workspace_id
        AND p.report_id=r.public_report_id
        AND p.event_type='PUBLISHED'
  )
  AND NOT EXISTS (
      SELECT 1
      FROM public.ttl_public_report_registry_events_v2 p
      WHERE p.workspace_id=r.workspace_id
        AND p.report_id=r.public_report_id
        AND p.event_type='REVOKED'
  )
  AND a.artifact_type='ALLOCATOR_DUE_DILIGENCE_REPORT'
  AND a.intended_audience='ALLOCATOR'
  AND a.purpose_code='ALLOCATOR_DUE_DILIGENCE'
  AND a.classification IN ('CONFIDENTIAL','RESTRICTED')
  AND a.artifact_status='GENERATED_INTERNAL_PREVIEW'
  AND a.publication_authorized IS FALSE
  AND a.external_access_enabled IS FALSE
  AND a.media_type='application/pdf'
  AND lower(a.file_name) LIKE '%.pdf'
  AND a.integrity_artifact_id IS NOT NULL
  AND a.integrity_manifest_sha256 ~ '^[0-9a-f]{64}$'
ORDER BY a.title, r.ptl_artifact_version DESC
""")


def _verified_published_report_rows(
    db: Session,
    *,
    integrity_session: Session,
    workspace_id: int,
) -> list[dict[str, Any]]:
    """Return exact allocator PDF versions whose publication ledger and AIV2 proof are valid."""
    rows = db.execute(
        _PRIVATE_REPORT_DISTRIBUTION_ELIGIBILITY_SQL,
        {"workspace_id": int(workspace_id)},
    ).mappings().all()

    eligible: list[dict[str, Any]] = []
    for row in rows:
        try:
            review_ledger, review_events = _load_review(
                db,
                workspace_id=int(workspace_id),
                review_id=UUID(str(row["review_id"])),
            )
        except (PTLReportReviewConflict, PTLReportReviewNotFound):
            continue

        if (
            len(review_events) != 3
            or _status_from_events(review_events) != "APPROVED_FOR_PUBLICATION"
            or str(review_ledger["public_report_id"]) != str(row["public_report_id"])
            or str(review_ledger["source_type"]) != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            or str(review_ledger["report_type"]) != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            or str(review_ledger["ptl_artifact_id"]) != str(row["ptl_artifact_id"])
            or int(review_ledger["ptl_artifact_version"]) != int(row["ptl_artifact_version"])
            or str(review_ledger["source_classification"]) != str(row["source_classification"])
            or str(review_ledger["integrity_artifact_id"]) != str(row["integrity_artifact_id"])
            or int(review_ledger["integrity_artifact_version"]) != int(row["integrity_artifact_version"])
            or str(review_ledger["integrity_manifest_sha256"]).lower()
                != str(row["integrity_manifest_sha256"]).lower()
        ):
            continue

        try:
            proof = verify_registered_artifact(
                integrity_session,
                workspace_id=int(workspace_id),
                artifact_id=str(row["integrity_artifact_id"]),
                artifact_version=int(row["integrity_artifact_version"]),
                expected_manifest_sha256=str(row["integrity_manifest_sha256"]).lower(),
                expected_fields={
                    "artifact_version": int(row["integrity_artifact_version"]),
                    "producer_domain": "PUBLIC_TRUST_LAYER",
                    "producer_kind": "ALLOCATOR_DUE_DILIGENCE_REPORT",
                    "producer_artifact_ref": str(row["ptl_artifact_id"]),
                    "producer_version": "PTL_ARTIFACT_SERVICE/1.0.0",
                    "artifact_role": "PTL_INTERNAL_ARTIFACT",
                    "classification": str(row["classification"]).upper(),
                    "file_name": str(row["file_name"]),
                    "media_type": str(row["media_type"]).lower(),
                    "byte_length": int(row["byte_length"]),
                    "content_sha256": str(row["content_sha256"]).lower(),
                },
            )
        except ArtifactIntegrityVerificationError:
            continue

        if (
            proof.get("verification_status") != "VERIFIED"
            or proof.get("signature_valid") is not True
            or proof.get("signing_key_trusted_at_issuance") is not True
            or str(proof.get("manifest_sha256") or "").lower()
                != str(row["integrity_manifest_sha256"]).lower()
            or str(proof.get("content_sha256") or "").lower()
                != str(row["content_sha256"]).lower()
            or int(proof.get("byte_length") or -1) != int(row["byte_length"])
        ):
            continue

        eligible.append({
            "publication_review_id": str(row["review_id"]),
            "public_report_id": str(row["public_report_id"]),
            "publication_review": {
                "review_id": str(row["review_id"]),
                "disclosure_review_status": "APPROVED",
                "publication_authorization_status": "APPROVED",
                "publication_status": "PUBLISHED",
            },
            "artifact": {
                "artifact_id": str(row["ptl_artifact_id"]),
                "artifact_version": int(row["ptl_artifact_version"]),
                "artifact_type": str(row["artifact_type"]),
                "title": str(row["title"]),
                "classification": str(row["classification"]),
                "file_name": str(row["file_name"]),
                "media_type": str(row["media_type"]),
            },
            "aiv2": {
                "verification_status": "VERIFIED",
                "manifest_sha256": str(proof["manifest_sha256"]),
                "content_sha256": str(proof["content_sha256"]),
                "byte_length": int(proof["byte_length"]),
                "signing_key_trusted_at_issuance": True,
            },
        })

    return eligible


def list_private_report_distribution_eligible_reports(
    db: Session,
    *,
    integrity_session: Session,
    workspace_id: int,
) -> dict[str, Any]:
    reports = _verified_published_report_rows(
        db,
        integrity_session=integrity_session,
        workspace_id=workspace_id,
    )
    return {
        "workspace_id": int(workspace_id),
        "items": reports,
        "count": len(reports),
    }


def list_private_report_distribution_grants(
    db: Session,
    *,
    workspace_id: int,
    limit: int = 200,
) -> dict[str, Any]:
    return list_file_access_requests(
        db,
        workspace_id=workspace_id,
        request_status="DIRECT_AUTHORIZED",
        limit=limit,
    )


def _has_valid_approver_attestation(db: Session, registration: PTLWorkspaceRecipientRegistrationV2) -> bool:
    """Require the exact append-only maker-checker attestation for this registration state."""
    if (
        registration.identity_assurance_level != "APPROVER_ATTESTED"
        or registration.evidence_source_type != "APPROVER_ATTESTATION"
        or not registration.evidence_reference
        or not re.fullmatch(r"[0-9a-f]{64}", str(registration.evidence_reference).lower())
        or registration.evidence_sha256 != registration.evidence_reference
        or registration.evidence_version != registration.version_number
        or registration.verified_by_user_id is None
        or registration.verified_by_user_id == registration.created_by_user_id
        or registration.verified_at is None
    ):
        return False

    events = (
        db.query(PTLWorkspaceRecipientEventV2)
        .filter(
            PTLWorkspaceRecipientEventV2.workspace_id == registration.workspace_id,
            PTLWorkspaceRecipientEventV2.registration_id == registration.registration_id,
        )
        .order_by(PTLWorkspaceRecipientEventV2.event_sequence)
        .all()
    )
    from app.services.public_trust_layer_v2.services.recipient_registry_service import (
        _verify_registration_event_chain,
    )

    if not events or not _verify_registration_event_chain(events):
        return False
    return any(
        event.event_type == "GRANT_ATTESTED"
        and event.new_state == "VERIFIED"
        and event.actor_user_id == registration.verified_by_user_id
        and event.evidence_source_type == "APPROVER_ATTESTATION"
        and event.evidence_reference == registration.evidence_reference
        and event.evidence_version == registration.version_number
        and event.evidence_sha256 == registration.evidence_sha256
        for event in events
    )


def _is_verified_active_allocator(db: Session, registration: PTLWorkspaceRecipientRegistrationV2 | None) -> bool:
    if (
        registration is None
        or registration.lifecycle_state != "VERIFIED"
        or registration.suspended_at is not None
        or registration.revoked_at is not None
        or registration.audience_class != "ALLOCATOR"
        or registration.verified_by_user_id is None
        or registration.verified_by_user_id == registration.created_by_user_id
        or registration.verified_at is None
    ):
        return False

    if registration.identity_assurance_level in {"DOCUMENTED", "REGISTRY_CONFIRMED"}:
        return (
            registration.evidence_source_type == "EVIDENCE_REGISTRY"
            and bool(registration.evidence_reference)
            and bool(re.fullmatch(r"[0-9a-f]{64}", str(registration.evidence_sha256 or "").lower()))
        )
    if registration.identity_assurance_level == "APPROVER_ATTESTED":
        return _has_valid_approver_attestation(db, registration)
    return False


def issue_private_report_distribution_grant(
    db: Session,
    *,
    integrity_session: Session,
    workspace_id: int,
    review_id: UUID,
    registration_id: UUID,
    issuer_user_id: int,
    purpose: str,
    validity_minutes: int = 14,
) -> dict[str, Any]:
    require_workspace_public_trust_preference(db, workspace_id=workspace_id, preference="registered_recipient_file_distribution")
    purpose = str(purpose or "").strip()
    if not purpose or len(purpose) > 1000:
        raise PTLFileAccessError("A distribution purpose of 1–1,000 characters is required.")
    if isinstance(validity_minutes, bool) or not 1 <= int(validity_minutes) <= 60:
        raise PTLFileAccessError("Grant validity must be between 1 and 60 minutes.")

    try:
        reports = _verified_published_report_rows(
            db,
            integrity_session=integrity_session,
            workspace_id=workspace_id,
        )
        report = next(
            (item for item in reports if item["publication_review_id"] == str(review_id)),
            None,
        )
        if report is None:
            raise PTLFileAccessError(
                "The exact report is not currently cleared for private distribution."
            )
        artifact = report["artifact"]

        registration = (
            db.query(PTLWorkspaceRecipientRegistrationV2)
            .filter_by(workspace_id=workspace_id, registration_id=registration_id)
            .with_for_update()
            .first()
        )
        if not _is_verified_active_allocator(db, registration):
            raise PTLFileAccessError(
                "Recipient identity is not independently verified and active."
            )

        entity = (
            db.query(PTLRecipientEntityV2)
            .filter(PTLRecipientEntityV2.recipient_entity_id == registration.recipient_entity_id)
            .first()
        )
        if entity is None:
            raise PTLFileAccessError("Canonical recipient identity was not found.")

        request_id = uuid4()
        request = PTLArtifactAccessRequestV2(
            request_id=request_id,
            workspace_id=workspace_id,
            artifact_id=UUID(artifact["artifact_id"]),
            artifact_version=int(artifact["artifact_version"]),
            artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
            recipient_registration_id=registration_id,
            requester_user_id=issuer_user_id,
            request_status="DIRECT_AUTHORIZED",
            purpose=purpose,
            approver_user_id=None,
            decision_reason=None,
            decided_at=None,
            publication_review_id=review_id,
        )
        db.add(request)
        db.flush()
        _event(
            db,
            workspace_id=workspace_id,
            request_id=request_id,
            event_type="DISTRIBUTION_AUTHORIZED",
            actor_user_id=issuer_user_id,
            payload={"publication_review_id": str(review_id), "purpose": purpose},
        )

        raw_token = secrets.token_urlsafe(48)
        expires_at = _now() + timedelta(minutes=int(validity_minutes))
        grant = PTLArtifactAccessGrantV2(
            grant_id=uuid4(),
            workspace_id=workspace_id,
            request_id=request_id,
            token_sha256=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            expires_at=expires_at,
        )
        db.add(grant)
        db.flush()
        _event(
            db,
            workspace_id=workspace_id,
            request_id=request_id,
            event_type="GRANT_ISSUED",
            actor_user_id=issuer_user_id,
            grant_id=grant.grant_id,
            payload={"expires_at": expires_at.isoformat()},
        )
        db.commit()

        return {
            "request_id": str(request_id),
            "request_status": "DIRECT_AUTHORIZED",
            "grant_id": str(grant.grant_id),
            "recipient_file_token": raw_token,
            "recipient_reference": entity.recipient_reference,
            "token_expires_in_seconds": int(validity_minutes) * 60,
            "publication_review": report["publication_review"],
            "artifact": artifact,
            "delivery_notice": (
                "Send the one-time token and registered recipient reference through an "
                "approved out-of-band channel. The token is shown only once."
            ),
        }
    except Exception:
        db.rollback()
        raise


__all__ = [
    "PTLFileAccessError",
    "create_file_access_request",
    "list_file_access_requests",
    "decide_file_access_request",
    "list_private_report_distribution_eligible_reports",
    "list_private_report_distribution_grants",
    "issue_private_report_distribution_grant",
    "revoke_file_access_grant",
    "consume_file_access_token",
]
