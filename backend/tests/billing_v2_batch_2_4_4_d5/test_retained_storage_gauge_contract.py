from __future__ import annotations

from pathlib import Path

from app.services.entitlements_v2 import usage
from app.services.entitlements_v2.resource_mappings import (
    STORAGE_BYTES_ENTITLEMENT_RESOURCE_MAPPINGS,
)


BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_ROOT = BACKEND_ROOT / "sql" / "billing_v2" / "batch_2_4_4_d5_storage_gauge_expansion"


def test_storage_mapping_provenance_covers_all_customer_retained_file_sources():
    assert STORAGE_BYTES_ENTITLEMENT_RESOURCE_MAPPINGS == {
        "quota.storage.bytes": (
            "operation",
            "ttl_artifact_integrity_records_v2.retained_workspace_bytes",
        )
    }
    sql = str(usage._CAPACITY_RETAINED_STORAGE_BYTES_SQL)
    for source in (
        "ttl_artifact_integrity_records_v2",
        "ttl_iis_report_artifacts_v2",
        "ttl_ptl_artifacts_v2",
        "ttl_entitlements_v22_feedback_retained_storage_bytes",
        "report_registry",
    ):
        assert source in sql
    assert "integrity_artifact_id IS NULL" in sql
    assert "r.storage_provider" in sql
    assert "r.storage_key" in sql
    assert "r.storage_version_id" in sql
    assert "GROUP BY r.storage_provider, r.storage_key, r.storage_version_id" in sql
    assert "SUM(r.file_size)" in sql


def test_storage_gauge_is_workspace_scoped_and_excludes_internal_snapshot_sidecars():
    sql = str(usage._CAPACITY_RETAINED_STORAGE_BYTES_SQL)
    assert sql.count(":workspace_id") >= 5
    assert "canonical_snapshot" not in sql
    assert "ttl_usage_events_v2" not in sql


def test_migration_uses_guarded_workspace_scoped_security_definer_aggregate():
    apply = (MIGRATION_ROOT / "01_workspace_retained_storage_gauge.sql").read_text(encoding="utf-8")
    assert "current_database() <> 'neondb' OR current_user <> 'neondb_owner'" in apply
    assert "exactly one validated storage-byte resource mapping" in apply
    assert "SECURITY DEFINER" in apply
    assert "SET search_path TO 'pg_catalog','public'" in apply
    assert "current_setting('ttl.workspace_id', true)" in apply
    assert "current_setting('ttl.user_id', true)" in apply
    assert "membership_status = 'active'" in apply
    assert "REVOKE ALL ON FUNCTION" in apply
    assert "GRANT EXECUTE ON FUNCTION" in apply
    assert "ALTER TABLE PUBLIC.TTL_FEEDBACK_ATTACHMENTS_V1" not in apply.upper()
    assert "DROP POLICY" not in apply.upper()
    assert "CREATE POLICY" not in apply.upper()  # no table policy is weakened or replaced


def test_migration_preflight_and_postcheck_are_read_only_and_cover_scope():
    preflight = (MIGRATION_ROOT / "00_preflight_read_only.sql").read_text(encoding="utf-8")
    postcheck = (MIGRATION_ROOT / "02_postcheck_read_only.sql").read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY" in preflight
    assert "BEGIN TRANSACTION READ ONLY" in postcheck
    assert "ttl_artifact_integrity_records_v2" in preflight
    assert "ttl_iis_report_artifacts_v2" in preflight
    assert "ttl_ptl_artifacts_v2" in preflight
    assert "report_registry" in preflight
    assert "ttl_feedback_attachments_v1" in preflight
    assert "public_can_execute" in postcheck
    assert "runtime_can_execute" in postcheck
    assert "force_rls" in postcheck
