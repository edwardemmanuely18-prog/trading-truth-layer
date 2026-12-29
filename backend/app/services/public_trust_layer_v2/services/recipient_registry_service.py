"""Workspace-scoped PTL recipient registration and independent verification service.

The canonical entity is not exposed as a global directory. Cross-workspace reuse
is possible only through an exact opaque-reference lookup that is protected by
the authenticated workspace context and the pinned database function.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.ptl_recipient_registry_v2 import (
    PTLRecipientEntityV2,
    PTLWorkspaceRecipientEventV2,
    PTLWorkspaceRecipientRegistrationV2,
)
from app.services.public_trust_layer_v2.services.publication_governance_service import (
    PTLGovernanceConflict,
    PTLGovernanceNotFound,
    PTLGovernanceValidationError,
    canonical_governance_json,
    normalize_recipient_reference,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _canonical(value: Mapping[str, Any]) -> str:
    return canonical_governance_json(value)


def _registration(db: Session, workspace_id: int, registration_id: UUID, *, lock: bool = False):
    query = db.query(PTLWorkspaceRecipientRegistrationV2).filter(
        PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id,
        PTLWorkspaceRecipientRegistrationV2.registration_id == registration_id,
    )
    if lock:
        query = query.with_for_update()
    row = query.first()
    if row is None:
        raise PTLGovernanceNotFound("Recipient registration was not found in this workspace.")
    return row


def _verify_registration_event_chain(events: list[PTLWorkspaceRecipientEventV2]) -> bool:
    previous_hash = None
    expected_sequence = 1
    for event in events:
        if int(event.event_sequence) != expected_sequence or event.previous_event_sha256 != previous_hash:
            return False
        document = {
            "event_id": event.event_id,
            "workspace_id": int(event.workspace_id),
            "registration_id": event.registration_id,
            "event_sequence": int(event.event_sequence),
            "event_type": event.event_type,
            "previous_state": event.previous_state,
            "new_state": event.new_state,
            "actor_user_id": int(event.actor_user_id),
            "reason": event.reason,
            "evidence_source_type": event.evidence_source_type,
            "evidence_reference": event.evidence_reference,
            "evidence_version": int(event.evidence_version) if event.evidence_version is not None else None,
            "evidence_sha256": event.evidence_sha256,
            "previous_event_sha256": event.previous_event_sha256,
            "created_at": event.created_at,
        }
        expected_hash = hashlib.sha256(_canonical(document).encode("utf-8")).hexdigest()
        if expected_hash != event.event_sha256:
            # Earlier PTL registry events were hashed before evidence_version was
            # introduced. Accept that exact legacy serialization only when the
            # stored evidence_version is NULL; new events always hash the field.
            if event.evidence_version is not None:
                return False
            legacy_document = dict(document)
            legacy_document.pop("evidence_version", None)
            legacy_hash = hashlib.sha256(_canonical(legacy_document).encode("utf-8")).hexdigest()
            if legacy_hash != event.event_sha256:
                return False
        previous_hash = event.event_sha256
        expected_sequence += 1
    return True


def _append_registration_event(
    db: Session,
    *,
    registration: PTLWorkspaceRecipientRegistrationV2,
    actor_user_id: int,
    event_type: str,
    previous_state: str | None,
    new_state: str | None,
    reason: str,
    evidence_source_type: str | None = None,
    evidence_reference: str | None = None,
    evidence_version: int | None = None,
    evidence_sha256: str | None = None,
) -> PTLWorkspaceRecipientEventV2:
    # The registration row is locked by every mutating caller, serializing event
    # sequence allocation for this workspace/registration pair.
    previous = (
        db.query(PTLWorkspaceRecipientEventV2)
        .filter(
            PTLWorkspaceRecipientEventV2.workspace_id == registration.workspace_id,
            PTLWorkspaceRecipientEventV2.registration_id == registration.registration_id,
        )
        .order_by(PTLWorkspaceRecipientEventV2.event_sequence.desc())
        .first()
    )
    existing_events = (
        db.query(PTLWorkspaceRecipientEventV2)
        .filter(
            PTLWorkspaceRecipientEventV2.workspace_id == registration.workspace_id,
            PTLWorkspaceRecipientEventV2.registration_id == registration.registration_id,
        )
        .order_by(PTLWorkspaceRecipientEventV2.event_sequence)
        .all()
    )
    if not _verify_registration_event_chain(existing_events):
        raise PTLGovernanceConflict("Recipient registration event-chain integrity verification failed.")
    sequence = int(previous.event_sequence) + 1 if previous else 1
    previous_hash = previous.event_sha256 if previous else None
    event_id = uuid4()
    created_at = _utcnow()
    document = {
        "event_id": event_id,
        "workspace_id": int(registration.workspace_id),
        "registration_id": registration.registration_id,
        "event_sequence": sequence,
        "event_type": event_type,
        "previous_state": previous_state,
        "new_state": new_state,
        "actor_user_id": int(actor_user_id),
        "reason": reason,
        "evidence_source_type": evidence_source_type,
        "evidence_reference": evidence_reference,
        "evidence_version": evidence_version,
        "evidence_sha256": evidence_sha256,
        "previous_event_sha256": previous_hash,
        "created_at": created_at,
    }
    digest = hashlib.sha256(_canonical(document).encode("utf-8")).hexdigest()
    event = PTLWorkspaceRecipientEventV2(
        event_id=event_id,
        workspace_id=registration.workspace_id,
        registration_id=registration.registration_id,
        event_sequence=sequence,
        event_type=event_type,
        previous_state=previous_state,
        new_state=new_state,
        actor_user_id=actor_user_id,
        reason=reason,
        evidence_source_type=evidence_source_type,
        evidence_reference=evidence_reference,
        evidence_version=evidence_version,
        evidence_sha256=evidence_sha256,
        previous_event_sha256=previous_hash,
        event_sha256=digest,
        created_at=created_at,
    )
    db.add(event)
    db.flush()
    return event


def _commit_or_conflict(db: Session, message: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise PTLGovernanceConflict(message) from exc


def list_recipient_registrations(db: Session, *, workspace_id: int) -> dict[str, Any]:
    """List only registrations associated with the caller's authorized workspace."""
    rows = (
        db.query(PTLWorkspaceRecipientRegistrationV2, PTLRecipientEntityV2)
        .join(
            PTLRecipientEntityV2,
            PTLRecipientEntityV2.recipient_entity_id == PTLWorkspaceRecipientRegistrationV2.recipient_entity_id,
        )
        .filter(PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id)
        .order_by(
            PTLWorkspaceRecipientRegistrationV2.updated_at.desc(),
            PTLWorkspaceRecipientRegistrationV2.registration_id,
        )
        .limit(200)
        .all()
    )
    registration_ids = [registration.registration_id for registration, _entity in rows]
    event_rows = (
        db.query(PTLWorkspaceRecipientEventV2)
        .filter(
            PTLWorkspaceRecipientEventV2.workspace_id == workspace_id,
            PTLWorkspaceRecipientEventV2.registration_id.in_(registration_ids),
        )
        .order_by(
            PTLWorkspaceRecipientEventV2.registration_id,
            PTLWorkspaceRecipientEventV2.event_sequence,
        )
        .all()
    ) if registration_ids else []
    events_by_registration: dict[UUID, list[PTLWorkspaceRecipientEventV2]] = {}
    for event in event_rows:
        events_by_registration.setdefault(event.registration_id, []).append(event)
    items = []
    for registration, entity in rows:
        registration_events = events_by_registration.get(registration.registration_id, [])
        if not _verify_registration_event_chain(registration_events):
            raise PTLGovernanceConflict("Recipient registration event-chain integrity verification failed.")
        items.append({
            "registration_id": str(registration.registration_id),
            "workspace_id": int(registration.workspace_id),
            "recipient_entity_id": str(entity.recipient_entity_id),
            "recipient_reference": entity.recipient_reference,
            "legal_name": entity.legal_name,
            "institution_type": entity.institution_type,
            "jurisdiction": entity.jurisdiction,
            "registry_authority": entity.registry_authority,
            "audience_class": registration.audience_class,
            "lifecycle_state": registration.lifecycle_state,
            "identity_assurance_level": registration.identity_assurance_level,
            "evidence_source_type": registration.evidence_source_type,
            "evidence_reference": registration.evidence_reference,
            "evidence_reference_fingerprint": (
                hashlib.sha256(registration.evidence_reference.encode("utf-8")).hexdigest()[:12]
                if registration.evidence_reference else None
            ),
            "evidence_version": registration.evidence_version,
            "evidence_sha256": registration.evidence_sha256,
            "created_by_user_id": int(registration.created_by_user_id),
            "verified_by_user_id": int(registration.verified_by_user_id) if registration.verified_by_user_id is not None else None,
            "verified_at": registration.verified_at.isoformat() if registration.verified_at else None,
            "suspended_at": registration.suspended_at.isoformat() if registration.suspended_at else None,
            "revoked_at": registration.revoked_at.isoformat() if registration.revoked_at else None,
            "version_number": int(registration.version_number),
            "created_at": registration.created_at.isoformat() if registration.created_at else None,
            "updated_at": registration.updated_at.isoformat() if registration.updated_at else None,
            "events": [{
                "event_id": str(event.event_id),
                "event_sequence": int(event.event_sequence),
                "event_type": event.event_type,
                "previous_state": event.previous_state,
                "new_state": event.new_state,
                "actor_user_id": int(event.actor_user_id),
                "reason": event.reason,
                "evidence_source_type": event.evidence_source_type,
                "evidence_reference": event.evidence_reference,
                "evidence_version": int(event.evidence_version) if event.evidence_version is not None else None,
                "evidence_sha256": event.evidence_sha256,
                "previous_event_sha256": event.previous_event_sha256,
                "event_sha256": event.event_sha256,
                "created_at": event.created_at.isoformat() if event.created_at else None,
            } for event in registration_events],
            "event_chain_integrity": "VERIFIED",
        })
    return {"items": items, "count": len(items), "workspace_id": workspace_id}


def create_recipient_registration(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    audience_class: str,
    reason: str,
    recipient_reference: str | None = None,
    legal_name: str | None = None,
    institution_type: str | None = None,
    jurisdiction: str | None = None,
    registry_authority: str | None = None,
    external_registry_reference: str | None = None,
) -> dict[str, Any]:
    """Create a pending workspace association; exact-reference reuse never duplicates an entity."""
    audience = str(audience_class or "").strip().upper()
    allowed = {"ALLOCATOR", "REGULATOR", "INDEPENDENT_AUDITOR", "MANAGEMENT_REPRESENTATIVE"}
    if audience not in allowed:
        raise PTLGovernanceValidationError("The external recipient registry does not register INTERNAL_USER or unsupported audiences.")
    reason_value = str(reason or "").strip()
    if not reason_value or len(reason_value) > 2000:
        raise PTLGovernanceValidationError("A recipient-registration reason of 1–2,000 characters is required.")

    entity = None
    normalized_reference = (
        normalize_recipient_reference(recipient_reference, audience_class=audience)
        if recipient_reference else None
    )
    try:
        if normalized_reference:
            # SECURITY DEFINER function returns only the exact opaque-reference
            # match for this active workspace member; it is not a directory API.
            found = db.execute(
                text("""
                    SELECT recipient_entity_id, recipient_reference, legal_name,
                           institution_type, jurisdiction, registry_authority,
                           external_registry_reference
                    FROM public.ttl_ptl_lookup_recipient_entity_by_reference_v2(
                        :workspace_id, :recipient_reference
                    )
                """),
                {"workspace_id": workspace_id, "recipient_reference": normalized_reference},
            ).mappings().one_or_none()
            if found is None:
                raise PTLGovernanceNotFound("The exact recipient reference was not found in the canonical identity catalogue.")
            entity = db.query(PTLRecipientEntityV2).filter(
                PTLRecipientEntityV2.recipient_entity_id == found["recipient_entity_id"]
            ).first()
            if entity is None:
                # The entity may be invisible to the ordinary RLS SELECT path in
                # this workspace. Use the safe projection returned by the exact
                # lookup function to form the registration without global search.
                entity_id = found["recipient_entity_id"]
                entity_reference = found["recipient_reference"]
                entity_fields = dict(found)
            else:
                entity_id = entity.recipient_entity_id
                entity_reference = entity.recipient_reference
                entity_fields = None
            identity_is_new = False
        else:
            name = str(legal_name or "").strip()
            kind = str(institution_type or "").strip()
            if not name or len(name) > 512 or not kind or len(kind) > 128:
                raise PTLGovernanceValidationError("Legal name and institution type are required for a new canonical recipient.")
            if jurisdiction is not None and len(str(jurisdiction).strip()) > 128:
                raise PTLGovernanceValidationError("Jurisdiction must not exceed 128 characters.")
            if registry_authority is not None and len(str(registry_authority).strip()) > 256:
                raise PTLGovernanceValidationError("Registry authority must not exceed 256 characters.")
            if external_registry_reference is not None and len(str(external_registry_reference).strip()) > 256:
                raise PTLGovernanceValidationError("External registry reference must not exceed 256 characters.")
            entity = PTLRecipientEntityV2(
                legal_name=name,
                institution_type=kind,
                jurisdiction=str(jurisdiction).strip().upper() if jurisdiction else None,
                registry_authority=str(registry_authority).strip() if registry_authority else None,
                external_registry_reference=str(external_registry_reference).strip() if external_registry_reference else None,
                created_in_workspace_id=workspace_id,
                created_by_user_id=actor_user_id,
            )
            db.add(entity)
            db.flush()
            entity_id = entity.recipient_entity_id
            entity_reference = entity.recipient_reference
            entity_fields = None
            identity_is_new = True

        if entity_fields is not None:
            # Only identity fields from exact lookup are used; entity is already
            # canonical and no duplicate entity row is inserted.
            entity_projection = entity_fields
        else:
            entity_projection = {
                "legal_name": entity.legal_name,
                "institution_type": entity.institution_type,
                "jurisdiction": entity.jurisdiction,
                "registry_authority": entity.registry_authority,
                "external_registry_reference": entity.external_registry_reference,
            }

        existing = db.query(PTLWorkspaceRecipientRegistrationV2).filter(
            PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id,
            PTLWorkspaceRecipientRegistrationV2.recipient_entity_id == entity_id,
            PTLWorkspaceRecipientRegistrationV2.audience_class == audience,
        ).with_for_update().first()
        if existing is not None:
            raise PTLGovernanceConflict("A registration for this recipient and audience already exists in the workspace.")

        registration = PTLWorkspaceRecipientRegistrationV2(
            workspace_id=workspace_id,
            recipient_entity_id=entity_id,
            audience_class=audience,
            lifecycle_state="PENDING_VERIFICATION",
            identity_assurance_level="DECLARED",
            created_by_user_id=actor_user_id,
            version_number=1,
        )
        db.add(registration)
        db.flush()
        _append_registration_event(
            db,
            registration=registration,
            actor_user_id=actor_user_id,
            event_type="REGISTERED",
            previous_state=None,
            new_state="PENDING_VERIFICATION",
            reason=reason_value,
        )
        _commit_or_conflict(db, "The recipient registration conflicts with an existing workspace association or canonical identity.")
        return {
            "registration_id": str(registration.registration_id),
            "workspace_id": int(workspace_id),
            "recipient_entity_id": str(entity_id),
            "recipient_reference": entity_reference,
            "audience_class": audience,
            "lifecycle_state": registration.lifecycle_state,
            "identity_created": identity_is_new,
            "legal_name": entity_projection["legal_name"],
            "institution_type": entity_projection["institution_type"],
            "jurisdiction": entity_projection["jurisdiction"],
            "registry_authority": entity_projection["registry_authority"],
            "external_registry_reference": entity_projection["external_registry_reference"],
            "version_number": int(registration.version_number),
        }
    except Exception:
        db.rollback()
        raise


def _same_identity_text(left: Any, right: Any) -> bool:
    return bool(str(left or "").strip()) and str(left).strip().casefold() == str(right or "").strip().casefold()


def _resolve_verification_evidence(
    db: Session,
    *,
    workspace_id: int,
    registration_id: UUID,
    entity: PTLRecipientEntityV2,
    identity_assurance_level: str,
    evidence_source_type: str,
    evidence_reference: str,
    evidence_version: int,
    evidence_sha256: str,
    actor_user_id: int,
    documentary_identity_attested: bool = False,
    integrity_runtime: Any = None,
) -> dict[str, Any]:
    source_type = str(evidence_source_type or "").strip().upper()
    reference = str(evidence_reference or "").strip()
    digest = str(evidence_sha256 or "").strip().lower()
    assurance = str(identity_assurance_level or "").strip().upper()
    if source_type == "DOCUMENTARY_EVIDENCE":
        if documentary_identity_attested is not True:
            raise PTLGovernanceValidationError("The independent reviewer must explicitly attest that the inspected document identifies the exact registered recipient.")
        if assurance != "DOCUMENTED":
            raise PTLGovernanceValidationError(
                "Uploaded documentary evidence may establish DOCUMENTED assurance only; REGISTRY_CONFIRMED requires an independently verified authoritative registry source."
            )
        if not reference or len(reference) > 256 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{1,255}", reference):
            raise PTLGovernanceValidationError("Evidence reference must be a canonical Evidence Registry identifier.")
        if isinstance(evidence_version, bool) or int(evidence_version) != 1:
            raise PTLGovernanceValidationError("Documentary evidence must reference its original immutable version 1.")
        row = db.execute(
            text("""
                SELECT e.canonical_evidence_id, e.evidence_type, e.evidence_hash,
                       e.evidence_version, e.lifecycle, e.metadata
                FROM public.v2_evidence_registry AS e
                WHERE e.workspace_id = :workspace_id
                  AND e.canonical_evidence_id = :evidence_reference
                  AND upper(e.evidence_type) = 'INSTITUTIONAL_SOURCE_RECORD'
                LIMIT 1
            """),
            {"workspace_id": workspace_id, "evidence_reference": reference},
        ).mappings().one_or_none()
        if row is None:
            raise PTLGovernanceNotFound("The referenced documentary Evidence Registry record does not exist in this workspace.")
        if str(row["lifecycle"] or "").upper() != "REGISTERED":
            raise PTLGovernanceConflict("Recipient documentary evidence is not in REGISTERED lifecycle.")
        if int(row["evidence_version"]) != int(evidence_version):
            raise PTLGovernanceConflict("The supplied documentary Evidence Registry version does not match the canonical record.")
        if str(row["evidence_hash"] or "").lower() != digest:
            raise PTLGovernanceConflict("The supplied documentary hash does not match the canonical Evidence Registry record.")

        metadata = row["metadata"] if isinstance(row["metadata"], Mapping) else {}
        source_document = metadata.get("documentary_evidence")
        if not isinstance(source_document, Mapping) or (
            str(source_document.get("recipient_registration_id") or "") != str(registration_id)
            or str(source_document.get("recipient_entity_id") or "") != str(entity.recipient_entity_id)
            or int(source_document.get("schema_version") or 0) != 1
        ):
            raise PTLGovernanceConflict("The immutable documentary evidence is not bound to this exact workspace recipient registration and canonical entity.")
        identity_context = metadata.get("documentary_recipient_identity_context")
        if not isinstance(identity_context, Mapping):
            raise PTLGovernanceConflict("The documentary Evidence Registry record has no canonical recipient identity context.")
        if str(metadata.get("institutional_source_record_type") or "").strip().upper() != "LEGAL_ENTITY":
            raise PTLGovernanceConflict("The documentary evidence is not classified for legal-entity identity review.")
        if str(metadata.get("identity_evidence_mode") or "").strip().upper() != "DOCUMENTARY":
            raise PTLGovernanceConflict("The Evidence Registry record is not registered through governed documentary intake.")
        if not _same_identity_text(identity_context.get("legal_name"), entity.legal_name):
            raise PTLGovernanceConflict("The recorded recipient legal name context no longer matches the canonical entity.")
        if entity.jurisdiction and not _same_identity_text(identity_context.get("jurisdiction"), entity.jurisdiction):
            raise PTLGovernanceConflict("The recorded recipient jurisdiction context no longer matches the canonical entity.")

        inspected_event = (
            db.query(PTLWorkspaceRecipientEventV2)
            .filter(
                PTLWorkspaceRecipientEventV2.workspace_id == workspace_id,
                PTLWorkspaceRecipientEventV2.registration_id == registration_id,
                PTLWorkspaceRecipientEventV2.actor_user_id == actor_user_id,
                PTLWorkspaceRecipientEventV2.event_type == "EVIDENCE_ACCESSED",
                PTLWorkspaceRecipientEventV2.evidence_source_type == "DOCUMENTARY_EVIDENCE",
                PTLWorkspaceRecipientEventV2.evidence_reference == reference,
                PTLWorkspaceRecipientEventV2.evidence_version == evidence_version,
                PTLWorkspaceRecipientEventV2.evidence_sha256 == digest,
            )
            .first()
        )
        if inspected_event is None:
            raise PTLGovernanceConflict(
                "An independent reviewer must retrieve and inspect this exact immutable document before verification."
            )

        from app.services.public_trust_layer_v2.services.recipient_registry_evidence_service import (
            verify_documentary_evidence,
        )
        verified_document = verify_documentary_evidence(
            workspace_id=workspace_id,
            metadata=metadata,
            evidence_sha256=digest,
            integrity_runtime=integrity_runtime,
            actor_user_id=actor_user_id,
        )
        return {
            "source_type": "DOCUMENTARY_EVIDENCE",
            "reference": str(row["canonical_evidence_id"]),
            "version": int(row["evidence_version"]),
            "sha256": str(row["evidence_hash"]).lower(),
            "evidence_type": str(row["evidence_type"]),
            "provider_source_context_id": None,
            "artifact_id": verified_document["artifact_id"],
            "artifact_version": verified_document["artifact_version"],
            "manifest_sha256": verified_document["manifest_sha256"],
            "file_name": verified_document["file_name"],
        }

    if source_type != "EVIDENCE_REGISTRY":
        raise PTLGovernanceValidationError("Recipient verification evidence must be sourced from the canonical Evidence Registry.")
    if not reference or len(reference) > 256 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{1,255}", reference):
        raise PTLGovernanceValidationError("Evidence reference must be a canonical Evidence Registry identifier.")
    if isinstance(evidence_version, bool) or int(evidence_version) < 1:
        raise PTLGovernanceValidationError("Evidence Registry version must be a positive integer.")
    if len(digest) != 64 or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise PTLGovernanceValidationError("Evidence hash must be a lowercase SHA-256 digest.")

    row = db.execute(
        text("""
            SELECT e.canonical_evidence_id, e.evidence_type, e.evidence_hash,
                   e.evidence_version, e.lifecycle, e.metadata,
                   c.psc_id, c.environment AS source_context_environment,
                   c.state AS source_context_state, c.authority_json
            FROM public.v2_evidence_registry AS e
            LEFT JOIN public.provider_source_contexts AS c
              ON c.workspace_id = e.workspace_id
             AND c.psc_id = e.metadata->>'provider_source_context_id'
            WHERE e.workspace_id = :workspace_id
              AND e.canonical_evidence_id = :evidence_reference
              AND upper(e.evidence_type) = 'INSTITUTIONAL_SOURCE_RECORD'
            LIMIT 1
        """),
        {"workspace_id": workspace_id, "evidence_reference": reference},
    ).mappings().one_or_none()
    if row is None:
        raise PTLGovernanceNotFound("The referenced Evidence Registry record does not exist in this workspace.")
    if str(row["lifecycle"] or "").upper() != "REGISTERED":
        raise PTLGovernanceConflict("Recipient verification evidence is not in REGISTERED lifecycle.")
    if int(row["evidence_version"]) != int(evidence_version):
        raise PTLGovernanceConflict("The supplied Evidence Registry version does not match the canonical record.")
    if str(row["evidence_hash"] or "").lower() != digest:
        raise PTLGovernanceConflict("The supplied evidence hash does not match the canonical Evidence Registry record.")

    metadata = row["metadata"] if isinstance(row["metadata"], Mapping) else {}
    source_fields = metadata.get("institutional_source_fields")
    if not isinstance(source_fields, Mapping):
        raise PTLGovernanceConflict("The Evidence Registry record does not contain a structured institutional identity projection.")
    if str(metadata.get("institutional_source_record_type") or "").strip().upper() != "LEGAL_ENTITY":
        raise PTLGovernanceConflict("The Evidence Registry record is not a legal-entity identity source record.")
    if not _same_identity_text(source_fields.get("legal_name"), entity.legal_name):
        raise PTLGovernanceConflict("The canonical evidence record does not identify the registered recipient legal name.")
    if entity.jurisdiction and not _same_identity_text(source_fields.get("jurisdiction"), entity.jurisdiction):
        raise PTLGovernanceConflict("The canonical evidence jurisdiction does not match the registered recipient identity.")

    # An Evidence Registry row by itself is not proof of source authority. It must
    # resolve to its exact workspace-scoped Provider Source Context, and test,
    # demo, staging, sandbox and development sources cannot verify real identity.
    context_id = str(row["psc_id"] or "").strip()
    environment = str(row["source_context_environment"] or "").strip().upper()
    context_state = str(row["source_context_state"] or "").strip().upper()
    if not context_id or context_state != "ACTIVE":
        raise PTLGovernanceConflict("The Evidence Registry source has no active, live Provider Source Context in this workspace.")
    if environment not in {"PROD", "PRODUCTION", "LIVE"}:
        raise PTLGovernanceConflict("Test, staging, demo, sandbox or unclassified source environments cannot verify recipient identity.")

    if assurance == "REGISTRY_CONFIRMED":
        if not entity.registry_authority or not entity.external_registry_reference:
            raise PTLGovernanceValidationError(
                "REGISTRY_CONFIRMED assurance requires a canonical external registry authority and reference on the recipient identity."
            )
        if not _same_identity_text(source_fields.get("registry_authority"), entity.registry_authority):
            raise PTLGovernanceConflict("The evidence record does not identify the recipient's canonical registry authority.")
        if not _same_identity_text(source_fields.get("registry_reference"), entity.external_registry_reference):
            raise PTLGovernanceConflict("The evidence record's external registry reference does not match the canonical recipient identity.")
        authority = row["authority_json"] if isinstance(row["authority_json"], Mapping) else {}
        if str(authority.get("authority_status") or "").strip().upper() != "INDEPENDENTLY_VERIFIED":
            raise PTLGovernanceConflict("The Provider Source Context authority has not been independently verified.")
        if authority.get("independence") is not True:
            raise PTLGovernanceConflict("The Provider Source Context does not establish independent registry authority.")

    return {
        "source_type": "EVIDENCE_REGISTRY",
        "reference": str(row["canonical_evidence_id"]),
        "version": int(row["evidence_version"]),
        "sha256": str(row["evidence_hash"]).lower(),
        "evidence_type": str(row["evidence_type"]),
        "provider_source_context_id": context_id,
    }


def verify_recipient_registration(
    db: Session,
    *,
    workspace_id: int,
    registration_id: UUID,
    actor_user_id: int,
    identity_assurance_level: str,
    evidence_source_type: str,
    evidence_reference: str,
    evidence_version: int,
    evidence_sha256: str,
    reason: str,
    documentary_identity_attested: bool = False,
    integrity_runtime: Any = None,
) -> dict[str, Any]:
    assurance = str(identity_assurance_level or "").strip().upper()
    if assurance not in {"DOCUMENTED", "REGISTRY_CONFIRMED"}:
        raise PTLGovernanceValidationError("Verification requires DOCUMENTED or REGISTRY_CONFIRMED assurance.")
    reason_value = str(reason or "").strip()
    if not reason_value or len(reason_value) > 2000:
        raise PTLGovernanceValidationError("An independent verification reason of 1–2,000 characters is required.")
    try:
        parsed = UUID(str(registration_id))
    except (TypeError, ValueError) as exc:
        raise PTLGovernanceValidationError("Recipient registration identifier is invalid.") from exc
    try:
        row = _registration(db, workspace_id, parsed, lock=True)
        if int(row.created_by_user_id) == int(actor_user_id):
            raise PTLGovernanceConflict("The registration creator cannot independently verify the same registration.")
        entity = db.query(PTLRecipientEntityV2).filter(
            PTLRecipientEntityV2.recipient_entity_id == row.recipient_entity_id
        ).first()
        if entity is None:
            raise PTLGovernanceNotFound("The canonical recipient identity was not found in this workspace context.")
        evidence = _resolve_verification_evidence(
            db,
            workspace_id=workspace_id,
            registration_id=parsed,
            entity=entity,
            identity_assurance_level=assurance,
            evidence_source_type=evidence_source_type,
            evidence_reference=evidence_reference,
            evidence_version=evidence_version,
            evidence_sha256=evidence_sha256,
            actor_user_id=actor_user_id,
            documentary_identity_attested=documentary_identity_attested,
            integrity_runtime=integrity_runtime,
        )
        if row.lifecycle_state == "VERIFIED":
            same = (
                row.verified_by_user_id == actor_user_id
                and row.identity_assurance_level == assurance
                and row.evidence_source_type == evidence["source_type"]
                and row.evidence_reference == evidence["reference"]
                and row.evidence_version == evidence["version"]
                and row.evidence_sha256 == evidence["sha256"]
            )
            if same:
                result = {
                    "registration_id": str(parsed),
                    "workspace_id": int(row.workspace_id),
                    "lifecycle_state": "VERIFIED",
                    "idempotent_replay": True,
                    "version_number": int(row.version_number),
                }
                db.rollback()
                return result
            raise PTLGovernanceConflict("Recipient registration is already verified with a different verification record.")
        if row.lifecycle_state not in {"PENDING_VERIFICATION", "SUSPENDED"}:
            raise PTLGovernanceConflict("Only pending or suspended recipient registrations may be independently verified.")

        previous_state = row.lifecycle_state
        row.lifecycle_state = "VERIFIED"
        row.identity_assurance_level = assurance
        row.evidence_source_type = evidence["source_type"]
        row.evidence_reference = evidence["reference"]
        row.evidence_version = evidence["version"]
        row.evidence_sha256 = evidence["sha256"]
        row.verified_by_user_id = actor_user_id
        row.verified_at = _utcnow()
        if previous_state == "SUSPENDED":
            row.suspended_at = None
        row.version_number = int(row.version_number) + 1
        row.updated_at = _utcnow()
        event_type = "REACTIVATED" if previous_state == "SUSPENDED" else "VERIFIED"
        _append_registration_event(
            db,
            registration=row,
            actor_user_id=actor_user_id,
            event_type=event_type,
            previous_state=previous_state,
            new_state="VERIFIED",
            reason=(
                f"DOCUMENTARY_IDENTITY_ATTESTED: {reason_value}"
                if evidence["source_type"] == "DOCUMENTARY_EVIDENCE"
                else reason_value
            ),
            evidence_source_type=evidence["source_type"],
            evidence_reference=evidence["reference"],
            evidence_version=evidence["version"],
            evidence_sha256=evidence["sha256"],
        )
        _commit_or_conflict(db, "Recipient verification conflicted with a concurrent lifecycle transition.")
        return {
            "registration_id": str(row.registration_id),
            "workspace_id": int(row.workspace_id),
            "lifecycle_state": row.lifecycle_state,
            "identity_assurance_level": row.identity_assurance_level,
            "verified_by_user_id": int(row.verified_by_user_id),
            "verified_at": row.verified_at.isoformat() if row.verified_at else None,
            "evidence_reference": row.evidence_reference,
            "evidence_version": row.evidence_version,
            "evidence_sha256": row.evidence_sha256,
            "version_number": int(row.version_number),
        }
    except Exception:
        db.rollback()
        raise



def attest_recipient_registration_for_grant(
    db: Session,
    *,
    workspace_id: int,
    registration_id: UUID,
    actor_user_id: int,
    publication_id: UUID,
    publication_version: int,
    disclosure_snapshot_id: UUID,
    disclosure_sha256: str,
    purpose_code: str,
    expires_at: datetime,
    reason: str,
) -> dict[str, Any]:
    """Record an independent, disclosure-bound identity attestation atomically with grant issuance."""
    reason_value = str(reason or "").strip()
    if len(reason_value) < 6 or len(reason_value) > 2000:
        raise PTLGovernanceValidationError(
            "An approver attestation rationale of 6–2,000 characters is required."
        )
    try:
        parsed = UUID(str(registration_id))
        publication = UUID(str(publication_id))
        disclosure = UUID(str(disclosure_snapshot_id))
    except (TypeError, ValueError) as exc:
        raise PTLGovernanceValidationError("Recipient attestation identifiers are invalid.") from exc

    try:
        row = _registration(db, workspace_id, parsed, lock=True)
        if int(row.created_by_user_id) == int(actor_user_id):
            raise PTLGovernanceConflict(
                "The recipient registration creator cannot attest to or issue a grant for their own registration."
            )
        if row.lifecycle_state != "VERIFIED":
            raise PTLGovernanceConflict(
                "Recipient identity must be independently verified before a grant-specific approver attestation can be recorded."
            )
        if row.identity_assurance_level not in {"DOCUMENTED", "REGISTRY_CONFIRMED"}:
            raise PTLGovernanceConflict(
                "Grant-specific approver attestation cannot substitute for DOCUMENTED or REGISTRY_CONFIRMED recipient identity evidence."
            )
        if row.suspended_at is not None or row.revoked_at is not None:
            raise PTLGovernanceConflict("Suspended or revoked recipient registrations cannot receive grants.")
        if (
            row.verified_by_user_id is None
            or int(row.verified_by_user_id) == int(row.created_by_user_id)
            or row.verified_at is None
            or row.evidence_source_type not in {"EVIDENCE_REGISTRY", "DOCUMENTARY_EVIDENCE"}
            or not row.evidence_reference
            or not row.evidence_version
            or not row.evidence_sha256
        ):
            raise PTLGovernanceConflict(
                "Recipient registration is missing independent verification evidence or its verifier record."
            )
        entity = db.query(PTLRecipientEntityV2).filter(
            PTLRecipientEntityV2.recipient_entity_id == row.recipient_entity_id
        ).first()
        if entity is None:
            raise PTLGovernanceNotFound("The canonical recipient identity was not found in this workspace context.")

        attested_registration_version = int(row.version_number)
        attestation_document = {
            "schema_version": 1,
            "attestation_type": "PTL_RECIPIENT_GRANT_IDENTITY",
            "workspace_id": int(workspace_id),
            "registration_id": str(parsed),
            "registration_version": attested_registration_version,
            "recipient_entity_id": str(entity.recipient_entity_id),
            "recipient_reference": entity.recipient_reference,
            "legal_name": entity.legal_name,
            "institution_type": entity.institution_type,
            "jurisdiction": entity.jurisdiction,
            "audience_class": row.audience_class,
            "publication_id": str(publication),
            "publication_version": int(publication_version),
            "disclosure_snapshot_id": str(disclosure),
            "disclosure_sha256": str(disclosure_sha256).lower(),
            "purpose_code": str(purpose_code).strip().upper(),
            "expires_at": expires_at,
            "approver_user_id": int(actor_user_id),
            "reason": reason_value,
        }
        attestation_sha256 = hashlib.sha256(
            _canonical(attestation_document).encode("utf-8")
        ).hexdigest()

        events = (
            db.query(PTLWorkspaceRecipientEventV2)
            .filter(
                PTLWorkspaceRecipientEventV2.workspace_id == workspace_id,
                PTLWorkspaceRecipientEventV2.registration_id == parsed,
            )
            .order_by(PTLWorkspaceRecipientEventV2.event_sequence)
            .all()
        )
        if not _verify_registration_event_chain(events):
            raise PTLGovernanceConflict("Recipient registration event-chain integrity verification failed.")

        existing_attestation = next((
            event for event in events
            if event.event_type == "GRANT_ATTESTED"
            and int(event.actor_user_id) == int(actor_user_id)
            and event.evidence_source_type == "APPROVER_ATTESTATION"
            and event.evidence_reference == attestation_sha256
            and event.evidence_version == attested_registration_version
            and event.evidence_sha256 == attestation_sha256
        ), None)
        if existing_attestation is not None:
            if row.lifecycle_state != "VERIFIED":
                raise PTLGovernanceConflict(
                    "A prior grant-attestation event exists without its verified registration state."
                )
            return {
                "registration_id": str(parsed),
                "registration_version": int(row.version_number),
                "lifecycle_state": row.lifecycle_state,
                "attestation_sha256": attestation_sha256,
                "attestation_event_id": str(existing_attestation.event_id),
                "idempotent_replay": True,
            }

        previous_state = row.lifecycle_state
        event = _append_registration_event(
            db,
            registration=row,
            actor_user_id=actor_user_id,
            event_type="GRANT_ATTESTED",
            previous_state=previous_state,
            new_state=row.lifecycle_state,
            reason=f"GRANT_APPROVER_ATTESTED: {reason_value}",
            evidence_source_type="APPROVER_ATTESTATION",
            evidence_reference=attestation_sha256,
            evidence_version=attested_registration_version,
            evidence_sha256=attestation_sha256,
        )
        db.flush()
        return {
            "registration_id": str(parsed),
            "registration_version": int(row.version_number),
            "lifecycle_state": row.lifecycle_state,
            "attestation_sha256": attestation_sha256,
            "attestation_event_id": str(event.event_id),
            "idempotent_replay": False,
        }
    except Exception:
        db.rollback()
        raise


def suspend_recipient_registration(
    db: Session,
    *,
    workspace_id: int,
    registration_id: UUID,
    actor_user_id: int,
    reason: str,
) -> dict[str, Any]:
    reason_value = str(reason or "").strip()
    if not reason_value or len(reason_value) > 2000:
        raise PTLGovernanceValidationError("A suspension reason of 1–2,000 characters is required.")
    try:
        row = _registration(db, workspace_id, registration_id, lock=True)
        if row.lifecycle_state == "SUSPENDED":
            latest = db.query(PTLWorkspaceRecipientEventV2).filter_by(
                workspace_id=workspace_id, registration_id=registration_id
            ).order_by(PTLWorkspaceRecipientEventV2.event_sequence.desc()).first()
            if latest is not None and latest.event_type == "SUSPENDED" and latest.reason == reason_value:
                result = {
                    "registration_id": str(registration_id),
                    "workspace_id": int(workspace_id),
                    "lifecycle_state": "SUSPENDED",
                    "idempotent_replay": True,
                    "version_number": int(row.version_number),
                }
                db.rollback()
                return result
            raise PTLGovernanceConflict("Recipient registration is already suspended; conflicting replay rejected.")
        if row.lifecycle_state != "VERIFIED":
            raise PTLGovernanceConflict("Only a verified recipient registration can be suspended.")
        previous_state = row.lifecycle_state
        row.lifecycle_state = "SUSPENDED"
        row.suspended_at = _utcnow()
        row.version_number = int(row.version_number) + 1
        row.updated_at = _utcnow()
        _append_registration_event(
            db,
            registration=row,
            actor_user_id=actor_user_id,
            event_type="SUSPENDED",
            previous_state=previous_state,
            new_state="SUSPENDED",
            reason=reason_value,
        )
        _commit_or_conflict(db, "Recipient suspension conflicted with a concurrent lifecycle transition.")
        return {
            "registration_id": str(row.registration_id),
            "workspace_id": int(row.workspace_id),
            "lifecycle_state": row.lifecycle_state,
            "version_number": int(row.version_number),
        }
    except Exception:
        db.rollback()
        raise


def revoke_recipient_registration(
    db: Session,
    *,
    workspace_id: int,
    registration_id: UUID,
    actor_user_id: int,
    reason: str,
) -> dict[str, Any]:
    reason_value = str(reason or "").strip()
    if not reason_value or len(reason_value) > 2000:
        raise PTLGovernanceValidationError("A revocation reason of 1–2,000 characters is required.")
    try:
        row = _registration(db, workspace_id, registration_id, lock=True)
        if row.lifecycle_state == "REVOKED":
            latest = db.query(PTLWorkspaceRecipientEventV2).filter_by(
                workspace_id=workspace_id, registration_id=registration_id, event_type="REVOKED"
            ).order_by(PTLWorkspaceRecipientEventV2.event_sequence.desc()).first()
            if latest is not None and latest.reason == reason_value:
                result = {
                    "registration_id": str(registration_id),
                    "workspace_id": int(workspace_id),
                    "lifecycle_state": "REVOKED",
                    "idempotent_replay": True,
                    "version_number": int(row.version_number),
                }
                db.rollback()
                return result
            raise PTLGovernanceConflict("Recipient registration is already permanently revoked; conflicting replay rejected.")
        previous_state = row.lifecycle_state
        row.lifecycle_state = "REVOKED"
        row.revoked_at = _utcnow()
        row.version_number = int(row.version_number) + 1
        row.updated_at = _utcnow()
        _append_registration_event(
            db,
            registration=row,
            actor_user_id=actor_user_id,
            event_type="REVOKED",
            previous_state=previous_state,
            new_state="REVOKED",
            reason=reason_value,
        )
        _commit_or_conflict(db, "Recipient revocation conflicted with a concurrent lifecycle transition.")
        return {
            "registration_id": str(row.registration_id),
            "workspace_id": int(row.workspace_id),
            "lifecycle_state": row.lifecycle_state,
            "version_number": int(row.version_number),
        }
    except Exception:
        db.rollback()
        raise


__all__ = [
    "list_recipient_registrations",
    "create_recipient_registration",
    "verify_recipient_registration",
    "attest_recipient_registration_for_grant",
    "suspend_recipient_registration",
    "revoke_recipient_registration",
]
