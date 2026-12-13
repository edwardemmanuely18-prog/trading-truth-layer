"""Fail-closed verification for signed Agent update manifests.

This module validates signed metadata only. It does not download, execute,
replace, or install update artifacts.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Mapping
from urllib.parse import urlparse


_VERSION_PATTERN = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:[-+]([0-9A-Za-z.-]+))?$"
)
_SHA256_PATTERN = re.compile(r"^[a-fA-F0-9]{64}$")
_REQUIRED_FIELDS = {
    "schema_version",
    "key_id",
    "version",
    "channel",
    "artifact_url",
    "artifact_sha256",
    "issued_at",
    "expires_at",
}


class UpdateVerificationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class VerifiedUpdateManifest:
    key_id: str
    version: str
    channel: str
    artifact_url: str
    artifact_sha256: str
    issued_at: datetime
    expires_at: datetime
    manifest_sha256: str


def _parse_timestamp(value: object, field_name: str) -> datetime:
    if not isinstance(value, str):
        raise UpdateVerificationError(f"{field_name} must be an ISO-8601 timestamp.")
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise UpdateVerificationError(f"{field_name} is not a valid ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        raise UpdateVerificationError(f"{field_name} must include a timezone.")
    return parsed.astimezone(timezone.utc)


def verify_signed_update_manifest(
    manifest_bytes: bytes,
    signature_b64: str,
    *,
    trusted_public_keys: Mapping[str, bytes],
    allowed_hosts: set[str],
    now: datetime | None = None,
    clock_skew: timedelta = timedelta(minutes=5),
) -> VerifiedUpdateManifest:
    """Verify Ed25519 signature, manifest policy, expiry and release origin."""
    if not trusted_public_keys:
        raise UpdateVerificationError("No pinned update signing keys are configured.")
    try:
        payload = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateVerificationError("Update manifest is not valid UTF-8 JSON.") from exc
    if not isinstance(payload, dict) or set(payload) != _REQUIRED_FIELDS:
        raise UpdateVerificationError("Update manifest fields do not match the required schema.")

    key_id = payload.get("key_id")
    if not isinstance(key_id, str) or key_id not in trusted_public_keys:
        raise UpdateVerificationError("Update manifest signing key is not trusted.")

    try:
        signature = base64.b64decode(signature_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UpdateVerificationError("Update manifest signature is not valid base64.") from exc

    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise UpdateVerificationError("Cryptographic verification dependency is unavailable.") from exc

    try:
        public_key = Ed25519PublicKey.from_public_bytes(trusted_public_keys[key_id])
        public_key.verify(signature, manifest_bytes)
    except (ValueError, InvalidSignature) as exc:
        raise UpdateVerificationError("Update manifest signature verification failed.") from exc

    if payload.get("schema_version") != 1:
        raise UpdateVerificationError("Unsupported update manifest schema version.")

    version = payload.get("version")
    if not isinstance(version, str) or not _VERSION_PATTERN.fullmatch(version):
        raise UpdateVerificationError("Update version must use semantic version syntax.")

    channel = payload.get("channel")
    if channel not in {"stable", "preview"}:
        raise UpdateVerificationError("Update channel must be stable or preview.")

    artifact_url = payload.get("artifact_url")
    if not isinstance(artifact_url, str):
        raise UpdateVerificationError("Update artifact URL must be a string.")
    parsed_url = urlparse(artifact_url)
    trusted_hosts = {host.casefold() for host in allowed_hosts}
    if (
        parsed_url.scheme != "https"
        or not parsed_url.hostname
        or parsed_url.username
        or parsed_url.password
        or parsed_url.port not in (None, 443)
        or parsed_url.hostname.casefold() not in trusted_hosts
    ):
        raise UpdateVerificationError("Update artifact URL is outside the trusted HTTPS release origins.")

    artifact_hash = payload.get("artifact_sha256")
    if not isinstance(artifact_hash, str) or not _SHA256_PATTERN.fullmatch(artifact_hash):
        raise UpdateVerificationError("Update artifact SHA-256 is malformed.")

    issued_at = _parse_timestamp(payload.get("issued_at"), "issued_at")
    expires_at = _parse_timestamp(payload.get("expires_at"), "expires_at")
    current_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if issued_at > current_time + clock_skew:
        raise UpdateVerificationError("Update manifest is not yet valid.")
    if expires_at <= current_time:
        raise UpdateVerificationError("Update manifest has expired.")
    if expires_at <= issued_at:
        raise UpdateVerificationError("Update manifest expiry must follow its issue time.")

    return VerifiedUpdateManifest(
        key_id=key_id,
        version=version,
        channel=channel,
        artifact_url=artifact_url,
        artifact_sha256=artifact_hash.lower(),
        issued_at=issued_at,
        expires_at=expires_at,
        manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
    )
