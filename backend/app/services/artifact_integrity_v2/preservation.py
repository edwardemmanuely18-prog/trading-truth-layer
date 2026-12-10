"""Preserve original artifact bytes and canonical content snapshots.

This module does not register artifacts or commit database transactions. The
caller stores both objects, creates the B1.1 ArtifactManifest using
PreservationReceipt.manifest_fields(), signs it with B1.2 and registers it
through ArtifactIntegrityRepository in the caller-owned transaction.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from .canonical import canonical_json_bytes
from .contracts import (
    ArtifactIntegrityContractError,
    CanonicalContentSnapshotReference,
    StorageReference,
    validate_sha256,
)
from .preservation_store import ImmutableBlobStore, StoredObjectVersion

_MEDIA_TYPE_RE = re.compile(r"^[a-z0-9.+-]+/[a-z0-9.+-]+$")
_CANONICAL_SNAPSHOT_MEDIA_TYPE = "application/vnd.ttl.canonical-content+json"


class PreservationError(RuntimeError):
    """Artifact preservation failed or cannot safely claim the requested guarantees."""


class PreservationIntegrityError(PreservationError):
    """Stored bytes do not match the digest and length committed by the receipt."""


@dataclass(frozen=True, slots=True)
class PreservedObject:
    storage_reference: StorageReference
    content_sha256: str
    byte_length: int
    media_type: str
    object_kind: str

    def __post_init__(self) -> None:
        if not isinstance(self.storage_reference, StorageReference):
            raise TypeError("storage_reference must be StorageReference")
        object.__setattr__(self, "content_sha256", validate_sha256(self.content_sha256, "content_sha256"))
        if isinstance(self.byte_length, bool) or not isinstance(self.byte_length, int) or self.byte_length <= 0:
            raise ValueError("byte_length must be a positive integer")
        if not _MEDIA_TYPE_RE.fullmatch(str(self.media_type or "").strip().lower()):
            raise ValueError("media_type must be a valid lower-case type/subtype")
        if self.object_kind not in {"ORIGINAL", "CANONICAL_SNAPSHOT"}:
            raise ValueError("unsupported preserved object_kind")


@dataclass(frozen=True, slots=True)
class PreservationReceipt:
    workspace_id: int
    original: PreservedObject
    canonical_snapshot: CanonicalContentSnapshotReference
    canonical_snapshot_byte_length: int
    preservation_level: str

    def __post_init__(self) -> None:
        if isinstance(self.workspace_id, bool) or not isinstance(self.workspace_id, int) or self.workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer")
        if self.original.object_kind != "ORIGINAL":
            raise ValueError("receipt original must be an ORIGINAL object")
        if not isinstance(self.canonical_snapshot, CanonicalContentSnapshotReference):
            raise TypeError("canonical_snapshot must be CanonicalContentSnapshotReference")
        if isinstance(self.canonical_snapshot_byte_length, bool) or not isinstance(self.canonical_snapshot_byte_length, int) or self.canonical_snapshot_byte_length <= 0:
            raise ValueError("canonical_snapshot_byte_length must be a positive integer")
        if self.preservation_level not in {"APPLICATION_APPEND_ONLY", "PROVIDER_RETENTION_LOCK"}:
            raise ValueError("unsupported preservation_level")

    def manifest_fields(self) -> dict[str, Any]:
        """Return the exact B1.1 manifest values bound to the preserved objects."""
        return {
            "byte_length": self.original.byte_length,
            "content_sha256": self.original.content_sha256,
            "canonical_content_sha256": self.canonical_snapshot.content_sha256,
            "storage_reference": self.original.storage_reference,
            "canonical_snapshot": self.canonical_snapshot,
        }

    def producer_metadata(self) -> dict[str, Any]:
        """Return non-secret preservation assurance metadata for the signed manifest."""
        return {
            "preservation_level": self.preservation_level,
            "canonical_snapshot_byte_length": self.canonical_snapshot_byte_length,
            "original_storage_provider": self.original.storage_reference.provider,
            "canonical_snapshot_storage_provider": self.canonical_snapshot.storage_reference.provider,
        }


class ArtifactPreservationService:
    """Stores and verifies original bytes plus a canonical JSON content snapshot.

    Retention lock is required by default. The local filesystem adapter is only
    accepted when the caller explicitly sets allow_application_append_only=True;
    this is intended for development/test until a provider Object-Lock adapter
    is configured for production.
    """

    def __init__(self, store: ImmutableBlobStore, *, allow_application_append_only: bool = False) -> None:
        if not isinstance(store, ImmutableBlobStore):
            raise TypeError("store must implement provider_id, capabilities, put_if_absent and get")
        caps = store.capabilities
        if not (caps.write_once and caps.versioned_reads and caps.read_after_write):
            raise PreservationError("storage provider must support write-once objects, versioned reads and read-after-write")
        if not caps.retention_locked and not allow_application_append_only:
            raise PreservationError(
                "provider-level retention lock is required; local/application-only append mode must be explicitly enabled"
            )
        self._store = store
        self._preservation_level = "PROVIDER_RETENTION_LOCK" if caps.retention_locked else "APPLICATION_APPEND_ONLY"

    @staticmethod
    def _validate_media_type(value: str) -> str:
        normalized = str(value or "").strip().lower()
        if not _MEDIA_TYPE_RE.fullmatch(normalized) or len(normalized) > 120:
            raise ValueError("original_media_type must be a valid bounded media type")
        return normalized

    @staticmethod
    def _canonical_snapshot(value: bytes) -> Any:
        if not isinstance(value, bytes) or not value:
            raise ValueError("canonical_snapshot_bytes must be non-empty bytes")
        try:
            parsed = json.loads(value.decode("utf-8", errors="strict"))
            recanonicalized = canonical_json_bytes(parsed)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
            raise ValueError("canonical snapshot must be valid UTF-8 TTL-CJSON-1 JSON") from exc
        if recanonicalized != value:
            raise ValueError("canonical snapshot bytes are not in exact TTL-CJSON-1 form")
        return parsed

    @staticmethod
    def _key(workspace_id: int, object_kind: str, digest: str) -> str:
        return f"workspaces/{workspace_id}/{object_kind.lower()}/sha256/{digest[:2]}/{digest}"

    def _store_object(self, workspace_id: int, object_kind: str, content: bytes, media_type: str) -> PreservedObject:
        digest = sha256(content).hexdigest()
        key = self._key(workspace_id, object_kind, digest)
        stored: StoredObjectVersion = self._store.put_if_absent(key, content, media_type)
        if stored.key != key or not stored.version_id:
            raise PreservationError("storage provider returned an unexpected object key or missing immutable version")
        reference = StorageReference(
            provider=self._store.provider_id,
            key=stored.key,
            version_id=stored.version_id,
            immutable=True,
        )
        blob = PreservedObject(reference, digest, len(content), media_type, object_kind)
        self.read_verified(blob)
        return blob

    def preserve(
        self,
        *,
        workspace_id: int,
        original_bytes: bytes,
        original_media_type: str,
        canonical_snapshot_bytes: bytes,
        snapshot_schema_id: str = "ttl.canonical-content",
        snapshot_schema_version: int = 1,
    ) -> PreservationReceipt:
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer")
        if not isinstance(original_bytes, bytes) or not original_bytes:
            raise ValueError("original_bytes must be non-empty bytes")
        original_media_type = self._validate_media_type(original_media_type)
        self._canonical_snapshot(canonical_snapshot_bytes)

        original = self._store_object(workspace_id, "ORIGINAL", original_bytes, original_media_type)
        snapshot_media_type = _CANONICAL_SNAPSHOT_MEDIA_TYPE
        snapshot = self._store_object(workspace_id, "CANONICAL_SNAPSHOT", canonical_snapshot_bytes, snapshot_media_type)
        snapshot_reference = CanonicalContentSnapshotReference(
            storage_reference=snapshot.storage_reference,
            content_sha256=snapshot.content_sha256,
            media_type=snapshot.media_type,
            schema_id=snapshot_schema_id,
            schema_version=snapshot_schema_version,
        )
        return PreservationReceipt(
            workspace_id=workspace_id,
            original=original,
            canonical_snapshot=snapshot_reference,
            canonical_snapshot_byte_length=snapshot.byte_length,
            preservation_level=self._preservation_level,
        )

    def read_verified(self, preserved: PreservedObject) -> bytes:
        if not isinstance(preserved, PreservedObject):
            raise TypeError("preserved must be PreservedObject")
        if preserved.storage_reference.provider != self._store.provider_id:
            raise PreservationError("storage provider does not match preserved object reference")
        try:
            content = self._store.get(preserved.storage_reference.key, preserved.storage_reference.version_id or "")
        except Exception as exc:
            # Providers may detect a hash mismatch before returning bytes. Keep
            # that distinction visible to the preservation caller without
            # exposing local filesystem paths or provider internals.
            detail = "storage provider rejected the pinned object version"
            if "SHA-256" in str(exc) or "digest" in str(exc).lower():
                detail = "storage provider detected a content digest mismatch"
            raise PreservationIntegrityError(f"preserved object integrity verification failed: {detail}") from exc
        observed_hash = sha256(content).hexdigest()
        if observed_hash != preserved.content_sha256 or len(content) != preserved.byte_length:
            raise PreservationIntegrityError("retrieved bytes do not match the preserved SHA-256 and byte length")
        return content

    def read_original(self, receipt: PreservationReceipt) -> bytes:
        if not isinstance(receipt, PreservationReceipt):
            raise TypeError("receipt must be PreservationReceipt")
        return self.read_verified(receipt.original)

    def read_canonical_snapshot(self, receipt: PreservationReceipt) -> bytes:
        if not isinstance(receipt, PreservationReceipt):
            raise TypeError("receipt must be PreservationReceipt")
        blob = PreservedObject(
            storage_reference=receipt.canonical_snapshot.storage_reference,
            content_sha256=receipt.canonical_snapshot.content_sha256,
            byte_length=receipt.canonical_snapshot_byte_length,
            media_type=receipt.canonical_snapshot.media_type,
            object_kind="CANONICAL_SNAPSHOT",
        )
        content = self.read_verified(blob)
        self._canonical_snapshot(content)
        return content


__all__ = [
    "ArtifactPreservationService",
    "PreservedObject",
    "PreservationError",
    "PreservationIntegrityError",
    "PreservationReceipt",
]
