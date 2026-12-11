from __future__ import annotations

import re

import pytest

from app.services.artifact_integrity_v2.preservation_store import FileSystemContentAddressedStore
from app.services.artifact_integrity_v2.storage_adapter import (
    ArtifactStorageReferenceError,
    ContentAddressedArtifactStorage,
    ImmutableArtifactDeleteRefused,
    IntegrityBackedArtifactStorage,
)


class _Legacy:
    def __init__(self):
        self.values = {"historic/key.pdf": b"legacy-pdf"}
        self.deleted = []

    def get(self, key):
        return self.values[key]

    def delete(self, key):
        self.deleted.append(key)
        self.values.pop(key, None)


def test_content_addressed_adapter_round_trip_uses_workspace_scoped_reference(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path / "cas")
    adapter = ContentAddressedArtifactStorage(44, store, allow_application_append_only=True)
    stored = adapter.put("reports/r-1/1/report.pdf", b"%PDF-fake", "application/pdf")

    assert stored.sha256
    assert stored.byte_length == len(b"%PDF-fake")
    assert stored.key.startswith("ttlcas1-")
    assert ":" not in stored.key  # IIS storage_key CHECK explicitly prohibits colons.
    assert "\\" not in stored.key
    assert re.fullmatch(r"[A-Za-z0-9_-]+", stored.key)  # Safe under the IIS storage_key CHECK.
    assert adapter.get(stored.key) == b"%PDF-fake"


def test_same_bytes_reuse_one_object_but_domain_pointers_remain_unique(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path / "cas")
    adapter = ContentAddressedArtifactStorage(44, store, allow_application_append_only=True)
    one = adapter.put("reports/r-1/1/report.json", b'{"a":1}', "application/json")
    two = adapter.put("reports/r-2/1/report.json", b'{"a":1}', "application/json")
    assert one.sha256 == two.sha256
    assert one.key != two.key  # producer storage_key columns may be UNIQUE (IIS)
    assert adapter.get(one.key) == adapter.get(two.key) == b'{"a":1}'
    assert len([p for p in (tmp_path / "cas").rglob("*" ) if p.is_file()]) == 1


def test_same_domain_key_and_content_produces_stable_storage_pointer(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path / "cas")
    adapter = ContentAddressedArtifactStorage(44, store, allow_application_append_only=True)
    one = adapter.put("reports/r-1/1/report.json", b'{"a":1}', "application/json")
    two = adapter.put("reports/r-1/1/report.json", b'{"a":1}', "application/json")
    assert one.key == two.key


def test_storage_adapter_refuses_application_only_mode_without_explicit_opt_in(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path / "cas")
    with pytest.raises(ValueError, match="retention lock"):
        ContentAddressedArtifactStorage(44, store)


def test_domain_delete_cannot_remove_preserved_original(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path / "cas")
    adapter = ContentAddressedArtifactStorage(44, store, allow_application_append_only=True)
    stored = adapter.put("reports/r-1/1/report.json", b'{"a":1}', "application/json")
    with pytest.raises(ImmutableArtifactDeleteRefused):
        adapter.delete(stored.key)
    assert adapter.get(stored.key) == b'{"a":1}'


def test_dual_read_uses_shared_store_for_new_and_read_only_legacy_for_old_keys(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path / "cas")
    shared = ContentAddressedArtifactStorage(44, store, allow_application_append_only=True)
    legacy = _Legacy()
    adapter = IntegrityBackedArtifactStorage(shared, legacy)

    new = adapter.put("reports/r-1/1/report.json", b'{"a":1}', "application/json")
    assert adapter.get(new.key) == b'{"a":1}'
    assert adapter.get("historic/key.pdf") == b"legacy-pdf"
    with pytest.raises(ImmutableArtifactDeleteRefused, match="historical legacy artifact bytes are read-only"):
        adapter.delete("historic/key.pdf")
    assert legacy.values["historic/key.pdf"] == b"legacy-pdf"
    assert legacy.deleted == []


def test_legacy_read_path_does_not_require_a_delete_capability(tmp_path):
    class ReadOnlyLegacy:
        def get(self, key):
            return {"historic/key.pdf": b"legacy-pdf"}[key]

    store = FileSystemContentAddressedStore(tmp_path / "cas")
    shared = ContentAddressedArtifactStorage(44, store, allow_application_append_only=True)
    adapter = IntegrityBackedArtifactStorage(shared, ReadOnlyLegacy())
    assert adapter.get("historic/key.pdf") == b"legacy-pdf"
    with pytest.raises(ImmutableArtifactDeleteRefused):
        adapter.delete("historic/key.pdf")


def test_pointer_cannot_be_replayed_across_workspaces(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path / "cas")
    first = ContentAddressedArtifactStorage(44, store, allow_application_append_only=True)
    second = ContentAddressedArtifactStorage(45, store, allow_application_append_only=True)
    stored = first.put("reports/r-1/1/report.json", b'{"a":1}', "application/json")
    with pytest.raises(ArtifactStorageReferenceError, match="another workspace"):
        second.get(stored.key)


def test_malformed_shared_pointer_is_rejected(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path / "cas")
    adapter = ContentAddressedArtifactStorage(44, store, allow_application_append_only=True)
    with pytest.raises(ArtifactStorageReferenceError):
        adapter.get("ttlcas1-not-valid-json")



def test_storage_pointer_pins_opaque_provider_version_id_not_digest():
    from hashlib import sha256
    from app.services.artifact_integrity_v2.preservation_store import StorageCapabilities, StoredObjectVersion

    class OpaqueVersionStore:
        provider_id = "TEST_OBJECT_LOCK_V1"
        capabilities = StorageCapabilities(
            write_once=True, versioned_reads=True, read_after_write=True, retention_locked=True,
        )

        def __init__(self):
            self.items = {}

        def put_if_absent(self, key, content, media_type):
            digest = key.rsplit("/", 1)[-1]
            assert sha256(content).hexdigest() == digest
            self.items[(key, "opaque-version-0001")] = content
            return StoredObjectVersion(key=key, version_id="opaque-version-0001")

        def get(self, key, version_id):
            return self.items[(key, version_id)]

    store = OpaqueVersionStore()
    adapter = ContentAddressedArtifactStorage(44, store)
    result = adapter.put("reports/r-3/1/report.pdf", b"%PDF-opaque-version", "application/pdf")
    assert adapter.get(result.key) == b"%PDF-opaque-version"
    import base64
    import json
    token = result.key[len("ttlcas1-"):]
    payload = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    assert payload["version_id"] == "opaque-version-0001"



def test_storage_adapter_verifies_content_digest_independently_of_opaque_version():
    from app.services.artifact_integrity_v2.preservation_store import StorageCapabilities, StoredObjectVersion
    from app.services.artifact_integrity_v2.storage_adapter import ContentAddressedArtifactStorage
    from app.services.artifact_integrity_v2.storage_adapter import ArtifactStorageReferenceError

    class OpaqueVersionStore:
        provider_id = "TEST_OBJECT_LOCK_V1"
        capabilities = StorageCapabilities(True, True, True, True)

        def put_if_absent(self, key, content, media_type):
            return StoredObjectVersion(key=key, version_id="opaque-version-0002")

        def get(self, key, version_id):
            assert version_id == "opaque-version-0002"
            return b"tampered bytes"

    adapter = ContentAddressedArtifactStorage(44, OpaqueVersionStore())
    result = adapter.put("reports/r-4/1/report.pdf", b"original bytes", "application/pdf")
    with pytest.raises(ArtifactStorageReferenceError, match="content-addressed storage key"):
        adapter.get(result.key)
