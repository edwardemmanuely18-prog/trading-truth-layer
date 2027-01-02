"""Governed public verification of PTL verification-certificate integrity.

This service exposes proof metadata only. It never reads or returns artifact
bytes, storage pointers, producer lineage, workspace identifiers, or private
metadata. The caller owns both SQLAlchemy session and transaction lifecycles. Production
resolves the canonical TVS certificate and PTL source record; the isolated AIV2
session owns integrity records, signing-key reads, public grants, and events.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from time import perf_counter
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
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

_CERTIFICATE_RE = re.compile(r"^TVS2-[0-9A-Fa-f]{32}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_DEFAULT_GRANT_DAYS = 365
_MAX_GRANT_DAYS = 730
_PUBLIC_VERIFICATION_MODE_ENV = "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE"
_PERF_LOGGER = logging.getLogger("uvicorn.error")


def _log_public_integrity_stage(stage: str, started: float, **fields: Any) -> None:
    suffix = "".join(f" {key}={value}" for key, value in fields.items())
    _PERF_LOGGER.info(
        "ttl.public_verification.integrity stage=%s elapsed_ms=%.2f%s",
        stage,
        (perf_counter() - started) * 1000.0,
        suffix,
    )


def _public_verification_enabled() -> bool:
    return os.getenv(_PUBLIC_VERIFICATION_MODE_ENV, "DISABLED").strip().upper() == "ENABLED"

_LOCK_ARTIFACT = text("""
SELECT pg_advisory_xact_lock(
    hashtextextended(
        'ttl.ptl.public-artifact-verification.artifact.v2:' || CAST(:workspace_id AS text)
        || ':' || CAST(:ptl_artifact_id AS text) || ':' || CAST(:ptl_artifact_version AS text), 0
    )
)
""")
_LOCK_GRANT = text("""
SELECT pg_advisory_xact_lock(
    hashtextextended('ttl.ptl.public-artifact-verification.grant.v2:' || CAST(:verification_id AS text), 0)
)
""")

_SELECT_PTL_ARTIFACT = text("""
SELECT workspace_id, artifact_id, artifact_version, artifact_type,
       artifact_status, classification, publication_authorized,
       external_access_enabled, artifact_metadata_json, source_lineage_json,
       integrity_artifact_id, integrity_artifact_version,
       integrity_manifest_sha256, integrity_signing_key_id,
       content_sha256, byte_length, media_type, render_input_sha256
FROM public.ttl_ptl_artifacts_v2
WHERE workspace_id = :workspace_id
  AND artifact_id = :artifact_id
  AND artifact_version = :artifact_version
""")

_SELECT_INTEGRITY_RECORD = text("""
SELECT workspace_id, artifact_id, artifact_version, manifest_json,
       manifest_sha256, signature_algorithm, signing_key_id,
       manifest_signature_base64, content_sha256, byte_length, media_type,
       classification, created_at, storage_immutable, producer_domain,
       producer_kind, producer_artifact_ref, producer_version,
       artifact_role, producer_metadata_json
FROM public.ttl_artifact_integrity_records_v2
WHERE workspace_id = :workspace_id
  AND artifact_id = :artifact_id
  AND artifact_version = :artifact_version
""")

_RESOLVE_CERTIFICATE = text("""
SELECT workspace_id, claim_id, version_number, composite_snapshot_id
FROM public.ttl_resolve_public_ucs_certificate(:certificate_id)
""")

_FIND_ACTIVE_GRANT = text("""
SELECT g.verification_id, g.certificate_id, g.manifest_sha256,
       g.ptl_artifact_id, g.ptl_artifact_version, g.integrity_artifact_id,
       g.integrity_artifact_version, g.expires_at, g.created_at
FROM public.ttl_artifact_public_verification_grants_v2 AS g
WHERE g.workspace_id = :workspace_id
  AND g.ptl_artifact_id = :ptl_artifact_id
  AND g.ptl_artifact_version = :ptl_artifact_version
  AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
  AND NOT EXISTS (
      SELECT 1
      FROM public.ttl_artifact_public_verification_events_v2 AS e
      WHERE e.workspace_id = g.workspace_id
        AND e.verification_id = g.verification_id
        AND e.event_type = 'REVOKED'
  )
ORDER BY g.created_at DESC, g.verification_id
LIMIT 2
""")

_SELECT_PUBLIC_GRANT = text("""
SELECT g.workspace_id, g.verification_id, g.ptl_artifact_id,
       g.ptl_artifact_version, g.integrity_artifact_id,
       g.integrity_artifact_version, g.certificate_id,
       g.manifest_sha256, g.expires_at, g.created_at
FROM public.ttl_artifact_public_verification_grants_v2 AS g
WHERE g.certificate_id = :certificate_id
  AND g.workspace_id = NULLIF(current_setting('ttl.public_verification_workspace_id', true), '')::integer
  AND g.certificate_id = NULLIF(current_setting('ttl.public_verification_certificate_id', true), '')
  AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
  AND NOT EXISTS (
      SELECT 1
      FROM public.ttl_artifact_public_verification_events_v2 AS e
      WHERE e.workspace_id = g.workspace_id
        AND e.verification_id = g.verification_id
        AND e.event_type = 'REVOKED'
  )
ORDER BY g.created_at DESC, g.verification_id
LIMIT 101
""")

_SELECT_ANY_GRANT = text("""
SELECT g.verification_id, g.certificate_id, g.manifest_sha256,
       g.integrity_artifact_id, g.integrity_artifact_version,
       g.expires_at, g.created_at,
       EXISTS (
           SELECT 1 FROM public.ttl_artifact_public_verification_events_v2 AS e
           WHERE e.workspace_id = g.workspace_id
             AND e.verification_id = g.verification_id
             AND e.event_type = 'REVOKED'
       ) AS revoked
FROM public.ttl_artifact_public_verification_grants_v2 AS g
WHERE g.workspace_id = :workspace_id
  AND g.ptl_artifact_id = :ptl_artifact_id
  AND g.ptl_artifact_version = :ptl_artifact_version
ORDER BY g.created_at DESC, g.verification_id
LIMIT 101
""")

_SELECT_PUBLIC_GRANT_BY_REFERENCE = text("""
SELECT g.workspace_id, g.verification_id, g.ptl_artifact_id,
       g.ptl_artifact_version, g.integrity_artifact_id,
       g.integrity_artifact_version, g.certificate_id,
       g.manifest_sha256, g.expires_at, g.created_at
FROM public.ttl_artifact_public_verification_grants_v2 AS g
WHERE g.verification_id = :verification_id
  AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
  AND NOT EXISTS (
      SELECT 1
      FROM public.ttl_artifact_public_verification_events_v2 AS e
      WHERE e.workspace_id = g.workspace_id
        AND e.verification_id = g.verification_id
        AND e.event_type = 'REVOKED'
  )
LIMIT 2
""")

_INSERT_GRANT = text("""
INSERT INTO public.ttl_artifact_public_verification_grants_v2 (
    workspace_id, verification_id, ptl_artifact_id, ptl_artifact_version,
    integrity_artifact_id, integrity_artifact_version, certificate_id,
    manifest_sha256, created_by_user_id, expires_at
) VALUES (
    :workspace_id, :verification_id, :ptl_artifact_id, :ptl_artifact_version,
    :integrity_artifact_id, :integrity_artifact_version, :certificate_id,
    :manifest_sha256, :created_by_user_id, :expires_at
)
""")

_INSERT_EVENT = text("""
INSERT INTO public.ttl_artifact_public_verification_events_v2 (
    workspace_id, event_id, verification_id, certificate_id, event_type,
    reason, actor_user_id, event_sha256
) VALUES (
    :workspace_id, :event_id, :verification_id, :certificate_id, :event_type,
    :reason, :actor_user_id, :event_sha256
)
""")

_SELECT_GRANT_FOR_REVOKE = text("""
SELECT workspace_id, verification_id, ptl_artifact_id, ptl_artifact_version,
       certificate_id, manifest_sha256, expires_at, created_at
FROM public.ttl_artifact_public_verification_grants_v2
WHERE workspace_id = :workspace_id
  AND verification_id = :verification_id
  AND ptl_artifact_id = :ptl_artifact_id
FOR UPDATE
""")

_SELECT_REVOKED = text("""
SELECT 1
FROM public.ttl_artifact_public_verification_events_v2
WHERE workspace_id = :workspace_id
  AND verification_id = :verification_id
  AND event_type = 'REVOKED'
LIMIT 1
""")


class PublicArtifactVerificationError(RuntimeError):
    """Base error for a governed public artifact-verification grant."""


class PublicArtifactVerificationNotFound(PublicArtifactVerificationError):
    pass


class PublicArtifactVerificationConflict(PublicArtifactVerificationError):
    pass


class PublicArtifactVerificationValidationError(PublicArtifactVerificationError):
    pass


class PublicArtifactVerificationUnavailable(PublicArtifactVerificationError):
    pass


def _mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        value = json.loads(value)
    return dict(value) if isinstance(value, Mapping) else {}


def _aware_datetime(value: Any, label: str) -> datetime:
    if isinstance(value, datetime):
        result = value
    else:
        raw = str(value or "").strip()
        if not raw:
            raise ValueError(f"{label} is missing")
        result = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return result.astimezone(timezone.utc)


def _build_signed_manifest(row: Mapping[str, Any]) -> SignedArtifactManifest:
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
    canonical_raw = raw.get("canonical_snapshot")
    canonical_snapshot = None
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
        created_at=_aware_datetime(raw["created_at"], "manifest.created_at"),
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


def _verify_integrity_record(session: Session, record: Mapping[str, Any], *, workspace_id: int, artifact_id: UUID, artifact_version: int, expected_manifest_sha256: str) -> tuple[SignedArtifactManifest, Any]:
    signed = _build_signed_manifest(record)
    manifest = signed.manifest
    if signed.manifest_sha256 != expected_manifest_sha256.lower():
        raise PublicArtifactVerificationValidationError("The PTL artifact and integrity record manifest hashes do not match.")
    if (manifest.identity.workspace_id != workspace_id
        or manifest.identity.artifact_id != artifact_id
        or manifest.identity.artifact_version != artifact_version):
        raise PublicArtifactVerificationValidationError("The signed manifest identity does not match the PTL artifact link.")
    public_report_types = {
        "VERIFICATION_CERTIFICATE",
        "INSTITUTIONAL_CLAIM_REPORT",
        "ALLOCATOR_DUE_DILIGENCE_REPORT",
    }
    producer_kind = str(manifest.identity.producer_kind).strip().upper()
    if (manifest.identity.producer_domain != "PUBLIC_TRUST_LAYER"
        or producer_kind not in public_report_types
        or manifest.identity.producer_artifact_ref != str(artifact_id)):
        raise PublicArtifactVerificationValidationError("The signed manifest is not an eligible PTL public-verification report registration.")
    producer_metadata = manifest.producer_metadata
    if (str(producer_metadata.get("ptl_artifact_type") or "").strip().upper() != producer_kind
        or producer_metadata.get("ptl_artifact_status") != "GENERATED_INTERNAL_PREVIEW"
        or producer_metadata.get("ptl_publication_authorized") is not False
        or producer_metadata.get("ptl_external_access_enabled") is not False):
        raise PublicArtifactVerificationValidationError("The signed manifest does not match the PTL internal-preview boundary.")
    if (str(record["content_sha256"]).strip().lower() != manifest.content_sha256
        or int(record["byte_length"]) != manifest.byte_length
        or str(record["media_type"]).strip().lower() != manifest.media_type
        or str(record["classification"]).upper() != manifest.classification
        or str(record["producer_domain"]).upper() != manifest.identity.producer_domain
        or str(record["producer_kind"]).upper() != manifest.identity.producer_kind
        or str(record["producer_artifact_ref"]) != manifest.identity.producer_artifact_ref
        or str(record["producer_version"]) != manifest.identity.producer_version
        or str(record["artifact_role"]).upper() != manifest.artifact_role
        or manifest.artifact_role != "PTL_INTERNAL_ARTIFACT"
        or manifest.media_type != "application/pdf"
        or manifest.storage_reference.immutable is not True
        or record["storage_immutable"] is not True):
        raise PublicArtifactVerificationValidationError("The integrity record fields do not match the signed manifest.")
    result = verify_signed_manifest(signed, SqlAlchemySigningKeyDirectory(session))
    return signed, result


def _event_hash(*, workspace_id: int, event_id: UUID, verification_id: UUID, certificate_id: str | None, event_type: str, reason: str, actor_user_id: int) -> str:
    # Hash only fields persisted verbatim on the immutable event row. The
    # database-generated created_at timestamp remains a separate audit field.
    return canonical_json_sha256({
        "schema_id": "ttl.ptl.public-artifact-verification.event",
        "schema_version": 1,
        "workspace_id": workspace_id,
        "event_id": str(event_id),
        "verification_id": str(verification_id),
        "certificate_id": certificate_id,
        "event_type": event_type,
        "reason": reason,
        "actor_user_id": actor_user_id,
    })


def _validate_reason(reason: str) -> str:
    value = str(reason or "").strip()
    if not value or len(value) > 500:
        raise PublicArtifactVerificationValidationError("A reason of 1-500 characters is required.")
    return value


def _validate_verification_reference(value: UUID | str | None) -> UUID | None:
    if value is None:
        return None
    try:
        parsed = value if isinstance(value, UUID) else UUID(str(value).strip())
    except (TypeError, ValueError, AttributeError) as exc:
        raise PublicArtifactVerificationValidationError("The artifact verification reference must be a canonical UUID.") from exc
    if parsed.version != 4:
        raise PublicArtifactVerificationValidationError("The artifact verification reference must be a random UUIDv4 token.")
    return parsed


def _validate_expires_at(expires_at: datetime | None) -> datetime:
    now = datetime.now(timezone.utc)
    if expires_at is None:
        return now + timedelta(days=_DEFAULT_GRANT_DAYS)
    value = _aware_datetime(expires_at, "expires_at")
    if value <= now:
        raise PublicArtifactVerificationValidationError("expires_at must be in the future.")
    if value > now + timedelta(days=_MAX_GRANT_DAYS):
        raise PublicArtifactVerificationValidationError(f"expires_at may not exceed {_MAX_GRANT_DAYS} days.")
    return value


def _row_map(result: Any) -> list[Mapping[str, Any]]:
    return list(result.mappings().all())


def _validate_allocator_source_identity(
    internal_refs: Mapping[str, Any],
    *,
    workspace_id: int,
    source_rows: Any,
    signed_source_lineage: Any,
) -> None:
    """Reconcile every selected claim version to a signed AIV2 lineage entry.

    The PTL's protected source index is not trusted on its own. Each exact
    claim ID/version/snapshot must map to a source-reference token in the signed
    AIV2 manifest, and the render-input digest must be independently pinned.
    """
    source_workspace_id = internal_refs.get("workspace_id")
    if (
        isinstance(source_workspace_id, bool)
        or not isinstance(source_workspace_id, int)
        or source_workspace_id != workspace_id
    ):
        raise PublicArtifactVerificationValidationError(
            "The allocator report source lineage does not match the authorized workspace."
        )

    subject_id = str(internal_refs.get("subject_id") or "").strip()
    subject_version = internal_refs.get("subject_version")
    try:
        parsed_subject_id = UUID(subject_id)
    except (TypeError, ValueError, AttributeError) as exc:
        raise PublicArtifactVerificationValidationError(
            "The allocator report source lineage contains an invalid PTL subject identifier."
        ) from exc
    if parsed_subject_id.version != 4:
        raise PublicArtifactVerificationValidationError(
            "The allocator report PTL subject identifier must be a UUIDv4."
        )
    if isinstance(subject_version, bool) or not isinstance(subject_version, int) or subject_version <= 0:
        raise PublicArtifactVerificationValidationError(
            "The allocator report source lineage lacks a positive subject version."
        )

    selected_claims = internal_refs.get("claims")
    if not isinstance(selected_claims, list) or not selected_claims or len(selected_claims) > 100:
        raise PublicArtifactVerificationValidationError(
            "The allocator report must retain one to 100 explicitly selected canonical claim versions."
        )
    if not isinstance(source_rows, list):
        raise PublicArtifactVerificationValidationError(
            "The allocator report canonical source register is malformed."
        )
    claim_source_indices = {
        index for index, row in enumerate(source_rows)
        if isinstance(row, Mapping)
        and str(row.get("source_domain") or "").strip().upper() == "CLAIM_OPERATIONS_UCS"
        and str(row.get("object_type") or "").strip().upper() == "LOCKED_PUBLIC_CLAIM_VERSION"
    }
    if len(claim_source_indices) != len(selected_claims):
        raise PublicArtifactVerificationValidationError(
            "The allocator report selected-claim index does not match its canonical source register."
        )

    def _source_value(item: Any, key: str) -> Any:
        if isinstance(item, Mapping):
            return item.get(key)
        return getattr(item, key, None)

    signed_claim_sources: list[tuple[str, str, str, str, str]] = []
    for item in signed_source_lineage or ():
        signed_claim_sources.append((
            str(_source_value(item, "source_domain") or "").strip().upper(),
            str(_source_value(item, "source_type") or "").strip().upper(),
            str(_source_value(item, "source_ref") or "").strip(),
            str(_source_value(item, "source_version") or "").strip(),
            str(_source_value(item, "source_sha256") or "").strip().lower(),
        ))

    seen: set[tuple[int, int]] = set()
    used_sources: set[int] = set()
    for index, item in enumerate(selected_claims, start=1):
        if not isinstance(item, Mapping):
            raise PublicArtifactVerificationValidationError(
                f"Allocator report source claim {index} is malformed."
            )
        claim_id = item.get("claim_id")
        claim_version = item.get("version_number")
        snapshot_ref = str(item.get("ucs_snapshot_ref") or "").strip()
        if (
            isinstance(claim_id, bool)
            or not isinstance(claim_id, int)
            or claim_id <= 0
            or isinstance(claim_version, bool)
            or not isinstance(claim_version, int)
            or claim_version <= 0
            or not snapshot_ref
            or len(snapshot_ref) > 240
        ):
            raise PublicArtifactVerificationValidationError(
                f"Allocator report source claim {index} lacks an exact canonical claim-version reference."
            )
        identity = (claim_id, claim_version)
        if identity in seen:
            raise PublicArtifactVerificationValidationError(
                "The allocator report source lineage contains a duplicate canonical claim version."
            )
        seen.add(identity)

        matches: list[int] = []
        for source_index, row in enumerate(source_rows):
            if source_index in used_sources or not isinstance(row, Mapping):
                continue
            source_ref = str(row.get("source_ref") or "")
            source_domain = str(row.get("source_domain") or "").strip().upper()
            object_type = str(row.get("object_type") or "").strip().upper()
            source_version = str(row.get("source_version") or "").strip()
            source_snapshot = str(row.get("source_snapshot_ref") or "").strip()
            source_digest = str(row.get("content_sha256") or "").strip().lower()
            expected_ref_marker = f"· claim ID {claim_id} ·"
            expected_snapshot_marker = f"· snapshot {snapshot_ref}"
            if (
                source_domain != "CLAIM_OPERATIONS_UCS"
                or object_type != "LOCKED_PUBLIC_CLAIM_VERSION"
                or source_version != str(claim_version)
                or source_snapshot != snapshot_ref
                or expected_ref_marker not in source_ref
                or expected_snapshot_marker not in source_ref
                or not _SHA256_RE.fullmatch(source_digest)
            ):
                continue
            ref_token = "PTLREF-" + hashlib.sha256(source_ref.encode("utf-8")).hexdigest()
            signed_identity = (
                source_domain,
                object_type,
                ref_token,
                source_version,
                source_digest,
            )
            signed_identity_count = sum(
                1 for candidate in signed_claim_sources if candidate == signed_identity
            )
            if signed_identity_count == 1:
                matches.append(source_index)
            elif signed_identity_count > 1:
                raise PublicArtifactVerificationValidationError(
                    f"Allocator report claim {claim_id} version {claim_version} has duplicate signed source-lineage entries."
                )

        if len(matches) != 1:
            raise PublicArtifactVerificationValidationError(
                f"Allocator report claim {claim_id} version {claim_version} does not reconcile to one exact signed AIV2 source-lineage entry."
            )
        used_sources.add(matches[0])

    if used_sources != claim_source_indices:
        raise PublicArtifactVerificationValidationError(
            "The allocator report source register contains an unselected or unverified canonical claim."
        )



def issue_public_artifact_verification(
    session: Session,
    *,
    integrity_session: Session | None = None,
    workspace_id: int,
    ptl_artifact_id: UUID,
    ptl_artifact_version: int,
    actor_user_id: int,
    reason: str,
    expires_at: datetime | None = None,
    verification_id: UUID | str | None = None,
    automatic: bool = False,
    commit: bool = True,
) -> dict[str, Any]:
    """Issue an append-only proof for one PTL artifact version.

    Automatic enrollment is idempotent and never silently replaces a previously
    expired or revoked proof. The PTL row is resolved on the source database;
    the proof, signed manifest, key trust state and immutable event are persisted
    only in the independent AIV2 database.
    """
    normalized_reason = _validate_reason(reason)
    requested_verification_id = _validate_verification_reference(verification_id)
    for value, label in ((workspace_id, "workspace_id"), (actor_user_id, "actor_user_id"), (ptl_artifact_version, "artifact_version")):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise PublicArtifactVerificationValidationError(f"{label} must be a positive integer.")
    expires = _validate_expires_at(expires_at)
    persistence = integrity_session if integrity_session is not None else session
    if not _public_verification_enabled():
        raise PublicArtifactVerificationUnavailable("Public artifact verification is disabled by configuration.")
    require_workspace_public_trust_preference(session, workspace_id=workspace_id, preference="public_artifact_verification")
    try:
        ptl = session.execute(_SELECT_PTL_ARTIFACT, {
            "workspace_id": workspace_id,
            "artifact_id": ptl_artifact_id,
            "artifact_version": ptl_artifact_version,
        }).mappings().first()
        if ptl is None:
            raise PublicArtifactVerificationNotFound("The PTL artifact version was not found in this workspace.")
        if (str(ptl["artifact_type"] or "").strip().upper() not in {
            "VERIFICATION_CERTIFICATE",
            "INSTITUTIONAL_CLAIM_REPORT",
            "ALLOCATOR_DUE_DILIGENCE_REPORT",
        }
            or ptl["artifact_status"] != "GENERATED_INTERNAL_PREVIEW"
            or ptl["publication_authorized"] is not False
            or ptl["external_access_enabled"] is not False):
            raise PublicArtifactVerificationValidationError("Only unpublished verification certificates, institutional claim reports or allocator due-diligence reports are eligible for artifact proof verification.")
        integrity_id = ptl["integrity_artifact_id"]
        integrity_version = ptl["integrity_artifact_version"]
        manifest_digest = str(ptl["integrity_manifest_sha256"] or "").strip().lower()
        signing_key_id = str(ptl["integrity_signing_key_id"] or "").strip()
        if integrity_id is None or integrity_version is None or not _SHA256_RE.fullmatch(manifest_digest) or not signing_key_id:
            raise PublicArtifactVerificationValidationError("The PTL artifact has no complete shared-integrity registration link.")
        if str(integrity_id) != str(ptl_artifact_id) or int(integrity_version) != int(ptl_artifact_version):
            raise PublicArtifactVerificationValidationError("The PTL artifact and AIV2 record do not share the exact artifact-centric identity and version.")
        lineage = _mapping(ptl["source_lineage_json"])
        internal_refs = _mapping(lineage.get("internal_source_refs"))
        certificate_value = str(internal_refs.get("verification_certificate_id") or "").strip()
        certificate_id: str | None = certificate_value or None
        artifact_type = str(ptl["artifact_type"] or "").strip().upper()
        if certificate_id is not None and not _CERTIFICATE_RE.fullmatch(certificate_id):
            raise PublicArtifactVerificationValidationError("The PTL artifact contains a malformed TVS certificate identity.")
        if artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT":
            if certificate_id is not None:
                raise PublicArtifactVerificationValidationError(
                    "Allocator due-diligence reports use an artifact-specific proof, not a single TVS claim certificate."
                )
        else:
            if certificate_id is None and artifact_type != "INSTITUTIONAL_CLAIM_REPORT":
                raise PublicArtifactVerificationValidationError(
                    "Only an institutional claim report may use artifact-specific verification without a TVS certificate."
                )
            claim_id = internal_refs.get("claim_id")
            claim_version = internal_refs.get("version_number")
            if not isinstance(claim_id, int) or isinstance(claim_id, bool) or claim_id <= 0 or not isinstance(claim_version, int) or isinstance(claim_version, bool) or claim_version <= 0:
                raise PublicArtifactVerificationValidationError("The PTL artifact lacks an exact canonical claim-version reference.")
            if certificate_id is not None:
                located = session.execute(_RESOLVE_CERTIFICATE, {"certificate_id": certificate_id}).first()
                if located is None or int(located[0]) != workspace_id or int(located[1]) != claim_id or int(located[2]) != claim_version:
                    raise PublicArtifactVerificationValidationError("The canonical TVS certificate does not resolve to the PTL artifact's exact locked/public claim version.")
        artifact_metadata = _mapping(ptl["artifact_metadata_json"])
        stored_reference = _validate_verification_reference(artifact_metadata.get("public_artifact_proof_reference_id"))
        if requested_verification_id is not None and stored_reference is not None and requested_verification_id != stored_reference:
            raise PublicArtifactVerificationValidationError("The requested verification reference does not match the PTL artifact's immutable proof reference.")
        requested_verification_id = requested_verification_id or stored_reference
        integrity = persistence.execute(_SELECT_INTEGRITY_RECORD, {
            "workspace_id": workspace_id,
            "artifact_id": integrity_id,
            "artifact_version": integrity_version,
        }).mappings().first()
        if integrity is None:
            raise PublicArtifactVerificationValidationError("The linked shared-integrity record is unavailable in the authorized workspace.")
        if str(integrity["signing_key_id"]).strip() != signing_key_id:
            raise PublicArtifactVerificationValidationError("The PTL signing-key link does not match the immutable integrity record.")
        _signed, verification = _verify_integrity_record(
            persistence, integrity,
            workspace_id=workspace_id,
            artifact_id=integrity_id,
            artifact_version=int(integrity_version),
            expected_manifest_sha256=manifest_digest,
        )
        if verification.signature_valid is not True or verification.trusted is not True:
            raise PublicArtifactVerificationValidationError("The integrity signature is not valid and trusted at issuance time.")
        if artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT":
            render_input_sha256 = str(ptl.get("render_input_sha256") or "").strip().lower()
            lineage_snapshot_sha256 = str(lineage.get("snapshot_sha256") or "").strip().lower()
            signed_snapshot_sha256 = str(
                _signed.manifest.producer_metadata.get("ptl_render_input_sha256") or ""
            ).strip().lower()
            if (
                not _SHA256_RE.fullmatch(render_input_sha256)
                or lineage_snapshot_sha256 != render_input_sha256
                or signed_snapshot_sha256 != render_input_sha256
            ):
                raise PublicArtifactVerificationValidationError(
                    "The allocator report render-input digest does not reconcile to the signed AIV2 manifest."
                )
            signed_snapshot_refs = [
                reference for reference in _signed.manifest.source_lineage
                if reference.source_domain == "PUBLIC_TRUST_LAYER"
                and reference.source_type == "CANONICAL_RENDER_SNAPSHOT"
                and reference.source_sha256 == render_input_sha256
            ]
            if len(signed_snapshot_refs) != 1:
                raise PublicArtifactVerificationValidationError(
                    "The allocator report canonical render snapshot is not uniquely pinned in the signed manifest."
                )
            _validate_allocator_source_identity(
                internal_refs,
                workspace_id=workspace_id,
                source_rows=lineage.get("sources"),
                signed_source_lineage=_signed.manifest.source_lineage,
            )
        if (str(ptl["content_sha256"]).strip().lower() != _signed.manifest.content_sha256
            or int(ptl["byte_length"]) != _signed.manifest.byte_length
            or str(ptl["media_type"]).strip().lower() != _signed.manifest.media_type
            or str(ptl["classification"]).upper() != _signed.manifest.classification):
            raise PublicArtifactVerificationValidationError("The PTL artifact metadata does not match its signed integrity manifest.")
        persistence.execute(_LOCK_ARTIFACT, {
            "workspace_id": workspace_id,
            "ptl_artifact_id": ptl_artifact_id,
            "ptl_artifact_version": ptl_artifact_version,
        })
        active_rows = _row_map(persistence.execute(_FIND_ACTIVE_GRANT, {
            "workspace_id": workspace_id,
            "ptl_artifact_id": ptl_artifact_id,
            "ptl_artifact_version": ptl_artifact_version,
        }))
        if len(active_rows) > 1:
            raise PublicArtifactVerificationConflict("Multiple active proof grants exist for this exact PTL artifact version; manual reconciliation is required.")
        if active_rows:
            existing = active_rows[0]
            existing_certificate_id = str(existing["certificate_id"]).strip() if existing["certificate_id"] else None
            if (str(existing["manifest_sha256"]).strip().lower() == manifest_digest
                and existing_certificate_id == certificate_id
                and str(existing["integrity_artifact_id"]) == str(integrity_id)
                and int(existing["integrity_artifact_version"]) == int(integrity_version)
                and (requested_verification_id is None or str(existing["verification_id"]) == str(requested_verification_id))):
                persistence.rollback()
                resolved_id = str(existing["verification_id"])
                return {
                    "verification_id": resolved_id,
                    "certificate_id": certificate_id,
                    "ptl_artifact_id": str(ptl_artifact_id),
                    "ptl_artifact_version": int(ptl_artifact_version),
                    "manifest_sha256": manifest_digest,
                    "verification_path": f"/verify/claim/{certificate_id}" if certificate_id else f"/verify/artifact/{resolved_id}",
                    "expires_at": existing["expires_at"].isoformat() if existing["expires_at"] else None,
                    "status": "ACTIVE",
                    "idempotent": True,
                }
            raise PublicArtifactVerificationConflict("A different active proof grant already exists for this exact PTL artifact version.")
        if automatic:
            historical_rows = _row_map(persistence.execute(_SELECT_ANY_GRANT, {
                "workspace_id": workspace_id,
                "ptl_artifact_id": ptl_artifact_id,
                "ptl_artifact_version": ptl_artifact_version,
            }))
            if historical_rows:
                raise PublicArtifactVerificationConflict("A previous proof grant exists but is no longer active; automatic enrollment will not override an expiry or revocation history.")
        verification_id = requested_verification_id or uuid4()
        persistence.execute(_INSERT_GRANT, {
            "workspace_id": workspace_id,
            "verification_id": verification_id,
            "ptl_artifact_id": ptl_artifact_id,
            "ptl_artifact_version": ptl_artifact_version,
            "integrity_artifact_id": integrity_id,
            "integrity_artifact_version": integrity_version,
            "certificate_id": certificate_id,
            "manifest_sha256": manifest_digest,
            "created_by_user_id": actor_user_id,
            "expires_at": expires,
        })
        event_id = uuid4()
        persistence.execute(_INSERT_EVENT, {
            "workspace_id": workspace_id,
            "event_id": event_id,
            "verification_id": verification_id,
            "certificate_id": certificate_id,
            "event_type": "ISSUED",
            "reason": normalized_reason,
            "actor_user_id": actor_user_id,
            "event_sha256": _event_hash(
                workspace_id=workspace_id, event_id=event_id, verification_id=verification_id,
                certificate_id=certificate_id, event_type="ISSUED",
                reason=normalized_reason, actor_user_id=actor_user_id,
            ),
        })
        if commit:
            persistence.commit()
        return {
            "verification_id": str(verification_id),
            "certificate_id": certificate_id,
            "ptl_artifact_id": str(ptl_artifact_id),
            "ptl_artifact_version": int(ptl_artifact_version),
            "manifest_sha256": manifest_digest,
            "verification_path": f"/verify/claim/{certificate_id}" if certificate_id else f"/verify/artifact/{verification_id}",
            "expires_at": expires.isoformat(),
            "status": "ACTIVE" if commit else "PREPARED",
            "commit_pending": not commit,
            "idempotent": False,
        }
    except Exception:
        if persistence.in_transaction():
            persistence.rollback()
        raise


def ensure_public_artifact_verification(
    session: Session,
    *,
    integrity_session: Session,
    workspace_id: int,
    ptl_artifact_id: UUID,
    ptl_artifact_version: int,
    actor_user_id: int,
    verification_id: UUID | str | None = None,
    commit: bool = True,
) -> dict[str, Any]:
    """Automatically enroll an eligible, committed PTL report exactly once.

    The random verification reference is created and persisted on the PTL row
    before PDF rendering. This helper verifies that source row and the exact
    AIV2 Ed25519 manifest, then appends the grant and ISSUED event on AIV2.
    """
    # Keep the workspace preference lookup lazy with the optional proof path.
    # This function is invoked after artifact rendering/registration and must
    # fail closed when the workspace has not enabled public artifact verification.
    from app.services.workspace_settings_v2.public_trust_preferences import (
        workspace_public_trust_preference_enabled,
    )

    if not workspace_public_trust_preference_enabled(session, workspace_id=workspace_id, preference="public_artifact_verification"):
        return {"status": "DISABLED", "idempotent": True}
    return issue_public_artifact_verification(
        session,
        integrity_session=integrity_session,
        workspace_id=workspace_id,
        ptl_artifact_id=ptl_artifact_id,
        ptl_artifact_version=ptl_artifact_version,
        actor_user_id=actor_user_id,
        reason="Automatically enrolled after successful PTL report generation and AIV2 registration.",
        verification_id=verification_id,
        automatic=True,
        commit=commit,
    )


def revoke_public_artifact_verification(
    session: Session,
    *,
    integrity_session: Session | None = None,
    workspace_id: int,
    ptl_artifact_id: UUID,
    verification_id: UUID,
    actor_user_id: int,
    reason: str,
) -> dict[str, Any]:
    """Revoke a proof grant through one immutable REVOKED event."""
    normalized_reason = _validate_reason(reason)
    persistence = integrity_session if integrity_session is not None else session
    try:
        persistence.execute(_LOCK_GRANT, {"verification_id": verification_id})
        grant = persistence.execute(_SELECT_GRANT_FOR_REVOKE, {
            "workspace_id": workspace_id,
            "verification_id": verification_id,
            "ptl_artifact_id": ptl_artifact_id,
        }).mappings().first()
        if grant is None:
            raise PublicArtifactVerificationNotFound("The public artifact-verification grant was not found for this PTL artifact.")
        revoked = persistence.execute(_SELECT_REVOKED, {
            "workspace_id": workspace_id,
            "verification_id": verification_id,
        }).first()
        if revoked is not None:
            persistence.rollback()
            return {
                "verification_id": str(verification_id),
                "certificate_id": grant["certificate_id"],
                "status": "REVOKED",
                "idempotent": True,
            }
        event_id = uuid4()
        persistence.execute(_INSERT_EVENT, {
            "workspace_id": workspace_id,
            "event_id": event_id,
            "verification_id": verification_id,
            "certificate_id": grant["certificate_id"],
            "event_type": "REVOKED",
            "reason": normalized_reason,
            "actor_user_id": actor_user_id,
            "event_sha256": _event_hash(
                workspace_id=workspace_id, event_id=event_id, verification_id=verification_id,
                certificate_id=str(grant["certificate_id"]) if grant["certificate_id"] else None, event_type="REVOKED",
                reason=normalized_reason, actor_user_id=actor_user_id,
            ),
        })
        persistence.commit()
        return {
            "verification_id": str(verification_id),
            "certificate_id": grant["certificate_id"],
            "status": "REVOKED",
            "idempotent": False,
        }
    except Exception:
        if persistence.in_transaction():
            persistence.rollback()
        raise


def resolve_public_artifact_integrity_projections(
    session: Session, *, certificate_id: str,
) -> list[dict[str, Any]]:
    """Return every independently verified proof granted for one public TVS certificate.

    Proofs are resolved by their individual PTL artifact and AIV2 identities. The
    result is bounded to 100 records; exceeding that bound fails closed rather
    than silently truncating the public integrity projection.
    """
    total_started = perf_counter()
    try:
        stage_started = perf_counter()
        enabled = _public_verification_enabled()
        certificate_valid = bool(_CERTIFICATE_RE.fullmatch(str(certificate_id or "")))
        _log_public_integrity_stage("eligibility_configuration", stage_started)
        if not enabled or not certificate_valid:
            return []

        stage_started = perf_counter()
        grants = _row_map(session.execute(_SELECT_PUBLIC_GRANT, {"certificate_id": certificate_id}))
        _log_public_integrity_stage("public_grant_lookup", stage_started, rows=len(grants))
        if not grants:
            return []
        if len(grants) > 100:
            raise PublicArtifactVerificationUnavailable(
                "The certificate has more active artifact proofs than the public verification limit permits."
            )

        projections: list[dict[str, Any]] = []
        seen_artifact_versions: set[tuple[str, int]] = set()
        for grant in grants:
            ptl_artifact_id = str(grant["ptl_artifact_id"])
            ptl_artifact_version = int(grant["ptl_artifact_version"])
            identity_key = (ptl_artifact_id, ptl_artifact_version)
            if identity_key in seen_artifact_versions:
                raise PublicArtifactVerificationUnavailable(
                    "The certificate has duplicate active grants for one artifact version; public proof resolution is unavailable."
                )
            seen_artifact_versions.add(identity_key)
            if (ptl_artifact_id != str(grant["integrity_artifact_id"])
                or ptl_artifact_version != int(grant["integrity_artifact_version"])):
                projections.append({
                    "artifact_version": ptl_artifact_version,
                    "manifest_sha256": str(grant["manifest_sha256"]).strip().lower(),
                    "verification_status": "NOT_VERIFIED",
                    "signature_valid": False,
                    "signing_key_trusted_at_issuance": False,
                    "signature_algorithm": "ED25519",
                    "content_sha256": None,
                    "byte_length": None,
                    "media_type": None,
                    "artifact_type": "UNKNOWN",
                    "artifact_role": "PTL_ARTIFACT_PROOF",
                    "created_at": None,
                    "scope_notice": "The registered artifact proof does not resolve to the same artifact-centric identity. No document or internal storage details are disclosed.",
                })
                continue
            proof_base = {
                "artifact_version": ptl_artifact_version,
                "manifest_sha256": str(grant["manifest_sha256"]).strip().lower(),
            }
            stage_started = perf_counter()
            record = session.execute(_SELECT_INTEGRITY_RECORD, {
                "workspace_id": grant["workspace_id"],
                "artifact_id": grant["integrity_artifact_id"],
                "artifact_version": grant["integrity_artifact_version"],
            }).mappings().first()
            _log_public_integrity_stage(
                "integrity_record_lookup", stage_started,
                found=record is not None,
                artifact_version=ptl_artifact_version,
            )
            if record is None:
                projections.append({
                    **proof_base,
                    "verification_status": "NOT_VERIFIED",
                    "signature_valid": False,
                    "signing_key_trusted_at_issuance": False,
                    "signature_algorithm": "ED25519",
                    "content_sha256": None,
                    "byte_length": None,
                    "media_type": None,
                    "artifact_type": "UNKNOWN",
                    "artifact_role": "PTL_ARTIFACT_PROOF",
                    "created_at": None,
                    "scope_notice": "The registered artifact proof could not be resolved. No document or internal storage details are disclosed.",
                })
                continue

            try:
                try:
                    stage_started = perf_counter()
                    signed, result = _verify_integrity_record(
                        session, record,
                        workspace_id=int(grant["workspace_id"]),
                        artifact_id=grant["integrity_artifact_id"],
                        artifact_version=int(grant["integrity_artifact_version"]),
                        expected_manifest_sha256=str(grant["manifest_sha256"]).strip().lower(),
                    )
                finally:
                    _log_public_integrity_stage("signature_and_manifest_verification", stage_started)

                artifact_type = str(signed.manifest.producer_metadata.get("ptl_artifact_type") or "").strip().upper()
                role_by_type = {
                    "VERIFICATION_CERTIFICATE": "PTL_VERIFICATION_CERTIFICATE",
                    "INSTITUTIONAL_CLAIM_REPORT": "PTL_INSTITUTIONAL_CLAIM_REPORT",
                    "ALLOCATOR_DUE_DILIGENCE_REPORT": "PTL_ALLOCATOR_DUE_DILIGENCE_REPORT",
                }
                verified = (
                    result.signature_valid is True
                    and result.trusted is True
                    and result.status.value == "VALID"
                    and artifact_type in role_by_type
                )
                projections.append({
                    **proof_base,
                    "verification_status": "VERIFIED" if verified else "NOT_VERIFIED",
                    "signature_valid": result.signature_valid,
                    "signing_key_trusted_at_issuance": bool(result.trusted),
                    "signature_algorithm": signed.signature_algorithm,
                    "content_sha256": signed.manifest.content_sha256,
                    "byte_length": signed.manifest.byte_length,
                    "media_type": signed.manifest.media_type,
                    "artifact_type": artifact_type,
                    "artifact_role": role_by_type.get(artifact_type, "PTL_ARTIFACT_PROOF"),
                    "created_at": signed.manifest.created_at.isoformat(),
                    "scope_notice": (
                        "This check verifies the registered artifact's Ed25519 signature and exact content fingerprint. "
                        "It does not evaluate the underlying claim, publish the document, or authorize its distribution."
                    ),
                })
            except SQLAlchemyError:
                raise
            except Exception:
                # Public output is generic; do not disclose storage, signing-key directory,
                # producer metadata, workspace identifiers or internal exception detail.
                projections.append({
                    **proof_base,
                    "verification_status": "NOT_VERIFIED",
                    "signature_valid": False,
                    "signing_key_trusted_at_issuance": False,
                    "signature_algorithm": "ED25519",
                    "content_sha256": None,
                    "byte_length": None,
                    "media_type": None,
                    "artifact_type": "UNKNOWN",
                    "artifact_role": "PTL_ARTIFACT_PROOF",
                    "created_at": None,
                    "scope_notice": "The registered artifact proof could not be verified. No document or internal storage details are disclosed.",
                })
        return projections
    finally:
        _log_public_integrity_stage("total", total_started)


def resolve_public_artifact_integrity_projection_by_reference(
    session: Session, *, verification_id: UUID | str, include_workspace_id: bool = False,
) -> dict[str, Any] | None:
    """Resolve one opaque artifact proof reference without requiring a TVS certificate.

    The reference is a UUIDv4 bearer locator. RLS is narrowed to that single
    reference for the lifetime of the current AIV2 transaction; only the grant,
    its event history and its exact signed integrity record are visible.
    """
    if not _public_verification_enabled():
        return None
    parsed_reference = _validate_verification_reference(verification_id)
    if parsed_reference is None:
        return None
    try:
        session.execute(text("SELECT set_config('ttl.public_verification_verification_id', :verification_id, true)"), {
            "verification_id": str(parsed_reference),
        })
        grants = _row_map(session.execute(_SELECT_PUBLIC_GRANT_BY_REFERENCE, {
            "verification_id": parsed_reference,
        }))
        if not grants:
            return None
        if len(grants) != 1:
            raise PublicArtifactVerificationUnavailable("The artifact verification reference is not unique.")
        grant = grants[0]
        if (
            str(grant["ptl_artifact_id"]) != str(grant["integrity_artifact_id"])
            or int(grant["ptl_artifact_version"]) != int(grant["integrity_artifact_version"])
        ):
            return {
                "verification_id": str(grant["verification_id"]),
                **({"_workspace_id": int(grant["workspace_id"])} if include_workspace_id else {}),
                "verification_status": "NOT_VERIFIED",
                "signature_valid": False,
                "signing_key_trusted_at_issuance": False,
                "signature_algorithm": "ED25519",
                "manifest_sha256": str(grant["manifest_sha256"]).strip().lower(),
                "content_sha256": None,
                "byte_length": None,
                "media_type": None,
                "artifact_role": "PTL_ARTIFACT_PROOF",
                "artifact_type": "UNKNOWN",
                "artifact_version": int(grant["ptl_artifact_version"]),
                "created_at": None,
                "scope_notice": "The PTL and signed integrity artifact identities do not match. No document or internal storage details are disclosed.",
            }
        record = session.execute(_SELECT_INTEGRITY_RECORD, {
            "workspace_id": grant["workspace_id"],
            "artifact_id": grant["integrity_artifact_id"],
            "artifact_version": grant["integrity_artifact_version"],
        }).mappings().first()
        if record is None:
            return {
                "verification_id": str(grant["verification_id"]),
                **({"_workspace_id": int(grant["workspace_id"])} if include_workspace_id else {}),
                "verification_status": "NOT_VERIFIED",
                "signature_valid": False,
                "signing_key_trusted_at_issuance": False,
                "signature_algorithm": "ED25519",
                "manifest_sha256": str(grant["manifest_sha256"]).strip().lower(),
                "content_sha256": None,
                "byte_length": None,
                "media_type": None,
                "artifact_role": "PTL_ARTIFACT_PROOF",
                "artifact_type": "UNKNOWN",
                "artifact_version": int(grant["ptl_artifact_version"]),
                "created_at": None,
                "scope_notice": "The registered artifact proof could not be resolved. No document or internal storage details are disclosed.",
            }
        try:
            signed, result = _verify_integrity_record(
                session, record,
                workspace_id=int(grant["workspace_id"]),
                artifact_id=grant["integrity_artifact_id"],
                artifact_version=int(grant["integrity_artifact_version"]),
                expected_manifest_sha256=str(grant["manifest_sha256"]).strip().lower(),
            )
            artifact_type = str(signed.manifest.producer_metadata.get("ptl_artifact_type") or "").strip().upper()
            role_by_type = {
                "VERIFICATION_CERTIFICATE": "PTL_VERIFICATION_CERTIFICATE",
                "INSTITUTIONAL_CLAIM_REPORT": "PTL_INSTITUTIONAL_CLAIM_REPORT",
                "ALLOCATOR_DUE_DILIGENCE_REPORT": "PTL_ALLOCATOR_DUE_DILIGENCE_REPORT",
            }
            verified = (
                result.signature_valid is True
                and result.trusted is True
                and result.status.value == "VALID"
                and artifact_type in role_by_type
            )
            return {
                "verification_id": str(grant["verification_id"]),
                **({"_workspace_id": int(grant["workspace_id"])} if include_workspace_id else {}),
                "verification_status": "VERIFIED" if verified else "NOT_VERIFIED",
                "signature_valid": result.signature_valid,
                "signing_key_trusted_at_issuance": bool(result.trusted),
                "signature_algorithm": signed.signature_algorithm,
                "manifest_sha256": str(grant["manifest_sha256"]).strip().lower(),
                "content_sha256": signed.manifest.content_sha256,
                "byte_length": signed.manifest.byte_length,
                "media_type": signed.manifest.media_type,
                "artifact_role": role_by_type.get(artifact_type, "PTL_ARTIFACT_PROOF"),
                "artifact_type": artifact_type,
                "artifact_version": int(grant["ptl_artifact_version"]),
                "created_at": signed.manifest.created_at.isoformat(),
                "scope_notice": (
                    "This check verifies the registered report artifact's Ed25519 signature and exact content fingerprint. "
                    "It does not evaluate the underlying claim, publish the document, or authorize its distribution."
                ),
            }
        except SQLAlchemyError:
            raise
        except Exception:
            return {
                "verification_id": str(grant["verification_id"]),
                **({"_workspace_id": int(grant["workspace_id"])} if include_workspace_id else {}),
                "verification_status": "NOT_VERIFIED",
                "signature_valid": False,
                "signing_key_trusted_at_issuance": False,
                "signature_algorithm": "ED25519",
                "manifest_sha256": str(grant["manifest_sha256"]).strip().lower(),
                "content_sha256": None,
                "byte_length": None,
                "media_type": None,
                "artifact_role": "PTL_ARTIFACT_PROOF",
                "artifact_type": "UNKNOWN",
                "artifact_version": int(grant["ptl_artifact_version"]),
                "created_at": None,
                "scope_notice": "The registered artifact proof could not be verified. No document or internal storage details are disclosed.",
            }
    except SQLAlchemyError:
        raise


def resolve_public_artifact_integrity_projection(
    session: Session, *, certificate_id: str,
) -> dict[str, Any] | None:
    """Backward-compatible singular projection; new clients should use the plural API."""
    projections = resolve_public_artifact_integrity_projections(session, certificate_id=certificate_id)
    return projections[0] if projections else None


__all__ = [
    "PublicArtifactVerificationError",
    "PublicArtifactVerificationNotFound",
    "PublicArtifactVerificationConflict",
    "PublicArtifactVerificationValidationError",
    "PublicArtifactVerificationUnavailable",
    "issue_public_artifact_verification",
    "ensure_public_artifact_verification",
    "revoke_public_artifact_verification",
    "resolve_public_artifact_integrity_projection_by_reference",
    "resolve_public_artifact_integrity_projection",
    "resolve_public_artifact_integrity_projections",
]
