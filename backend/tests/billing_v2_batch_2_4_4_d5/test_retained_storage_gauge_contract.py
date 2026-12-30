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


def test_storage_gauge_counts_canonical_evidence_and_claim_content_without_duplicate_snapshots():
    sql = str(usage._CAPACITY_RETAINED_STORAGE_BYTES_SQL)
    expected_sources = (
        "v2_evidence_registry",
        "ucs_claims",
        "ucs_claim_snapshot_revisions",
        "ucs_claim_snapshots",
        "claim_schemas",
        "claim_disputes",
        "ucs_claim_governance_records",
    )
    for source in expected_sources:
        assert f"public.{source}" in sql
    assert "pg_column_size(e.canonical_payload)" in sql
    assert "pg_column_size(e.provenance_payload)" in sql
    assert "pg_column_size(e.metadata)" in sql
    assert "pg_column_size(c.canonical_json)" in sql
    assert "pg_column_size(c.authoring_contract_json)" in sql
    assert "pg_column_size(s.bundle_json)" in sql
    assert "snapshot.bundle_json #> ARRAY[" in sql
    assert "snapshot.workspace_id = g.workspace_id" in sql
    assert "snapshot.claim_id = g.claim_id" in sql
    assert "snapshot.version_number = g.version_number" in sql
    assert "jsonb_build_array(jsonb_build_object('id', g.id))" in sql
    assert "pg_column_size(s.data_governance_context_json)" in sql
    assert "revision.claim_id = s.claim_id" in sql
    assert "revision.version_number = s.version_number" in sql
    assert "revision.workspace_id = s.workspace_id" in sql
    assert "NOT EXISTS" in sql
    assert "governance_history" in sql
    assert "pg_column_size(g.payload_json)" in sql


def test_every_new_retained_content_source_is_workspace_scoped():
    sql = str(usage._CAPACITY_RETAINED_STORAGE_BYTES_SQL)
    for alias in ("e", "c", "s", "d", "g"):
        assert f"{alias}.workspace_id = :workspace_id" in sql
    assert "ttl_usage_events_v2" not in sql
    assert "trust_projection_json" not in sql
    assert "public_claim_directory_projection_json" not in sql


def test_storage_gauge_is_workspace_scoped_and_excludes_internal_snapshot_sidecars():
    sql = str(usage._CAPACITY_RETAINED_STORAGE_BYTES_SQL)
    assert sql.count(":workspace_id") >= 5
    assert "canonical_snapshot" not in sql
    assert "ttl_usage_events_v2" not in sql


def test_migration_preserves_existing_workspace_scoped_security_definer_aggregate():
    apply = (MIGRATION_ROOT / "01_workspace_retained_storage_gauge.sql").read_text(encoding="utf-8")
    assert "current_database() <> 'neondb' OR current_user <> 'neondb_owner'" in apply
    assert "exactly one validated storage-byte resource mapping" in apply
    assert "Feedback Centre aggregate was installed" in apply
    assert "CREATE OR REPLACE FUNCTION" not in apply
    assert "REVOKE ALL" not in apply
    assert "GRANT EXECUTE" not in apply
    assert "ttl_entitlements_v22_feedback_retained_storage_bytes" in apply
    assert "p.pronargs=1" in apply
    assert "p.proargtypes[0]='integer'::regtype" in apply
    assert "has_function_privilege('ttl_app_runtime'" in apply
    assert "p.prosecdef" in apply
    assert "DROP POLICY" not in apply.upper()
    assert "CREATE POLICY" not in apply.upper()
    assert "ALTER TABLE" not in apply.upper()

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
    assert "feedback_aggregate_security_contract_present" in preflight
    assert "feedback_aggregate_not_yet_installed" not in preflight
    assert "WITH counted_snapshots AS (" in preflight
    assert "WITH counted_snapshots AS (" in postcheck
    assert "claim_governance_not_embedded" in preflight
    assert "claim_governance_not_embedded" in postcheck
    assert "GROUP BY workspace_id" in preflight
    assert "GROUP BY workspace_id" in postcheck
    assert "jsonb_build_array(jsonb_build_object('id',g.id))" in preflight
    assert "jsonb_build_array(jsonb_build_object('id',g.id))" in postcheck
    assert "COALESCE(pg_column_size(name),0)" in preflight
