"""In-memory generation of Ed25519 key material for secure external provisioning."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .key_models import SigningKeyRecord, validate_key_id


@dataclass(frozen=True, slots=True)
class GeneratedEd25519KeyMaterial:
    """Private PKCS#8 PEM is encrypted and excluded from repr/log output."""

    key_record: SigningKeyRecord
    encrypted_private_key_pem: bytes = field(repr=False)

    @property
    def public_key_base64(self) -> str:
        return base64.b64encode(self.key_record.public_key_bytes).decode("ascii")


def new_key_id(prefix: str = "ttl-ed25519") -> str:
    normalized_prefix = validate_key_id(prefix)
    value = f"{normalized_prefix}-{uuid4().hex}"
    return validate_key_id(value)


def generate_ed25519_key_material(
    key_id: str,
    passphrase: bytes,
    *,
    not_before: datetime | None = None,
    not_after: datetime | None = None,
    registered_by_user_id: int | None = None,
) -> GeneratedEd25519KeyMaterial:
    """Generate an Ed25519 keypair; return only encrypted private PKCS#8 bytes.

    The caller is responsible for placing encrypted_private_key_pem and its
    passphrase into an approved external secret manager. This function never
    writes key material to disk, logs it or inserts it into PostgreSQL.
    """
    normalized_key_id = validate_key_id(key_id)
    if not isinstance(passphrase, bytes) or len(passphrase) < 16:
        raise ValueError("passphrase must contain at least 16 bytes")
    effective_not_before = not_before or datetime.now(timezone.utc)
    if effective_not_before.tzinfo is None or effective_not_before.utcoffset() is None:
        raise ValueError("not_before must be timezone-aware")
    if not_after is not None and (not_after.tzinfo is None or not_after.utcoffset() is None):
        raise ValueError("not_after must be timezone-aware")
    if not_after is not None and not_after <= effective_not_before:
        raise ValueError("not_after must be later than not_before")

    private_key = Ed25519PrivateKey.generate()
    public_key_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    encrypted_private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.BestAvailableEncryption(passphrase),
    )
    record = SigningKeyRecord(
        key_id=normalized_key_id,
        algorithm="ED25519",
        public_key_bytes=public_key_bytes,
        public_key_sha256=sha256(public_key_bytes).hexdigest(),
        not_before=effective_not_before,
        not_after=not_after,
        registered_by_user_id=registered_by_user_id,
    )
    return GeneratedEd25519KeyMaterial(record, encrypted_private_pem)
