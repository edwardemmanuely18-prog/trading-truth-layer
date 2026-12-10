"""Typed, format-neutral contracts for shared artifact integrity records."""
from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,255}$")
_DOMAIN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,95}$")
_CLASSIFICATIONS = {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}
_EVENT_TYPE_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")


class ArtifactIntegrityContractError(ValueError):
    """Raised when an artifact integrity contract is incomplete or unsafe."""


def validate_sha256(value: str, field_name: str = "sha256") -> str:
    normalized = str(value or "").strip().lower()
    if not _SHA256_RE.fullmatch(normalized):
        raise ArtifactIntegrityContractError(f"{field_name} must be a 64-character SHA-256 hex digest")
    return normalized


def _required_token(value: str, label: str, maximum: int = 256) -> str:
    normalized = str(value or "").strip()
    if len(normalized) > maximum or not _TOKEN_RE.fullmatch(normalized):
        raise ArtifactIntegrityContractError(f"{label} must be a non-empty bounded identifier")
    return normalized


def _required_domain(value: str, label: str) -> str:
    normalized = str(value or "").strip()
    if not _DOMAIN_RE.fullmatch(normalized):
        raise ArtifactIntegrityContractError(f"{label} must be a non-empty domain identifier")
    return normalized


def _positive_integer(value: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ArtifactIntegrityContractError(f"{label} must be a positive integer")
    return value


def _json_object(value: Mapping[str, Any], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise ArtifactIntegrityContractError(f"{label} must be an object with string keys")
    # Copy the top-level mapping so later mutation of the caller's dictionary
    # cannot silently alter a frozen contract after it has been constructed.
    return dict(value)


@dataclass(frozen=True, slots=True)
class StorageReference:
    """Internal pointer to the preserved original bytes; never a public URL."""

    provider: str
    key: str
    version_id: str | None = None
    immutable: bool = True

    def __post_init__(self) -> None:
        provider = _required_domain(self.provider, "storage provider").upper()
        key = str(self.key or "").strip()
        if not key or len(key) > 700 or "\x00" in key or "\\" in key:
            raise ArtifactIntegrityContractError("storage key must be a bounded internal POSIX-style reference")
        if key.startswith("/") or any(part in {"", ".", ".."} for part in key.split("/")):
            raise ArtifactIntegrityContractError("storage key must be a safe relative reference")
        if not self.immutable:
            raise ArtifactIntegrityContractError("the preserved original artifact reference must be immutable")
        version = None if self.version_id is None else _required_token(self.version_id, "storage version id")
        object.__setattr__(self, "provider", provider)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "version_id", version)


@dataclass(frozen=True, slots=True)
class CanonicalContentSnapshotReference:
    """Immutable pointer to a protected canonical text/structure snapshot."""

    storage_reference: StorageReference
    content_sha256: str
    media_type: str
    schema_id: str
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.storage_reference, StorageReference):
            raise ArtifactIntegrityContractError("canonical snapshot storage_reference must be a StorageReference")
        object.__setattr__(self, "content_sha256", validate_sha256(self.content_sha256, "canonical snapshot content_sha256"))
        media_type = str(self.media_type or "").strip().lower()
        if not media_type or len(media_type) > 120 or not re.fullmatch(r"[a-z0-9.+-]+/[a-z0-9.+-]+", media_type):
            raise ArtifactIntegrityContractError("canonical snapshot media_type is invalid")
        object.__setattr__(self, "media_type", media_type)
        object.__setattr__(self, "schema_id", _required_token(self.schema_id, "canonical snapshot schema_id", 128))
        _positive_integer(self.schema_version, "canonical snapshot schema_version")


@dataclass(frozen=True, slots=True)
class ArtifactIdentity:
    """Stable TTL artifact identity and the V2 producer identity that emitted it."""

    workspace_id: int
    artifact_id: UUID
    artifact_version: int
    producer_domain: str
    producer_kind: str
    producer_artifact_ref: str
    producer_version: str

    def __post_init__(self) -> None:
        _positive_integer(self.workspace_id, "workspace_id")
        _positive_integer(self.artifact_version, "artifact_version")
        if not isinstance(self.artifact_id, UUID):
            raise ArtifactIntegrityContractError("artifact_id must be a UUID")
        object.__setattr__(self, "producer_domain", _required_domain(self.producer_domain, "producer_domain").upper())
        object.__setattr__(self, "producer_kind", _required_domain(self.producer_kind, "producer_kind").upper())
        object.__setattr__(self, "producer_artifact_ref", _required_token(self.producer_artifact_ref, "producer_artifact_ref"))
        object.__setattr__(self, "producer_version", _required_token(self.producer_version, "producer_version", 128))


@dataclass(frozen=True, slots=True)
class SourceLineageReference:
    """Hash-pinned reference to an upstream source object; source content is not copied here."""

    source_domain: str
    source_type: str
    source_ref: str
    source_version: str
    source_sha256: str
    relationship: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_domain", _required_domain(self.source_domain, "source_domain").upper())
        object.__setattr__(self, "source_type", _required_domain(self.source_type, "source_type").upper())
        object.__setattr__(self, "source_ref", _required_token(self.source_ref, "source_ref"))
        object.__setattr__(self, "source_version", _required_token(self.source_version, "source_version", 128))
        object.__setattr__(self, "source_sha256", validate_sha256(self.source_sha256, "source_sha256"))
        object.__setattr__(self, "relationship", _required_domain(self.relationship, "relationship").upper())


@dataclass(frozen=True, slots=True)
class ComponentFingerprint:
    """Hash-only fingerprint for a page, archive member, structured node or content block."""

    component_id: str
    component_type: str
    component_path: str
    ordinal: int
    byte_length: int
    content_sha256: str
    canonical_sha256: str | None = None
    media_type: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "component_id", _required_token(self.component_id, "component_id"))
        object.__setattr__(self, "component_type", _required_domain(self.component_type, "component_type").upper())
        path = str(self.component_path or "")
        if len(path) > 1024 or "\x00" in path:
            raise ArtifactIntegrityContractError("component_path exceeds its permitted length")
        if isinstance(self.ordinal, bool) or not isinstance(self.ordinal, int) or self.ordinal < 0:
            raise ArtifactIntegrityContractError("component ordinal must be a non-negative integer")
        if isinstance(self.byte_length, bool) or not isinstance(self.byte_length, int) or self.byte_length < 0:
            raise ArtifactIntegrityContractError("component byte_length must be a non-negative integer")
        object.__setattr__(self, "content_sha256", validate_sha256(self.content_sha256, "component content_sha256"))
        if self.canonical_sha256 is not None:
            object.__setattr__(self, "canonical_sha256", validate_sha256(self.canonical_sha256, "component canonical_sha256"))
        if self.media_type is not None and (not self.media_type.strip() or len(self.media_type) > 120):
            raise ArtifactIntegrityContractError("component media_type is invalid")
        object.__setattr__(self, "metadata", _json_object(self.metadata, "component metadata"))


@dataclass(frozen=True, slots=True)
class ArtifactManifest:
    """Canonical artifact manifest payload, excluding its detached signature."""

    identity: ArtifactIdentity
    artifact_role: str
    file_name: str
    media_type: str
    classification: str
    byte_length: int
    content_sha256: str
    canonical_content_sha256: str
    storage_reference: StorageReference
    created_at: datetime
    canonical_snapshot: CanonicalContentSnapshotReference | None = None
    source_lineage: tuple[SourceLineageReference, ...] = ()
    components: tuple[ComponentFingerprint, ...] = ()
    producer_metadata: Mapping[str, Any] = field(default_factory=dict)
    canonicalization_id: str = "TTL-CJSON-1"
    schema_id: str = "ttl.artifact-integrity.manifest"
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.identity, ArtifactIdentity):
            raise ArtifactIntegrityContractError("identity must be an ArtifactIdentity")
        object.__setattr__(self, "artifact_role", _required_domain(self.artifact_role, "artifact_role").upper())
        file_name = str(self.file_name or "").strip()
        if not file_name or len(file_name) > 260 or any(ch in file_name for ch in ("/", "\\", "\x00")):
            raise ArtifactIntegrityContractError("file_name must be a bounded leaf filename")
        object.__setattr__(self, "file_name", file_name)
        media_type = str(self.media_type or "").strip().lower()
        if not media_type or len(media_type) > 120 or "/" not in media_type:
            raise ArtifactIntegrityContractError("media_type must be a valid bounded media type")
        object.__setattr__(self, "media_type", media_type)
        classification = str(self.classification or "").strip().upper()
        if classification not in _CLASSIFICATIONS:
            raise ArtifactIntegrityContractError("classification must be INTERNAL, CONFIDENTIAL or RESTRICTED")
        object.__setattr__(self, "classification", classification)
        if isinstance(self.byte_length, bool) or not isinstance(self.byte_length, int) or self.byte_length <= 0:
            raise ArtifactIntegrityContractError("artifact byte_length must be a positive integer")
        object.__setattr__(self, "content_sha256", validate_sha256(self.content_sha256, "content_sha256"))
        object.__setattr__(self, "canonical_content_sha256", validate_sha256(self.canonical_content_sha256, "canonical_content_sha256"))
        if not isinstance(self.storage_reference, StorageReference):
            raise ArtifactIntegrityContractError("storage_reference must be a StorageReference")
        if self.canonical_snapshot is not None:
            if not isinstance(self.canonical_snapshot, CanonicalContentSnapshotReference):
                raise ArtifactIntegrityContractError("canonical_snapshot must be a CanonicalContentSnapshotReference or None")
            if self.canonical_snapshot.content_sha256 != self.canonical_content_sha256:
                raise ArtifactIntegrityContractError("canonical snapshot hash must equal canonical_content_sha256")
        if not isinstance(self.created_at, datetime) or self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ArtifactIntegrityContractError("created_at must be timezone-aware")
        object.__setattr__(self, "created_at", self.created_at.astimezone(timezone.utc))
        if isinstance(self.schema_version, bool) or not isinstance(self.schema_version, int) or self.schema_version < 1:
            raise ArtifactIntegrityContractError("schema_version must be a positive integer")
        object.__setattr__(self, "schema_id", _required_token(self.schema_id, "schema_id", 128))
        canonicalization_id = _required_token(self.canonicalization_id, "canonicalization_id", 48)
        if canonicalization_id != "TTL-CJSON-1":
            raise ArtifactIntegrityContractError("canonicalization_id must be TTL-CJSON-1")
        object.__setattr__(self, "canonicalization_id", canonicalization_id)
        source_lineage = tuple(self.source_lineage)
        if any(not isinstance(item, SourceLineageReference) for item in source_lineage):
            raise ArtifactIntegrityContractError("source_lineage must contain SourceLineageReference values")
        components = tuple(self.components)
        if any(not isinstance(item, ComponentFingerprint) for item in components):
            raise ArtifactIntegrityContractError("components must contain ComponentFingerprint values")
        component_ids = [item.component_id for item in components]
        if len(component_ids) != len(set(component_ids)):
            raise ArtifactIntegrityContractError("component_id values must be unique within an artifact version")
        object.__setattr__(self, "source_lineage", source_lineage)
        object.__setattr__(self, "components", components)
        object.__setattr__(self, "producer_metadata", _json_object(self.producer_metadata, "producer_metadata"))


@dataclass(frozen=True, slots=True)
class SignedArtifactManifest:
    """Manifest plus detached Ed25519 signature material."""

    manifest: ArtifactManifest
    manifest_sha256: str
    signature_algorithm: str
    signing_key_id: str
    signature_base64: str

    def __post_init__(self) -> None:
        if not isinstance(self.manifest, ArtifactManifest):
            raise ArtifactIntegrityContractError("manifest must be an ArtifactManifest")
        object.__setattr__(self, "manifest_sha256", validate_sha256(self.manifest_sha256, "manifest_sha256"))
        algorithm = str(self.signature_algorithm or "").strip().upper()
        if algorithm != "ED25519":
            raise ArtifactIntegrityContractError("signature_algorithm must be ED25519")
        object.__setattr__(self, "signature_algorithm", algorithm)
        object.__setattr__(self, "signing_key_id", _required_token(self.signing_key_id, "signing_key_id", 96))
        # Import locally to avoid a module-level contracts/canonical dependency.
        from .canonical import canonical_json_sha256

        if canonical_json_sha256(self.manifest) != self.manifest_sha256:
            raise ArtifactIntegrityContractError("manifest_sha256 does not match the canonical manifest payload")
        try:
            decoded = base64.b64decode(self.signature_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ArtifactIntegrityContractError("signature_base64 is not valid base64") from exc
        if len(decoded) != 64:
            raise ArtifactIntegrityContractError("an Ed25519 signature must decode to exactly 64 bytes")


@dataclass(frozen=True, slots=True)
class ArtifactIntegrityEvent:
    """Append-only event contract for an artifact's integrity lifecycle."""

    event_type: str
    event_payload: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.event_type, str):
            raise ArtifactIntegrityContractError("event_type must be a string")
        event_type = self.event_type.strip().upper()
        if not _EVENT_TYPE_RE.fullmatch(event_type):
            raise ArtifactIntegrityContractError("event_type must contain 3-64 uppercase letters, digits or underscores")
        object.__setattr__(self, "event_type", event_type)
        object.__setattr__(self, "event_payload", _json_object(self.event_payload, "event_payload"))
