from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import pytest

from app.services.artifact_integrity_v2.inventory import (
    FileSystemObjectInventoryAdapter,
    InventoryObjectVersion,
    InventoryPage,
    ObjectInventoryError,
    ObjectInventoryLimitExceeded,
    ObjectInventoryWorkspaceMismatch,
    inventory_workspace_objects,
)


@dataclass(frozen=True)
class _Capabilities:
    write_once: bool = True
    versioned_reads: bool = True
    read_after_write: bool = True
    retention_locked: bool = True


class _ScalarResult:
    def __init__(self, value=7):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, workspace_id=7):
        self.workspace_id = workspace_id
        self.calls = []

    def execute(self, statement, params=None):
        self.calls.append((str(statement), params))
        if "current_setting('ttl.workspace_id'" in str(statement):
            return _ScalarResult(self.workspace_id)
        return None


class _Provider:
    provider_id = "TEST_OBJECT_LOCK"
    capabilities = _Capabilities()
    inventory_includes_all_versions = True
    inventory_includes_delete_markers = True

    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []

    def list_versions(self, *, prefix, continuation_token, page_size):
        self.calls.append((prefix, continuation_token, page_size))
        if not self.pages:
            raise AssertionError("provider called after final page")
        return self.pages.pop(0)


def _object(key="workspaces/7/original/sha256/aa/" + "a" * 64, version="v1"):
    return InventoryObjectVersion(
        provider_id="TEST_OBJECT_LOCK",
        object_key=key,
        version_id=version,
        byte_length=12,
        provider_checksum_sha256=sha256(b"not-read").hexdigest(),
        retention_mode="COMPLIANCE",
        retention_until=datetime(2030, 1, 1, tzinfo=timezone.utc),
        legal_hold=False,
    )


def test_inventory_captures_one_workspace_and_does_not_commit():
    session = _Session()
    provider = _Provider([InventoryPage((_object(),), None, snapshot_id="inventory-snap-7")])

    receipt = inventory_workspace_objects(session, 7, provider, actor_user_id=12)

    assert receipt.workspace_id == 7
    assert receipt.object_count == 1
    assert receipt.page_count == 1
    assert receipt.provider_retention_locked is True
    assert receipt.provider_includes_all_versions is True
    assert receipt.provider_includes_delete_markers is True
    assert receipt.inventory_consistency == "STABLE"
    assert receipt.provider_snapshot_id_sha256 == sha256(b"inventory-snap-7").hexdigest()
    assert len(receipt.inventory_digest_sha256) == 64
    assert len(session.calls) == 3  # workspace assertion, run insert, object insert
    assert "COMMIT" not in " ".join(call[0].upper() for call in session.calls)


def test_inventory_paginates_until_provider_declares_completion():
    session = _Session()
    first = _object(version="v1")
    second = _object(key="workspaces/7/canonical_snapshot/sha256/bb/" + "b" * 64, version="v2")
    provider = _Provider([
        InventoryPage((first,), "page-2", snapshot_id="inventory-snap-7"),
        InventoryPage((second,), None, snapshot_id="inventory-snap-7"),
    ])

    receipt = inventory_workspace_objects(session, 7, provider, page_size=1)

    assert receipt.object_count == 2
    assert receipt.page_count == 2
    assert provider.calls[1][1] == "page-2"


def test_inventory_rejects_cross_workspace_objects_before_persistence():
    session = _Session()
    provider = _Provider([InventoryPage((_object(key="workspaces/8/original/sha256/aa/" + "a" * 64),), None)])

    with pytest.raises(ObjectInventoryError, match="outside the authorized workspace prefix"):
        inventory_workspace_objects(session, 7, provider)

    assert len(session.calls) == 1



def test_inventory_rejects_snapshot_identity_change_during_pagination():
    session = _Session()
    provider = _Provider([
        InventoryPage((_object(),), "p2", snapshot_id="snapshot-a"),
        InventoryPage((), None, snapshot_id="snapshot-b"),
    ])

    with pytest.raises(ObjectInventoryError, match="snapshot identity changed"):
        inventory_workspace_objects(session, 7, provider)

    assert len(session.calls) == 1


def test_inventory_rejects_duplicate_object_versions_across_pages():
    session = _Session()
    item = _object()
    provider = _Provider([InventoryPage((item,), "p2"), InventoryPage((item,), None)])

    with pytest.raises(ObjectInventoryError, match="duplicate object version"):
        inventory_workspace_objects(session, 7, provider)

    assert len(session.calls) == 1


def test_inventory_rejects_repeated_continuation_token():
    session = _Session()
    item = _object()
    provider = _Provider([InventoryPage((item,), "p2"), InventoryPage((), "p2")])

    with pytest.raises(ObjectInventoryError, match="pagination token repeated"):
        inventory_workspace_objects(session, 7, provider)

    assert len(session.calls) == 1


def test_inventory_enforces_object_limit_before_persistence():
    session = _Session()
    provider = _Provider([InventoryPage((_object(), _object(version="v2")), None)])

    with pytest.raises(ObjectInventoryLimitExceeded):
        inventory_workspace_objects(session, 7, provider, max_objects=1)

    assert len(session.calls) == 1


def test_inventory_requires_exact_workspace_session_context():
    session = _Session(workspace_id=8)
    provider = _Provider([InventoryPage((_object(),), None)])

    with pytest.raises(ObjectInventoryWorkspaceMismatch):
        inventory_workspace_objects(session, 7, provider)

    assert len(session.calls) == 1


def test_filesystem_adapter_lists_metadata_and_reports_no_provider_lock(tmp_path: Path):
    digest = sha256(b"preserved object").hexdigest()
    object_path = tmp_path / "workspaces" / "7" / "original" / "sha256" / digest[:2] / digest
    object_path.parent.mkdir(parents=True)
    object_path.write_bytes(b"preserved object")

    store = type(
        "FakeStore",
        (),
        {
            "root": tmp_path,
            "provider_id": "TTL_CAS_FS_V1",
            "capabilities": _Capabilities(retention_locked=False),
            "inventory_includes_all_versions": False,
            "inventory_includes_delete_markers": False,
        },
    )()
    adapter = FileSystemObjectInventoryAdapter(store)

    page = adapter.list_versions(
        prefix="workspaces/7/",
        continuation_token=None,
        page_size=10,
    )

    assert len(page.objects) == 1
    assert page.objects[0].object_key.endswith("/" + digest)
    assert page.objects[0].provider_checksum_sha256 is None
    assert page.objects[0].retention_mode == "NONE"
    assert adapter.capabilities.retention_locked is False
    assert adapter.inventory_includes_all_versions is False
    assert adapter.inventory_includes_delete_markers is False



def test_filesystem_inventory_is_recorded_as_best_effort(tmp_path: Path):
    digest = sha256(b"preserved object").hexdigest()
    object_path = tmp_path / "workspaces" / "7" / "original" / "sha256" / digest[:2] / digest
    object_path.parent.mkdir(parents=True)
    object_path.write_bytes(b"preserved object")

    store = type(
        "FakeStore",
        (),
        {
            "root": tmp_path,
            "provider_id": "TTL_CAS_FS_V1",
            "capabilities": _Capabilities(retention_locked=False),
            "inventory_includes_all_versions": False,
            "inventory_includes_delete_markers": False,
        },
    )()
    provider = FileSystemObjectInventoryAdapter(store)
    receipt = inventory_workspace_objects(_Session(), 7, provider)

    assert receipt.inventory_consistency == "BEST_EFFORT"
    assert receipt.provider_snapshot_id_sha256 is None
    assert receipt.provider_retention_locked is False
    assert receipt.provider_includes_all_versions is False
    assert receipt.provider_includes_delete_markers is False


def test_filesystem_adapter_rejects_a_different_workspace_scope(tmp_path: Path):
    store = type(
        "FakeStore",
        (),
        {
            "root": tmp_path,
            "provider_id": "TTL_CAS_FS_V1",
            "capabilities": _Capabilities(retention_locked=False),
            "inventory_includes_all_versions": False,
            "inventory_includes_delete_markers": False,
        },
    )()

    adapter = FileSystemObjectInventoryAdapter(store)
    with pytest.raises(ObjectInventoryError, match="exactly workspaces"):
        adapter.list_versions(prefix="workspaces/8/original/", continuation_token=None, page_size=10)


def test_inventory_object_rejects_unsafe_keys():
    with pytest.raises(ValueError, match="safe POSIX"):
        InventoryObjectVersion(
            provider_id="TEST_OBJECT_LOCK",
            object_key="workspaces/7/../8/object",
            version_id="v1",
            byte_length=1,
        )


def test_inventory_object_rejects_non_string_identifiers():
    with pytest.raises(ValueError, match="provider_id must be a string"):
        InventoryObjectVersion(
            provider_id=123,
            object_key="workspaces/7/original/sha256/aa/" + "a" * 64,
            version_id="v1",
            byte_length=1,
        )
    with pytest.raises(ValueError, match="object_key must be a string"):
        InventoryObjectVersion(
            provider_id="TEST_OBJECT_LOCK",
            object_key=123,
            version_id="v1",
            byte_length=1,
        )
    with pytest.raises(ValueError, match="version_id must be a string"):
        InventoryObjectVersion(
            provider_id="TEST_OBJECT_LOCK",
            object_key="workspaces/7/original/sha256/aa/" + "a" * 64,
            version_id=123,
            byte_length=1,
        )


def test_inventory_rejects_workspace_id_outside_postgresql_integer_range():
    session = _Session()
    provider = _Provider([InventoryPage((_object(),), None)])
    with pytest.raises(ValueError, match="PostgreSQL INTEGER"):
        inventory_workspace_objects(session, 2_147_483_648, provider)
    assert session.calls == []


def test_inventory_page_rejects_invalid_utf8_snapshot_identifier():
    with pytest.raises(ValueError, match="valid UTF-8"):
        InventoryPage((), None, snapshot_id="\ud800")
