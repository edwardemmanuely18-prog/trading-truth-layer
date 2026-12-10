"""Private signing-key provider boundary.

Production providers must delegate signing to an approved secret manager or
KMS. This module never persists private keys to PostgreSQL or repository files.
"""
from __future__ import annotations

from typing import Callable, Protocol

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .key_models import validate_key_id


class Ed25519PrivateKeyProvider(Protocol):
    """Minimal provider contract; private key bytes never cross this boundary."""

    def sign(self, key_id: str, message: bytes) -> bytes:
        """Return a 64-byte Ed25519 signature for the exact supplied message."""
        ...


class CallbackEd25519KeyProvider:
    """Adapter for an injected KMS/HSM or managed-secret signing operation.

    The callbacks should resolve an opaque key_id to a non-exportable signing
    operation. The application receives only the detached signature bytes.
    """

    def __init__(self, sign_callback: Callable[[str, bytes], bytes]) -> None:
        if not callable(sign_callback):
            raise TypeError("sign_callback must be callable")
        self._sign_callback = sign_callback

    def sign(self, key_id: str, message: bytes) -> bytes:
        normalized = validate_key_id(key_id)
        if not isinstance(message, bytes):
            raise TypeError("Ed25519 signing input must be bytes")
        signature = self._sign_callback(normalized, message)
        if not isinstance(signature, bytes) or len(signature) != 64:
            raise ValueError("key provider must return exactly 64 signature bytes")
        return signature


class EncryptedPemEd25519KeyProvider:
    """Adapter for encrypted PKCS#8 material fetched from an external secret store.

    Both callbacks must read from an approved secret manager. The provider does
    not read environment variables, local files, databases or repository paths.
    Passphrases and decrypted key objects remain process-local and are not logged.
    For non-exportable cloud KMS/HSM keys, implement Ed25519PrivateKeyProvider
    directly or use CallbackEd25519KeyProvider.
    """

    def __init__(
        self,
        encrypted_pem_resolver: Callable[[str], bytes],
        passphrase_resolver: Callable[[str], bytes],
    ) -> None:
        if not callable(encrypted_pem_resolver) or not callable(passphrase_resolver):
            raise TypeError("both secret-manager resolvers must be callable")
        self._encrypted_pem_resolver = encrypted_pem_resolver
        self._passphrase_resolver = passphrase_resolver

    def sign(self, key_id: str, message: bytes) -> bytes:
        normalized = validate_key_id(key_id)
        if not isinstance(message, bytes):
            raise TypeError("Ed25519 signing input must be bytes")
        encrypted_pem = self._encrypted_pem_resolver(normalized)
        passphrase = self._passphrase_resolver(normalized)
        if not isinstance(encrypted_pem, bytes) or not encrypted_pem:
            raise ValueError("secret manager returned no encrypted private-key material")
        if not isinstance(passphrase, bytes) or len(passphrase) < 16:
            raise ValueError("secret manager returned an invalid private-key passphrase")
        private_key = serialization.load_pem_private_key(encrypted_pem, password=passphrase)
        if not isinstance(private_key, Ed25519PrivateKey):
            raise TypeError("secret reference does not contain an Ed25519 private key")
        signature = private_key.sign(message)
        if len(signature) != 64:
            raise ValueError("Ed25519 provider produced an invalid signature length")
        return signature


class InMemoryEd25519KeyProvider:
    """Ephemeral test/development provider. Never configure this in production."""

    def __init__(self) -> None:
        self._keys: dict[str, Ed25519PrivateKey] = {}

    def add_generated_key(self, key_id: str) -> bytes:
        normalized = validate_key_id(key_id)
        if normalized in self._keys:
            raise ValueError("key_id already exists in this in-memory provider")
        private_key = Ed25519PrivateKey.generate()
        self._keys[normalized] = private_key
        return private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

    def add_private_key(self, key_id: str, private_key: Ed25519PrivateKey) -> bytes:
        normalized = validate_key_id(key_id)
        if not isinstance(private_key, Ed25519PrivateKey):
            raise TypeError("private_key must be Ed25519PrivateKey")
        if normalized in self._keys:
            raise ValueError("key_id already exists in this in-memory provider")
        self._keys[normalized] = private_key
        return private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

    def sign(self, key_id: str, message: bytes) -> bytes:
        normalized = validate_key_id(key_id)
        if not isinstance(message, bytes):
            raise TypeError("Ed25519 signing input must be bytes")
        try:
            private_key = self._keys[normalized]
        except KeyError as exc:
            raise KeyError(f"private signing key is not available from provider: {normalized}") from exc
        return private_key.sign(message)
