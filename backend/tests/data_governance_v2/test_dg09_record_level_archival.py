from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import UUID

import pytest

from app.services.artifact_integrity_v2.canonical import canonical_json_bytes
from app.services.data_governance_v2.archival import (
    ArchiveNotReady,
    _aiv2_object_versions,
    _archive_id,
    _serialize,
    _verify_exact_object,
)

BACKEND = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND / "app/services/data_governance_v2/sql/013_dg09_record_level_archival_apply.sql"
ROUTE_INVENTORY = BACKEND / "app/services/authorization_v2/route_policy_inventory.json"
BOOTSTRAP = BACKEND / "app/services/artifact_integrity_v2/request_bootstrap.py"
PROVIDER_FACTORY = BACKEND / "app/services/artifact_integrity_v2/b2_cloudflare_provider_factory.py"


class ExactVersionStore:
    def __init__(self, objects: dict[tuple[str, str], bytes]):
        self.objects = objects
        self.calls: list[tuple[str, str, int]] = []

    def get_bounded(self, key: str, version_id: str, *, max_bytes: int) -> bytes:
        self.calls.append((key, version_id, max_bytes))
        content = self.objects[(key, version_id)]
        if len(content) > max_bytes:
            raise ValueError("read budget exceeded")
        return content


def _record(*, original: bytes, snapshot: bytes, provider: str = "BACKBLAZE_B2_OBJECT_LOCK_V1") -> tuple[dict, ExactVersionStore]:
    original_key = "workspaces/7/original/sha256/" + hashlib.sha256(original).hexdigest()
    snapshot_key = "workspaces/7/canonical/sha256/" + hashlib.sha256(snapshot).hexdigest()
    original_version = "b2-version-original"
    snapshot_version = "b2-version-snapshot"
    manifest = {
        "storage_reference": {
            "provider": provider,
            "key": original_key,
            "version_id": original_version,
            "immutable": True,
        },
        "canonical_snapshot": {
            "content_sha256": hashlib.sha256(snapshot).hexdigest(),
            "storage_reference": {
                "provider": provider,
                "key": snapshot_key,
                "version_id": snapshot_version,
                "immutable": True,
            },
        },
        "producer_metadata": {
            "_integrity_canonical_snapshot_byte_length": len(snapshot),
        },
    }
    record = {
        "storage_provider": provider,
        "storage_key": original_key,
        "storage_version_id": original_version,
        "content_sha256": hashlib.sha256(original).hexdigest(),
        "byte_length": len(original),
        "manifest_json": manifest,
    }
    store = ExactVersionStore({
        (original_key, original_version): original,
        (snapshot_key, snapshot_version): snapshot,
    })
    return record, store


def test_aiv2_object_versions_resolve_exact_original_and_canonical_snapshot():
    original = b"immutable original bytes"
    snapshot = canonical_json_bytes({
        "schema": "ttl.canonical-content",
        "version": 1,
        "blocks": [{"type": "paragraph", "ordinal": 0, "text": "Preserved content"}],
    })
    record, store = _record(original=original, snapshot=snapshot)

    refs = _aiv2_object_versions(record, label="test artifact")

    assert [item["kind"] for item in refs] == ["ORIGINAL", "CANONICAL_SNAPSHOT"]
    assert refs[0]["digest"] == hashlib.sha256(original).hexdigest()
    assert refs[0]["length"] == len(original)
    assert refs[1]["digest"] == hashlib.sha256(snapshot).hexdigest()
    assert refs[1]["length"] == len(snapshot)
    for ref in refs:
        _verify_exact_object(store, ref)

    assert len(store.calls) == 2


def test_aiv2_object_versions_reject_root_column_manifest_mismatch():
    record, _ = _record(original=b"source", snapshot=canonical_json_bytes({"v": 1}))
    record["storage_version_id"] = "different-version"

    with pytest.raises(ArchiveNotReady, match="root storage columns"):
        _aiv2_object_versions(record, label="test artifact")


def test_aiv2_object_versions_reject_snapshot_provider_mismatch():
    record, _ = _record(original=b"source", snapshot=canonical_json_bytes({"v": 1}))
    record["manifest_json"]["canonical_snapshot"]["storage_reference"]["provider"] = "OTHER_PROVIDER"

    with pytest.raises(ArchiveNotReady, match="same immutable provider"):
        _aiv2_object_versions(record, label="test artifact")


def test_aiv2_object_versions_reject_missing_snapshot_byte_length():
    record, _ = _record(original=b"source", snapshot=canonical_json_bytes({"v": 1}))
    del record["manifest_json"]["producer_metadata"]["_integrity_canonical_snapshot_byte_length"]

    with pytest.raises(ArchiveNotReady, match="no authoritative byte length"):
        _aiv2_object_versions(record, label="test artifact")


def test_exact_version_read_rejects_digest_and_byte_length_mismatch():
    original = b"approved source bytes"
    snapshot = canonical_json_bytes({"schema": "ttl.canonical-content", "version": 1, "blocks": []})
    record, store = _record(original=original, snapshot=snapshot)
    ref = _aiv2_object_versions(record, label="test artifact")[0]

    corrupt = dict(ref, digest="0" * 64)
    with pytest.raises(Exception, match="SHA-256"):
        _verify_exact_object(store, corrupt)

    overlong = dict(ref, length=len(original) - 1)
    with pytest.raises(ValueError, match="read budget exceeded"):
        _verify_exact_object(store, overlong)


def test_archive_identity_is_deterministic_for_exact_record_and_evaluation():
    evaluation_id = UUID("f318e663-1e51-46d3-a7f5-39cc2da9fb91")
    first = _archive_id(7, "TRADE_RECORD", "trade_records", "trade-123", evaluation_id)
    second = _archive_id(7, "TRADE_RECORD", "trade_records", "trade-123", evaluation_id)
    changed_record = _archive_id(7, "TRADE_RECORD", "trade_records", "trade-456", evaluation_id)
    assert first == second
    assert first != changed_record


def test_archive_response_never_returns_raw_source_record_key():
    raw_key = "private-record-reference-123"
    result = _serialize({
        "archive_id": UUID("c88580ef-95f5-45da-a2f6-c1e7102da9bc"),
        "source_record_key": raw_key,
        "created_at": None,
    })

    assert "source_record_key" not in result
    assert result["source_record_key_sha256"] == hashlib.sha256(raw_key.encode()).hexdigest()


def test_dg09_migration_enforces_workspace_rls_immutable_events_and_inventory():
    sql = MIGRATION.read_text(encoding="utf-8")

    assert "CREATE TABLE public.ttl_dg_archives_v2" in sql
    assert "CREATE TABLE public.ttl_dg_archive_events_v2" in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "ttl_dg_reject_archive_event_mutation_v2" in sql
    assert "BEFORE UPDATE OR DELETE ON public.ttl_dg_archive_events_v2" in sql
    assert "BEFORE TRUNCATE ON public.ttl_dg_archive_events_v2" in sql
    assert "LOCK TABLE public.ttl_dg_legal_holds_v2 IN SHARE MODE" in sql
    assert "FOR SHARE OF c" in sql
    assert "inventory_status='COMPLETE'" in sql
    assert "inventory does not contain every exact immutable original and canonical snapshot version" in sql
    assert "inventory_consistency='STABLE'" in sql
    assert "GRANT SELECT,INSERT ON TABLE public.ttl_dg_archive_events_v2 TO ttl_app_runtime" in sql
    assert "GRANT DELETE ON TABLE public.ttl_dg_archives_v2" not in sql


def test_dg09_request_bootstrap_and_b2_provider_accept_archival_producer():
    bootstrap = BOOTSTRAP.read_text(encoding="utf-8")
    provider = PROVIDER_FACTORY.read_text(encoding="utf-8")

    assert '"DG_ARCHIVAL"' in bootstrap
    assert 'get_dg_archival_artifact_integrity_runtime = _runtime_dependency("DG_ARCHIVAL")' in bootstrap
    assert '"DG_ARCHIVAL"' in provider


def test_dg09_route_inventory_contains_scoped_read_and_create_routes():
    inventory = json.loads(ROUTE_INVENTORY.read_text(encoding="utf-8"))
    expected = {
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/data-governance/archives"),
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/data-governance/archives/{archive_id}"),
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/archives"),
    }
    observed = {(row["method"], row["path"]) for row in inventory["routes"]}
    assert expected <= observed
    assert inventory["route_registration_count"] == len(inventory["routes"])
    create = next(
        row for row in inventory["routes"]
        if row["method"] == "POST"
        and row["path"] == "/api/workspaces/{workspace_id}/settings/v2/data-governance/archives"
    )
    assert "get_dg_archival_artifact_integrity_runtime" in create["dependencies"]
