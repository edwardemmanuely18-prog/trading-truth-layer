from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from hashlib import sha256

import pytest

from app.services.artifact_integrity_v2.canonical import canonical_json_bytes, canonical_json_sha256
from app.services.artifact_integrity_v2.contracts import (
    ArtifactIdentity,
    ArtifactManifest,
    SignedArtifactManifest,
    StorageReference,
)
from app.services.artifact_integrity_v2.key_models import (
    SigningKeyRecord,
    create_key_event,
)
from app.services.artifact_integrity_v2.key_provider import InMemoryEd25519KeyProvider
from app.services.artifact_integrity_v2 import verification as artifact_verification
from app.services.artifact_integrity_v2.signing import (
    Ed25519ManifestSigner,
    SignatureVerificationStatus,
    SigningOperationError,
    SigningProviderKeyMismatch,
    verify_signed_manifest,
)


class MemoryDirectory:
    def __init__(self):
        self.keys = {}
        self.events = {}

    def add(self, record, *events):
        self.keys[record.key_id] = record
        self.events[record.key_id] = list(events)

    def get_key(self, key_id):
        return self.keys.get(key_id)

    def get_events(self, key_id):
        return tuple(self.events.get(key_id, ()))

    def list_keys(self):
        return tuple(self.keys.values())


def _manifest(created_at=None, metadata=None):
    digest = sha256(b"original artifact bytes").hexdigest()
    return ArtifactManifest(
        identity=ArtifactIdentity(7, uuid4(), 1, "REPORTING_V2", "REPORT", "report-123", "1"),
        artifact_role="REPORT",
        file_name="report.pdf",
        media_type="application/pdf",
        classification="CONFIDENTIAL",
        byte_length=23,
        content_sha256=digest,
        canonical_content_sha256=digest,
        storage_reference=StorageReference("REPORTING_V2", "reports/report-123/v1/report.pdf"),
        created_at=created_at or datetime.now(timezone.utc),
        producer_metadata=metadata or {"renderer": "test"},
    )


def _active_directory(provider, key_id="ttl-test-key-01", *, retired=False, revoked=False):
    now = datetime.now(timezone.utc)
    public_bytes = provider.add_generated_key(key_id)
    record = SigningKeyRecord(
        key_id, "ED25519", public_bytes, sha256(public_bytes).hexdigest(), now - timedelta(days=1), None,
    )
    events = [
        create_key_event(key_id, "REGISTERED", created_at=now - timedelta(minutes=3)),
        create_key_event(key_id, "ACTIVATED", created_at=now - timedelta(minutes=2)),
    ]
    if retired:
        events.append(create_key_event(key_id, "RETIRED", created_at=now - timedelta(minutes=1)))
    if revoked:
        events.append(create_key_event(key_id, "REVOKED", {"reason": "incident"}, created_at=now))
    directory = MemoryDirectory()
    directory.add(record, *events)
    return directory, record, events


def test_ed25519_sign_and_verify_canonical_manifest():
    provider = InMemoryEd25519KeyProvider()
    directory, record, _ = _active_directory(provider)
    signed = Ed25519ManifestSigner(provider, directory).sign(_manifest())
    result = verify_signed_manifest(signed, directory)
    assert signed.signing_key_id == record.key_id
    assert result.status is SignatureVerificationStatus.VALID
    assert result.signature_valid is True
    assert result.trusted is True


def test_manifest_mutation_invalidates_signature_even_with_recomputed_manifest_hash():
    provider = InMemoryEd25519KeyProvider()
    directory, _, _ = _active_directory(provider)
    signed = Ed25519ManifestSigner(provider, directory).sign(_manifest())
    changed = replace(signed.manifest, producer_metadata={"renderer": "modified"})
    forged_container = SignedArtifactManifest(
        changed,
        canonical_json_sha256(changed),
        "ED25519", signed.signing_key_id, signed.signature_base64,
    )
    result = verify_signed_manifest(forged_container, directory)
    assert result.status is SignatureVerificationStatus.INVALID_SIGNATURE
    assert result.signature_valid is False
    assert result.trusted is False


def test_revoked_key_signature_remains_mathematically_valid_but_untrusted():
    provider = InMemoryEd25519KeyProvider()
    directory, _, events = _active_directory(provider)
    manifest = _manifest()
    signed = Ed25519ManifestSigner(provider, directory).sign(manifest)
    revoked = create_key_event(signed.signing_key_id, "REVOKED", {"reason": "compromise"}, created_at=datetime.now(timezone.utc) + timedelta(seconds=1))
    directory.events[signed.signing_key_id] = list(events) + [revoked]
    result = verify_signed_manifest(signed, directory)
    assert result.status is SignatureVerificationStatus.KEY_REVOKED
    assert result.signature_valid is True
    assert result.trusted is False


def test_retired_key_verifies_artifacts_created_while_key_was_active():
    provider = InMemoryEd25519KeyProvider()
    now = datetime.now(timezone.utc)
    public_bytes = provider.add_generated_key("ttl-retired-key-01")
    record = SigningKeyRecord("ttl-retired-key-01", "ED25519", public_bytes, sha256(public_bytes).hexdigest(), now - timedelta(days=1))
    registered = create_key_event(record.key_id, "REGISTERED", created_at=now - timedelta(minutes=5))
    activated = create_key_event(record.key_id, "ACTIVATED", created_at=now - timedelta(minutes=4))
    retired = create_key_event(record.key_id, "RETIRED", created_at=now - timedelta(minutes=1))
    directory = MemoryDirectory()
    directory.add(record, registered, activated, retired)
    manifest = _manifest(created_at=now - timedelta(minutes=2))
    signature = provider.sign(record.key_id, canonical_json_bytes(manifest))
    import base64
    signed = SignedArtifactManifest(manifest, canonical_json_sha256(manifest), "ED25519", record.key_id, base64.b64encode(signature).decode("ascii"))
    result = verify_signed_manifest(signed, directory)
    assert result.status is SignatureVerificationStatus.VALID
    assert result.trusted is True


def test_signer_requires_exactly_one_active_key():
    provider = InMemoryEd25519KeyProvider()
    public = provider.add_generated_key("ttl-registered-key")
    now = datetime.now(timezone.utc)
    record = SigningKeyRecord("ttl-registered-key", "ED25519", public, sha256(public).hexdigest(), now - timedelta(days=1))
    directory = MemoryDirectory()
    directory.add(record, create_key_event(record.key_id, "REGISTERED", created_at=now - timedelta(minutes=1)))
    with pytest.raises(SigningOperationError):
        Ed25519ManifestSigner(provider, directory).sign(_manifest())


def test_signer_detects_provider_public_key_mismatch():
    registered_provider = InMemoryEd25519KeyProvider()
    directory, _, _ = _active_directory(registered_provider)
    wrong_provider = InMemoryEd25519KeyProvider()
    wrong_provider.add_generated_key("ttl-test-key-01")
    with pytest.raises(SigningProviderKeyMismatch):
        Ed25519ManifestSigner(wrong_provider, directory).sign(_manifest())


def test_unknown_key_is_not_treated_as_verified():
    provider = InMemoryEd25519KeyProvider()
    directory, _, _ = _active_directory(provider)
    signed = Ed25519ManifestSigner(provider, directory).sign(_manifest())
    empty_directory = MemoryDirectory()
    result = verify_signed_manifest(signed, empty_directory)
    assert result.status is SignatureVerificationStatus.UNKNOWN_KEY
    assert result.signature_valid is None
    assert result.trusted is False


def test_signer_rejects_key_past_current_expiry_even_for_backdated_manifest():
    provider = InMemoryEd25519KeyProvider()
    now = datetime.now(timezone.utc)
    public_bytes = provider.add_generated_key("ttl-expired-key-01")
    record = SigningKeyRecord(
        "ttl-expired-key-01", "ED25519", public_bytes, sha256(public_bytes).hexdigest(),
        now - timedelta(days=2), now - timedelta(minutes=1),
    )
    directory = MemoryDirectory()
    directory.add(
        record,
        create_key_event(record.key_id, "REGISTERED", created_at=now - timedelta(days=1, minutes=2)),
        create_key_event(record.key_id, "ACTIVATED", created_at=now - timedelta(days=1, minutes=1)),
    )
    with pytest.raises(SigningOperationError):
        Ed25519ManifestSigner(provider, directory).sign(_manifest(created_at=now - timedelta(minutes=2)))


def test_signer_rejects_manifest_timestamp_materially_in_the_future():
    provider = InMemoryEd25519KeyProvider()
    directory, _, _ = _active_directory(provider)
    future_manifest = _manifest(created_at=datetime.now(timezone.utc) + timedelta(minutes=10))
    with pytest.raises(SigningOperationError):
        Ed25519ManifestSigner(provider, directory).sign(future_manifest)


class _VerificationMappingResult:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _VerificationSession:
    def __init__(self, row):
        self.row = row

    def execute(self, statement, params=None):
        assert "ttl_artifact_integrity_records_v2" in str(statement)
        assert params["workspace_id"] == self.row["workspace_id"]
        assert params["artifact_id"] == self.row["artifact_id"]
        assert params["artifact_version"] == self.row["artifact_version"]
        return _VerificationMappingResult(self.row)


def test_registered_artifact_verification_returns_signed_producer_version(monkeypatch):
    provider = InMemoryEd25519KeyProvider()
    directory, _, _ = _active_directory(provider)
    manifest = _manifest()
    signed = Ed25519ManifestSigner(provider, directory).sign(manifest)
    identity = manifest.identity
    row = {
        "workspace_id": identity.workspace_id,
        "artifact_id": identity.artifact_id,
        "artifact_version": identity.artifact_version,
        "manifest_json": canonical_json_bytes(manifest).decode("utf-8"),
        "manifest_sha256": signed.manifest_sha256,
        "signature_algorithm": signed.signature_algorithm,
        "signing_key_id": signed.signing_key_id,
        "manifest_signature_base64": signed.signature_base64,
        "content_sha256": manifest.content_sha256,
        "byte_length": manifest.byte_length,
        "media_type": manifest.media_type,
        "classification": manifest.classification,
        "created_at": manifest.created_at,
        "storage_immutable": True,
        "producer_domain": identity.producer_domain,
        "producer_kind": identity.producer_kind,
        "producer_artifact_ref": identity.producer_artifact_ref,
        "producer_version": identity.producer_version,
        "artifact_role": manifest.artifact_role,
        "producer_metadata_json": dict(manifest.producer_metadata),
        "file_name": manifest.file_name,
    }
    session = _VerificationSession(row)
    monkeypatch.setattr(
        artifact_verification,
        "SqlAlchemySigningKeyDirectory",
        lambda _session: directory,
    )

    proof = artifact_verification.verify_registered_artifact(
        session,
        workspace_id=identity.workspace_id,
        artifact_id=identity.artifact_id,
        artifact_version=identity.artifact_version,
    )

    assert proof["verification_status"] == "VERIFIED"
    assert proof["producer_version"] == identity.producer_version
    assert "storage_key" not in proof

