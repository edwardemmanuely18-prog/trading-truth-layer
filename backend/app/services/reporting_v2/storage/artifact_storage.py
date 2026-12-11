"""Immutable artifact storage abstraction and safe local implementation."""
from __future__ import annotations

import os
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class StoredArtifact:
    key: str
    sha256: str
    byte_length: int
    media_type: str


@runtime_checkable
class ArtifactStorage(Protocol):
    def put(self, key: str, content: bytes, media_type: str) -> StoredArtifact:
        """Persist immutable artifact bytes under a storage key."""
        ...

    def get(self, key: str) -> bytes:
        """Retrieve exact artifact bytes."""
        ...

    def delete(self, key: str) -> None:
        """Delete an artifact only through an explicitly authorized caller."""
        ...


class LocalArtifactStorage:
    """Local filesystem adapter for development and controlled deployments.

    Keys are relative POSIX-style paths. Existing keys are never overwritten.
    This adapter does not create registry rows or decide retention permissions.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _validate_key(key: str) -> PurePosixPath:
        if not isinstance(key, str) or not key.strip():
            raise ValueError("storage key must be a non-empty string")
        if "\\" in key or "\x00" in key:
            raise ValueError("storage key must use forward slashes and contain no NUL bytes")
        if any(character in key for character in '<>:"|?*'):
            raise ValueError("storage key contains characters that are not portable across supported filesystems")
        path = PurePosixPath(key)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError("storage key must be a safe relative path")
        reserved = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
        for part in path.parts:
            if part.endswith((".", " ")) or part.split(".", 1)[0].upper() in reserved:
                raise ValueError("storage key contains a reserved or non-portable path segment")
        return path

    def _target(self, key: str) -> Path:
        relative = self._validate_key(key)
        target = self.root.joinpath(*relative.parts)
        resolved_parent = target.parent.resolve()
        if resolved_parent != self.root and self.root not in resolved_parent.parents:
            raise ValueError("storage key resolves outside storage root")
        if target.is_symlink():
            raise ValueError("storage key cannot target a symbolic link")
        return target

    def put(self, key: str, content: bytes, media_type: str = "application/octet-stream") -> StoredArtifact:
        if not isinstance(content, bytes) or not content:
            raise ValueError("artifact content must be non-empty bytes")
        if not media_type or not media_type.strip():
            raise ValueError("media_type must be non-empty")
        target = self._target(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        descriptor = os.open(target, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        except Exception:
            try:
                target.unlink(missing_ok=True)
            finally:
                raise
        return StoredArtifact(key=key, sha256=sha256(content).hexdigest(), byte_length=len(content), media_type=media_type)

    def get(self, key: str) -> bytes:
        target = self._target(key)
        if not target.is_file():
            raise FileNotFoundError(key)
        return target.read_bytes()

    def delete(self, key: str) -> None:
        target = self._target(key)
        target.unlink(missing_ok=True)

    def verify(self, key: str, expected_sha256: str) -> bool:
        content = self.get(key)
        return sha256(content).hexdigest() == expected_sha256.lower()
