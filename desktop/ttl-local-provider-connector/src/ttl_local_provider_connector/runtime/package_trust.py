"""Verify Ed25519-signed LPC packages and install them without path traversal.

The manifest is detached from the archive to avoid a self-referential digest.
Its signed payload binds the archive SHA-256, provider identity, engine/pack,
version and declared capabilities. Installation never executes package code.
"""
from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unicodedata
import uuid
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
_MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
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
        packs = frozenset(self.allowed_packs)
        if not packs or not packs.issubset({"desktop", "gateway", "financial"}):
            raise ValueError("Signing key pack scope is invalid.")
        object.__setattr__(self, "allowed_packs", packs)


@dataclass(frozen=True, slots=True)
class PackageTrustReadiness:
    total_keys: int
    active_keys: int
    verify_only_keys: int
    revoked_keys: int
    active_packs: tuple[str, ...]
    install_ready: bool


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
        from types import MappingProxyType
        self._keys = MappingProxyType(normalized)

    def readiness(self) -> PackageTrustReadiness:
        """Return aggregate trust health without exposing key IDs or key material."""
        records = tuple(self._keys.values())
        active = tuple(record for record in records if record.status == "active")
        return PackageTrustReadiness(
            total_keys=len(records),
            active_keys=len(active),
            verify_only_keys=sum(record.status == "verify_only" for record in records),
            revoked_keys=sum(record.status == "revoked" for record in records),
            active_packs=tuple(sorted({
                pack for record in active for pack in record.allowed_packs
            })),
            install_ready=bool(active),
        )

    def can_install(self, pack_id: str) -> bool:
        if pack_id not in {"desktop", "gateway", "financial"}:
            return False
        return any(
            record.status == "active" and pack_id in record.allowed_packs
            for record in self._keys.values()
        )

    def resolve_for_install(self, key_id: str, pack_id: str) -> TrustedSigningKey:
        record = self._keys.get(key_id)
        if record is None or record.status == "revoked":
            raise PackageTrustError("package_signing_key_revoked_or_unknown")
        if record.status != "active":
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
    encoded = json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    if len(encoded) > _MAX_MANIFEST_BYTES:
        raise PackageTrustError("package_manifest_too_large")
    return _SIGNATURE_DOMAIN + encoded


def _is_reparse_or_symlink(path: Path) -> bool:
    """Reject symbolic links and Windows reparse points, including junctions."""
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(metadata.st_mode):
        return True
    attributes = getattr(metadata, "st_file_attributes", 0)
    return bool(attributes & 0x0400)  # FILE_ATTRIBUTE_REPARSE_POINT


def _hash_open_file(path: Path):
    if _is_reparse_or_symlink(path):
        raise PackageTrustError("package_archive_symlink_rejected")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = None
    try:
        descriptor = os.open(path, flags)
        metadata = os.fstat(descriptor)
        if metadata.st_size > _MAX_ARCHIVE_BYTES:
            raise PackageTrustError("package_archive_file_limit_exceeded")
        if not stat.S_ISREG(metadata.st_mode):
            raise PackageTrustError("package_archive_not_regular_file")
        stream = os.fdopen(descriptor, "rb", closefd=True)
        descriptor = None
    except PackageTrustError:
        if descriptor is not None:
            os.close(descriptor)
        raise
    except OSError as exc:
        if descriptor is not None:
            os.close(descriptor)
        raise PackageTrustError("package_archive_unavailable") from exc

    digest = hashlib.sha256()
    try:
        stream.seek(0)
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        stream.seek(0)
        return stream, digest.hexdigest()
    except OSError as exc:
        stream.close()
        raise PackageTrustError("package_archive_read_failed") from exc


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


def _apply_windows_install_acl(path: Path) -> None:
    """Restrict installer-managed directories to the current user and SYSTEM."""
    if os.name != "nt":
        return
    try:
        result = subprocess.run(
            ["whoami.exe", "/user", "/fo", "csv", "/nh"],
            check=True, capture_output=True, text=True, timeout=5.0, shell=False,
        )
        rows = list(csv.reader(result.stdout.splitlines()))
        sid = rows[0][-1].strip() if rows and rows[0] else ""
        if not sid.startswith("S-1-"):
            raise ValueError("Current user SID is unavailable.")
        subprocess.run(
            [
                "icacls.exe", str(path), "/inheritance:r", "/grant:r",
                f"*{sid}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F",
            ],
            check=True, capture_output=True, text=True, timeout=10.0, shell=False,
        )
    except Exception as exc:
        raise PackageTrustError("package_windows_acl_unavailable") from exc


def _ensure_secure_directory(path: Path) -> None:
    """Create and secure only the managed leaf; never chmod unrelated parents."""
    absolute = path.absolute()
    cursor = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        cursor = cursor / part
        if cursor.exists() and _is_reparse_or_symlink(cursor):
            raise PackageTrustError("package_install_directory_symlink_rejected")
        try:
            cursor.mkdir(mode=0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise PackageTrustError("package_install_directory_invalid") from exc
        if _is_reparse_or_symlink(cursor) or not cursor.is_dir():
            raise PackageTrustError("package_install_directory_invalid")

    # The caller passes only directories owned by this installer (install
    # root, pack/provider roots, staging or extracted package subdirectories).
    # Ancestors such as /tmp or the user's home are deliberately untouched.
    if os.name != "nt":
        os.chmod(absolute, 0o700)
    else:
        _apply_windows_install_acl(absolute)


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
    raw_parts = normalized.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        raise PackageTrustError("package_archive_path_invalid")
    parts = tuple(raw_parts)
    if any(part.endswith((".", " ")) for part in parts):
        raise PackageTrustError("package_archive_path_invalid")
    if any(any(char in part for char in '<>"|?*') for part in parts):
        raise PackageTrustError("package_archive_path_invalid")
    reserved = {"install.json", "manifest.json", "package.zip"}
    if parts[0].casefold() in reserved or any(part.casefold() == ".archive-input.tmp" for part in parts):
        raise PackageTrustError("package_archive_reserved_path")
    windows_reserved = {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
    if any(part.split(".")[0].upper() in windows_reserved for part in parts):
        raise PackageTrustError("package_archive_path_invalid")
    return parts


def _atomic_json(path: Path, value: Mapping[str, Any]) -> None:
    if _is_reparse_or_symlink(path):
        raise PackageTrustError("package_activation_pointer_symlink_rejected")
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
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



def verify_installed_package_for_launch(
    package_path: Path,
    provider_id: str,
    trust_store: PackageTrustStore | None,
) -> tuple[ProviderManifest, str]:
    """Revalidate signatures and the installed tree immediately before launch."""
    if trust_store is None:
        raise PackageTrustError("package_trust_store_unavailable")
    path = Path(package_path)
    if _is_reparse_or_symlink(path):
        raise PackageTrustError("package_activation_path_invalid")
    try:
        resolved = path.resolve(strict=True)
        if len(resolved.parents) < 3 or resolved.parent.name != provider_id:
            raise PackageTrustError("package_provider_scope_mismatch")
        pack_id = resolved.parent.parent.name
        if pack_id not in {"desktop", "gateway", "financial"}:
            raise PackageTrustError("package_pack_scope_mismatch")
        installer = SignedPackageInstaller(resolved.parents[2], trust_store)
        manifest, digest = installer._verify_installed_package(resolved)
        if manifest.provider_id != provider_id or manifest.pack_id != pack_id:
            raise PackageTrustError("package_provider_scope_mismatch")
        if resolved.name != f"{manifest.plugin_version}-{digest[:16]}":
            raise PackageTrustError("package_install_path_mismatch")
        return manifest, digest
    except PackageTrustError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise PackageTrustError("package_install_verification_failed") from exc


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
        if not isinstance(trust_store, PackageTrustStore):
            raise ValueError("A configured PackageTrustStore is required.")
        self.install_root = Path(install_root).expanduser().absolute()
        self.trust_store = trust_store
        self.max_archive_entries = max_archive_entries
        self.max_total_uncompressed_bytes = max_total_uncompressed_bytes

    def install(
        self,
        archive_path: Path,
        manifest_data: Mapping[str, Any],
    ) -> Path:
        archive_path = Path(archive_path)
        try:
            manifest = ProviderManifest.from_mapping(manifest_data)
        except ProviderManifestError as exc:
            raise PackageTrustError("package_manifest_invalid") from exc

        _ensure_secure_directory(self.install_root)
        provider_root = self.install_root / manifest.pack_id / manifest.provider_id
        _ensure_secure_directory(provider_root)
        staging = Path(tempfile.mkdtemp(prefix=".install-", dir=provider_root))
        if os.name != "nt":
            os.chmod(staging, 0o700)

        archive_snapshot = staging / ".archive-input.tmp"
        try:
            digest = self._copy_archive_snapshot(archive_path, archive_snapshot)
            verified_manifest, verified_digest = verify_signed_package(
                archive_snapshot, manifest_data, self.trust_store, for_install=True
            )
            if verified_digest != digest or verified_manifest != manifest:
                raise PackageTrustError("package_archive_changed_during_install")

            destination = provider_root / f"{manifest.plugin_version}-{digest[:16]}"
            if destination.exists() or destination.is_symlink():
                self._verify_installed_package(destination, manifest_data)
                shutil.rmtree(staging, ignore_errors=True)
                return destination

            self._extract_archive(archive_snapshot, staging)
            os.replace(archive_snapshot, staging / "package.zip")
            _atomic_json(staging / "manifest.json", manifest_data)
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
            # Validate the complete staged tree before publishing a final version
            # directory. A failed check leaves no partially published package.
            self._verify_installed_package(staging, manifest_data)
            os.replace(staging, destination)
            return destination
        except PackageTrustError:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
            shutil.rmtree(staging, ignore_errors=True)
            raise PackageTrustError("package_install_failed") from exc

    @staticmethod
    def _copy_archive_snapshot(source: Path, destination: Path) -> str:
        if _is_reparse_or_symlink(source):
            raise PackageTrustError("package_archive_symlink_rejected")
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        source_fd = None
        dest_fd = None
        try:
            source_fd = os.open(source, flags)
            source_stat = os.fstat(source_fd)
            if source_stat.st_size > _MAX_ARCHIVE_BYTES:
                raise PackageTrustError("package_archive_file_limit_exceeded")
            if not stat.S_ISREG(source_stat.st_mode):
                raise PackageTrustError("package_archive_not_regular_file")
            dest_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_NOFOLLOW"):
                dest_flags |= os.O_NOFOLLOW
            dest_fd = os.open(destination, dest_flags, 0o600)
            digest = hashlib.sha256()
            with os.fdopen(source_fd, "rb", closefd=True) as source_stream:
                source_fd = None
                with os.fdopen(dest_fd, "wb", closefd=True) as dest_stream:
                    dest_fd = None
                    for chunk in iter(lambda: source_stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                        dest_stream.write(chunk)
                    dest_stream.flush()
                    os.fsync(dest_stream.fileno())
            return digest.hexdigest()
        except PackageTrustError:
            destination.unlink(missing_ok=True)
            raise
        except OSError as exc:
            destination.unlink(missing_ok=True)
            raise PackageTrustError("package_archive_snapshot_failed") from exc
        finally:
            if source_fd is not None:
                os.close(source_fd)
            if dest_fd is not None:
                os.close(dest_fd)

    def _extract_archive(self, archive_snapshot: Path, staging: Path) -> None:
        with zipfile.ZipFile(archive_snapshot, "r") as archive:
            entries = archive.infolist()
            if not entries or len(entries) > self.max_archive_entries:
                raise PackageTrustError("package_archive_entry_limit_exceeded")
            seen: set[str] = set()
            total = 0
            for entry in entries:
                parts = _safe_archive_name(entry.filename)
                normalized_name = unicodedata.normalize("NFKC", "/".join(parts)).casefold()
                if normalized_name in seen:
                    raise PackageTrustError("package_archive_duplicate_path")
                seen.add(normalized_name)

                mode = (entry.external_attr >> 16) & 0xFFFF
                file_type = stat.S_IFMT(mode)
                if file_type == stat.S_IFLNK:
                    raise PackageTrustError("package_archive_symlink_entry_rejected")
                if file_type not in {0, stat.S_IFREG, stat.S_IFDIR}:
                    raise PackageTrustError("package_archive_special_file_rejected")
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

    def _verify_installed_package(
        self,
        package_path: Path,
        expected_manifest: Mapping[str, Any] | None = None,
    ) -> tuple[ProviderManifest, str]:
        if _is_reparse_or_symlink(package_path) or not package_path.is_dir():
            raise PackageTrustError("package_existing_install_invalid")
        manifest_path = package_path / "manifest.json"
        archive_path = package_path / "package.zip"
        metadata_path = package_path / "install.json"
        for candidate in (manifest_path, archive_path, metadata_path):
            if _is_reparse_or_symlink(candidate) or not candidate.is_file():
                raise PackageTrustError("package_install_metadata_invalid")

        if archive_path.stat().st_size > _MAX_ARCHIVE_BYTES:
            raise PackageTrustError("package_archive_file_limit_exceeded")
        try:
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PackageTrustError("package_install_metadata_invalid") from exc
        if not isinstance(manifest_data, dict) or not isinstance(metadata, dict):
            raise PackageTrustError("package_install_metadata_invalid")
        if expected_manifest is not None and manifest_data != dict(expected_manifest):
            raise PackageTrustError("package_install_manifest_mismatch")

        manifest, digest = verify_signed_package(
            archive_path, manifest_data, self.trust_store, for_install=False
        )
        if (
            metadata.get("schema_version") != 1
            or metadata.get("pack_id") != manifest.pack_id
            or metadata.get("provider_id") != manifest.provider_id
            or metadata.get("plugin_version") != manifest.plugin_version
            or metadata.get("package_sha256") != digest
            or metadata.get("signing_key_id") != manifest.signature_key_id
        ):
            raise PackageTrustError("package_install_metadata_mismatch")

        expected_files: dict[str, str] = {}
        with zipfile.ZipFile(archive_path, "r") as archive:
            entries = archive.infolist()
            if not entries or len(entries) > self.max_archive_entries:
                raise PackageTrustError("package_archive_entry_limit_exceeded")
            total = 0
            seen: set[str] = set()
            for entry in entries:
                parts = _safe_archive_name(entry.filename)
                name = "/".join(parts)
                key = unicodedata.normalize("NFKC", name).casefold()
                if key in seen:
                    raise PackageTrustError("package_archive_duplicate_path")
                seen.add(key)
                mode = (entry.external_attr >> 16) & 0xFFFF
                file_type = stat.S_IFMT(mode)
                if file_type == stat.S_IFLNK:
                    raise PackageTrustError("package_archive_symlink_entry_rejected")
                if file_type not in {0, stat.S_IFREG, stat.S_IFDIR}:
                    raise PackageTrustError("package_archive_special_file_rejected")
                total += entry.file_size
                if total > self.max_total_uncompressed_bytes:
                    raise PackageTrustError("package_archive_size_limit_exceeded")
                if entry.file_size > _MAX_FILE_UNCOMPRESSED:
                    raise PackageTrustError("package_archive_file_limit_exceeded")
                if entry.file_size and entry.compress_size == 0:
                    raise PackageTrustError("package_archive_compression_ratio_invalid")
                if entry.compress_size and entry.file_size / entry.compress_size > _MAX_COMPRESSION_RATIO:
                    raise PackageTrustError("package_archive_compression_ratio_exceeded")
                if entry.is_dir():
                    continue
                file_hash = hashlib.sha256()
                with archive.open(entry, "r") as source:
                    read_total = 0
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        read_total += len(chunk)
                        if read_total > entry.file_size:
                            raise PackageTrustError("package_archive_size_mismatch")
                        file_hash.update(chunk)
                if read_total != entry.file_size:
                    raise PackageTrustError("package_archive_size_mismatch")
                expected_files[name] = file_hash.hexdigest()

        actual_files: set[str] = set()
        for candidate in package_path.rglob("*"):
            relative = candidate.relative_to(package_path).as_posix()
            if _is_reparse_or_symlink(candidate):
                raise PackageTrustError("package_installed_symlink_rejected")
            if candidate.is_file():
                if relative in {"install.json", "manifest.json", "package.zip"}:
                    continue
                actual_files.add(relative)
                if relative not in expected_files:
                    raise PackageTrustError("package_installed_unexpected_file")
                file_hash = hashlib.sha256()
                with candidate.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        file_hash.update(chunk)
                if file_hash.hexdigest() != expected_files[relative]:
                    raise PackageTrustError("package_installed_file_integrity_mismatch")
            elif not candidate.is_dir():
                raise PackageTrustError("package_installed_special_file_rejected")
        if actual_files != set(expected_files):
            raise PackageTrustError("package_installed_file_set_mismatch")

        return manifest, digest

    def activate(
        self,
        manifest: ProviderManifest,
        package_path: Path,
        manifest_data: Mapping[str, Any],
    ) -> None:
        provider_root = (
            self.install_root / manifest.pack_id / manifest.provider_id
        ).resolve(strict=True)
        resolved = Path(package_path).resolve(strict=True)
        if not resolved.is_relative_to(provider_root) or _is_reparse_or_symlink(Path(package_path)):
            raise PackageTrustError("package_activation_path_invalid")
        verified_manifest, digest = self._verify_installed_package(resolved, manifest_data)
        if (
            verified_manifest.provider_id != manifest.provider_id
            or verified_manifest.pack_id != manifest.pack_id
            or verified_manifest.plugin_version != manifest.plugin_version
            or verified_manifest.package_sha256 != manifest.package_sha256
        ):
            raise PackageTrustError("package_activation_manifest_mismatch")

        pointer_root = self.install_root / manifest.pack_id / manifest.provider_id
        active = pointer_root / "active.json"
        previous = pointer_root / "previous.json"
        old_active = self._read_pointer(active)
        if old_active is not None:
            _atomic_json(previous, old_active)
        _atomic_json(active, {
            "schema_version": 1,
            "version_dir": resolved.name,
            "package_sha256": digest,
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
            or not re.fullmatch(
                r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?-[a-f0-9]{16}",
                value["version_dir"],
            )
            or not isinstance(value.get("package_sha256"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", value["package_sha256"])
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
        if _is_reparse_or_symlink(version_path) or not version_path.is_dir():
            raise PackageTrustError("package_rollback_target_invalid")
        verified_manifest, digest = self._verify_installed_package(version_path)
        if digest != previous["package_sha256"]:
            raise PackageTrustError("package_rollback_digest_mismatch")
        current = self._read_pointer(pointer_root / "active.json")
        if current is not None:
            _atomic_json(pointer_root / "previous.json", current)
        _atomic_json(pointer_root / "active.json", previous)
