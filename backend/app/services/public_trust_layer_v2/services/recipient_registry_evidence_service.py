"""Governed upload and verification of PTL recipient identity documents.

Documentary evidence is preserved as an immutable AIV2 object and separately
registered in the canonical workspace Evidence Registry. A user-supplied hash
or declaration is never accepted as proof.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy.orm import Session

from app.models.evidence_registry import EvidenceRegistryModel
from app.models.ptl_recipient_registry_v2 import (
    PTLRecipientEntityV2,
    PTLWorkspaceRecipientEventV2,
    PTLWorkspaceRecipientRegistrationV2,
)
from app.services.artifact_integrity_v2.registration import ProducerArtifactRegistration
from app.services.artifact_integrity_v2.verification import (
    ArtifactIntegrityVerificationError,
    verify_registered_artifact,
)
from app.services.evidence_registry_v2.persistence.database import (
    DatabaseEvidenceRegistryPersistence,
)
from app.services.public_trust_layer_v2.services.publication_governance_service import (
    PTLGovernanceConflict,
    PTLGovernanceNotFound,
    PTLGovernanceValidationError,
)
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceLifecycle,
    EvidenceRegistryRecord,
    ProviderIdentity,
)

MAX_RECIPIENT_IDENTITY_DOCUMENT_BYTES = 20 * 1024 * 1024
DOCUMENTARY_EVIDENCE_MODE = "DOCUMENTARY"
_DOCUMENT_NAMESPACE = NAMESPACE_URL
_ALLOWED_DOCUMENTS = {
    ".pdf": ("application/pdf",),
    ".png": ("image/png",),
    ".jpg": ("image/jpeg",),
    ".jpeg": ("image/jpeg",),
    ".webp": ("image/webp",),
}


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def inspect_recipient_identity_document(
    *,
    file_name: str,
    media_type: str,
    content: bytes,
) -> dict[str, Any]:
    """Accept only bounded PDF/raster documents with matching extension and magic."""
    name = str(file_name or "").strip()
    if (
        not name
        or len(name) > 160
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or any(ord(char) < 32 or ord(char) == 127 for char in name)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,150}\.(?:pdf|png|jpe?g|webp)", name, re.I)
    ):
        raise PTLGovernanceValidationError("Use a safe leaf filename ending in PDF, PNG, JPG, JPEG or WEBP.")

    if not isinstance(content, bytes) or not content:
        raise PTLGovernanceValidationError("The uploaded identity document is empty.")
    if len(content) > MAX_RECIPIENT_IDENTITY_DOCUMENT_BYTES:
        raise PTLGovernanceValidationError("The identity document exceeds the 20 MiB upload limit.")

    suffix = "." + name.rsplit(".", 1)[-1].lower()
    normalized_media = str(media_type or "").split(";", 1)[0].strip().lower()
    allowed_media = _ALLOWED_DOCUMENTS.get(suffix)
    if not allowed_media or normalized_media not in allowed_media:
        raise PTLGovernanceValidationError("The uploaded document's media type does not match its file extension.")

    signatures = {
        ".pdf": content.startswith(b"%PDF-") and b"%%EOF" in content[-4096:],
        ".png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": content.startswith(b"\xff\xd8\xff"),
        ".jpeg": content.startswith(b"\xff\xd8\xff"),
        ".webp": content.startswith(b"RIFF") and content[8:12] == b"WEBP",
    }
    if not signatures.get(suffix, False):
        raise PTLGovernanceValidationError("The uploaded bytes do not match a supported PDF or image document signature.")

    return {
        "file_name": name,
        "media_type": normalized_media,
        "byte_length": len(content),
        "content_sha256": hashlib.sha256(content).hexdigest(),
    }


def _artifact_contract(document: Mapping[str, Any]) -> tuple[UUID, int, dict[str, Any]]:
    artifact = _mapping(document)
    try:
        artifact_id = UUID(str(artifact["aiv2_artifact_id"]))
        artifact_version = int(artifact["aiv2_artifact_version"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PTLGovernanceConflict("The documentary evidence is missing its canonical AIV2 artifact identity.") from exc

    expected_fields = {
        "producer_domain": "PUBLIC_TRUST_LAYER",
        "producer_kind": "RECIPIENT_IDENTITY_DOCUMENT",
        "producer_artifact_ref": str(artifact_id),
        "producer_version": "PTL_RECIPIENT_IDENTITY_DOCUMENT/1.0.0",
        "artifact_role": "RECIPIENT_IDENTITY_DOCUMENT",
        "classification": "CONFIDENTIAL",
        "file_name": str(artifact.get("file_name") or ""),
        "media_type": str(artifact.get("media_type") or ""),
        "byte_length": int(artifact.get("byte_length") or 0),
        "content_sha256": str(artifact.get("content_sha256") or "").lower(),
    }
    if artifact_version != 1:
        raise PTLGovernanceConflict("Only the original immutable recipient identity document version can be used.")
    if not re.fullmatch(r"[0-9a-f]{64}", str(artifact.get("aiv2_manifest_sha256") or "").lower()):
        raise PTLGovernanceConflict("The documentary evidence has no valid signed AIV2 manifest fingerprint.")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_fields["content_sha256"]):
        raise PTLGovernanceConflict("The documentary evidence has no valid content SHA-256 fingerprint.")
    if not str(artifact.get("storage_pointer") or "").startswith("ttlcas1-"):
        raise PTLGovernanceConflict("The documentary evidence has no immutable content-addressed storage reference.")
    return artifact_id, artifact_version, expected_fields


def verify_documentary_evidence(
    *,
    workspace_id: int,
    metadata: Mapping[str, Any],
    evidence_sha256: str,
    integrity_runtime: Any,
    actor_user_id: int,
) -> dict[str, Any]:
    """Reverify the signed AIV2 manifest and reread the exact immutable bytes."""
    document = _mapping(metadata.get("documentary_evidence"))
    if not document:
        raise PTLGovernanceConflict("The Evidence Registry record has no documentary source object.")
    if str(metadata.get("identity_evidence_mode") or "").strip().upper() != DOCUMENTARY_EVIDENCE_MODE:
        raise PTLGovernanceConflict("The selected evidence is not registered as documentary identity evidence.")
    if integrity_runtime is None:
        raise PTLGovernanceConflict("The independent Artifact Integrity runtime is unavailable; documentary verification is blocked.")
    if int(getattr(integrity_runtime, "workspace_id", 0) or 0) != int(workspace_id):
        raise PTLGovernanceConflict("The documentary integrity runtime belongs to a different workspace.")
    integrity_session = getattr(integrity_runtime, "integrity_session", None)
    request_session = getattr(integrity_runtime, "session", None)
    storage = getattr(integrity_runtime, "storage", None)
    if integrity_session is None or integrity_session is request_session or not callable(getattr(storage, "get", None)):
        raise PTLGovernanceConflict("Documentary evidence requires a separate, workspace-bound AIV2 session and immutable storage.")

    uploader_id = int(document.get("uploaded_by_user_id") or 0)
    if uploader_id <= 0 or uploader_id == int(actor_user_id):
        raise PTLGovernanceConflict("The document uploader cannot independently review or retrieve the same identity document.")
    artifact_id, artifact_version, expected_fields = _artifact_contract(document)
    try:
        verified = verify_registered_artifact(
            integrity_session,
            workspace_id=int(workspace_id),
            artifact_id=artifact_id,
            artifact_version=artifact_version,
            expected_manifest_sha256=str(document["aiv2_manifest_sha256"]).lower(),
            expected_fields=expected_fields,
        )
        if (
            verified.get("verification_status") != "VERIFIED"
            or verified.get("signature_valid") is not True
            or verified.get("signing_key_trusted_at_issuance") is not True
            or verified.get("storage_immutable") is not True
        ):
            raise PTLGovernanceConflict("The documentary AIV2 manifest signature or trusted-key status is not valid.")
        content = storage.get(str(document["storage_pointer"]))
    except ArtifactIntegrityVerificationError as exc:
        raise PTLGovernanceConflict("The documentary evidence failed its independent AIV2 signature verification.") from exc
    except PTLGovernanceConflict:
        raise
    except Exception as exc:
        raise PTLGovernanceConflict("The original documentary evidence could not be read from immutable storage.") from exc

    digest = hashlib.sha256(content).hexdigest()
    if (
        digest != str(evidence_sha256 or "").lower()
        or digest != str(document["content_sha256"]).lower()
        or len(content) != int(document["byte_length"])
        or len(content) != int(verified["byte_length"])
    ):
        raise PTLGovernanceConflict("The documentary bytes do not match the Evidence Registry and signed AIV2 fingerprints.")

    return {
        "artifact_id": str(artifact_id),
        "artifact_version": artifact_version,
        "manifest_sha256": str(document["aiv2_manifest_sha256"]).lower(),
        "content_sha256": digest,
        "byte_length": len(content),
        "file_name": str(document["file_name"]),
        "media_type": str(document["media_type"]),
        "uploaded_by_user_id": int(document["uploaded_by_user_id"]),
        "content": content,
    }


def register_recipient_identity_document(
    db: Session,
    *,
    workspace_id: int,
    registration_id: UUID,
    actor_user_id: int,
    file_name: str,
    media_type: str,
    content: bytes,
    reason: str,
    integrity_runtime: Any,
) -> dict[str, Any]:
    """Preserve one source document in AIV2 and register its canonical evidence envelope."""
    normalized = inspect_recipient_identity_document(
        file_name=file_name,
        media_type=media_type,
        content=content,
    )
    reason_value = str(reason or "").strip()
    if not reason_value or len(reason_value) > 2000:
        raise PTLGovernanceValidationError("An evidence-submission reason of 1–2,000 characters is required.")

    registration = (
        db.query(PTLWorkspaceRecipientRegistrationV2)
        .filter(
            PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id,
            PTLWorkspaceRecipientRegistrationV2.registration_id == registration_id,
        )
        .with_for_update()
        .first()
    )
    if registration is None:
        raise PTLGovernanceNotFound("Recipient registration was not found in this workspace.")
    if registration.lifecycle_state not in {"PENDING_VERIFICATION", "SUSPENDED"}:
        raise PTLGovernanceConflict("Documentary evidence can be attached only to a pending or suspended recipient registration.")

    entity = (
        db.query(PTLRecipientEntityV2)
        .filter(PTLRecipientEntityV2.recipient_entity_id == registration.recipient_entity_id)
        .first()
    )
    if entity is None:
        raise PTLGovernanceNotFound("The canonical recipient identity was not found in this workspace.")

    existing = (
        db.query(EvidenceRegistryModel)
        .filter(
            EvidenceRegistryModel.workspace_id == workspace_id,
            EvidenceRegistryModel.evidence_hash == normalized["content_sha256"],
        )
        .first()
    )
    if existing is not None:
        existing_metadata = _mapping(existing.metadata_payload)
        existing_document = _mapping(existing_metadata.get("documentary_evidence"))
        if str(existing.lifecycle or "").upper() != "REGISTERED":
            raise PTLGovernanceConflict("These exact document bytes were previously archived; submit a new, distinct source document rather than reactivating rejected evidence.")
        if (
            str(existing_metadata.get("identity_evidence_mode") or "").upper() == DOCUMENTARY_EVIDENCE_MODE
            and str(existing_document.get("recipient_registration_id") or "") == str(registration_id)
            and str(existing_document.get("file_name") or "") == normalized["file_name"]
            and str(existing_document.get("media_type") or "") == normalized["media_type"]
        ):
            return {
                "workspace_id": workspace_id,
                "registration_id": str(registration_id),
                "canonical_evidence_id": str(existing.canonical_evidence_id),
                "evidence_version": int(existing.evidence_version),
                "evidence_sha256": str(existing.evidence_hash).lower(),
                "file_name": normalized["file_name"],
                "media_type": normalized["media_type"],
                "byte_length": normalized["byte_length"],
                "idempotent_replay": True,
            }
        raise PTLGovernanceConflict("These exact document bytes are already registered as different workspace evidence.")

    if integrity_runtime is None:
        raise PTLGovernanceConflict("Document onboarding is unavailable until the independent Artifact Integrity runtime is configured.")
    if int(getattr(integrity_runtime, "workspace_id", 0) or 0) != workspace_id:
        raise PTLGovernanceConflict("The Artifact Integrity runtime does not match the recipient workspace.")
    if getattr(integrity_runtime, "integrity_session", None) is getattr(integrity_runtime, "session", None):
        raise PTLGovernanceConflict("Document onboarding requires a separate Artifact Integrity persistence session.")

    digest = normalized["content_sha256"]
    artifact_id = uuid5(
        _DOCUMENT_NAMESPACE,
        f"ttl:ptl:recipient-identity-document:{workspace_id}:{registration_id}:{digest}",
    )
    canonical_evidence_id = "CE-" + uuid5(
        _DOCUMENT_NAMESPACE,
        f"ttl:ptl:recipient-evidence:{workspace_id}:{registration_id}:{digest}",
    ).hex.upper()
    now = datetime.now(timezone.utc)
    request = ProducerArtifactRegistration(
        workspace_id=workspace_id,
        producer_domain="PUBLIC_TRUST_LAYER",
        producer_kind="RECIPIENT_IDENTITY_DOCUMENT",
        producer_artifact_ref=str(artifact_id),
        producer_version="PTL_RECIPIENT_IDENTITY_DOCUMENT/1.0.0",
        artifact_version=1,
        artifact_role="RECIPIENT_IDENTITY_DOCUMENT",
        file_name=normalized["file_name"],
        media_type=normalized["media_type"],
        classification="CONFIDENTIAL",
        content=content,
        actor_user_id=actor_user_id,
        artifact_id=artifact_id,
        producer_metadata={"document_category": "LEGAL_ENTITY_IDENTITY", "source_method": "WORKSPACE_USER_UPLOAD"},
        created_at=now,
    )
    storage_key = (
        f"recipient-registry/{registration_id}/{artifact_id}/{normalized['file_name']}"
    )
    try:
        stored, artifact_registration = integrity_runtime.register_and_store(request, storage_key)
        if (
            str(getattr(stored, "sha256", "")).lower() != digest
            or int(getattr(stored, "byte_length", 0)) != normalized["byte_length"]
            or not str(getattr(stored, "key", "")).startswith("ttlcas1-")
        ):
            raise PTLGovernanceConflict("Immutable storage returned a receipt that does not match the uploaded document.")
        manifest_sha256 = str(getattr(artifact_registration, "manifest_sha256", "")).lower()
        verified = verify_registered_artifact(
            integrity_runtime.integrity_session,
            workspace_id=workspace_id,
            artifact_id=artifact_id,
            artifact_version=1,
            expected_manifest_sha256=manifest_sha256,
            expected_fields={
                "producer_domain": "PUBLIC_TRUST_LAYER",
                "producer_kind": "RECIPIENT_IDENTITY_DOCUMENT",
                "producer_artifact_ref": str(artifact_id),
                "producer_version": "PTL_RECIPIENT_IDENTITY_DOCUMENT/1.0.0",
                "artifact_role": "RECIPIENT_IDENTITY_DOCUMENT",
                "classification": "CONFIDENTIAL",
                "file_name": normalized["file_name"],
                "media_type": normalized["media_type"],
                "byte_length": normalized["byte_length"],
                "content_sha256": digest,
            },
        )
        if (
            verified.get("verification_status") != "VERIFIED"
            or verified.get("signature_valid") is not True
            or verified.get("signing_key_trusted_at_issuance") is not True
        ):
            raise PTLGovernanceConflict("The newly registered documentary artifact did not pass AIV2 signature verification.")
        readback = integrity_runtime.storage.get(stored.key)
        if hashlib.sha256(readback).hexdigest() != digest or readback != content:
            raise PTLGovernanceConflict("The immutable document failed read-after-write byte verification.")
        integrity_runtime.commit_integrity()
    except Exception:
        integrity_runtime.rollback_integrity()
        raise

    metadata = {
        "identity_evidence_mode": DOCUMENTARY_EVIDENCE_MODE,
        "institutional_source_record_type": "LEGAL_ENTITY",
        # This is explicitly a snapshot of the canonical recipient context,
        # not data extracted from or independently asserted by the uploaded file.
        # The independent reviewer must compare the original document to this
        # context and make an explicit attestation during verification.
        "documentary_recipient_identity_context": {
            "legal_name": entity.legal_name,
            "jurisdiction": entity.jurisdiction,
            "registry_authority": entity.registry_authority,
            "registry_reference": entity.external_registry_reference,
        },
        "documentary_evidence": {
            "schema_version": 1,
            "recipient_registration_id": str(registration_id),
            "recipient_entity_id": str(entity.recipient_entity_id),
            "aiv2_artifact_id": str(artifact_id),
            "aiv2_artifact_version": 1,
            "aiv2_manifest_sha256": manifest_sha256,
            "producer_domain": "PUBLIC_TRUST_LAYER",
            "producer_kind": "RECIPIENT_IDENTITY_DOCUMENT",
            "producer_artifact_ref": str(artifact_id),
            "producer_version": "PTL_RECIPIENT_IDENTITY_DOCUMENT/1.0.0",
            "artifact_role": "RECIPIENT_IDENTITY_DOCUMENT",
            "classification": "CONFIDENTIAL",
            "file_name": normalized["file_name"],
            "media_type": normalized["media_type"],
            "byte_length": normalized["byte_length"],
            "content_sha256": digest,
            "storage_pointer": stored.key,
            "uploaded_by_user_id": int(actor_user_id),
            "uploaded_at": now.isoformat(),
        },
    }
    evidence_record = EvidenceRegistryRecord(
        canonical_evidence_id=canonical_evidence_id,
        provider=ProviderIdentity(
            provider_name="TTL Secure Document Intake",
            provider_platform="TTL_SECURE_FILE_EXCHANGE",
        ),
        workspace_id=workspace_id,
        provider_id=str(registration.recipient_entity_id),
        evidence_hash=digest,
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        evidence_version=1,
        lifecycle=EvidenceLifecycle.REGISTERED,
        registered_at=now,
        metadata=metadata,
    )
    persistence = DatabaseEvidenceRegistryPersistence(session_factory=lambda: db)
    persistence.save(
        evidence_record,
        db_session=db,
        canonical_payload={
            "documentary_evidence": {
                "file_name": normalized["file_name"],
                "media_type": normalized["media_type"],
                "byte_length": normalized["byte_length"],
            }
        },
        provenance_payload={
            "origin": "WORKSPACE_USER_UPLOAD",
            "uploaded_by_user_id": int(actor_user_id),
            "uploaded_at": now.isoformat(),
            "aiv2_artifact_id": str(artifact_id),
            "aiv2_manifest_sha256": manifest_sha256,
        },
        payload_hash=digest,
        evidence_payload_size=normalized["byte_length"],
    )
    try:
        from app.services.public_trust_layer_v2.services.recipient_registry_service import (
            _append_registration_event,
        )
        _append_registration_event(
            db,
            registration=registration,
            actor_user_id=actor_user_id,
            event_type="EVIDENCE_ATTACHED",
            previous_state=registration.lifecycle_state,
            new_state=registration.lifecycle_state,
            reason=reason_value,
            evidence_source_type="DOCUMENTARY_EVIDENCE",
            evidence_reference=canonical_evidence_id,
            evidence_version=1,
            evidence_sha256=digest,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "workspace_id": workspace_id,
        "registration_id": str(registration_id),
        "canonical_evidence_id": canonical_evidence_id,
        "evidence_version": 1,
        "evidence_sha256": digest,
        "file_name": normalized["file_name"],
        "media_type": normalized["media_type"],
        "byte_length": normalized["byte_length"],
        "idempotent_replay": False,
    }


def list_recipient_identity_documents(
    db: Session,
    *,
    workspace_id: int,
    registration_id: UUID,
) -> dict[str, Any]:
    """List document metadata for one exact workspace registration."""
    registration = (
        db.query(PTLWorkspaceRecipientRegistrationV2)
        .filter(
            PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id,
            PTLWorkspaceRecipientRegistrationV2.registration_id == registration_id,
        )
        .first()
    )
    if registration is None:
        raise PTLGovernanceNotFound("Recipient registration was not found in this workspace.")
    rows = (
        db.query(EvidenceRegistryModel)
        .filter(
            EvidenceRegistryModel.workspace_id == workspace_id,
            EvidenceRegistryModel.evidence_type == "INSTITUTIONAL_SOURCE_RECORD",
        )
        .order_by(EvidenceRegistryModel.registered_at.desc())
        .limit(500)
        .all()
    )
    items: list[dict[str, Any]] = []
    for row in rows:
        metadata = _mapping(row.metadata_payload)
        document = _mapping(metadata.get("documentary_evidence"))
        if (
            str(metadata.get("identity_evidence_mode") or "").upper() != DOCUMENTARY_EVIDENCE_MODE
            or str(document.get("recipient_registration_id") or "") != str(registration_id)
        ):
            continue
        items.append({
            "canonical_evidence_id": str(row.canonical_evidence_id),
            "evidence_version": int(row.evidence_version),
            "evidence_sha256": str(row.evidence_hash).lower(),
            "lifecycle": str(row.lifecycle).upper(),
            "file_name": str(document.get("file_name") or ""),
            "media_type": str(document.get("media_type") or ""),
            "byte_length": int(document.get("byte_length") or 0),
            "uploaded_by_user_id": int(document.get("uploaded_by_user_id") or 0),
            "uploaded_at": document.get("uploaded_at"),
            "aiv2_manifest_sha256": str(document.get("aiv2_manifest_sha256") or ""),
        })
    return {"workspace_id": workspace_id, "registration_id": str(registration_id), "items": items, "count": len(items)}


def reject_recipient_identity_document(
    db: Session,
    *,
    workspace_id: int,
    registration_id: UUID,
    canonical_evidence_id: str,
    actor_user_id: int,
    reason: str,
) -> dict[str, Any]:
    """Reject, rather than delete, one document. Immutable bytes are retained."""
    reason_value = str(reason or "").strip()
    if not reason_value or len(reason_value) > 2000:
        raise PTLGovernanceValidationError("A document rejection reason of 1–2,000 characters is required.")
    registration = (
        db.query(PTLWorkspaceRecipientRegistrationV2)
        .filter(
            PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id,
            PTLWorkspaceRecipientRegistrationV2.registration_id == registration_id,
        )
        .with_for_update()
        .first()
    )
    if registration is None:
        raise PTLGovernanceNotFound("Recipient registration was not found in this workspace.")
    if int(registration.created_by_user_id) == int(actor_user_id):
        raise PTLGovernanceConflict("The recipient registration creator cannot independently reject its identity documents.")
    if registration.lifecycle_state not in {"PENDING_VERIFICATION", "SUSPENDED"}:
        raise PTLGovernanceConflict("Documentary evidence cannot be rejected after the recipient registration has been verified or revoked.")
    evidence = (
        db.query(EvidenceRegistryModel)
        .filter(
            EvidenceRegistryModel.workspace_id == workspace_id,
            EvidenceRegistryModel.canonical_evidence_id == canonical_evidence_id,
            EvidenceRegistryModel.evidence_type == "INSTITUTIONAL_SOURCE_RECORD",
        )
        .with_for_update()
        .first()
    )
    if evidence is None:
        raise PTLGovernanceNotFound("The documentary Evidence Registry record was not found in this workspace.")
    metadata = _mapping(evidence.metadata_payload)
    document = _mapping(metadata.get("documentary_evidence"))
    if (
        str(metadata.get("identity_evidence_mode") or "").upper() != DOCUMENTARY_EVIDENCE_MODE
        or str(document.get("recipient_registration_id") or "") != str(registration_id)
    ):
        raise PTLGovernanceNotFound("The document is not attached to this recipient registration.")
    if int(document.get("uploaded_by_user_id") or 0) in {0, int(actor_user_id)}:
        raise PTLGovernanceConflict("The uploader cannot review or reject their own documentary evidence.")
    inspected = (
        db.query(PTLWorkspaceRecipientEventV2)
        .filter(
            PTLWorkspaceRecipientEventV2.workspace_id == workspace_id,
            PTLWorkspaceRecipientEventV2.registration_id == registration_id,
            PTLWorkspaceRecipientEventV2.actor_user_id == actor_user_id,
            PTLWorkspaceRecipientEventV2.event_type == "EVIDENCE_ACCESSED",
            PTLWorkspaceRecipientEventV2.evidence_source_type == "DOCUMENTARY_EVIDENCE",
            PTLWorkspaceRecipientEventV2.evidence_reference == canonical_evidence_id,
            PTLWorkspaceRecipientEventV2.evidence_version == int(evidence.evidence_version),
            PTLWorkspaceRecipientEventV2.evidence_sha256 == str(evidence.evidence_hash).lower(),
        )
        .first()
    )
    if inspected is None:
        raise PTLGovernanceConflict("An independent reviewer must retrieve and inspect this exact document before rejecting it.")
    if str(evidence.lifecycle or "").upper() == "ARCHIVED":
        return {"workspace_id": workspace_id, "registration_id": str(registration_id), "canonical_evidence_id": canonical_evidence_id, "lifecycle": "ARCHIVED", "idempotent_replay": True}
    if str(evidence.lifecycle or "").upper() != "REGISTERED":
        raise PTLGovernanceConflict("Only currently registered documentary evidence may be rejected.")
    evidence.lifecycle = "ARCHIVED"
    try:
        from app.services.public_trust_layer_v2.services.recipient_registry_service import (
            _append_registration_event,
        )
        _append_registration_event(
            db,
            registration=registration,
            actor_user_id=actor_user_id,
            event_type="EVIDENCE_REJECTED",
            previous_state=registration.lifecycle_state,
            new_state=registration.lifecycle_state,
            reason=reason_value,
            evidence_source_type="DOCUMENTARY_EVIDENCE",
            evidence_reference=canonical_evidence_id,
            evidence_version=int(evidence.evidence_version),
            evidence_sha256=str(evidence.evidence_hash).lower(),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"workspace_id": workspace_id, "registration_id": str(registration_id), "canonical_evidence_id": canonical_evidence_id, "lifecycle": "ARCHIVED", "idempotent_replay": False}


def load_recipient_identity_document(
    db: Session,
    *,
    workspace_id: int,
    registration_id: UUID,
    canonical_evidence_id: str,
    integrity_runtime: Any,
    actor_user_id: int,
) -> dict[str, Any]:
    """Return original bytes only after revalidating the AIV2 signature and CAS hash."""
    registration = (
        db.query(PTLWorkspaceRecipientRegistrationV2)
        .filter(
            PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id,
            PTLWorkspaceRecipientRegistrationV2.registration_id == registration_id,
        )
        .first()
    )
    if registration is None:
        raise PTLGovernanceNotFound("Recipient registration was not found in this workspace.")
    if int(registration.created_by_user_id) == int(actor_user_id):
        raise PTLGovernanceConflict("The recipient registration creator cannot independently inspect its identity documents.")
    entity = (
        db.query(PTLRecipientEntityV2)
        .filter(PTLRecipientEntityV2.recipient_entity_id == registration.recipient_entity_id)
        .first()
    )
    if entity is None:
        raise PTLGovernanceNotFound("The canonical recipient identity was not found in this workspace.")
    evidence = (
        db.query(EvidenceRegistryModel)
        .filter(
            EvidenceRegistryModel.workspace_id == workspace_id,
            EvidenceRegistryModel.canonical_evidence_id == canonical_evidence_id,
        )
        .first()
    )
    if evidence is None:
        raise PTLGovernanceNotFound("The documentary Evidence Registry record was not found in this workspace.")
    metadata = _mapping(evidence.metadata_payload)
    document = _mapping(metadata.get("documentary_evidence"))
    if (
        str(metadata.get("identity_evidence_mode") or "").upper() != DOCUMENTARY_EVIDENCE_MODE
        or str(document.get("recipient_registration_id") or "") != str(registration_id)
        or str(document.get("recipient_entity_id") or "") != str(entity.recipient_entity_id)
        or str(evidence.evidence_type or "").upper() != "INSTITUTIONAL_SOURCE_RECORD"
        or str(evidence.lifecycle or "").upper() != "REGISTERED"
    ):
        raise PTLGovernanceNotFound("The requested evidence is not an active document attached to this recipient registration.")

    verified = verify_documentary_evidence(
        workspace_id=workspace_id,
        metadata=metadata,
        evidence_sha256=str(evidence.evidence_hash or ""),
        integrity_runtime=integrity_runtime,
        actor_user_id=actor_user_id,
    )
    try:
        from app.services.public_trust_layer_v2.services.recipient_registry_service import (
            _append_registration_event,
        )
        _append_registration_event(
            db,
            registration=registration,
            actor_user_id=actor_user_id,
            event_type="EVIDENCE_ACCESSED",
            previous_state=registration.lifecycle_state,
            new_state=registration.lifecycle_state,
            reason="Independent reviewer accessed the immutable recipient identity document.",
            evidence_source_type="DOCUMENTARY_EVIDENCE",
            evidence_reference=canonical_evidence_id,
            evidence_version=int(evidence.evidence_version),
            evidence_sha256=str(evidence.evidence_hash).lower(),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "file_name": verified["file_name"],
        "media_type": verified["media_type"],
        "content": verified["content"],
        "byte_length": verified["byte_length"],
        "content_sha256": verified["content_sha256"],
    }


__all__ = [
    "DOCUMENTARY_EVIDENCE_MODE",
    "MAX_RECIPIENT_IDENTITY_DOCUMENT_BYTES",
    "inspect_recipient_identity_document",
    "verify_documentary_evidence",
    "register_recipient_identity_document",
    "list_recipient_identity_documents",
    "reject_recipient_identity_document",
    "load_recipient_identity_document",
]
