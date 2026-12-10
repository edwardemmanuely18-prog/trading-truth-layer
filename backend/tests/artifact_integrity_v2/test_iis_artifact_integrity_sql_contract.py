from pathlib import Path

SQL_ROOT = Path(__file__).resolve().parents[2] / "app" / "services" / "investigation_center_v2" / "sql"
PREFLIGHT = SQL_ROOT / "014_iis_artifact_integrity_link_v2_preflight.sql"
INSTALL = SQL_ROOT / "014_iis_artifact_integrity_link_v2_install.sql"
VERIFY = SQL_ROOT / "014_iis_artifact_integrity_link_v2_verify.sql"


def test_iis_integrity_preflight_and_verification_are_read_only():
    preflight = PREFLIGHT.read_text(encoding="utf-8")
    verify = VERIFY.read_text(encoding="utf-8")
    assert preflight.strip().startswith("-- IIS-08-03 shared artifact-integrity link: READ-ONLY PREFLIGHT")
    assert preflight.strip().endswith("ROLLBACK;")
    assert "BEGIN READ ONLY;" in preflight
    assert verify.strip().endswith("ROLLBACK;")
    assert "BEGIN READ ONLY;" in verify
    assert "UPDATE " not in preflight.upper()
    assert "UPDATE " not in verify.upper()
    assert "DELETE " not in preflight.upper()
    assert "DELETE " not in verify.upper()


def test_iis_integrity_install_is_additive_and_transaction_wrapped():
    source = INSTALL.read_text(encoding="utf-8")
    assert source.strip().startswith("-- IIS-08-03 shared artifact-integrity linkage.")
    assert source.strip().endswith("COMMIT;")
    assert "BEGIN;" in source
    assert "ALTER TABLE public.ttl_iis_report_artifacts_v2" in source
    assert "ADD COLUMN integrity_artifact_id UUID" in source
    assert "ADD COLUMN integrity_artifact_version INTEGER" in source
    assert "ADD COLUMN integrity_manifest_sha256 CHAR(64)" in source
    assert "ADD COLUMN integrity_signing_key_id VARCHAR(96)" in source
    assert "FOREIGN KEY (workspace_id, integrity_artifact_id, integrity_artifact_version)" in source
    assert "ON DELETE RESTRICT" in source
    assert "CREATE UNIQUE INDEX uq_iis0803_artifact_integrity_record_v2" in source
    assert "trg_iis0803_validate_artifact_integrity_link_v2" in source
    assert "RAISE EXCEPTION 'IIS_ARTIFACT_INTEGRITY_LINK_MISMATCH" in source
    assert "DROP TABLE" not in source.upper()
    assert "DROP COLUMN" not in source.upper()
    assert "DELETE FROM" not in source.upper()
    assert "UPDATE public.ttl_iis_report_artifacts_v2" not in source


def test_iis_integrity_link_trigger_checks_exact_producer_and_source_bindings():
    source = INSTALL.read_text(encoding="utf-8")
    for expected in (
        "INSTITUTIONAL_INVESTIGATION",
        "IIS_REPORT_PDF",
        "IIS_INTERNAL_REVIEW_REPORT",
        "iis_investigation_id",
        "iis_report_id",
        "iis_document_id",
        "iis_document_sha256",
        "iis_contract_hash",
        "iis_source_snapshot_sha256",
        "iis_audience",
        "iis_disclosure_layer",
        "content_sha256",
        "manifest_sha256",
        "signing_key_id",
    ):
        assert expected in source


def test_iis_render_service_registers_before_domain_insert_and_never_deletes_shared_originals():
    backend_root = Path(__file__).resolve().parents[2]
    service = (backend_root / "app" / "services" / "investigation_center_v2" / "services" / "report_assembly.py").read_text(encoding="utf-8")
    repository = (backend_root / "app" / "services" / "investigation_center_v2" / "repositories" / "report_assembly_repository.py").read_text(encoding="utf-8")
    assert "resolve_iis_runtime_for_registration(self.db, workspace_id)" in service
    assert "register_and_store_iis_report_pdf(" in service
    assert '"integrity_artifact_id"' in service
    assert '"integrity_manifest_sha256"' in service
    assert "if stored_key and not shared_storage_write:" in service
    assert "orphan" in service.lower()
    assert "get_integrity_record_link" in service
    assert "INSERT INTO ttl_iis_report_artifacts_v2" in repository
    assert "integrity_artifact_id" in repository
    assert "def get_integrity_record_link" in repository


def test_iis_integrity_preflight_checks_existing_runtime_acl_and_workspace_policies_without_granting():
    preflight = PREFLIGHT.read_text(encoding="utf-8")
    install = INSTALL.read_text(encoding="utf-8")
    assert "runtime_select" in preflight
    assert "runtime_insert" in preflight
    assert "runtime_update" in preflight
    assert "ttl.workspace_id" in preflight
    assert "has_table_privilege('ttl_app_runtime'" in install
    assert "pg_policies" in install
    assert "ttl.workspace_id" in install
    assert "GRANT " not in install.upper()
    assert "REVOKE " not in install.upper()


def test_iis_integrity_link_trigger_binds_signed_registry_row_and_case_event_in_same_transaction():
    install = INSTALL.read_text(encoding="utf-8")
    assert "SECURITY INVOKER" in install
    assert "SET search_path TO 'pg_catalog', 'public'" in install
    assert "v_record.storage_immutable IS DISTINCT FROM TRUE" in install
    assert "v_record.actor_user_id::text IS DISTINCT FROM NEW.created_by_user_id::text" in install
    assert "FROM public.ttl_investigation_events_v2 e" in install
    assert "e.payload_json->>'integrity_artifact_id'" in install
    assert "e.payload_json->>'integrity_artifact_version'" in install
    assert "e.payload_json->>'integrity_manifest_sha256'" in install
    assert "e.payload_json->>'integrity_signing_key_id'" in install
    assert "IIS_ARTIFACT_INTEGRITY_EVENT_LINK_MISMATCH" in install


def test_iis_integrity_postcheck_reports_runtime_privileges_policies_and_legacy_rows():
    verify = VERIFY.read_text(encoding="utf-8")
    for expected in (
        "runtime_select", "runtime_insert", "runtime_update", "runtime_delete",
        "pg_policies", "legacy_unlinked_artifacts", "linked_artifacts", "force_rls_enabled",
    ):
        assert expected in verify


def test_iis_migration_preserves_existing_rls_and_acl_without_grants_or_policy_changes():
    install = INSTALL.read_text(encoding="utf-8")
    assert "GRANT " not in install.upper()
    assert "REVOKE " not in install.upper()
    assert "ENABLE ROW LEVEL SECURITY" not in install.upper()
    assert "FORCE ROW LEVEL SECURITY" not in install.upper()
    assert "CREATE POLICY" not in install.upper()
    assert "DROP POLICY" not in install.upper()
    assert "runtime SELECT/INSERT only" in install or "API SELECT/INSERT only" in install
    assert "pg_policies" in install


def test_iis_event_link_policy_requires_select_and_insert_workspace_scope():
    install = INSTALL.read_text(encoding="utf-8")
    assert "ttl_investigation_events_v2" in install
    assert "p.cmd IN ('INSERT','ALL')" in install
    assert "p.cmd IN ('SELECT','ALL')" in install
    assert "IIS_ARTIFACT_INTEGRITY_EVENT_LINK_MISMATCH" in install
