"""ArtifactStorage-compatible adapter backed by the B1 content-addressed store.

New writes use the same ORIGINAL content-addressed key as B1.3 preservation,
so a subsequent preservation receipt reuses the object instead of duplicating
final artifact bytes. Opaque ``ttlcas1-`` pointers are stored in domain rows;
legacy pointers can still be resolved through a dual-read wrapper.
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Any

from .canonical import canonical_json_bytes
from .contracts import StorageReference
from .preservation_store import ImmutableBlobStore, StoredObjectVersion

_PREFIX = "ttlcas1-"


class ImmutableArtifactDeleteRefused(RuntimeError):
    """A shared preserved original cannot be deleted through a producer storage API."""


class ArtifactStorageReferenceError(ValueError):
    """A domain storage pointer is malformed or belongs to another workspace/provider."""


@dataclass(frozen=True, slots=True)
class SharedStoredArtifact:
    key: str
    sha256: str
    byte_length: int
    media_type: str


class ContentAddressedArtifactStorage:
    """Adapter implementing the Reporting V2 put/get/delete shape over B1 CAS."""

    def __init__(
        self,
        workspace_id: int,
        store: ImmutableBlobStore,
        *,
        allow_application_append_only: bool = False,
    ) -> None:
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer")
        if not isinstance(store, ImmutableBlobStore):
            raise TypeError("store must implement the ImmutableBlobStore protocol")
        caps = store.capabilities
        if not (caps.write_once and caps.versioned_reads and caps.read_after_write):
            raise ValueError("shared artifact storage requires write-once, versioned-read and read-after-write capabilities")
        if not caps.retention_locked and not allow_application_append_only:
            raise ValueError("provider retention lock is required unless application append-only is explicitly enabled")
        self.workspace_id = workspace_id
        self.store = store
        self.allow_application_append_only = bool(allow_application_append_only)

    @property
    def preservation_level(self) -> str:
        return "PROVIDER_RETENTION_LOCK" if self.store.capabilities.retention_locked else "APPLICATION_APPEND_ONLY"

    @staticmethod
    def _validate_logical_key(key: str) -> None:
        if not isinstance(key, str) or not key.strip() or "\\" in key or "\x00" in key:
            raise ValueError("producer storage key must be a non-empty POSIX relative path")
        if any(character in key for character in '<>:"|?*'):
            raise ValueError("producer storage key contains non-portable characters")
        path = PurePosixPath(key)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in key.split("/")):
            raise ValueError("producer storage key contains an unsafe path segment")

    def _original_key(self, digest: str) -> str:
        return f"workspaces/{self.workspace_id}/original/sha256/{digest[:2]}/{digest}"

    @staticmethod
    def _pointer(reference: StorageReference, logical_key: str) -> str:
        # Domain artifact tables (notably IIS) may require storage_key UNIQUE.
        # Bind the opaque row pointer to the logical producer key while the
        # physical original remains deduplicated by its shared content address.
        payload = {
            "provider": reference.provider,
            "key": reference.key,
            "version_id": reference.version_id,
            "immutable": True,
            "logical_key_sha256": sha256(logical_key.encode("utf-8")).hexdigest(),
        }
        encoded = base64.urlsafe_b64encode(canonical_json_bytes(payload)).decode("ascii").rstrip("=")
        return _PREFIX + encoded

    @staticmethod
    def is_shared_reference(key: str) -> bool:
        return isinstance(key, str) and key.startswith(_PREFIX)

    def _decode_pointer(self, pointer: str) -> StorageReference:
        if not self.is_shared_reference(pointer):
            raise ArtifactStorageReferenceError("storage pointer is not a TTL content-addressed reference")
        token = pointer[len(_PREFIX):]
        if not token or len(token) > 1200:
            raise ArtifactStorageReferenceError("TTL content-addressed reference is invalid")
        try:
            padded = token + "=" * (-len(token) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            if set(payload) != {"provider", "key", "version_id", "immutable", "logical_key_sha256"}:
                raise ValueError("unexpected storage reference fields")
            if payload["immutable"] is not True:
                raise ValueError("shared artifact references must be immutable")
            logical_key_digest = str(payload["logical_key_sha256"])
            if len(logical_key_digest) != 64 or any(ch not in "0123456789abcdef" for ch in logical_key_digest):
                raise ValueError("logical producer key digest is invalid")
            reference = StorageReference(
                provider=payload["provider"], key=payload["key"],
                version_id=payload["version_id"], immutable=payload["immutable"],
            )
        except Exception as exc:
            raise ArtifactStorageReferenceError("TTL content-addressed reference could not be decoded") from exc
        if reference.provider != self.store.provider_id:
            raise ArtifactStorageReferenceError("storage pointer provider does not match configured provider")
        expected_prefix = f"workspaces/{self.workspace_id}/original/sha256/"
        if not reference.key.startswith(expected_prefix):
            raise ArtifactStorageReferenceError("storage pointer belongs to another workspace or object class")
        digest = PurePosixPath(reference.key).name
        if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
            raise ArtifactStorageReferenceError("storage pointer content address is not a SHA-256 digest")
        if not reference.version_id:
            raise ArtifactStorageReferenceError("storage pointer does not pin an immutable provider version")
        return reference

    def put(self, key: str, content: bytes, media_type: str) -> SharedStoredArtifact:
        self._validate_logical_key(key)
        if not isinstance(content, bytes) or not content:
            raise ValueError("artifact content must be non-empty bytes")
        if not isinstance(media_type, str) or not media_type.strip():
            raise ValueError("media_type must be non-empty")
        normalized_media = media_type.split(";", 1)[0].strip().lower()
        if "/" not in normalized_media:
            raise ValueError("media_type must be type/subtype")
        digest = sha256(content).hexdigest()
        object_key = self._original_key(digest)
        stored: StoredObjectVersion = self.store.put_if_absent(object_key, content, normalized_media)
        if stored.key != object_key or not stored.version_id:
            raise ArtifactStorageReferenceError("content-addressed provider returned an unexpected immutable reference")
        pointer = self._pointer(StorageReference(
            provider=self.store.provider_id, key=object_key, version_id=stored.version_id, immutable=True,
        ), key)
        if len(pointer) > 700:
            raise ArtifactStorageReferenceError("encoded shared storage pointer exceeds the domain storage-key limit")
        return SharedStoredArtifact(pointer, digest, len(content), normalized_media)

    def get(self, key: str) -> bytes:
        reference = self._decode_pointer(key)
        data = self.store.get(reference.key, reference.version_id or "")
        digest = sha256(data).hexdigest()
        expected_digest = PurePosixPath(reference.key).name
        if digest != expected_digest:
            raise ArtifactStorageReferenceError("retrieved content does not match its content-addressed storage key")
        return data

    def delete(self, key: str) -> None:
        if self.is_shared_reference(key):
            raise ImmutableArtifactDeleteRefused(
                "shared TTL original bytes are immutable; producer rollback must not delete preserved originals"
            )
        raise ArtifactStorageReferenceError("refusing to delete an unrecognized shared storage pointer")


class IntegrityBackedArtifactStorage:
    """Write new artifacts to shared CAS; read historic non-CAS keys from legacy storage."""

    def __init__(self, shared: ContentAddressedArtifactStorage, legacy_storage: Any) -> None:
        if not isinstance(shared, ContentAddressedArtifactStorage):
            raise TypeError("shared must be ContentAddressedArtifactStorage")
        if not callable(getattr(legacy_storage, "get", None)):
            raise TypeError("legacy_storage must implement get")
        self.shared = shared
        self.legacy_storage = legacy_storage

    def put(self, key: str, content: bytes, media_type: str) -> SharedStoredArtifact:
        return self.shared.put(key, content, media_type)

    def get(self, key: str) -> bytes:
        if self.shared.is_shared_reference(key):
            return self.shared.get(key)
        return self.legacy_storage.get(key)

    def delete(self, key: str) -> None:
        """Refuse deletion for both shared originals and historical legacy bytes.

        Legacy storage is intentionally retained as a read-only compatibility
        path. New writes always use the shared content-addressed store, so a
        non-CAS key represents historical data and must not be deleted through
        this adapter or a producer rollback path.
        """
        if self.shared.is_shared_reference(key):
            return self.shared.delete(key)
        raise ImmutableArtifactDeleteRefused(
            "historical legacy artifact bytes are read-only; disposition must use the approved preservation lifecycle"
        )


__all__ = [
    "ArtifactStorageReferenceError", "ContentAddressedArtifactStorage",
    "ImmutableArtifactDeleteRefused", "IntegrityBackedArtifactStorage",
    "SharedStoredArtifact",
]
