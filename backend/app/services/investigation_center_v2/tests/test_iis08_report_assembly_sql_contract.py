from pathlib import Path

SQL_ROOT = Path(__file__).resolve().parents[1] / "sql"
MIGRATION = SQL_ROOT / "013_iis_report_assembly_rendering.sql"


def test_iis0803_migration_is_additive_transaction_wrapped_and_append_only():
    source = MIGRATION.read_text(encoding="utf-8")
    assert source.strip().startswith("-- IIS-08-03")
    assert source.strip().endswith("COMMIT;")
    assert "BEGIN;" in source and "SET LOCAL search_path TO public;" in source
    assert "CREATE TABLE ttl_iis_report_documents_v2" in source
    assert "CREATE TABLE ttl_iis_report_artifacts_v2" in source
    assert "ON UPDATE" not in source
    assert "ON DELETE CASCADE" not in source
    assert "DROP TABLE" not in source
    assert "trg_iis0803_document_append_only" in source
    assert "trg_iis0803_artifact_append_only" in source
    assert "trg_iis0803_report_submit_artifact_guard" in source


def test_iis0803_migration_enforces_internal_audience_and_exact_document_hash_linkage():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "INTERNAL_REVIEWER','MANAGEMENT" in source
    assert "document_sha256" in source
    assert "source_snapshot_sha256" in source
    assert "contract_hash" in source
    assert "ttl_iis07_assignment_eligible" in source
    assert "ttl_iis07_has_active_conflict" in source
    assert "DEFERRABLE INITIALLY DEFERRED" in source
    assert "INVESTIGATION_REPORT_DOCUMENT_ASSEMBLED" in source
    assert "INVESTIGATION_REPORT_ARTIFACT_RENDERED" in source

