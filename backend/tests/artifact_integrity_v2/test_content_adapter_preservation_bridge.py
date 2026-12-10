from __future__ import annotations

from hashlib import sha256

from app.services.artifact_integrity_v2.content_adapter_registry import ContentAdapterRegistry
from app.services.artifact_integrity_v2.preservation import ArtifactPreservationService
from app.services.artifact_integrity_v2.preservation_store import FileSystemContentAddressedStore


def test_adapter_snapshot_and_component_fingerprints_bind_to_preservation_receipt(tmp_path):
    original = b'{"claim_id":"CLM-100","status":"VERIFIED"}'
    inspection = ContentAdapterRegistry().inspect(original, "application/json", "claim.json")
    service = ArtifactPreservationService(
        FileSystemContentAddressedStore(tmp_path), allow_application_append_only=True
    )
    receipt = service.preserve(
        workspace_id=42,
        original_bytes=original,
        original_media_type="application/json",
        canonical_snapshot_bytes=inspection.canonical_snapshot_bytes,
    )
    fields = receipt.manifest_fields()
    assert fields["content_sha256"] == sha256(original).hexdigest()
    assert fields["canonical_content_sha256"] == inspection.canonical_snapshot_sha256
    assert service.read_original(receipt) == original
    assert service.read_canonical_snapshot(receipt) == inspection.canonical_snapshot_bytes
    assert len(inspection.components) >= 3
