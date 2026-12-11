from __future__ import annotations

from hashlib import sha256

import pytest

from app.services.artifact_integrity_v2.canonical import canonical_json_bytes
from app.services.artifact_integrity_v2.preservation import (
    ArtifactPreservationService,
    PreservationError,
    PreservationIntegrityError,
)
from app.services.artifact_integrity_v2.preservation_store import FileSystemContentAddressedStore


def _service(tmp_path, *, allow_application_append_only=True):
    store = FileSystemContentAddressedStore(tmp_path)
    return ArtifactPreservationService(store, allow_application_append_only=allow_application_append_only), store


def _snapshot(text="Approved report wording"):
    return canonical_json_bytes({
        "schema": "ttl.canonical-content",
        "version": 1,
        "blocks": [{"type": "paragraph", "ordinal": 0, "text": text}],
    })


def test_preserve_original_and_canonical_snapshot_and_read_them_back(tmp_path):
    service, _ = _service(tmp_path)
    original = b"%PDF-1.7\noriginal exact bytes\n%%EOF"
    snapshot = _snapshot()
    receipt = service.preserve(
        workspace_id=21,
        original_bytes=original,
        original_media_type="application/pdf",
        canonical_snapshot_bytes=snapshot,
    )
    assert receipt.original.content_sha256 == sha256(original).hexdigest()
    assert receipt.original.byte_length == len(original)
    assert receipt.canonical_snapshot.content_sha256 == sha256(snapshot).hexdigest()
    assert receipt.canonical_snapshot_byte_length == len(snapshot)
    assert receipt.preservation_level == "APPLICATION_APPEND_ONLY"
    assert service.read_original(receipt) == original
    assert service.read_canonical_snapshot(receipt) == snapshot


def test_manifest_fields_bind_final_bytes_and_snapshot_reference(tmp_path):
    service, _ = _service(tmp_path)
    original = b"final-rendered-document"
    snapshot = _snapshot("Final rendered document text")
    receipt = service.preserve(
        workspace_id=3,
        original_bytes=original,
        original_media_type="application/pdf",
        canonical_snapshot_bytes=snapshot,
    )
    fields = receipt.manifest_fields()
    assert fields["content_sha256"] == sha256(original).hexdigest()
    assert fields["byte_length"] == len(original)
    assert fields["canonical_content_sha256"] == sha256(snapshot).hexdigest()
    assert fields["canonical_snapshot"] == receipt.canonical_snapshot
    assert fields["storage_reference"] == receipt.original.storage_reference
    assert receipt.producer_metadata()["preservation_level"] == "APPLICATION_APPEND_ONLY"


def test_workspace_paths_are_tenant_scoped_even_for_identical_bytes(tmp_path):
    service, _ = _service(tmp_path)
    original = b"shared bytes"
    snapshot = _snapshot()
    a = service.preserve(workspace_id=1, original_bytes=original, original_media_type="application/pdf", canonical_snapshot_bytes=snapshot)
    b = service.preserve(workspace_id=2, original_bytes=original, original_media_type="application/pdf", canonical_snapshot_bytes=snapshot)
    assert a.original.storage_reference.key != b.original.storage_reference.key
    assert a.canonical_snapshot.storage_reference.key != b.canonical_snapshot.storage_reference.key


def test_provider_retention_lock_is_required_by_default(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path)
    with pytest.raises(PreservationError, match="retention lock"):
        ArtifactPreservationService(store)


def test_noncanonical_json_snapshot_is_rejected(tmp_path):
    service, _ = _service(tmp_path)
    with pytest.raises(ValueError, match="exact TTL-CJSON-1"):
        service.preserve(
            workspace_id=1,
            original_bytes=b"file-bytes",
            original_media_type="application/pdf",
            canonical_snapshot_bytes=b'{ "a": 1 }',
        )


def test_invalid_or_empty_content_is_rejected(tmp_path):
    service, _ = _service(tmp_path)
    with pytest.raises(ValueError, match="non-empty bytes"):
        service.preserve(workspace_id=1, original_bytes=b"", original_media_type="application/pdf", canonical_snapshot_bytes=_snapshot())
    with pytest.raises(ValueError, match="media type"):
        service.preserve(workspace_id=1, original_bytes=b"file", original_media_type="PDF", canonical_snapshot_bytes=_snapshot())


def test_tampered_original_is_detected_when_retrieved(tmp_path):
    service, _ = _service(tmp_path)
    receipt = service.preserve(workspace_id=1, original_bytes=b"original", original_media_type="application/pdf", canonical_snapshot_bytes=_snapshot())
    original_key = receipt.original.storage_reference.key
    target = tmp_path.joinpath(*original_key.split("/"))
    target.chmod(0o600)
    target.write_bytes(b"one byte changed")
    with pytest.raises(PreservationIntegrityError, match="integrity verification failed"):
        service.read_original(receipt)


def test_tampered_canonical_snapshot_is_detected_when_retrieved(tmp_path):
    service, _ = _service(tmp_path)
    receipt = service.preserve(workspace_id=1, original_bytes=b"original", original_media_type="application/pdf", canonical_snapshot_bytes=_snapshot())
    key = receipt.canonical_snapshot.storage_reference.key
    target = tmp_path.joinpath(*key.split("/"))
    target.chmod(0o600)
    target.write_bytes(_snapshot("changed"))
    with pytest.raises(PreservationIntegrityError, match="integrity verification failed"):
        service.read_canonical_snapshot(receipt)


def test_storage_write_failure_does_not_expose_a_manifest_receipt(tmp_path):
    service, _ = _service(tmp_path)
    # Invalid snapshot fails before any object is stored.
    with pytest.raises(ValueError):
        service.preserve(workspace_id=1, original_bytes=b"original", original_media_type="application/pdf", canonical_snapshot_bytes=b"not-json")
    assert list(tmp_path.rglob("*")) == []
