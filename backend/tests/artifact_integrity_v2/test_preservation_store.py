from __future__ import annotations

from hashlib import sha256

import pytest

from app.services.artifact_integrity_v2.preservation_store import (
    FileSystemContentAddressedStore,
    PreservationObjectExists,
    PreservationStorageError,
)


def _key(workspace_id: int, content: bytes, kind: str = "original") -> str:
    digest = sha256(content).hexdigest()
    return f"workspaces/{workspace_id}/{kind}/sha256/{digest[:2]}/{digest}"


def test_content_addressed_store_writes_and_reads_exact_bytes(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path)
    content = b"immutable-original-pdf-bytes"
    key = _key(17, content)
    written = store.put_if_absent(key, content, "application/pdf")
    assert written.key == key
    assert written.version_id == sha256(content).hexdigest()
    assert store.get(key, written.version_id) == content


def test_same_content_is_idempotent_but_different_content_cannot_reuse_address(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path)
    content = b"same bytes"
    key = _key(4, content)
    first = store.put_if_absent(key, content, "application/pdf")
    second = store.put_if_absent(key, content, "application/pdf")
    assert first == second
    with pytest.raises(ValueError, match="does not match the digest"):
        store.put_if_absent(key, b"different bytes", "application/pdf")


def test_store_exposes_no_delete_or_overwrite_operation(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path)
    assert not hasattr(store, "delete")
    assert store.capabilities.write_once is True
    assert store.capabilities.versioned_reads is True
    assert store.capabilities.retention_locked is False


def test_existing_corrupted_object_fails_closed(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path)
    content = b"original"
    key = _key(9, content)
    stored = store.put_if_absent(key, content, "application/pdf")
    target = tmp_path.joinpath(*key.split("/"))
    target.chmod(0o600)
    target.write_bytes(b"tampered")
    with pytest.raises(PreservationStorageError, match="SHA-256"):
        store.get(key, stored.version_id)
    with pytest.raises(PreservationStorageError, match="SHA-256"):
        store.put_if_absent(key, content, "application/pdf")


def test_version_pin_and_path_traversal_are_rejected(tmp_path):
    store = FileSystemContentAddressedStore(tmp_path)
    content = b"versioned"
    key = _key(12, content)
    stored = store.put_if_absent(key, content, "application/pdf")
    with pytest.raises(PreservationStorageError, match="version"):
        store.get(key, "wrong-version")
    with pytest.raises(ValueError, match="unsafe"):
        store.get("workspaces/12/../outside/" + stored.version_id, stored.version_id)
