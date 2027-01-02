"""Verify Ed25519-signed LPC packages and install them without path traversal.

The manifest is detached from the archive to avoid a self-referential digest.
Its signed payload binds the archive SHA-256, provider identity, engine/pack,
version and declared capabilities. Installation never executes package code.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ttl_local_provider_connector.contracts.provider_manifest import (
    ProviderManifest,
    ProviderManifestError,
)

_SIGNATURE_DOMAIN = b"TTL-LPC-SIGNED-PACKAGE-V1\x00"
_KEY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")
_MAX_MANIFEST_BYTES = 128 * 1024
_MAX_ARCHIVE_ENTRIES = 10_000
_MAX_TOTAL_UNCOMPRESSED = 512 * 1024 * 1024
_MAX_FILE_UNCOMPRESSED = 128 * 1024 * 1024
_MAX_COMPRESSION_RATIO = 250


class PackageTrustError(RuntimeError):
    """A package failed signing, integrity, extraction or activation checks."""


@dataclass(frozen=True, slots=True)
class TrustedSigningKey:
    key_id: str
    public_key: bytes
    status: str = "active"  # active, verify_only, revoked
    allowed_packs: frozenset[str] = frozenset({"desktop", "gateway", "financial"})

    def __post_init__(self) -> None:
        if not isinstance(self.key_id, str) or not _KEY_ID.fullmatch(self.key_id):
            raise ValueError("Signing key identifier is invalid.")
        if not isinstance(self.public_key, bytes) or len(self.public_key) != 32:
            raise ValueError("Ed25519 public keys must contain exactly 32 bytes.")
        if self.status not in {"active", "verify_only", "revoked"}:
            raise ValueError("Signing key status must be active, verify_only or revoked.")
        if not self.allowed_packs or not self.allowed_packs.issubset(
            {"desktop", "gateway", "financial"}
        ):
            raise ValueError("Signing key pack scope is invalid.")


class PackageTrustStore:
    """Immutable trust-anchor snapshot with explicit rotation/revocation states."""

    def __init__(self, keys: Mapping[str, TrustedSigningKey]) -> None:
        normalized: dict[str, TrustedSigningKey] = {}
        for key_id, record in keys.items():
            if not isinstance(record, TrustedSigningKey) or key_id != record.key_id:
                raise ValueError("Trust anchors must be keyed by their validated key_id.")
            if key_id in normalized:
                raise ValueError("Duplicate signing key identifier.")
            normalized[key_id] = record
        self._keys = normalized

    def resolve_for_install(self, key_id: str, pack_id: str) -> TrustedSigningKey:
        record = self._keys.get(key_id)
        if record is None or record.status != "active":
            raise PackageTrustError("package_signing_key_not_active")
        if pack_id not in record.allowed_packs:
            raise PackageTrustError("package_signing_key_scope_mismatch")
        return record

    def resolve_for_verification(self, key_id: str, pack_id: str) -> TrustedSigningKey:
        record = self._keys.get(key_id)
        if record is None or record.status == "revoked":
            raise PackageTrustError("package_signing_key_revoked_or_unknown")
        if pack_id not in record.allowed_packs:
            raise PackageTrustError("package_signing_key_scope_mismatch")
        return record


def canonical_manifest_payload(manifest: Mapping[str, Any]) -> bytes:
    """Canonical bytes signed by the publisher; excludes only signature.value."""
    if not isinstance(manifest, Mapping):
        raise PackageTrustError("package_manifest_invalid")
    data = json.loads(json.dumps(manifest, sort_keys=True, separators=(",", ":")))
    try:
        signature = data["artifact"]["signature"]
        signature.pop("value")
    except (KeyError, TypeError, AttributeError) as exc:
        raise PackageTrustError("package_manifest_signature_missing") from exc
    return _SIGNATURE_DOMAIN + json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _hash_open_file(path: Path):
    if path.is_symlink():
        raise PackageTrustError("package_archive_symlink_rejected")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            os.close(descriptor)
            raise PackageTrustError("package_archive_not_regular_file")
        stream = os.fdopen(descriptor, "rb", closefd=True)
    except PackageTrustError:
        raise
    except OSError as exc:
        raise PackageTrustError("package_archive_unavailable") from exc

    digest = hashlib.sha256()
    stream.seek(0)
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    stream.seek(0)
    return stream, digest.hexdigest()


def verify_signed_package(
    archive_path: Path,
    manifest_data: Mapping[str, Any],
    trust_store: PackageTrustStore,
    *,
    for_install: bool = True,
) -> tuple[ProviderManifest, str]:
    try:
        parsed = ProviderManifest.from_mapping(manifest_data)
    except ProviderManifestError as exc:
        raise PackageTrustError("package_manifest_invalid") from exc

    record = (
        trust_store.resolve_for_install(parsed.signature_key_id, parsed.pack_id)
        if for_install
        else trust_store.resolve_for_verification(parsed.signature_key_id, parsed.pack_id)
    )

    try:
        signature_text = parsed.signature_value
        signature = base64.urlsafe_b64decode(
            signature_text + "=" * (-len(signature_text) % 4)
        )
        public_key = Ed25519PublicKey.from_public_bytes(record.public_key)
        public_key.verify(signature, canonical_manifest_payload(manifest_data))
    except (ValueError, binascii.Error, InvalidSignature) as exc:
        raise PackageTrustError("package_signature_invalid") from exc

    stream, digest = _hash_open_file(Path(archive_path))
    try:
        if digest != parsed.package_sha256:
            raise PackageTrustError("package_digest_mismatch")
    finally:
        stream.close()
    return parsed, digest


def _ensure_secure_directory(path: Path) -> None:
    absolute = path.absolute()
    cursor = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        cursor = cursor / part
        if cursor.exists() and cursor.is_symlink():
            raise PackageTrustError("package_install_directory_symlink_rejected")
        cursor.mkdir(exist_ok=True, mode=0o700)
        if cursor.is_symlink() or not cursor.is_dir():
            raise PackageTrustError("package_install_directory_invalid")
    if os.name != "nt":
        os.chmod(absolute, 0o700)


def _safe_archive_name(name: str) -> tuple[str, ...]:
    if (
        not isinstance(name, str)
        or not name
        or "\\" in name
        or name.startswith("/")
        or "\x00" in name
        or ":" in name
    ):
        raise PackageTrustError("package_archive_path_invalid")
    normalized = name[:-1] if name.endswith("/") else name
    path = PurePosixPath(normalized)
    parts = path.parts
    if (
        not parts
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in parts)
        or any(part.endswith((".", " ")) for part in parts)
        or any(part.split(".")[0].upper() in {
            "CON", "PRN", "AUX", "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10)),
        } for part in parts)
    ):
        raise PackageTrustError("package_archive_path_invalid")
    return parts


def _atomic_json(path: Path, value: Mapping[str, Any]) -> None:
    if path.is_symlink():
        raise PackageTrustError("package_activation_pointer_symlink_rejected")
    temp = path.with_name(f".{path.name}.{os.getpid()}.{next(tempfile._get_candidate_names())}.tmp")
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = None
    try:
        descriptor = os.open(temp, flags, 0o600)
        with os.fdopen(descriptor, "wb", closefd=True) as stream:
            descriptor = None
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        if os.name != "nt":
            os.chmod(path, 0o600)
    except OSError as exc:
        raise PackageTrustError("package_activation_pointer_write_failed") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
        temp.unlink(missing_ok=True)


class SignedPackageInstaller:
    """Install verified immutable package versions and manage atomic activation."""

    def __init__(
        self,
        install_root: Path,
        trust_store: PackageTrustStore,
        *,
        max_archive_entries: int = _MAX_ARCHIVE_ENTRIES,
        max_total_uncompressed_bytes: int = _MAX_TOTAL_UNCOMPRESSED,
    ) -> None:
        if not 1 <= max_archive_entries <= _MAX_ARCHIVE_ENTRIES:
            raise ValueError("Archive entry limit is invalid.")
        if not 1 <= max_total_uncompressed_bytes <= _MAX_TOTAL_UNCOMPRESSED:
            raise ValueError("Archive size limit is invalid.")
        self.install_root = Path(install_root)
        self.trust_store = trust_store
        self.max_archive_entries = max_archive_entries
        self.max_total_uncompressed_bytes = max_total_uncompressed_bytes

    def install(
        self,
        archive_path: Path,
        manifest_data: Mapping[str, Any],
    ) -> Path:
        archive_path = Path(archive_path)
        manifest, digest = verify_signed_package(
            archive_path, manifest_data, self.trust_store, for_install=True
        )
        _ensure_secure_directory(self.install_root)
        provider_root = (
            self.install_root / manifest.pack_id / manifest.provider_id
        )
        _ensure_secure_directory(provider_root)
        destination = provider_root / f"{manifest.plugin_version}-{digest[:16]}"
        if destination.exists():
            self._verify_installed_metadata(destination, manifest, digest)
            return destination

        staging = Path(tempfile.mkdtemp(prefix=".install-", dir=provider_root))
        if os.name != "nt":
            os.chmod(staging, 0o700)
        try:
            with zipfile.ZipFile(archive_path, "r") as archive:
                entries = archive.infolist()
                if not entries or len(entries) > self.max_archive_entries:
                    raise PackageTrustError("package_archive_entry_limit_exceeded")
                seen: set[tuple[str, ...]] = set()
                total = 0
                for entry in entries:
                    parts = _safe_archive_name(entry.filename)
                    if parts in seen:
                        raise PackageTrustError("package_archive_duplicate_path")
                    seen.add(parts)
                    mode = (entry.external_attr >> 16) & 0xFFFF
                    if stat.S_ISLNK(mode):
                        raise PackageTrustError("package_archive_symlink_entry_rejected")
                    if entry.flag_bits & 0x1:
                        raise PackageTrustError("package_archive_encrypted_entry_rejected")
                    if entry.file_size < 0 or entry.file_size > _MAX_FILE_UNCOMPRESSED:
                        raise PackageTrustError("package_archive_file_limit_exceeded")
                    total += entry.file_size
                    if total > self.max_total_uncompressed_bytes:
                        raise PackageTrustError("package_archive_size_limit_exceeded")
                    if entry.file_size and entry.compress_size == 0:
                        raise PackageTrustError("package_archive_compression_ratio_invalid")
                    if entry.compress_size and entry.file_size / entry.compress_size > _MAX_COMPRESSION_RATIO:
                        raise PackageTrustError("package_archive_compression_ratio_exceeded")

                    target = staging.joinpath(*parts)
                    if entry.is_dir():
                        _ensure_secure_directory(target)
                        continue
                    _ensure_secure_directory(target.parent)
                    if target.exists() or target.is_symlink():
                        raise PackageTrustError("package_archive_duplicate_path")
                    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
                    if hasattr(os, "O_NOFOLLOW"):
                        flags |= os.O_NOFOLLOW
                    try:
                        descriptor = os.open(target, flags, 0o600)
                    except OSError as exc:
                        raise PackageTrustError("package_archive_extract_failed") from exc
                    written = 0
                    with archive.open(entry, "r") as source:
                        with os.fdopen(descriptor, "wb", closefd=True) as output:
                            while True:
                                chunk = source.read(1024 * 1024)
                                if not chunk:
                                    break
                                written += len(chunk)
                                if written > entry.file_size:
                                    raise PackageTrustError("package_archive_size_mismatch")
                                output.write(chunk)
                            output.flush()
                            os.fsync(output.fileno())
                    if written != entry.file_size:
                        raise PackageTrustError("package_archive_size_mismatch")

            # Re-hash after extraction to detect mutation during the install.
            stream, final_digest = _hash_open_file(archive_path)
            stream.close()
            if final_digest != digest:
                raise PackageTrustError("package_archive_changed_during_install")

            metadata = {
                "schema_version": 1,
                "pack_id": manifest.pack_id,
                "provider_id": manifest.provider_id,
                "plugin_version": manifest.plugin_version,
                "package_sha256": digest,
                "signing_key_id": manifest.signature_key_id,
                "installed_at": datetime.now(timezone.utc).isoformat(),
            }
            _atomic_json(staging / "install.json", metadata)
            os.replace(staging, destination)
            return destination
        except PackageTrustError:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
            shutil.rmtree(staging, ignore_errors=True)
            raise PackageTrustError("package_install_failed") from exc

    def activate(self, manifest: ProviderManifest, package_path: Path) -> None:
        provider_root = (
            self.install_root / manifest.pack_id / manifest.provider_id
        ).resolve(strict=True)
        resolved = Path(package_path).resolve(strict=True)
        if not resolved.is_relative_to(provider_root) or resolved.is_symlink():
            raise PackageTrustError("package_activation_path_invalid")
        metadata_path = resolved / "install.json"
        if metadata_path.is_symlink() or not metadata_path.is_file():
            raise PackageTrustError("package_install_metadata_invalid")
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PackageTrustError("package_install_metadata_invalid") from exc
        if (
            metadata.get("schema_version") != 1
            or metadata.get("pack_id") != manifest.pack_id
            or metadata.get("provider_id") != manifest.provider_id
            or metadata.get("plugin_version") != manifest.plugin_version
            or not isinstance(metadata.get("package_sha256"), str)
        ):
            raise PackageTrustError("package_install_metadata_mismatch")

        pointer_root = self.install_root / manifest.pack_id / manifest.provider_id
        active = pointer_root / "active.json"
        previous = pointer_root / "previous.json"
        old_active = self._read_pointer(active)
        if old_active is not None:
            _atomic_json(previous, old_active)
        _atomic_json(active, {
            "schema_version": 1,
            "version_dir": resolved.name,
            "package_sha256": metadata["package_sha256"],
        })

    @staticmethod
    def _read_pointer(path: Path) -> dict[str, Any] | None:
        if path.is_symlink():
            raise PackageTrustError("package_activation_pointer_symlink_rejected")
        if not path.exists():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PackageTrustError("package_activation_pointer_invalid") from exc
        if (
            not isinstance(value, dict)
            or set(value) != {"schema_version", "version_dir", "package_sha256"}
            or value.get("schema_version") != 1
            or not isinstance(value.get("version_dir"), str)
            or not isinstance(value.get("package_sha256"), str)
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-[a-f0-9]{16}", value["version_dir"])
        ):
            raise PackageTrustError("package_activation_pointer_invalid")
        return value

    def rollback(self, pack_id: str, provider_id: str) -> None:
        if pack_id not in {"desktop", "gateway", "financial"}:
            raise PackageTrustError("package_rollback_scope_invalid")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", provider_id):
            raise PackageTrustError("package_rollback_scope_invalid")
        pointer_root = self.install_root / pack_id / provider_id
        previous = self._read_pointer(pointer_root / "previous.json")
        if previous is None:
            raise PackageTrustError("package_rollback_unavailable")
        version_path = pointer_root / previous["version_dir"]
        if version_path.is_symlink() or not version_path.is_dir():
            raise PackageTrustError("package_rollback_target_invalid")
        self._read_install_metadata(version_path, previous["package_sha256"])
        current = self._read_pointer(pointer_root / "active.json")
        if current is not None:
            _atomic_json(pointer_root / "previous.json", current)
        _atomic_json(pointer_root / "active.json", previous)

    @staticmethod
    def _verify_installed_metadata(
        path: Path, manifest: ProviderManifest, digest: str
    ) -> None:
        if path.is_symlink() or not path.is_dir():
            raise PackageTrustError("package_existing_install_invalid")
        SignedPackageInstaller._read_install_metadata(path, digest)
        metadata = json.loads((path / "install.json").read_text(encoding="utf-8"))
        if metadata.get("provider_id") != manifest.provider_id or metadata.get("pack_id") != manifest.pack_id:
            raise PackageTrustError("package_existing_install_invalid")

    @staticmethod
    def _read_install_metadata(path: Path, expected_digest: str) -> dict[str, Any]:
        metadata_path = path / "install.json"
        if metadata_path.is_symlink() or not metadata_path.is_file():
            raise PackageTrustError("package_install_metadata_invalid")
        try:
            value = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PackageTrustError("package_install_metadata_invalid") from exc
        if (
            not isinstance(value, dict)
            or value.get("schema_version") != 1
            or value.get("package_sha256") != expected_digest
        ):
            raise PackageTrustError("package_install_metadata_mismatch")
        return value
