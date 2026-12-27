"""Artifact-centric cryptographic verification for registered AIV2 records.

This module is shared by domain-authenticated verification surfaces. It reads
only the exact workspace/artifact/version record from the independent AIV2
session supplied by the request-bound runtime or verified workspace bridge.
It never reads or returns stored artifact bytes or storage locations.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from .canonical import canonical_json_sha256
from .contracts import (
    ArtifactIdentity,
    ArtifactManifest,
    CanonicalContentSnapshotReference,
    ComponentFingerprint,
    SignedArtifactManifest,
    SourceLineageReference,
    StorageReference,
)
from .key_registry import SqlAlchemySigningKeyDirectory
from .signing import verify_signed_manifest


_SELECT_INTEGRITY_RECORD = text("""
SELECT workspace_id, artifact_id, artifact_version, manifest_json,
       manifest_sha256, signature_algorithm, signing_key_id,
       manifest_signature_base64, content_sha256, byte_length, media_type,
       classification, created_at, storage_immutable, producer_domain,
       producer_kind, producer_artifact_ref, producer_version,
       artifact_role, producer_metadata_json, file_name
FROM public.ttl_artifact_integrity_records_v2
WHERE workspace_id = :workspace_id
  AND artifact_id = :artifact_id
  AND artifact_version = :artifact_version
""")


class ArtifactIntegrityVerificationError(RuntimeError):
    """Raised when an exact AIV2 record cannot be reconciled to its signature."""


def _mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise ArtifactIntegrityVerificationError("AIV2 JSON field is malformed") from exc
    return dict(value) if isinstance(value, Mapping) else {}


def _aware_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        result = value
    else:
        raw = str(value or "").strip()
        if not raw:
            raise ArtifactIntegrityVerificationError("AIV2 manifest timestamp is missing")
        try:
            result = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ArtifactIntegrityVerificationError("AIV2 manifest timestamp is invalid") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ArtifactIntegrityVerificationError("AIV2 manifest timestamp must be timezone-aware")
    return result.astimezone(timezone.utc)


def _build_signed_manifest(row: Mapping[str, Any]) -> SignedArtifactManifest:
    try:
        raw = _mapping(row["manifest_json"])
        identity_raw = _mapping(raw.get("identity"))
        identity = ArtifactIdentity(
            workspace_id=int(identity_raw["workspace_id"]),
            artifact_id=UUID(str(identity_raw["artifact_id"])),
            artifact_version=int(identity_raw["artifact_version"]),
            producer_domain=str(identity_raw["producer_domain"]),
            producer_kind=str(identity_raw["producer_kind"]),
            producer_artifact_ref=str(identity_raw["producer_artifact_ref"]),
            producer_version=str(identity_raw["producer_version"]),
        )
        storage_raw = _mapping(raw.get("storage_reference"))
        storage = StorageReference(
            provider=str(storage_raw["provider"]),
            key=str(storage_raw["key"]),
            version_id=storage_raw.get("version_id"),
            immutable=bool(storage_raw.get("immutable", True)),
        )
        canonical_snapshot = None
        canonical_raw = raw.get("canonical_snapshot")
        if canonical_raw is not None:
            canonical_map = _mapping(canonical_raw)
            canonical_storage_raw = _mapping(canonical_map.get("storage_reference"))
            canonical_snapshot = CanonicalContentSnapshotReference(
                storage_reference=StorageReference(
                    provider=str(canonical_storage_raw["provider"]),
                    key=str(canonical_storage_raw["key"]),
                    version_id=canonical_storage_raw.get("version_id"),
                    immutable=bool(canonical_storage_raw.get("immutable", True)),
                ),
                content_sha256=str(canonical_map["content_sha256"]),
                media_type=str(canonical_map["media_type"]),
                schema_id=str(canonical_map["schema_id"]),
                schema_version=int(canonical_map.get("schema_version", 1)),
            )
        source_lineage = tuple(
            SourceLineageReference(
                source_domain=str(item["source_domain"]),
                source_type=str(item["source_type"]),
                source_ref=str(item["source_ref"]),
                source_version=str(item["source_version"]),
                source_sha256=str(item["source_sha256"]),
                relationship=str(item["relationship"]),
            )
            for item in (raw.get("source_lineage") or [])
        )
        components = tuple(
            ComponentFingerprint(
                component_id=str(item["component_id"]),
                component_type=str(item["component_type"]),
                component_path=str(item.get("component_path") or ""),
                ordinal=int(item["ordinal"]),
                byte_length=int(item["byte_length"]),
                content_sha256=str(item["content_sha256"]),
                canonical_sha256=item.get("canonical_sha256"),
                media_type=item.get("media_type"),
                metadata=_mapping(item.get("metadata")),
            )
            for item in (raw.get("components") or [])
        )
        manifest = ArtifactManifest(
            identity=identity,
            artifact_role=str(raw["artifact_role"]),
            file_name=str(raw["file_name"]),
            media_type=str(raw["media_type"]),
            classification=str(raw["classification"]),
            byte_length=int(raw["byte_length"]),
            content_sha256=str(raw["content_sha256"]),
            canonical_content_sha256=str(raw["canonical_content_sha256"]),
            storage_reference=storage,
            created_at=_aware_datetime(raw["created_at"]),
            canonical_snapshot=canonical_snapshot,
            source_lineage=source_lineage,
            components=components,
            producer_metadata=_mapping(raw.get("producer_metadata")),
            canonicalization_id=str(raw.get("canonicalization_id", "TTL-CJSON-1")),
            schema_id=str(raw.get("schema_id", "ttl.artifact-integrity.manifest")),
            schema_version=int(raw.get("schema_version", 1)),
        )
        return SignedArtifactManifest(
            manifest=manifest,
            manifest_sha256=str(row["manifest_sha256"]).strip().lower(),
            signature_algorithm=str(row["signature_algorithm"]),
            signing_key_id=str(row["signing_key_id"]),
            signature_base64=str(row["manifest_signature_base64"]),
        )
    except ArtifactIntegrityVerificationError:
        raise
    except Exception as exc:
        raise ArtifactIntegrityVerificationError("AIV2 signed manifest is incomplete or malformed") from exc


def _normalise_field(name: str, value: Any) -> Any:
    if value is None:
        return None
    if name in {"workspace_id", "artifact_version", "byte_length"}:
        return int(value)
    if name in {"content_sha256", "manifest_sha256"}:
        return str(value).strip().lower()
    if name in {"producer_domain", "producer_kind", "artifact_role", "classification"}:
        return str(value).strip().upper()
    if name == "media_type":
        return str(value).split(";", 1)[0].strip().lower()
    return str(value)


def verify_registered_artifact(
    session: Session,
    *,
    workspace_id: int,
    artifact_id: UUID | str,
    artifact_version: int,
    expected_manifest_sha256: str | None = None,
    expected_fields: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify one exact AIV2 record and return a safe metadata-only projection.

    ``expected_fields`` lets the authenticated producer compare the record with
    its domain-owned immutable row. No broad scans or cross-workspace searches
    are performed.
    """
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ArtifactIntegrityVerificationError("A positive workspace identifier is required")
    if isinstance(artifact_version, bool) or not isinstance(artifact_version, int) or artifact_version <= 0:
        raise ArtifactIntegrityVerificationError("A positive artifact version is required")
    try:
        expected_id = UUID(str(artifact_id))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ArtifactIntegrityVerificationError("A valid artifact UUID is required") from exc

    row = session.execute(_SELECT_INTEGRITY_RECORD, {
        "workspace_id": workspace_id,
        "artifact_id": expected_id,
        "artifact_version": artifact_version,
    }).mappings().first()
    if row is None:
        raise ArtifactIntegrityVerificationError("The exact AIV2 artifact record is unavailable in the authorized workspace")

    signed = _build_signed_manifest(row)
    manifest = signed.manifest
    identity = manifest.identity
    if (
        identity.workspace_id != workspace_id
        or identity.artifact_id != expected_id
        or identity.artifact_version != artifact_version
    ):
        raise ArtifactIntegrityVerificationError("The signed manifest identity does not match the requested artifact version")

    manifest_digest = canonical_json_sha256(manifest)
    if manifest_digest != signed.manifest_sha256:
        raise ArtifactIntegrityVerificationError("The stored manifest digest does not match its canonical manifest")
    if expected_manifest_sha256 is not None:
        normalized_expected = str(expected_manifest_sha256).strip().lower()
        if len(normalized_expected) != 64 or manifest_digest != normalized_expected:
            raise ArtifactIntegrityVerificationError("The domain artifact and AIV2 manifest hashes do not match")

    # Reconcile the immutable AIV2 row itself to the signed manifest. This
    # protects against a database row whose metadata diverges from its signature.
    row_to_manifest = {
        "workspace_id": identity.workspace_id,
        "artifact_id": str(identity.artifact_id),
        "artifact_version": identity.artifact_version,
        "manifest_sha256": signed.manifest_sha256,
        "signature_algorithm": signed.signature_algorithm,
        "signing_key_id": signed.signing_key_id,
        "manifest_signature_base64": signed.signature_base64,
        "content_sha256": manifest.content_sha256,
        "byte_length": manifest.byte_length,
        "media_type": manifest.media_type,
        "classification": manifest.classification,
        "producer_domain": identity.producer_domain,
        "producer_kind": identity.producer_kind,
        "producer_artifact_ref": identity.producer_artifact_ref,
        "producer_version": identity.producer_version,
        "artifact_role": manifest.artifact_role,
        "file_name": manifest.file_name,
    }
    for field, expected in row_to_manifest.items():
        observed = row.get(field)
        if _normalise_field(field, observed) != _normalise_field(field, expected):
            raise ArtifactIntegrityVerificationError(f"AIV2 record field does not match its signed manifest: {field}")
    if row.get("storage_immutable") is not True or manifest.storage_reference.immutable is not True:
        raise ArtifactIntegrityVerificationError("The registered artifact storage reference is not immutable")
    if _mapping(row.get("producer_metadata_json")) != manifest.producer_metadata:
        raise ArtifactIntegrityVerificationError("AIV2 producer metadata does not match its signed manifest")

    for field, expected in (expected_fields or {}).items():
        if field not in row_to_manifest and field not in row:
            raise ArtifactIntegrityVerificationError(f"Unsupported AIV2 comparison field: {field}")
        observed = row.get(field)
        if _normalise_field(field, observed) != _normalise_field(field, expected):
            raise ArtifactIntegrityVerificationError(f"Domain artifact does not match AIV2 field: {field}")

    verification = verify_signed_manifest(signed, SqlAlchemySigningKeyDirectory(session))
    verified = (
        verification.signature_valid is True
        and verification.trusted is True
        and verification.status.value == "VALID"
    )
    return {
        "verification_status": "VERIFIED" if verified else "NOT_VERIFIED",
        "signature_valid": verification.signature_valid,
        "signing_key_trusted_at_issuance": bool(verification.trusted),
        "signature_algorithm": signed.signature_algorithm,
        "manifest_sha256": signed.manifest_sha256,
        "content_sha256": manifest.content_sha256,
        "byte_length": manifest.byte_length,
        "media_type": manifest.media_type,
        "artifact_id": str(identity.artifact_id),
        "artifact_version": int(identity.artifact_version),
        "artifact_role": manifest.artifact_role,
        "producer_domain": identity.producer_domain,
        "producer_kind": identity.producer_kind,
        "producer_artifact_ref": identity.producer_artifact_ref,
        # Producer version is signed AIV2 identity metadata. Domain registry
        # adapters persist it as provenance after this proof has been verified.
        "producer_version": identity.producer_version,
        "created_at": manifest.created_at.isoformat(),
        "storage_immutable": True,
    }


__all__ = ["ArtifactIntegrityVerificationError", "verify_registered_artifact"]
