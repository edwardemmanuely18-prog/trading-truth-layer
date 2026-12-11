"""Ed25519 signing and verification over the TTL-CJSON-1 manifest bytes."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Protocol, Sequence

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .canonical import canonical_json_bytes, canonical_json_sha256
from .contracts import ArtifactManifest, SignedArtifactManifest
from .key_models import (
    SigningKeyLifecycle,
    SigningKeyRecord,
    SigningKeyStatus,
    reduce_key_lifecycle,
)
from .key_provider import Ed25519PrivateKeyProvider


class SigningKeyDirectory(Protocol):
    def get_key(self, key_id: str) -> SigningKeyRecord | None: ...
    def get_events(self, key_id: str): ...
    def list_keys(self) -> Sequence[SigningKeyRecord]: ...


class SignatureVerificationStatus(str, Enum):
    VALID = "VALID"
    INVALID_SIGNATURE = "INVALID_SIGNATURE"
    UNKNOWN_KEY = "UNKNOWN_KEY"
    KEY_NOT_ACTIVE = "KEY_NOT_ACTIVE"
    KEY_NOT_ACTIVE_AT_SIGNING = "KEY_NOT_ACTIVE_AT_SIGNING"
    KEY_RETIRED_AT_SIGNING = "KEY_RETIRED_AT_SIGNING"
    KEY_REVOKED = "KEY_REVOKED"
    KEY_OUTSIDE_VALIDITY_WINDOW = "KEY_OUTSIDE_VALIDITY_WINDOW"
    KEY_DIRECTORY_INVALID = "KEY_DIRECTORY_INVALID"


@dataclass(frozen=True, slots=True)
class SignatureVerificationResult:
    status: SignatureVerificationStatus
    signature_valid: bool | None
    trusted: bool
    key_id: str
    manifest_sha256: str
    detail: str


class SigningOperationError(RuntimeError):
    """Raised when a manifest cannot be signed under the active key policy."""


class SigningProviderKeyMismatch(SigningOperationError):
    """Raised when the private-key provider does not match the registered public key."""


def _key_lifecycle(directory: SigningKeyDirectory, record: SigningKeyRecord) -> SigningKeyLifecycle:
    return reduce_key_lifecycle(record, directory.get_events(record.key_id))


def _manifest_time_policy(
    record: SigningKeyRecord,
    lifecycle: SigningKeyLifecycle,
    created_at: datetime,
) -> SignatureVerificationStatus | None:
    timestamp = created_at.astimezone(timezone.utc)
    if timestamp < record.not_before or (record.not_after is not None and timestamp >= record.not_after):
        return SignatureVerificationStatus.KEY_OUTSIDE_VALIDITY_WINDOW
    if lifecycle.status is SigningKeyStatus.REVOKED:
        return SignatureVerificationStatus.KEY_REVOKED
    if lifecycle.status is SigningKeyStatus.REGISTERED or lifecycle.activated_at is None:
        return SignatureVerificationStatus.KEY_NOT_ACTIVE
    if timestamp < lifecycle.activated_at:
        return SignatureVerificationStatus.KEY_NOT_ACTIVE_AT_SIGNING
    if lifecycle.status is SigningKeyStatus.RETIRED and lifecycle.retired_at is not None and timestamp > lifecycle.retired_at:
        return SignatureVerificationStatus.KEY_RETIRED_AT_SIGNING
    return None


class Ed25519ManifestSigner:
    """Signs manifests only with the single currently active registered key."""

    def __init__(self, key_provider: Ed25519PrivateKeyProvider, key_directory: SigningKeyDirectory) -> None:
        if not callable(getattr(key_provider, "sign", None)):
            raise TypeError("key_provider must implement sign(key_id, message)")
        for method_name in ("get_key", "get_events", "list_keys"):
            if not callable(getattr(key_directory, method_name, None)):
                raise TypeError(f"key_directory must implement {method_name}")
        self._provider = key_provider
        self._directory = key_directory

    def sign(self, manifest: ArtifactManifest) -> SignedArtifactManifest:
        if not isinstance(manifest, ArtifactManifest):
            raise TypeError("manifest must be an ArtifactManifest")
        active: list[tuple[SigningKeyRecord, SigningKeyLifecycle]] = []
        for record in self._directory.list_keys():
            lifecycle = _key_lifecycle(self._directory, record)
            if lifecycle.status is SigningKeyStatus.ACTIVE:
                active.append((record, lifecycle))
        if len(active) != 1:
            raise SigningOperationError(f"exactly one active signing key is required; found {len(active)}")

        record, lifecycle = active[0]
        signing_now = datetime.now(timezone.utc)
        if signing_now < record.not_before or (record.not_after is not None and signing_now >= record.not_after):
            raise SigningOperationError("active signing key is outside its current validity window")
        if lifecycle.activated_at is None or signing_now < lifecycle.activated_at:
            raise SigningOperationError("signing key is not yet active")
        if manifest.created_at > signing_now + timedelta(minutes=2):
            raise SigningOperationError("manifest created_at is too far in the future to sign")
        policy_status = _manifest_time_policy(record, lifecycle, manifest.created_at)
        if policy_status is not None:
            raise SigningOperationError(f"active signing key cannot sign this manifest: {policy_status.value}")

        payload = canonical_json_bytes(manifest)
        digest = canonical_json_sha256(manifest)
        signature = self._provider.sign(record.key_id, payload)
        if not isinstance(signature, bytes) or len(signature) != 64:
            raise SigningOperationError("private-key provider must return exactly 64 Ed25519 signature bytes")
        try:
            Ed25519PublicKey.from_public_bytes(record.public_key_bytes).verify(signature, payload)
        except InvalidSignature as exc:
            raise SigningProviderKeyMismatch("signature from provider does not match the registered public key") from exc
        except ValueError as exc:
            raise SigningProviderKeyMismatch("registered public key is not a valid Ed25519 key") from exc

        return SignedArtifactManifest(
            manifest=manifest,
            manifest_sha256=digest,
            signature_algorithm="ED25519",
            signing_key_id=record.key_id,
            signature_base64=base64.b64encode(signature).decode("ascii"),
        )


def verify_signed_manifest(
    signed_manifest: SignedArtifactManifest,
    key_directory: SigningKeyDirectory,
) -> SignatureVerificationResult:
    """Verify detached signature and whether its key was trusted at issuance.

    A revoked key remains mathematically verifiable but is not trusted. A
    retired key remains trusted for manifests created while it was active.
    """
    if not isinstance(signed_manifest, SignedArtifactManifest):
        raise TypeError("signed_manifest must be a SignedArtifactManifest")
    manifest = signed_manifest.manifest
    key_id = signed_manifest.signing_key_id
    digest = canonical_json_sha256(manifest)
    if digest != signed_manifest.manifest_sha256:
        return SignatureVerificationResult(
            SignatureVerificationStatus.INVALID_SIGNATURE, False, False, key_id, digest,
            "canonical manifest digest does not match the signed digest",
        )
    record = key_directory.get_key(key_id)
    if record is None:
        return SignatureVerificationResult(
            SignatureVerificationStatus.UNKNOWN_KEY, None, False, key_id, digest,
            "signing key is not present in the public key directory",
        )
    if record.algorithm != signed_manifest.signature_algorithm:
        return SignatureVerificationResult(
            SignatureVerificationStatus.KEY_DIRECTORY_INVALID, None, False, key_id, digest,
            "signature algorithm does not match the registered key algorithm",
        )
    try:
        lifecycle = _key_lifecycle(key_directory, record)
        signature = base64.b64decode(signed_manifest.signature_base64, validate=True)
        if base64.b64encode(signature).decode("ascii") != signed_manifest.signature_base64:
            raise ValueError("non-canonical base64 signature encoding")
        Ed25519PublicKey.from_public_bytes(record.public_key_bytes).verify(
            signature, canonical_json_bytes(manifest),
        )
    except InvalidSignature:
        return SignatureVerificationResult(
            SignatureVerificationStatus.INVALID_SIGNATURE, False, False, key_id, digest,
            "Ed25519 signature does not match the canonical manifest",
        )
    except Exception as exc:
        return SignatureVerificationResult(
            SignatureVerificationStatus.KEY_DIRECTORY_INVALID, False, False, key_id, digest,
            f"key directory or signature material is invalid: {type(exc).__name__}",
        )

    policy_status = _manifest_time_policy(record, lifecycle, manifest.created_at)
    if policy_status is not None:
        return SignatureVerificationResult(
            policy_status, True, False, key_id, digest,
            "signature is mathematically valid but the key lifecycle does not authorize trust for this issuance time",
        )
    return SignatureVerificationResult(
        SignatureVerificationStatus.VALID, True, True, key_id, digest,
        "Ed25519 signature and key lifecycle are valid",
    )
