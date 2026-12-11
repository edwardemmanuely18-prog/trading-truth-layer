from __future__ import annotations

import base64

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.services.artifact_integrity_v2.aws_secrets_manager_key_provider import AwsSecretsManagerEd25519KeyProvider
from app.services.artifact_integrity_v2.key_provisioning import generate_ed25519_key_material


class FakeSecretsManager:
    def __init__(self, entries):
        self.entries = entries
        self.calls = []

    def get_secret_value(self, **kwargs):
        self.calls.append(kwargs)
        name = kwargs["SecretId"]
        if name not in self.entries:
            raise RuntimeError("secret not found")
        return {"SecretString": self.entries[name]}


def test_aws_secrets_manager_provider_signs_with_encrypted_pem_and_separate_passphrase():
    key_id = "ttl-aws-secrets-test"
    passphrase = b"a sufficiently long test passphrase"
    material = generate_ed25519_key_material(key_id, passphrase)
    prefix = "ttl/test/artifact-integrity/keys"
    encoded_id = base64.urlsafe_b64encode(key_id.encode("utf-8")).decode("ascii").rstrip("=")
    secrets = FakeSecretsManager({
        f"{prefix}/{encoded_id}/encrypted-private-key-pem": material.encrypted_private_key_pem.decode("utf-8"),
        f"{prefix}/{encoded_id}/passphrase": passphrase.decode("utf-8"),
    })
    provider = AwsSecretsManagerEd25519KeyProvider(secrets, secret_prefix=prefix)

    message = b"TTL canonical manifest"
    signature = provider.sign(key_id, message)
    Ed25519PublicKey.from_public_bytes(material.key_record.public_key_bytes).verify(signature, message)
    assert len(signature) == 64
    assert len(secrets.calls) == 2


def test_aws_secrets_manager_provider_caches_secret_values_in_process():
    key_id = "ttl-aws-secrets-cache"
    passphrase = b"a sufficiently long test passphrase"
    material = generate_ed25519_key_material(key_id, passphrase)
    prefix = "ttl/test"
    encoded_id = base64.urlsafe_b64encode(key_id.encode("utf-8")).decode("ascii").rstrip("=")
    secrets = FakeSecretsManager({
        f"{prefix}/{encoded_id}/encrypted-private-key-pem": material.encrypted_private_key_pem.decode("utf-8"),
        f"{prefix}/{encoded_id}/passphrase": passphrase.decode("utf-8"),
    })
    provider = AwsSecretsManagerEd25519KeyProvider(secrets, secret_prefix=prefix, cache_ttl_seconds=60)
    provider.sign(key_id, b"one")
    provider.sign(key_id, b"two")
    assert len(secrets.calls) == 2
    provider.clear_cache()
    provider.sign(key_id, b"three")
    assert len(secrets.calls) == 4


def test_aws_secrets_manager_provider_does_not_disclose_missing_secret_name():
    secrets = FakeSecretsManager({})
    provider = AwsSecretsManagerEd25519KeyProvider(secrets, secret_prefix="ttl/prod")
    try:
        provider.sign("ttl-not-present", b"message")
    except RuntimeError as exc:
        assert "AWS Secrets Manager could not resolve" in str(exc)
        assert "ttl-not-present" not in str(exc)
    else:
        raise AssertionError("expected missing secret failure")


def test_aws_secrets_manager_provider_accepts_secret_binary_values():
    key_id = "ttl-aws-secrets-binary"
    passphrase = b"a sufficiently long test passphrase"
    material = generate_ed25519_key_material(key_id, passphrase)
    prefix = "ttl/test/binary"
    encoded_id = base64.urlsafe_b64encode(key_id.encode("utf-8")).decode("ascii").rstrip("=")

    class BinarySecretsManager(FakeSecretsManager):
        def get_secret_value(self, **kwargs):
            self.calls.append(kwargs)
            name = kwargs["SecretId"]
            if name not in self.entries:
                raise RuntimeError("secret not found")
            return {"SecretBinary": self.entries[name]}

    secrets = BinarySecretsManager({
        f"{prefix}/{encoded_id}/encrypted-private-key-pem": material.encrypted_private_key_pem,
        f"{prefix}/{encoded_id}/passphrase": passphrase,
    })
    provider = AwsSecretsManagerEd25519KeyProvider(secrets, secret_prefix=prefix)
    message = b"binary secret contract"
    signature = provider.sign(key_id, message)
    Ed25519PublicKey.from_public_bytes(material.key_record.public_key_bytes).verify(signature, message)


def test_aws_secrets_manager_provider_encodes_colon_bearing_ttl_key_ids():
    key_id = "ttl:key:with:colon"
    passphrase = b"a sufficiently long test passphrase"
    material = generate_ed25519_key_material(key_id, passphrase)
    prefix = "ttl/test/encoded"
    encoded_id = base64.urlsafe_b64encode(key_id.encode("utf-8")).decode("ascii").rstrip("=")
    secrets = FakeSecretsManager({
        f"{prefix}/{encoded_id}/encrypted-private-key-pem": material.encrypted_private_key_pem.decode("utf-8"),
        f"{prefix}/{encoded_id}/passphrase": passphrase.decode("utf-8"),
    })
    provider = AwsSecretsManagerEd25519KeyProvider(secrets, secret_prefix=prefix)
    message = b"colon-bearing registry identifier"
    signature = provider.sign(key_id, message)
    Ed25519PublicKey.from_public_bytes(material.key_record.public_key_bytes).verify(signature, message)
    assert all(":" not in call["SecretId"] for call in secrets.calls)


def test_aws_secrets_manager_provider_rejects_unsupported_secret_prefix_characters():
    try:
        AwsSecretsManagerEd25519KeyProvider(FakeSecretsManager({}), secret_prefix="ttl/prod/invalid:prefix")
    except ValueError as exc:
        assert "unsupported Secrets Manager" in str(exc)
    else:
        raise AssertionError("expected unsupported secret prefix to be rejected")
