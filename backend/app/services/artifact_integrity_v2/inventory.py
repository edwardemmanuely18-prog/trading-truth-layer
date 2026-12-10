"""Workspace-scoped immutable object inventory for TTL Artifact Integrity V2.

B4.1 adds an optional, provider-neutral inventory capability. It does not
change the existing ImmutableBlobStore contract. A provider opts into inventory
by implementing list_versions(prefix, continuation_token, page_size).

Inventory is metadata-only: this module does not read object contents, delete
objects, change retention, alter manifests, or commit the caller's transaction.
Only complete, bounded inventories are persisted.
"""
from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Protocol, Sequence, runtime_checkable
from uuid import UUID, uuid4

from sqlalchemy import text

from .canonical import canonical_json_bytes

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_PROVIDER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,95}$")
_WORKSPACE_PREFIX_RE = re.compile(r"^workspaces/([1-9][0-9]*)/$")
_RETENTION_MODES = {"COMPLIANCE", "GOVERNANCE", "NONE", "UNKNOWN"}

_SELECT_WORKSPACE = text("""
SELECT NULLIF(current_setting('ttl.workspace_id', true), '')::integer
""")

_INSERT_RUN = text("""
INSERT INTO public.ttl_artifact_integrity_inventory_runs_v2 (
    workspace_id, inventory_run_id, provider_id, scope_prefix,
    inventory_status, inventory_consistency, provider_snapshot_id_sha256,
    object_count, page_count, inventory_digest_sha256,
    provider_write_once, provider_versioned_reads, provider_read_after_write,
    provider_retention_locked, provider_includes_all_versions,
    provider_includes_delete_markers, provider_version_inventory,
    started_at, completed_at, actor_user_id
) VALUES (
    :workspace_id, :inventory_run_id, :provider_id, :scope_prefix,
    'COMPLETE', :inventory_consistency, :provider_snapshot_id_sha256,
    :object_count, :page_count, :inventory_digest_sha256,
    :provider_write_once, :provider_versioned_reads, :provider_read_after_write,
    :provider_retention_locked, :provider_includes_all_versions,
    :provider_includes_delete_markers, TRUE,
    :started_at, :completed_at, :actor_user_id
)
""")

_INSERT_OBJECT = text("""
INSERT INTO public.ttl_artifact_integrity_inventory_objects_v2 (
    workspace_id, inventory_run_id, provider_id, object_key, version_id,
    byte_length, media_type, provider_checksum_sha256, provider_etag,
    last_modified_at, retention_mode, retention_until, legal_hold,
    is_latest, is_delete_marker, provider_metadata_json
) VALUES (
    :workspace_id, :inventory_run_id, :provider_id, :object_key, :version_id,
    :byte_length, :media_type, :provider_checksum_sha256, :provider_etag,
    :last_modified_at, :retention_mode, :retention_until, :legal_hold,
    :is_latest, :is_delete_marker, CAST(:provider_metadata_json AS jsonb)
)
""")


class ObjectInventoryError(RuntimeError):
    """An object inventory cannot be safely completed or persisted."""


class ObjectInventoryLimitExceeded(ObjectInventoryError):
    """A provider inventory exceeded the explicit bounded-scan limits."""


class ObjectInventoryWorkspaceMismatch(ObjectInventoryError):
    """The caller's transaction is not bound to the requested workspace."""


@dataclass(frozen=True, slots=True)
class InventoryObjectVersion:
    """Allowlisted, non-secret metadata for one exact provider object version."""

    provider_id: str
    object_key: str
    version_id: str
    byte_length: int
    media_type: str | None = None
    provider_checksum_sha256: str | None = None
    provider_etag: str | None = None
    last_modified_at: datetime | None = None
    retention_mode: str = "UNKNOWN"
    retention_until: datetime | None = None
    legal_hold: bool | None = None
    is_latest: bool = True
    is_delete_marker: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.provider_id, str):
            raise ValueError("provider_id must be a string")
        provider = self.provider_id.strip()
        if provider != self.provider_id or not _PROVIDER_RE.fullmatch(provider):
            raise ValueError("provider_id must be a bounded provider identifier without surrounding whitespace")
        if not isinstance(self.object_key, str):
            raise ValueError("object_key must be a string")
        key = self.object_key
        if (
            not key or len(key) > 1024 or "\\" in key or "\x00" in key
            or key.startswith("/") or "//" in key
            or any(part in {"", ".", ".."} for part in key.split("/"))
        ):
            raise ValueError("object_key must be a safe POSIX relative key")
        if not isinstance(self.version_id, str):
            raise ValueError("version_id must be a string")
        version = self.version_id.strip()
        if not version or len(version) > 256 or "\x00" in version:
            raise ValueError("version_id must be a non-empty bounded provider version")
        if isinstance(self.byte_length, bool) or not isinstance(self.byte_length, int) or self.byte_length < 0:
            raise ValueError("byte_length must be a non-negative integer")
        if self.media_type is not None:
            media = str(self.media_type).strip().lower()
            if not media or len(media) > 120 or not re.fullmatch(r"[a-z0-9.+-]+/[a-z0-9.+-]+", media):
                raise ValueError("media_type must be a bounded type/subtype or None")
            object.__setattr__(self, "media_type", media)
        if self.provider_checksum_sha256 is not None:
            digest = str(self.provider_checksum_sha256).strip().lower()
            if not _SHA256_RE.fullmatch(digest):
                raise ValueError("provider_checksum_sha256 must be a lowercase SHA-256 digest or None")
            object.__setattr__(self, "provider_checksum_sha256", digest)
        if self.provider_etag is not None:
            etag = str(self.provider_etag).strip()
            if not etag or len(etag) > 256 or any(ord(ch) < 32 for ch in etag):
                raise ValueError("provider_etag must be a bounded, non-control string or None")
            object.__setattr__(self, "provider_etag", etag)
        mode = str(self.retention_mode or "UNKNOWN").strip().upper()
        if mode not in _RETENTION_MODES:
            raise ValueError("retention_mode must be COMPLIANCE, GOVERNANCE, NONE or UNKNOWN")
        object.__setattr__(self, "retention_mode", mode)
        for label, value in (("last_modified_at", self.last_modified_at), ("retention_until", self.retention_until)):
            if value is not None:
                if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                    raise ValueError(f"{label} must be a timezone-aware datetime or None")
                # Normalize before digest calculation and persistence because
                # PostgreSQL TIMESTAMPTZ stores the instant, not its source offset.
                object.__setattr__(self, label, value.astimezone(timezone.utc))
        if self.legal_hold is not None and type(self.legal_hold) is not bool:
            raise ValueError("legal_hold must be bool or None")
        if type(self.is_latest) is not bool or type(self.is_delete_marker) is not bool:
            raise ValueError("is_latest and is_delete_marker must be booleans")


@dataclass(frozen=True, slots=True)
class InventoryPage:
    objects: tuple[InventoryObjectVersion, ...]
    next_token: str | None = None
    # Stable, non-secret listing snapshot identifier. It is hashed before
    # persistence; provider continuation tokens are never stored.
    snapshot_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.objects, tuple):
            raise TypeError("InventoryPage.objects must be a tuple")
        if self.next_token is not None and (
            not isinstance(self.next_token, str) or not self.next_token or len(self.next_token) > 4096
        ):
            raise ValueError("next_token must be a non-empty string of at most 4096 characters or None")
        if self.snapshot_id is not None:
            if (
                not isinstance(self.snapshot_id, str)
                or not self.snapshot_id.strip()
                or len(self.snapshot_id) > 256
            ):
                raise ValueError("snapshot_id must be a non-empty string of at most 256 characters or None")
            try:
                self.snapshot_id.encode("utf-8", errors="strict")
            except UnicodeEncodeError as exc:
                raise ValueError("snapshot_id must contain valid UTF-8 text") from exc


@runtime_checkable
class VersionedObjectInventoryProvider(Protocol):
    """Optional inventory extension; it does not expand ImmutableBlobStore.

    Implementations must declare whether their listing includes every retained
    object version and delete markers. A provider that cannot prove either
    condition may still produce an informational inventory, but B4.2 must not
    treat absent objects as confirmed orphans/missing versions.
    """

    @property
    def provider_id(self) -> str: ...

    @property
    def capabilities(self) -> Any: ...

    @property
    def inventory_includes_all_versions(self) -> bool: ...

    @property
    def inventory_includes_delete_markers(self) -> bool: ...

    def list_versions(
        self,
        *,
        prefix: str,
        continuation_token: str | None,
        page_size: int,
    ) -> InventoryPage: ...


@dataclass(frozen=True, slots=True)
class InventoryRunReceipt:
    workspace_id: int
    inventory_run_id: UUID
    provider_id: str
    scope_prefix: str
    object_count: int
    page_count: int
    inventory_digest_sha256: str
    provider_retention_locked: bool
    provider_includes_all_versions: bool
    provider_includes_delete_markers: bool
    inventory_consistency: str
    provider_snapshot_id_sha256: str | None
    started_at: datetime
    completed_at: datetime


class FileSystemObjectInventoryAdapter:
    """Read-only inventory adapter for the existing development filesystem store.

    It reports retention_mode=NONE and provider_retention_locked=False. It is
    not a production Object Lock adapter and must never be used to qualify
    production enforcement or institutional retention assurance.
    """

    def __init__(self, store: Any) -> None:
        if not isinstance(getattr(store, "root", None), Path):
            raise TypeError("filesystem inventory requires FileSystemContentAddressedStore-like root")
        if not _PROVIDER_RE.fullmatch(str(getattr(store, "provider_id", "") or "")):
            raise TypeError("filesystem store provider_id is invalid")
        self._store = store
        self.root = Path(store.root).resolve()

    @property
    def provider_id(self) -> str:
        return str(self._store.provider_id)

    @property
    def capabilities(self) -> Any:
        return self._store.capabilities

    @property
    def inventory_includes_all_versions(self) -> bool:
        # The filesystem adapter exposes the current content-addressed files,
        # not provider-maintained historical versions of removed/replaced keys.
        return False

    @property
    def inventory_includes_delete_markers(self) -> bool:
        return False

    def _enumerate(self, prefix: str, *, max_objects: int = 50001) -> list[InventoryObjectVersion]:
        match = _WORKSPACE_PREFIX_RE.fullmatch(prefix)
        if not match:
            raise ObjectInventoryError("inventory prefix must be exactly workspaces/{workspace_id}/")
        workspace_id = int(match.group(1))
        candidate_base = self.root / "workspaces" / str(workspace_id)
        if candidate_base.is_symlink():
            raise ObjectInventoryError("workspace inventory root cannot be a symbolic link")
        base = candidate_base.resolve()
        if base != self.root and self.root not in base.parents:
            raise ObjectInventoryError("workspace inventory prefix resolves outside the configured store root")
        if not base.exists():
            return []
        if not base.is_dir():
            raise ObjectInventoryError("workspace inventory root is not a safe directory")

        observed: list[InventoryObjectVersion] = []
        for current, dirs, names in os.walk(str(base), topdown=True, followlinks=False):
            current_path = Path(current)
            safe_dirs: list[str] = []
            for dirname in dirs:
                candidate = current_path / dirname
                if candidate.is_symlink():
                    raise ObjectInventoryError("filesystem inventory encountered a symbolic-link directory")
                safe_dirs.append(dirname)
            dirs[:] = safe_dirs
            for name in names:
                if name.startswith(".ttl-preserve-"):
                    continue
                path = current_path / name
                if path.is_symlink() or not path.is_file():
                    raise ObjectInventoryError("filesystem inventory encountered a non-regular object")
                relative_key = path.relative_to(self.root).as_posix()
                if not relative_key.startswith(prefix):
                    raise ObjectInventoryError("filesystem inventory escaped the requested workspace prefix")
                digest = path.name
                if not _SHA256_RE.fullmatch(digest):
                    raise ObjectInventoryError("filesystem object name is not a canonical SHA-256 address")
                if path.parent.name != digest[:2] or path.parent.parent.name != "sha256":
                    raise ObjectInventoryError("filesystem object path is not in a supported content-addressed layout")
                info = path.stat(follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode):
                    raise ObjectInventoryError("filesystem inventory encountered a non-regular object")
                observed.append(InventoryObjectVersion(
                    provider_id=self.provider_id,
                    object_key=relative_key,
                    version_id=digest,
                    byte_length=int(info.st_size),
                    last_modified_at=datetime.fromtimestamp(info.st_mtime, timezone.utc),
                    retention_mode="NONE",
                    legal_hold=False,
                    is_latest=True,
                    is_delete_marker=False,
                ))
                if len(observed) > max_objects:
                    raise ObjectInventoryLimitExceeded(
                        "development filesystem inventory exceeded its 50000-object safety limit"
                    )
        observed.sort(key=lambda item: (item.object_key, item.version_id))
        return observed

    def list_versions(
        self,
        *,
        prefix: str,
        continuation_token: str | None,
        page_size: int,
    ) -> InventoryPage:
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 5000:
            raise ValueError("page_size must be between 1 and 5000")
        objects = self._enumerate(prefix)
        offset = 0
        if continuation_token is not None:
            if not continuation_token.isdigit():
                raise ValueError("filesystem continuation token is invalid")
            offset = int(continuation_token)
            if offset < 0 or offset > len(objects):
                raise ValueError("filesystem continuation token is outside the inventory")
        page = tuple(objects[offset:offset + page_size])
        next_offset = offset + len(page)
        next_token = str(next_offset) if next_offset < len(objects) else None
        return InventoryPage(page, next_token)


def _row_scalar(result: Any) -> Any:
    scalar = getattr(result, "scalar_one_or_none", None)
    if callable(scalar):
        return scalar()
    scalar = getattr(result, "scalar", None)
    if callable(scalar):
        return scalar()
    return None


def _workspace_id_from_session(session: Any) -> int | None:
    result = session.execute(_SELECT_WORKSPACE)
    value = _row_scalar(result)
    return None if value is None else int(value)


def _capability_snapshot(provider: VersionedObjectInventoryProvider) -> dict[str, bool]:
    caps = provider.capabilities
    values: dict[str, bool] = {}
    for name in ("write_once", "versioned_reads", "read_after_write", "retention_locked"):
        value = getattr(caps, name, None)
        if type(value) is not bool:
            raise ObjectInventoryError(f"provider capability {name} must be an explicit boolean")
        values[name] = value
    for name in ("inventory_includes_all_versions", "inventory_includes_delete_markers"):
        value = getattr(provider, name, None)
        if type(value) is not bool:
            raise ObjectInventoryError(f"provider inventory capability {name} must be an explicit boolean")
        values[name] = value
    if not (values["write_once"] and values["versioned_reads"] and values["read_after_write"]):
        raise ObjectInventoryError("inventory provider lacks required write-once/versioned-read/read-after-write capabilities")
    return values


def _validate_scope_object(item: InventoryObjectVersion, provider_id: str, prefix: str) -> None:
    if not isinstance(item, InventoryObjectVersion):
        raise ObjectInventoryError("provider returned an unsupported inventory object shape")
    if item.provider_id != provider_id:
        raise ObjectInventoryError("provider returned an object attributed to a different provider")
    if not item.object_key.startswith(prefix):
        raise ObjectInventoryError("provider returned an object outside the authorized workspace prefix")
    if item.is_delete_marker and item.byte_length != 0:
        raise ObjectInventoryError("provider delete-marker metadata must have zero byte length")


def _inventory_digest(items: Sequence[InventoryObjectVersion]) -> str:
    serializable = []
    for item in sorted(items, key=lambda value: (value.object_key, value.version_id)):
        serializable.append({
            "provider_id": item.provider_id,
            "object_key": item.object_key,
            "version_id": item.version_id,
            "byte_length": item.byte_length,
            "media_type": item.media_type,
            "provider_checksum_sha256": item.provider_checksum_sha256,
            "provider_etag": item.provider_etag,
            "last_modified_at": item.last_modified_at.isoformat() if item.last_modified_at else None,
            "retention_mode": item.retention_mode,
            "retention_until": item.retention_until.isoformat() if item.retention_until else None,
            "legal_hold": item.legal_hold,
            "is_latest": item.is_latest,
            "is_delete_marker": item.is_delete_marker,
        })
    return sha256(canonical_json_bytes(serializable)).hexdigest()


def inventory_workspace_objects(
    session: Any,
    workspace_id: int,
    provider: VersionedObjectInventoryProvider,
    *,
    actor_user_id: int | None = None,
    page_size: int = 500,
    max_objects: int = 50000,
    max_pages: int = 1000,
) -> InventoryRunReceipt:
    """Capture one complete workspace inventory; caller owns transaction commit/rollback.

    The function does not read object bodies or trust provider checksums as
    verified content hashes. A complete snapshot is inserted atomically by the
    caller's transaction. If listing/validation fails, no run or object rows
    are inserted. The service never commits, deletes, rewrites or rebinds data.
    """
    if (
        isinstance(workspace_id, bool) or not isinstance(workspace_id, int)
        or workspace_id <= 0 or workspace_id > 2_147_483_647
    ):
        raise ValueError("workspace_id must be a positive PostgreSQL INTEGER")
    if actor_user_id is not None and (
        isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int)
        or actor_user_id <= 0 or actor_user_id > 2_147_483_647
    ):
        raise ValueError("actor_user_id must be a positive PostgreSQL INTEGER or None")
    if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 5000:
        raise ValueError("page_size must be between 1 and 5000")
    if isinstance(max_objects, bool) or not isinstance(max_objects, int) or not 1 <= max_objects <= 250000:
        raise ValueError("max_objects must be between 1 and 250000")
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or not 1 <= max_pages <= 10000:
        raise ValueError("max_pages must be between 1 and 10000")
    if not callable(getattr(session, "execute", None)):
        raise TypeError("session must expose SQLAlchemy execute")
    if not callable(getattr(provider, "list_versions", None)):
        raise ObjectInventoryError("provider does not implement versioned object inventory")
    provider_value = getattr(provider, "provider_id", None)
    if not isinstance(provider_value, str):
        raise ObjectInventoryError("provider_id must be a string")
    provider_id = provider_value.strip()
    if not _PROVIDER_RE.fullmatch(provider_id):
        raise ObjectInventoryError("provider_id is invalid")

    current_workspace = _workspace_id_from_session(session)
    if current_workspace != workspace_id:
        raise ObjectInventoryWorkspaceMismatch(
            "transaction-local ttl.workspace_id is missing or differs from the requested workspace"
        )

    capabilities = _capability_snapshot(provider)
    prefix = f"workspaces/{workspace_id}/"
    run_id = uuid4()
    started_at = datetime.now(timezone.utc)
    collected: list[InventoryObjectVersion] = []
    seen_objects: set[tuple[str, str]] = set()
    seen_tokens: set[str] = set()
    token: str | None = None
    page_count = 0
    snapshot_id_seen = False
    provider_snapshot_id: str | None = None

    while True:
        if page_count >= max_pages:
            raise ObjectInventoryLimitExceeded("object inventory exceeded the configured page limit")
        page = provider.list_versions(prefix=prefix, continuation_token=token, page_size=page_size)
        if not isinstance(page, InventoryPage):
            raise ObjectInventoryError("provider list_versions must return InventoryPage")
        if not snapshot_id_seen:
            provider_snapshot_id = page.snapshot_id
            snapshot_id_seen = True
        elif page.snapshot_id != provider_snapshot_id:
            raise ObjectInventoryError("provider inventory snapshot identity changed during pagination")
        page_count += 1
        if len(page.objects) > page_size:
            raise ObjectInventoryError("provider returned more objects than the requested page size")
        for item in page.objects:
            _validate_scope_object(item, provider_id, prefix)
            identity = (item.object_key, item.version_id)
            if identity in seen_objects:
                raise ObjectInventoryError("provider returned a duplicate object version across inventory pages")
            seen_objects.add(identity)
            collected.append(item)
            if len(collected) > max_objects:
                raise ObjectInventoryLimitExceeded("object inventory exceeded the configured object limit")
        next_token = page.next_token
        if next_token is None:
            break
        if next_token in seen_tokens or next_token == token:
            raise ObjectInventoryError("provider pagination token repeated; inventory completeness cannot be established")
        seen_tokens.add(next_token)
        token = next_token

    completed_at = datetime.now(timezone.utc)
    digest = _inventory_digest(collected)
    snapshot_id_digest = (
        sha256(provider_snapshot_id.encode("utf-8")).hexdigest()
        if provider_snapshot_id is not None else None
    )
    receipt = InventoryRunReceipt(
        workspace_id=workspace_id,
        inventory_run_id=run_id,
        provider_id=provider_id,
        scope_prefix=prefix,
        object_count=len(collected),
        page_count=page_count,
        inventory_digest_sha256=digest,
        provider_retention_locked=capabilities["retention_locked"],
        provider_includes_all_versions=capabilities["inventory_includes_all_versions"],
        provider_includes_delete_markers=capabilities["inventory_includes_delete_markers"],
        inventory_consistency="STABLE" if provider_snapshot_id is not None else "BEST_EFFORT",
        provider_snapshot_id_sha256=snapshot_id_digest,
        started_at=started_at,
        completed_at=completed_at,
    )

    session.execute(_INSERT_RUN, {
        "workspace_id": workspace_id,
        "inventory_run_id": run_id,
        "provider_id": provider_id,
        "scope_prefix": prefix,
        "object_count": len(collected),
        "page_count": page_count,
        "inventory_digest_sha256": digest,
        "inventory_consistency": receipt.inventory_consistency,
        "provider_snapshot_id_sha256": snapshot_id_digest,
        "provider_write_once": capabilities["write_once"],
        "provider_versioned_reads": capabilities["versioned_reads"],
        "provider_read_after_write": capabilities["read_after_write"],
        "provider_retention_locked": capabilities["retention_locked"],
        "provider_includes_all_versions": capabilities["inventory_includes_all_versions"],
        "provider_includes_delete_markers": capabilities["inventory_includes_delete_markers"],
        "started_at": started_at,
        "completed_at": completed_at,
        "actor_user_id": actor_user_id,
    })

    if collected:
        rows = []
        for item in sorted(collected, key=lambda value: (value.object_key, value.version_id)):
            rows.append({
                "workspace_id": workspace_id,
                "inventory_run_id": run_id,
                "provider_id": provider_id,
                "object_key": item.object_key,
                "version_id": item.version_id,
                "byte_length": item.byte_length,
                "media_type": item.media_type,
                "provider_checksum_sha256": item.provider_checksum_sha256,
                "provider_etag": item.provider_etag,
                "last_modified_at": item.last_modified_at,
                "retention_mode": item.retention_mode,
                "retention_until": item.retention_until,
                "legal_hold": item.legal_hold,
                "is_latest": item.is_latest,
                "is_delete_marker": item.is_delete_marker,
                "provider_metadata_json": "{}",
            })
        for offset in range(0, len(rows), 1000):
            session.execute(_INSERT_OBJECT, rows[offset:offset + 1000])

    return receipt


__all__ = [
    "FileSystemObjectInventoryAdapter",
    "InventoryObjectVersion",
    "InventoryPage",
    "InventoryRunReceipt",
    "ObjectInventoryError",
    "ObjectInventoryLimitExceeded",
    "ObjectInventoryWorkspaceMismatch",
    "VersionedObjectInventoryProvider",
    "inventory_workspace_objects",
]
