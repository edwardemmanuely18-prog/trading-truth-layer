from pathlib import Path

SQL_ROOT = Path(__file__).resolve().parents[1] / "sql"
MIGRATION = SQL_ROOT / "014_iis_report_generation_version_management.sql"


def test_iis0804_migration_is_additive_transaction_wrapped_and_append_only():
    source = MIGRATION.read_text(encoding="utf-8")
    assert source.strip().startswith("-- IIS-08-04")
    assert source.strip().endswith("COMMIT;")
    assert "BEGIN;" in source and "SET LOCAL search_path TO public;" in source
    assert "CREATE TABLE ttl_iis_report_generation_runs_v2" in source
    assert "ON DELETE CASCADE" not in source
    assert "DROP TABLE" not in source
    assert "trg_iis0804_generation_no_update" in source
    assert "trg_iis0804_generation_no_delete" in source
    assert "DEFERRABLE INITIALLY DEFERRED" in source


def test_iis0804_ledger_binds_exact_08_02_version_and_08_03_document_artifact():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "ttl_iis_report_versions_v2" in source
    assert "ttl_iis_report_documents_v2" in source
    assert "ttl_iis_report_artifacts_v2" in source
    assert "source_snapshot_sha256" in source
    assert "document_sha256" in source
    assert "artifact_sha256" in source
    assert "INTERNAL_REVIEWER','MANAGEMENT" in source
    assert "ttl_iis07_assignment_eligible" in source
    assert "ttl_iis07_has_active_conflict" in source
    assert "INVESTIGATION_REPORT_GENERATION_COMPLETED" in source


def test_iis0804_generation_mode_and_event_pair_are_db_enforced():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "NEW.generation_mode='CREATE' AND NEW.version_number<>1" in source
    assert "NEW.generation_mode='NEW_VERSION' AND NEW.version_number<=1" in source
    assert "generation_event_id" in source and "generation_event_hash" in source
    assert "generation_reason" in source
    assert "trg_iis0804_generation_event_pair" in source
