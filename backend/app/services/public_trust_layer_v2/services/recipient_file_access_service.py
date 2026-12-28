"""Recipient-specific, one-time PTL private artifact file access."""
from __future__ import annotations

import hashlib
import json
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
from app.models.ptl_recipient_registry_v2 import PTLRecipientEntityV2, PTLWorkspaceRecipientRegistrationV2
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


def issue_published_report_file_grant(
    db: Session,
    *,
    workspace_id: int,
    publication_review_id: UUID,
    registration_id: UUID,
    issuer_user_id: int,
    purpose: str,
    assessment: Any,
    validity_minutes: int = 15,
) -> dict[str, Any]:
    """Issue a one-time private-file grant for an already-published exact report.

    This is distribution authorization, not another report approval. The
    report-review ledger must already contain the three distinct actors and
    the exact report must still be active in the public registry.
    """
    purpose = str(purpose or "").strip()
    if not purpose or len(purpose) > 1000:
        raise PTLFileAccessError("A distribution purpose of 1–1,000 characters is required.")
    if isinstance(validity_minutes, bool) or not isinstance(validity_minutes, int) or not 1 <= validity_minutes <= 15:
        raise PTLFileAccessError("Grant validity must be between 1 and 15 minutes.")

    try:
        from app.services.public_report_verification_v2.report_publication_approval import (
            get_published_report_distribution_binding_v2,
            _validate_workspace_actor,
        )

        binding = get_published_report_distribution_binding_v2(
            db, workspace_id=workspace_id, review_id=publication_review_id,
        )
        _validate_workspace_actor(db, workspace_id=workspace_id, actor_user_id=issuer_user_id)
        if (
            getattr(assessment, "source_type", None) != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            or getattr(assessment, "aiv2_verification_status", None) != "VERIFIED"
            or getattr(assessment, "source_reference", None) != f"PTL_ARTIFACT:{binding['ptl_artifact_id']}"
            or int(getattr(assessment, "source_version", 0)) != int(binding["ptl_artifact_version"])
            or str(getattr(assessment, "manifest_sha256", "")).lower() != str(binding["integrity_manifest_sha256"]).lower()
            or str(getattr(assessment, "artifact_id", "")) != str(binding["integrity_artifact_id"])
            or int(getattr(assessment, "artifact_version", 0)) != int(binding["integrity_artifact_version"])
        ):
            raise PTLFileAccessError("Fresh AIV2 verification does not match the published report binding.")

        artifact_id = UUID(str(binding["ptl_artifact_id"]))
        artifact_version = int(binding["ptl_artifact_version"])
        artifact = (
            db.query(PTLArtifactV2)
            .filter_by(
                workspace_id=workspace_id,
                artifact_id=artifact_id,
                artifact_version=artifact_version,
            )
            .with_for_update()
            .first()
        )
        if artifact is None:
            raise PTLFileAccessError("The exact published report artifact was not found.")
        if (
            binding["report_type"] != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            or binding["source_type"] != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            or artifact.artifact_type != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            or artifact.intended_audience != "ALLOCATOR"
            or artifact.purpose_code != "ALLOCATOR_DUE_DILIGENCE"
            or artifact.classification not in {"CONFIDENTIAL", "RESTRICTED"}
            or artifact.artifact_status != "GENERATED_INTERNAL_PREVIEW"
            or artifact.publication_authorized is not False
            or artifact.external_access_enabled is not False
            or artifact.media_type != "application/pdf"
            or not str(artifact.file_name or "").lower().endswith(".pdf")
            or artifact.integrity_artifact_id is None
            or str(artifact.integrity_artifact_id) != str(binding["integrity_artifact_id"])
            or int(artifact.integrity_artifact_version or 0) != int(binding["integrity_artifact_version"])
            or str(artifact.integrity_manifest_sha256 or "").lower() != str(binding["integrity_manifest_sha256"]).lower()
        ):
            raise PTLFileAccessError(
                "The exact PDF/AIV2 artifact no longer matches the actively published report version."
            )

        registration = (
            db.query(PTLWorkspaceRecipientRegistrationV2)
            .filter_by(workspace_id=workspace_id, registration_id=registration_id)
            .with_for_update()
            .first()
        )
        if registration is None or registration.lifecycle_state != "VERIFIED" or registration.suspended_at or registration.revoked_at:
            raise PTLFileAccessError("Recipient registration must be currently verified and active.")
        if registration.audience_class != "ALLOCATOR":
            raise PTLFileAccessError("Private published-report distribution is restricted to ALLOCATOR recipients.")
        if (
            registration.identity_assurance_level not in {"DOCUMENTED", "REGISTRY_CONFIRMED"}
            or registration.verified_by_user_id is None
            or registration.verified_by_user_id == registration.created_by_user_id
            or registration.verified_at is None
            or registration.evidence_source_type != "EVIDENCE_REGISTRY"
            or not registration.evidence_reference
            or not re.fullmatch(r"[0-9a-f]{64}", str(registration.evidence_sha256 or "").lower())
        ):
            raise PTLFileAccessError("Recipient identity assurance evidence is insufficient.")
        entity = db.query(PTLRecipientEntityV2).filter(
            PTLRecipientEntityV2.recipient_entity_id == registration.recipient_entity_id
        ).first()
        if entity is None:
            raise PTLFileAccessError("Canonical recipient identity was not found.")

        # Do not create overlapping active capabilities for one recipient
        # and exact published report. Reissue is possible after expiry,
        # consumption or explicit revocation.
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:distribution_key,0))"),
            {"distribution_key": f"ptl-distribution:{workspace_id}:{publication_review_id}:{registration_id}"},
        )
        active_existing = (
            db.query(PTLArtifactAccessRequestV2)
            .join(
                PTLArtifactAccessGrantV2,
                (PTLArtifactAccessGrantV2.workspace_id == PTLArtifactAccessRequestV2.workspace_id)
                & (PTLArtifactAccessGrantV2.request_id == PTLArtifactAccessRequestV2.request_id),
            )
            .filter(
                PTLArtifactAccessRequestV2.workspace_id == workspace_id,
                PTLArtifactAccessRequestV2.publication_review_id == publication_review_id,
                PTLArtifactAccessRequestV2.recipient_registration_id == registration_id,
                PTLArtifactAccessRequestV2.request_status == "DIRECT_AUTHORIZED",
                PTLArtifactAccessGrantV2.consumed_at.is_(None),
                PTLArtifactAccessGrantV2.revoked_at.is_(None),
                PTLArtifactAccessGrantV2.expires_at > _now(),
            )
            .first()
        )
        if active_existing is not None:
            raise PTLFileAccessError(
                "This recipient already has an active download authorization for this exact report version."
            )

        request_row = PTLArtifactAccessRequestV2(
            request_id=uuid4(),
            workspace_id=workspace_id,
            artifact_id=artifact_id,
            artifact_version=artifact_version,
            artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
            recipient_registration_id=registration_id,
            publication_review_id=publication_review_id,
            requester_user_id=issuer_user_id,
            request_status="DIRECT_AUTHORIZED",
            purpose=purpose,
            approver_user_id=None,
            decision_reason=None,
            decided_at=None,
        )
        db.add(request_row)
        db.flush()
        _event(
            db,
            workspace_id=workspace_id,
            request_id=request_row.request_id,
            event_type="DISTRIBUTION_AUTHORIZED",
            actor_user_id=issuer_user_id,
            payload={
                "publication_review_id": str(publication_review_id),
                "public_report_id": binding["public_report_id"],
                "report_version": binding["report_version"],
                "artifact_version": artifact_version,
                "recipient_registration_id": str(registration_id),
                "purpose": purpose,
            },
        )

        token = secrets.token_urlsafe(48)
        digest = hashlib.sha256(token.encode()).hexdigest()
        expires = _now() + timedelta(minutes=validity_minutes)
        grant = PTLArtifactAccessGrantV2(
            grant_id=uuid4(),
            workspace_id=workspace_id,
            request_id=request_row.request_id,
            token_sha256=digest,
            expires_at=expires,
        )
        db.add(grant)
        db.flush()
        _event(
            db,
            workspace_id=workspace_id,
            request_id=request_row.request_id,
            event_type="GRANT_ISSUED",
            actor_user_id=issuer_user_id,
            grant_id=grant.grant_id,
            payload={"expires_at": expires.isoformat(), "distribution_mode": "PUBLISHED_REPORT_OWNER_AUTHORIZED"},
        )
        db.commit()
        return {
            "request_id": str(request_row.request_id),
            "grant_id": str(grant.grant_id),
            "request_status": "DIRECT_AUTHORIZED",
            "publication_review_id": str(publication_review_id),
            "public_report_id": binding["public_report_id"],
            "report_title": binding["report_title"],
            "report_version": binding["report_version"],
            "artifact_id": str(artifact_id),
            "artifact_version": artifact_version,
            "recipient_file_token": token,
            "recipient_reference": entity.recipient_reference,
            "token_expires_in_seconds": validity_minutes * 60,
            "expires_at": expires.isoformat(),
            "delivery_notice": "Transmit this one-time credential and exact recipient reference only to the named registered recipient through an approved out-of-band channel. The token is shown only once.",
        }
    except Exception:
        db.rollback()
        raise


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
                 PTLRecipientEntityV2)
        .join(
            PTLWorkspaceRecipientRegistrationV2,
            (PTLWorkspaceRecipientRegistrationV2.workspace_id == PTLArtifactAccessRequestV2.workspace_id)
            & (PTLWorkspaceRecipientRegistrationV2.registration_id == PTLArtifactAccessRequestV2.recipient_registration_id),
        )
        .join(
            PTLRecipientEntityV2,
            PTLRecipientEntityV2.recipient_entity_id == PTLWorkspaceRecipientRegistrationV2.recipient_entity_id,
        )
        .filter(PTLArtifactAccessRequestV2.workspace_id == workspace_id)
    )
    if status:
        query = query.filter(PTLArtifactAccessRequestV2.request_status == status)
    rows = query.order_by(PTLArtifactAccessRequestV2.created_at.desc()).limit(bounded_limit).all()
    request_ids = [req.request_id for req, _registration, _entity in rows]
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
    for req, registration, entity in rows:
        safe_grant = db.execute(
            text("SELECT public.ttl_ptl_get_recipient_file_grant_status_v2(:workspace_id,:request_id)"),
            {"workspace_id": workspace_id, "request_id": str(req.request_id)},
        ).scalar_one_or_none()
        if isinstance(safe_grant, str):
            safe_grant = json.loads(safe_grant)
        if not isinstance(safe_grant, dict):
            safe_grant = None
        publication_review = None
        if req.publication_review_id is not None:
            review_row = db.execute(
                text("""
                    SELECT public_report_id, report_title, report_version
                    FROM public.ttl_ptl_report_publication_reviews_v2
                    WHERE workspace_id=:workspace_id AND review_id=:review_id
                """),
                {"workspace_id": workspace_id, "review_id": str(req.publication_review_id)},
            ).mappings().first()
            if review_row is not None:
                publication_review = {
                    "public_report_id": str(review_row["public_report_id"]),
                    "report_title": str(review_row["report_title"]),
                    "report_version": int(review_row["report_version"]),
                }
        items.append({
            "request_id": str(req.request_id),
            "workspace_id": int(req.workspace_id),
            "artifact_id": str(req.artifact_id),
            "artifact_version": int(req.artifact_version),
            "artifact_type": req.artifact_type,
            "publication_review_id": str(req.publication_review_id) if req.publication_review_id else None,
            "publication_review": publication_review,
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
        # Deliberately leave this transaction open. The caller must establish
        # workspace RLS scope, read and hash-check the exact file, then commit.
        return row
    except Exception:
        db.rollback()
        raise


__all__ = ["PTLFileAccessError", "issue_published_report_file_grant", "create_file_access_request", "list_file_access_requests", "decide_file_access_request", "revoke_file_access_grant", "consume_file_access_token"]
