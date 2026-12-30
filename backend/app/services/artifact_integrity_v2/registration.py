"""Transactional producer registration orchestration for TTL V2 artifacts.

This layer is intentionally producer-neutral. Producer services supply the
final bytes and their authoritative identity, workspace and classification.
The caller owns the SQLAlchemy transaction and must establish
``ttl.workspace_id`` before invoking this service.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Mapping, Sequence
from uuid import UUID, uuid5

from sqlalchemy import text
from sqlalchemy.orm import Session

from .canonical import canonical_json_bytes
from .content_adapter_registry import ContentAdapterRegistry
from .contracts import (
    ArtifactIdentity,
    ArtifactManifest,
    SourceLineageReference,
)
from .preservation import ArtifactPreservationService
from .repository import ArtifactIntegrityRepository
from .signing import Ed25519ManifestSigner

_REGISTRATION_NAMESPACE = UUID("a9f991b3-6f7e-4da6-a47c-b5c8d2a2a941")
_SELECT_WORKSPACE = text(
    "SELECT NULLIF(current_setting('ttl.workspace_id', true), '')::integer AS workspace_id"
)
_LOCK_REGISTRATION = text(
    "SELECT pg_advisory_xact_lock(hashtextextended(:lock_material, 0))"
)
_SELECT_EXISTING = text("""
SELECT artifact_id, artifact_version, registration_key, producer_domain, producer_kind,
       producer_artifact_ref, producer_version, artifact_role, file_name,
       media_type, classification, byte_length, content_sha256,
       canonical_content_sha256, manifest_sha256, signing_key_id,
       manifest_json, source_lineage_json, producer_metadata_json
FROM public.ttl_artifact_integrity_records_v2
WHERE workspace_id = :workspace_id AND registration_key = :registration_key
""")

_FORBIDDEN_METADATA_KEY_PARTS = (
    "secret", "token", "password", "credential", "authorization", "cookie",
    "private", "api_key", "apikey", "access_key", "refresh_key", "passphrase",
)


class ArtifactRegistrationError(RuntimeError):
    """Artifact registration could not be completed safely."""


class WorkspaceContextMismatch(ArtifactRegistrationError):
    """The transaction-local workspace context does not match the producer request."""


class RegistrationIdempotencyConflict(ArtifactRegistrationError):
    """The same producer/version key was reused for different artifact content or metadata."""


class SensitiveProducerMetadataError(ValueError):
    """Producer metadata contains a field that must not enter a signed manifest."""


@dataclass(frozen=True, slots=True)
class ProducerArtifactRegistration:
    """Authoritative inputs supplied by one V2 artifact producer.

    ``artifact_version`` is the immutable version within a producer artifact.
    ``producer_version`` identifies the producer's own contract/build version.
    ``artifact_id`` may be supplied when the producing domain already owns a
    stable UUID; otherwise a deterministic UUID is derived from producer identity.
    """

    workspace_id: int
    producer_domain: str
    producer_kind: str
    producer_artifact_ref: str
    producer_version: str
    artifact_version: int
    artifact_role: str
    file_name: str
    media_type: str
    classification: str
    content: bytes = field(repr=False)
    actor_user_id: int | None = None
    artifact_id: UUID | None = None
    source_lineage: tuple[SourceLineageReference, ...] = ()
    producer_metadata: Mapping[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if isinstance(self.workspace_id, bool) or not isinstance(self.workspace_id, int) or self.workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer")
        if isinstance(self.artifact_version, bool) or not isinstance(self.artifact_version, int) or self.artifact_version <= 0:
            raise ValueError("artifact_version must be a positive integer")
        if self.actor_user_id is not None and (
            isinstance(self.actor_user_id, bool) or not isinstance(self.actor_user_id, int) or self.actor_user_id <= 0
        ):
            raise ValueError("actor_user_id must be a positive integer or None")
        if self.artifact_id is not None and not isinstance(self.artifact_id, UUID):
            raise TypeError("artifact_id must be a UUID or None")
        if not isinstance(self.content, bytes) or not self.content:
            raise ValueError("content must be non-empty bytes")
        for value, label, limit in (
            (self.producer_domain, "producer_domain", 96),
            (self.producer_kind, "producer_kind", 96),
            (self.producer_artifact_ref, "producer_artifact_ref", 256),
            (self.producer_version, "producer_version", 128),
            (self.artifact_role, "artifact_role", 64),
            (self.file_name, "file_name", 260),
        ):
            normalized = str(value or "").strip()
            if not normalized or len(normalized) > limit or "\x00" in normalized:
                raise ValueError(f"{label} must be non-empty and within its length limit")
            object.__setattr__(self, label, normalized)
        if any(ch in self.file_name for ch in ("/", "\\")) or self.file_name in {".", ".."}:
            raise ValueError("file_name must be a leaf filename")
        media = str(self.media_type or "").split(";", 1)[0].strip().lower()
        if not re.fullmatch(r"[a-z0-9.+-]+/[a-z0-9.+-]+", media) or len(media) > 120:
            raise ValueError("media_type must be a valid bounded type/subtype")
        object.__setattr__(self, "media_type", media)
        classification = str(self.classification or "").strip().upper()
        if classification not in {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}:
            raise ValueError("classification must be INTERNAL, CONFIDENTIAL or RESTRICTED")
        object.__setattr__(self, "classification", classification)
        lineage = tuple(self.source_lineage)
        if any(not isinstance(item, SourceLineageReference) for item in lineage):
            raise TypeError("source_lineage must contain SourceLineageReference values")
        object.__setattr__(self, "source_lineage", lineage)
        safe_metadata = _validate_safe_metadata(self.producer_metadata)
        object.__setattr__(self, "producer_metadata", safe_metadata)
        if self.created_at is not None:
            if not isinstance(self.created_at, datetime) or self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
                raise ValueError("created_at must be timezone-aware")
            object.__setattr__(self, "created_at", self.created_at.astimezone(timezone.utc))


@dataclass(frozen=True, slots=True)
class ArtifactRegistrationResult:
    workspace_id: int
    artifact_id: UUID
    artifact_version: int
    registration_key: UUID
    manifest_sha256: str
    signing_key_id: str
    event_id: UUID | None
    idempotent_replay: bool


def _validate_safe_metadata(value: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise SensitiveProducerMetadataError("producer_metadata must be a mapping with string keys")

    def visit(item: Any, path: str) -> None:
        if isinstance(item, Mapping):
            for key, child in item.items():
                if not isinstance(key, str):
                    raise SensitiveProducerMetadataError("producer metadata object keys must be strings")
                normalized = key.lower().replace("-", "_")
                if any(part in normalized for part in _FORBIDDEN_METADATA_KEY_PARTS):
                    raise SensitiveProducerMetadataError(
                        f"sensitive metadata key is prohibited in signed manifests: {path}.{key}"
                    )
                visit(child, f"{path}.{key}")
        elif isinstance(item, (list, tuple)):
            for index, child in enumerate(item):
                visit(child, f"{path}[{index}]")
        elif item is None or isinstance(item, (str, int, float, bool)):
            if isinstance(item, float) and (item != item or item in (float("inf"), float("-inf"))):
                raise SensitiveProducerMetadataError(f"non-finite numeric metadata is prohibited: {path}")
        else:
            raise SensitiveProducerMetadataError(f"unsupported producer metadata value at {path}: {type(item).__name__}")

    copied = dict(value)
    visit(copied, "producer_metadata")
    # Enforce the exact canonical JSON profile before metadata enters a manifest.
    try:
        canonical_json_bytes(copied)
    except Exception as exc:
        raise SensitiveProducerMetadataError("producer_metadata is not TTL-CJSON-1 serializable") from exc
    return copied


def derive_artifact_identity(request: ProducerArtifactRegistration) -> tuple[UUID, UUID]:
    """Return stable artifact_id and registration_key for one producer version."""
    base = "|".join((
        str(request.workspace_id), request.producer_domain.upper(), request.producer_kind.upper(),
        request.producer_artifact_ref,
    ))
    artifact_id = request.artifact_id or uuid5(_REGISTRATION_NAMESPACE, "artifact|" + base)
    registration_key = uuid5(
        _REGISTRATION_NAMESPACE,
        "registration|" + base + "|" + str(request.artifact_version),
    )
    return artifact_id, registration_key


def _mapping_first(result: Any) -> Mapping[str, Any] | None:
    mapped = result.mappings() if callable(getattr(result, "mappings", None)) else result
    if callable(getattr(mapped, "first", None)):
        return mapped.first()
    if callable(getattr(mapped, "fetchone", None)):
        return mapped.fetchone()
    rows = list(mapped)
    return rows[0] if rows else None


def _row_value(row: Mapping[str, Any], key: str) -> Any:
    try:
        return row[key]
    except (KeyError, TypeError):
        return getattr(row, key)


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


class ArtifactIntegrityRegistrationService:
    """Preserve, sign and register a producer artifact in the caller transaction.

    No commit/rollback is performed here. The producer remains responsible for
    committing its domain artifact row and this registration together. CAS
    objects are write-once, so a DB rollback can leave harmless unreferenced
    objects for later orphan reconciliation; it never deletes originals.
    """

    def __init__(
        self,
        session: Session,
        *,
        preservation: ArtifactPreservationService,
        signer: Ed25519ManifestSigner,
        adapter_registry: ContentAdapterRegistry | None = None,
        repository: ArtifactIntegrityRepository | None = None,
        require_workspace_context: bool = True,
    ) -> None:
        if not callable(getattr(session, "execute", None)):
            raise TypeError("session must provide the SQLAlchemy execute interface")
        if not callable(getattr(preservation, "preserve", None)):
            raise TypeError("preservation must implement preserve")
        if not callable(getattr(signer, "sign", None)):
            raise TypeError("signer must implement sign(manifest)")
        self._session = session
        self._preservation = preservation
        self._signer = signer
        self._adapters = adapter_registry or ContentAdapterRegistry()
        self._repository = repository or ArtifactIntegrityRepository(session)
        self._require_workspace_context = bool(require_workspace_context)

    def _assert_workspace_context(self, workspace_id: int) -> None:
        if not self._require_workspace_context:
            return
        result = self._session.execute(_SELECT_WORKSPACE)
        scalar = getattr(result, "scalar_one_or_none", None)
        if callable(scalar):
            current = scalar()
        else:
            row = _mapping_first(result)
            current = None if row is None else _row_value(row, "workspace_id")
        if current is None or int(current) != workspace_id:
            raise WorkspaceContextMismatch(
                "transaction-local ttl.workspace_id is missing or differs from the producer workspace"
            )

    def _existing(self, request: ProducerArtifactRegistration, registration_key: UUID) -> Mapping[str, Any] | None:
        result = self._session.execute(_SELECT_EXISTING, {
            "workspace_id": request.workspace_id,
            "registration_key": registration_key,
        })
        return _mapping_first(result)

    @staticmethod
    def _assert_idempotent_match(
        request: ProducerArtifactRegistration,
        artifact_id: UUID,
        existing: Mapping[str, Any],
    ) -> ArtifactRegistrationResult:
        expected_hash = sha256(request.content).hexdigest()
        checks = {
            "artifact_id": artifact_id,
            "artifact_version": request.artifact_version,
            "producer_domain": request.producer_domain.upper(),
            "producer_kind": request.producer_kind.upper(),
            "producer_artifact_ref": request.producer_artifact_ref,
            "producer_version": request.producer_version,
            "artifact_role": request.artifact_role.upper(),
            "file_name": request.file_name,
            "media_type": request.media_type,
            "classification": request.classification,
            "byte_length": len(request.content),
            "content_sha256": expected_hash,
        }
        for column, expected in checks.items():
            observed = _row_value(existing, column)
            if column in {"artifact_id"} and isinstance(observed, str):
                observed = UUID(observed)
            if column in {"byte_length", "artifact_version"} and observed is not None:
                observed = int(observed)
            if column in {"producer_domain", "producer_kind", "artifact_role", "classification"} and observed is not None:
                observed = str(observed).upper()
            if observed != expected:
                raise RegistrationIdempotencyConflict(
                    "producer/version registration key already exists with different immutable artifact identity or bytes"
                )
        manifest = _json_value(_row_value(existing, "manifest_json"))
        stored_metadata = manifest.get("producer_metadata", {}) if isinstance(manifest, Mapping) else {}
        for key, expected_value in request.producer_metadata.items():
            if key not in stored_metadata or canonical_json_bytes(stored_metadata[key]) != canonical_json_bytes(expected_value):
                raise RegistrationIdempotencyConflict(
                    "producer/version registration key already exists with different producer metadata"
                )
        stored_lineage = manifest.get("source_lineage", []) if isinstance(manifest, Mapping) else []
        expected_lineage = json.loads(canonical_json_bytes(request.source_lineage).decode("utf-8"))
        if canonical_json_bytes(stored_lineage) != canonical_json_bytes(expected_lineage):
            raise RegistrationIdempotencyConflict(
                "producer/version registration key already exists with different source lineage"
            )
        return ArtifactRegistrationResult(
            workspace_id=request.workspace_id,
            artifact_id=artifact_id,
            artifact_version=request.artifact_version,
            registration_key=UUID(str(_row_value(existing, "registration_key"))) if "registration_key" in existing else derive_artifact_identity(request)[1],
            manifest_sha256=str(_row_value(existing, "manifest_sha256")).strip(),
            signing_key_id=str(_row_value(existing, "signing_key_id")),
            event_id=None,
            idempotent_replay=True,
        )

    def register(self, request: ProducerArtifactRegistration) -> ArtifactRegistrationResult:
        if not isinstance(request, ProducerArtifactRegistration):
            raise TypeError("request must be ProducerArtifactRegistration")
        self._assert_workspace_context(request.workspace_id)
        # Validate producer identity before any immutable storage write. This
        # prevents malformed identifiers from creating unregistered CAS blobs.
        artifact_id, registration_key = derive_artifact_identity(request)
        identity = ArtifactIdentity(
            workspace_id=request.workspace_id,
            artifact_id=artifact_id,
            artifact_version=request.artifact_version,
            producer_domain=request.producer_domain,
            producer_kind=request.producer_kind,
            producer_artifact_ref=request.producer_artifact_ref,
            producer_version=request.producer_version,
        )
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,95}", request.artifact_role):
            raise ValueError("artifact_role must be a bounded domain identifier")
        lock_material = f"ttl.artifact-integrity.producer-register.v2|{request.workspace_id}|{registration_key}"
        self._session.execute(_LOCK_REGISTRATION, {"lock_material": lock_material})

        existing = self._existing(request, registration_key)
        if existing is not None:
            return self._assert_idempotent_match(request, artifact_id, existing)

        inspection = self._adapters.inspect(request.content, request.media_type, request.file_name)

        # The storage quota measures customer-retained source bytes in the
        # registry. The canonical snapshot is an internal integrity sidecar and
        # is deliberately excluded from this customer storage allowance.
        from app.services.entitlements_v2.storage import (
            reserve_storage_bytes,
            commit_storage_bytes,
        )

        storage_reservation = reserve_storage_bytes(
            self._session,
            workspace_id=request.workspace_id,
            byte_length=len(request.content),
            idempotency_key=f"aiv2-artifact:{request.workspace_id}:{registration_key}",
            operation_key="artifact_integrity.retained_artifact.register",
            operation_reference=str(registration_key),
            actor_user_id=request.actor_user_id,
            ttl_seconds=3600,
        )
        if storage_reservation.get("reservation_status") != "reserved":
            raise ArtifactRegistrationError("artifact_storage_quota_reservation_not_open")

        receipt = self._preservation.preserve(
            workspace_id=request.workspace_id,
            original_bytes=request.content,
            original_media_type=request.media_type,
            canonical_snapshot_bytes=inspection.canonical_snapshot_bytes,
            snapshot_schema_id=f"ttl.content-snapshot.{inspection.format_family.lower()}",
            snapshot_schema_version=1,
        )
        manifest_metadata = dict(request.producer_metadata)
        manifest_metadata.update({
            "_integrity_adapter_id": inspection.adapter_id,
            "_integrity_adapter_version": inspection.adapter_version,
            "_integrity_format_family": inspection.format_family,
            "_integrity_coverage_complete": inspection.coverage_complete,
            "_integrity_coverage_warnings": list(inspection.coverage_warnings),
            "_integrity_semantic_comparison": inspection.semantic_comparison,
            "_integrity_preservation_level": receipt.preservation_level,
            "_integrity_original_storage_provider": receipt.original.storage_reference.provider,
            "_integrity_snapshot_storage_provider": receipt.canonical_snapshot.storage_reference.provider,
            "_integrity_canonical_snapshot_byte_length": receipt.canonical_snapshot_byte_length,
        })
        manifest = ArtifactManifest(
            identity=identity,
            artifact_role=request.artifact_role,
            file_name=request.file_name,
            media_type=request.media_type,
            classification=request.classification,
            created_at=request.created_at or datetime.now(timezone.utc),
            source_lineage=request.source_lineage,
            components=inspection.components,
            producer_metadata=manifest_metadata,
            **receipt.manifest_fields(),
        )
        signed = self._signer.sign(manifest)
        event_id = self._repository.insert_registration(
            signed,
            registration_key=registration_key,
            actor_user_id=request.actor_user_id,
        )
        committed_storage = commit_storage_bytes(
            self._session,
            workspace_id=request.workspace_id,
            reservation_id=str(storage_reservation["usage_reservation_id"]),
            byte_length=len(request.content),
            actor_user_id=request.actor_user_id,
        )
        if committed_storage.get("idempotent_replay") is True:
            raise ArtifactRegistrationError("artifact_storage_quota_commit_replayed")
        return ArtifactRegistrationResult(
            workspace_id=request.workspace_id,
            artifact_id=artifact_id,
            artifact_version=request.artifact_version,
            registration_key=registration_key,
            manifest_sha256=signed.manifest_sha256,
            signing_key_id=signed.signing_key_id,
            event_id=event_id,
            idempotent_replay=False,
        )


__all__ = [
    "ArtifactIntegrityRegistrationService", "ArtifactRegistrationError",
    "ArtifactRegistrationResult", "ProducerArtifactRegistration",
    "RegistrationIdempotencyConflict", "SensitiveProducerMetadataError",
    "WorkspaceContextMismatch", "derive_artifact_identity",
]
