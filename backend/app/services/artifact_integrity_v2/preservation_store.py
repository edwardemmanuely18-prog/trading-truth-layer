"""Append-only content-addressed blob storage for TTL V2 artifact preservation.

The filesystem adapter is a development/reference implementation. It provides
write-once application semantics and read-back verification, not provider-level
WORM/Object-Lock guarantees. Production providers must implement the same
protocol with retention lock and immutable version reads.
"""
from __future__ import annotations

import os
import stat
import tempfile
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Protocol, runtime_checkable


class PreservationStorageError(RuntimeError):
    """Storage operation failed or returned bytes inconsistent with its address."""


class PreservationObjectExists(PreservationStorageError):
    """An addressed object already exists with different or corrupted bytes."""


@dataclass(frozen=True, slots=True)
class StorageCapabilities:
    write_once: bool
    versioned_reads: bool
    read_after_write: bool
    retention_locked: bool


@dataclass(frozen=True, slots=True)
class StoredObjectVersion:
    key: str
    version_id: str

    def __post_init__(self) -> None:
        if not self.key or not self.version_id:
            raise ValueError("stored object key and version_id must be non-empty")


@runtime_checkable
class ImmutableBlobStore(Protocol):
    """Minimal immutable object-store contract; deliberately exposes no delete."""

    @property
    def provider_id(self) -> str: ...

    @property
    def capabilities(self) -> StorageCapabilities: ...

    def put_if_absent(self, key: str, content: bytes, media_type: str) -> StoredObjectVersion: ...

    def get(self, key: str, version_id: str) -> bytes: ...


class FileSystemContentAddressedStore:
    """Workspace-scoped content-addressed store with create-only application API.

    Writes use a staged file plus an atomic hard-link create. Existing objects
    are never overwritten. The final file is marked read-only. The class has no
    delete method. A privileged filesystem operator can still alter or remove
    local files, so this adapter is not a substitute for cloud Object Lock/WORM.
    """

    provider_id = "TTL_CAS_FS_V1"
    capabilities = StorageCapabilities(
        write_once=True,
        versioned_reads=True,
        read_after_write=True,
        retention_locked=False,
    )

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.root.is_dir():
            raise ValueError("content-addressed storage root must be a directory")

    @staticmethod
    def _validate_key(key: str) -> PurePosixPath:
        if not isinstance(key, str) or not key or "\\" in key or "\x00" in key:
            raise ValueError("storage key must be a non-empty POSIX relative path")
        raw_parts = key.split("/")
        if key.startswith("/") or any(part in {"", ".", ".."} for part in raw_parts):
            raise ValueError("storage key contains an unsafe path segment")
        path = PurePosixPath(key)
        if path.is_absolute():
            raise ValueError("storage key contains an unsafe path segment")
        if any(len(part) > 180 for part in path.parts):
            raise ValueError("storage key segment is too long")
        return path

    def _target(self, key: str, *, create_parents: bool = False) -> Path:
        relative = self._validate_key(key)
        current = self.root
        for part in relative.parts[:-1]:
            current = current / part
            if current.is_symlink():
                raise PreservationStorageError("storage path contains a symbolic-link directory")
            if create_parents:
                current.mkdir(exist_ok=True)
            if current.exists() and not current.is_dir():
                raise PreservationStorageError("storage path parent is not a directory")
        target = current / relative.parts[-1]
        if target.is_symlink():
            raise PreservationStorageError("storage object cannot be a symbolic link")
        resolved_parent = target.parent.resolve()
        if resolved_parent != self.root and self.root not in resolved_parent.parents:
            raise PreservationStorageError("storage key resolves outside the configured root")
        return target

    @staticmethod
    def _digest_from_key(key: str) -> str:
        digest = PurePosixPath(key).name
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise ValueError("content-addressed key must end with a lowercase SHA-256 digest")
        return digest

    def put_if_absent(self, key: str, content: bytes, media_type: str) -> StoredObjectVersion:
        if not isinstance(content, bytes) or not content:
            raise ValueError("preserved content must be non-empty bytes")
        if not isinstance(media_type, str) or not media_type.strip():
            raise ValueError("media_type must be non-empty")
        expected = self._digest_from_key(key)
        observed = sha256(content).hexdigest()
        if observed != expected:
            raise ValueError("content does not match the digest in its storage key")
        target = self._target(key, create_parents=True)
        version_id = expected

        if target.exists():
            existing = self.get(key, version_id)
            if existing != content:
                raise PreservationObjectExists("existing content-addressed object differs from the requested bytes")
            return StoredObjectVersion(key=key, version_id=version_id)

        descriptor, staged_name = tempfile.mkstemp(prefix=".ttl-preserve-", dir=str(target.parent))
        staged = Path(staged_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            created = False
            try:
                os.link(str(staged), str(target))
                created = True
            except FileExistsError:
                existing = self.get(key, version_id)
                if existing != content:
                    raise PreservationObjectExists("concurrent writer created a conflicting object")
            except OSError as exc:
                raise PreservationStorageError(
                    "atomic create-only hard-link publication is unavailable on this filesystem"
                ) from exc
            # Remove the staging name before marking the final object read-only.
            # On Windows, deleting a read-only hard-link name can otherwise fail.
            staged.unlink(missing_ok=True)
            if created:
                try:
                    os.chmod(target, stat.S_IREAD)
                except OSError:
                    # Read-only file attributes are defense-in-depth only; the
                    # create-only API and hash validation remain authoritative.
                    pass
        finally:
            try:
                if staged.exists():
                    staged.chmod(stat.S_IREAD | stat.S_IWRITE)
                    staged.unlink(missing_ok=True)
            except OSError:
                pass

        stored = self.get(key, version_id)
        if stored != content:
            raise PreservationStorageError("read-after-write verification failed")
        return StoredObjectVersion(key=key, version_id=version_id)

    def get(self, key: str, version_id: str) -> bytes:
        expected = self._digest_from_key(key)
        if version_id != expected:
            raise PreservationStorageError("requested version does not match content-addressed object identity")
        target = self._target(key)
        if not target.is_file():
            raise FileNotFoundError(key)
        content = target.read_bytes()
        if sha256(content).hexdigest() != expected:
            raise PreservationStorageError("stored object SHA-256 does not match its content-addressed key")
        return content
