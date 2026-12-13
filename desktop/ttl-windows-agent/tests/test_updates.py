import base64
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ttl_windows_agent.updates import UpdateVerificationError, verify_signed_update_manifest


def _signed_manifest(private_key, **overrides):
    now = datetime.now(timezone.utc)
    payload = {
        "schema_version": 1,
        "key_id": "test-key",
        "version": "0.2.1",
        "channel": "stable",
        "artifact_url": "https://updates.tradingtruthlayer.com/TTLWindowsAgent.exe",
        "artifact_sha256": "a" * 64,
        "issued_at": (now - timedelta(minutes=1)).isoformat(),
        "expires_at": (now + timedelta(hours=1)).isoformat(),
    }
    payload.update(overrides)
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signature = base64.b64encode(private_key.sign(raw)).decode("ascii")
    return raw, signature


def _public_key(private_key):
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def test_verifies_valid_ed25519_update_manifest():
    private_key = Ed25519PrivateKey.generate()
    raw, signature = _signed_manifest(private_key)

    result = verify_signed_update_manifest(
        raw,
        signature,
        trusted_public_keys={"test-key": _public_key(private_key)},
        allowed_hosts={"updates.tradingtruthlayer.com"},
    )

    assert result.version == "0.2.1"
    assert result.channel == "stable"
    assert result.artifact_sha256 == "a" * 64


def test_rejects_empty_trust_store():
    private_key = Ed25519PrivateKey.generate()
    raw, signature = _signed_manifest(private_key)
    with pytest.raises(UpdateVerificationError, match="No pinned"):
        verify_signed_update_manifest(raw, signature, trusted_public_keys={}, allowed_hosts=set())


def test_rejects_manifest_tampering():
    private_key = Ed25519PrivateKey.generate()
    raw, signature = _signed_manifest(private_key)
    changed = raw.replace(b"0.2.1", b"9.9.9")
    with pytest.raises(UpdateVerificationError, match="signature verification failed"):
        verify_signed_update_manifest(
            changed,
            signature,
            trusted_public_keys={"test-key": _public_key(private_key)},
            allowed_hosts={"updates.tradingtruthlayer.com"},
        )


def test_rejects_untrusted_release_host_even_when_signed():
    private_key = Ed25519PrivateKey.generate()
    raw, signature = _signed_manifest(
        private_key,
        artifact_url="https://malicious.example/agent.exe",
    )
    with pytest.raises(UpdateVerificationError, match="trusted HTTPS"):
        verify_signed_update_manifest(
            raw,
            signature,
            trusted_public_keys={"test-key": _public_key(private_key)},
            allowed_hosts={"updates.tradingtruthlayer.com"},
        )


def test_rejects_expired_manifest():
    private_key = Ed25519PrivateKey.generate()
    raw, signature = _signed_manifest(
        private_key,
        expires_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
    )
    with pytest.raises(UpdateVerificationError, match="expired"):
        verify_signed_update_manifest(
            raw,
            signature,
            trusted_public_keys={"test-key": _public_key(private_key)},
            allowed_hosts={"updates.tradingtruthlayer.com"},
        )
