from __future__ import annotations

import base64
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

import pytest

from app.services.artifact_integrity_v2.canonical import canonical_json_sha256
from app.services.artifact_integrity_v2.contracts import ArtifactIdentity, ArtifactManifest, SignedArtifactManifest
from app.services.artifact_integrity_v2.key_models import SigningKeyRecord, create_key_event
from app.services.artifact_integrity_v2.key_provider import InMemoryEd25519KeyProvider
from app.services.artifact_integrity_v2.preservation import ArtifactPreservationService
from app.services.artifact_integrity_v2.preservation_store import FileSystemContentAddressedStore
from app.services.artifact_integrity_v2.signing import Ed25519ManifestSigner, SignatureVerificationStatus, verify_signed_manifest
from app.services.artifact_integrity_v2.canonical import canonical_json_bytes


class MemoryDirectory:
    def __init__(self, record, events):
        self.record = record
        self.events = tuple(events)

    def get_key(self, key_id):
        return self.record if key_id == self.record.key_id else None

    def get_events(self, key_id):
        return self.events if key_id == self.record.key_id else ()

    def list_keys(self):
        return (self.record,)


def test_preservation_receipt_values_are_covered_by_detached_manifest_signature(tmp_path):
    service = ArtifactPreservationService(FileSystemContentAddressedStore(tmp_path), allow_application_append_only=True)
    original = b"final pdf bytes - never regenerate for verification"
    snapshot = canonical_json_bytes({"schema": "ttl.canonical-content", "blocks": [{"ordinal": 0, "text": "approved final text"}]})
    receipt = service.preserve(workspace_id=7, original_bytes=original, original_media_type="application/pdf", canonical_snapshot_bytes=snapshot)
    manifest = ArtifactManifest(
        identity=ArtifactIdentity(7, uuid4(), 1, "REPORTING_V2", "REPORT", "report-42", "1"),
        artifact_role="REPORT",
        file_name="report.pdf",
        media_type="application/pdf",
        classification="CONFIDENTIAL",
        created_at=datetime.now(timezone.utc),
        producer_metadata={"preservation": receipt.producer_metadata()},
        **receipt.manifest_fields(),
    )
    provider = InMemoryEd25519KeyProvider()
    key_id = "ttl-preservation-test-key"
    public_bytes = provider.add_generated_key(key_id)
    now = datetime.now(timezone.utc)
    record = SigningKeyRecord(key_id, "ED25519", public_bytes, sha256(public_bytes).hexdigest(), now - timedelta(days=1))
    directory = MemoryDirectory(record, (
        create_key_event(key_id, "REGISTERED", created_at=now - timedelta(minutes=2)),
        create_key_event(key_id, "ACTIVATED", created_at=now - timedelta(minutes=1)),
    ))
    signed = Ed25519ManifestSigner(provider, directory).sign(manifest)
    result = verify_signed_manifest(signed, directory)
    assert result.status is SignatureVerificationStatus.VALID
    assert result.trusted is True
    assert signed.manifest.content_sha256 == sha256(original).hexdigest()
    assert signed.manifest.canonical_content_sha256 == sha256(snapshot).hexdigest()
    assert signed.manifest.storage_reference == receipt.original.storage_reference
    assert signed.manifest.canonical_snapshot == receipt.canonical_snapshot


def test_changing_preserved_byte_hash_invalidates_manifest_signature(tmp_path):
    service = ArtifactPreservationService(FileSystemContentAddressedStore(tmp_path), allow_application_append_only=True)
    original = b"original bytes"
    snapshot = canonical_json_bytes({"text": "original text"})
    receipt = service.preserve(workspace_id=7, original_bytes=original, original_media_type="application/pdf", canonical_snapshot_bytes=snapshot)
    manifest = ArtifactManifest(
        identity=ArtifactIdentity(7, uuid4(), 1, "REPORTING_V2", "REPORT", "report-43", "1"),
        artifact_role="REPORT", file_name="report.pdf", media_type="application/pdf", classification="CONFIDENTIAL",
        created_at=datetime.now(timezone.utc), **receipt.manifest_fields(),
    )
    provider = InMemoryEd25519KeyProvider()
    key_id = "ttl-preservation-test-key-2"
    public_bytes = provider.add_generated_key(key_id)
    now = datetime.now(timezone.utc)
    record = SigningKeyRecord(key_id, "ED25519", public_bytes, sha256(public_bytes).hexdigest(), now - timedelta(days=1))
    directory = MemoryDirectory(record, (
        create_key_event(key_id, "REGISTERED", created_at=now - timedelta(minutes=2)),
        create_key_event(key_id, "ACTIVATED", created_at=now - timedelta(minutes=1)),
    ))
    signed = Ed25519ManifestSigner(provider, directory).sign(manifest)
    tampered_manifest = replace(signed.manifest, content_sha256=sha256(b"substituted bytes").hexdigest())
    tampered_container = SignedArtifactManifest(
        manifest=tampered_manifest,
        manifest_sha256=canonical_json_sha256(tampered_manifest),
        signature_algorithm="ED25519",
        signing_key_id=signed.signing_key_id,
        signature_base64=signed.signature_base64,
    )
    result = verify_signed_manifest(tampered_container, directory)
    assert result.status is SignatureVerificationStatus.INVALID_SIGNATURE
    assert result.trusted is False
