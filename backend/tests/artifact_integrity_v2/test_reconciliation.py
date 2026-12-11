from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.services.artifact_integrity_v2.inventory import InventoryObjectVersion
from app.services.artifact_integrity_v2.reconciliation import (
    ReconciliationFinding,
    _ExpectedObject,
    _content_addressed_key_digest,
    _definitive_orphan_assessment_allowed,
    _finding_payload,
    _inventory_coverage_complete,
    _inventory_snapshot_integrity_complete,
    _is_ttl_content_object,
)


def _run(**overrides):
    values = {
        "inventory_status": "COMPLETE",
        "provider_version_inventory": True,
        "inventory_consistency": "STABLE",
        "provider_snapshot_id_sha256": "a" * 64,
        "provider_includes_all_versions": True,
        "provider_includes_delete_markers": True,
    }
    values.update(overrides)
    return values


def test_only_stable_all_version_delete_marker_inventory_supports_absence_conclusions():
    assert _inventory_coverage_complete(_run()) is True
    assert _inventory_coverage_complete(_run(inventory_consistency="BEST_EFFORT", provider_snapshot_id_sha256=None)) is False
    assert _inventory_coverage_complete(_run(provider_includes_all_versions=False)) is False
    assert _inventory_coverage_complete(_run(provider_includes_delete_markers=False)) is False
    assert _inventory_coverage_complete(_run(provider_version_inventory=False)) is False
    assert _inventory_coverage_complete(_run(inventory_status="PARTIAL")) is False


def test_content_addressed_key_scope_is_workspace_specific_and_exact():
    digest = "a" * 64
    assert _is_ttl_content_object(f"workspaces/7/original/sha256/aa/{digest}", 7) is True
    assert _is_ttl_content_object(f"workspaces/8/original/sha256/aa/{digest}", 7) is False
    assert _is_ttl_content_object(f"workspaces/7/other/sha256/aa/{digest}", 7) is False
    assert _is_ttl_content_object(f"workspaces/7/original/sha256/bb/{digest}", 7) is False
    assert _is_ttl_content_object(f"workspaces/7/original/sha256/aa/{digest}/extra", 7) is False


def test_expected_object_identity_pins_provider_key_and_exact_version():
    first = _ExpectedObject(
        "TEST_STORE", "workspaces/7/original/sha256/aa/" + "a" * 64,
        "version-1", "a" * 64, 10, "ORIGINAL", uuid4(), 1,
    )
    second = _ExpectedObject(
        "test_store", first.object_key, "version-2", "a" * 64, 10,
        "ORIGINAL", first.artifact_id, 1,
    )
    assert first.identity == ("TEST_STORE", first.object_key, "version-1")
    assert second.identity == ("TEST_STORE", first.object_key, "version-2")
    assert first.identity != second.identity


def test_finding_payload_uses_only_explicit_sanitized_detail_mapping():
    finding = ReconciliationFinding(
        finding_code="UNREGISTERED_OBJECT_CANDIDATE",
        severity="HIGH",
        certainty="CANDIDATE",
        provider_id="TEST_STORE",
        object_key="workspaces/7/original/sha256/aa/" + "a" * 64,
        version_id="v1",
        detail={"automatic_disposition": False, "candidate_basis": "COMPLETE_INVENTORY"},
    )
    assert _finding_payload(finding) == {
        "automatic_disposition": False,
        "candidate_basis": "COMPLETE_INVENTORY",
    }


def test_finding_payload_rejects_noncanonical_or_unsafe_detail_values():
    finding = ReconciliationFinding(
        finding_code="FINDING_TEST",
        severity="INFORMATIONAL",
        certainty="OBSERVED",
        provider_id="TEST_STORE",
        detail={"float_value": 1.5},
    )
    try:
        _finding_payload(finding)
    except Exception:
        pass
    else:
        raise AssertionError("TTL-CJSON-1 must reject floating point values")


def test_inventory_timestamps_are_normalized_to_utc_before_digest_persistence():
    offset = timezone(timedelta(hours=3))
    item = InventoryObjectVersion(
        provider_id="TEST_STORE",
        object_key="workspaces/7/original/sha256/aa/" + "a" * 64,
        version_id="v1",
        byte_length=10,
        last_modified_at=datetime(2026, 12, 1, 12, 0, tzinfo=offset),
        retention_until=datetime(2027, 1, 1, 12, 0, tzinfo=offset),
    )
    assert item.last_modified_at.utcoffset() == timedelta(0)
    assert item.retention_until.utcoffset() == timedelta(0)
    assert item.last_modified_at.hour == 9
    assert item.retention_until.hour == 9


def test_content_addressed_digest_extracts_only_valid_workspace_keys():
    digest = "a" * 64
    key = f"workspaces/7/canonical_snapshot/sha256/aa/{digest}"
    assert _content_addressed_key_digest(key, 7) == digest
    assert _content_addressed_key_digest(key, 8) is None
    assert _content_addressed_key_digest("workspaces/7/original/sha256/bb/" + digest, 7) is None




def test_inventory_snapshot_integrity_requires_digest_and_count_match():
    run = {"inventory_digest_sha256": "a" * 64, "object_count": 3}
    assert _inventory_snapshot_integrity_complete(run, "a" * 64, 3) is True
    assert _inventory_snapshot_integrity_complete(run, "b" * 64, 3) is False
    assert _inventory_snapshot_integrity_complete(run, "a" * 64, 2) is False

def test_definitive_orphan_candidate_requires_complete_inventory_and_reference_catalog():
    assert _definitive_orphan_assessment_allowed(True, True) is True
    assert _definitive_orphan_assessment_allowed(False, True) is False
    assert _definitive_orphan_assessment_allowed(True, False) is False
    assert _definitive_orphan_assessment_allowed(False, False) is False


def test_reconciles_manifest_primary_and_canonical_snapshot_providers_separately():
    from app.services.artifact_integrity_v2.reconciliation import _manifest_object_references

    artifact_id = uuid4()
    main_digest = "a" * 64
    snapshot_digest = "b" * 64
    row = {
        "workspace_id": 7,
        "artifact_id": artifact_id,
        "artifact_version": 1,
        "storage_provider": "PROVIDER_A",
        "storage_key": f"workspaces/7/original/sha256/aa/{main_digest}",
        "storage_version_id": "v-a",
        "content_sha256": main_digest,
        "byte_length": 10,
        "manifest_json": {
            "storage_reference": {
                "provider": "PROVIDER_B",
                "key": f"workspaces/7/original/sha256/aa/{main_digest}",
                "version_id": "v-b",
            },
            "content_sha256": main_digest,
            "byte_length": 10,
            "canonical_snapshot": {
                "storage_reference": {
                    "provider": "PROVIDER_C",
                    "key": f"workspaces/7/canonical_snapshot/sha256/bb/{snapshot_digest}",
                    "version_id": "v-c",
                },
                "content_sha256": snapshot_digest,
            },
            "producer_metadata": {"canonical_snapshot_byte_length": 20},
        },
    }

    provider_a = _manifest_object_references(row, "provider_a")
    provider_b = _manifest_object_references(row, "provider_b")
    provider_c = _manifest_object_references(row, "provider_c", reference_created_after_inventory_start=True)

    assert len(provider_a) == 1
    assert provider_a[0].version_id == "v-a"
    assert len(provider_b) == 1
    assert provider_b[0].version_id == "v-b"
    assert len(provider_c) == 1
    assert provider_c[0].version_id == "v-c"
    assert provider_c[0].expected_byte_length == 20
    assert provider_c[0].reference_created_after_inventory_start is True
