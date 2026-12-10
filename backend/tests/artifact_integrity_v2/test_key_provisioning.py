from __future__ import annotations

from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.services.artifact_integrity_v2.key_provider import EncryptedPemEd25519KeyProvider
from app.services.artifact_integrity_v2.key_provisioning import generate_ed25519_key_material, new_key_id


def test_key_provisioning_returns_encrypted_private_material_and_public_record():
    passphrase = b"a sufficiently long test passphrase"
    material = generate_ed25519_key_material(new_key_id("ttl-test"), passphrase, not_before=datetime.now(timezone.utc))
    loaded = serialization.load_pem_private_key(material.encrypted_private_key_pem, password=passphrase)
    assert isinstance(loaded, Ed25519PrivateKey)
    assert len(material.key_record.public_key_bytes) == 32
    assert material.key_record.algorithm == "ED25519"
    assert "PRIVATE KEY" in material.encrypted_private_key_pem.decode("ascii")
    assert "PRIVATE KEY" not in repr(material)


def test_key_provisioning_rejects_weak_passphrase_and_naive_dates():
    with pytest.raises(ValueError):
        generate_ed25519_key_material("ttl-test-weak", b"weak")
    with pytest.raises(ValueError):
        generate_ed25519_key_material("ttl-test-naive", b"a sufficiently long test passphrase", not_before=datetime.now())


def test_encrypted_pem_provider_fetches_material_only_through_injected_callbacks():
    passphrase = b"a sufficiently long test passphrase"
    material = generate_ed25519_key_material("ttl-vault-test", passphrase)
    provider = EncryptedPemEd25519KeyProvider(
        encrypted_pem_resolver=lambda key_id: material.encrypted_private_key_pem,
        passphrase_resolver=lambda key_id: passphrase,
    )
    signature = provider.sign("ttl-vault-test", b"canonical manifest bytes")
    assert len(signature) == 64
    assert callable(provider.sign)


def test_encrypted_pem_provider_rejects_wrong_key_type_or_missing_secrets():
    provider = EncryptedPemEd25519KeyProvider(lambda key_id: b"not a pem", lambda key_id: b"a sufficiently long passphrase")
    with pytest.raises(ValueError):
        provider.sign("ttl-missing", b"message")
