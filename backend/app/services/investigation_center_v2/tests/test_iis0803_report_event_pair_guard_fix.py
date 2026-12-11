from pathlib import Path
import re

SQL_ROOT = Path(__file__).resolve().parents[1] / "sql"
MIGRATION = SQL_ROOT / "018_iis0803_report_event_pair_guard_fix.sql"
PREFLIGHT = SQL_ROOT / "018_iis0803_report_event_pair_guard_preflight.sql"
POSTCHECK = SQL_ROOT / "018_iis0803_report_event_pair_guard_postcheck.sql"


def _function_body() -> str:
    source = MIGRATION.read_text(encoding="utf-8")
    match = re.search(
        r"CREATE OR REPLACE FUNCTION public\.ttl_iis0803_report_event_pair_guard\(\).*?"
        r"AS \$function\$(.*?)\$function\$;",
        source,
        flags=re.IGNORECASE | re.DOTALL,
    )
    assert match, "Correction migration must replace the canonical IIS-08-03 trigger function"
    return match.group(1)


def test_migration_is_transaction_wrapped_and_limited_to_function_replacement():
    source = MIGRATION.read_text(encoding="utf-8")
    assert source.lstrip().startswith("-- IIS-08-03 additive correction 018.")
    assert source.rstrip().endswith("COMMIT;")
    assert "BEGIN;" in source and "SET LOCAL search_path TO public;" in source
    assert "CREATE OR REPLACE FUNCTION public.ttl_iis0803_report_event_pair_guard()" in source
    assert "DROP TRIGGER" not in source
    assert "CREATE TRIGGER" not in source
    assert "DROP TABLE" not in source
    assert not re.search(r"\b(INSERT|UPDATE|DELETE)\s+(INTO\s+)?(public\.)?ttl_iis_", source, re.IGNORECASE)
    assert "ttl_iis_report_documents_v2" in source
    assert "ttl_iis_report_artifacts_v2" in source


def test_document_branch_never_references_artifact_only_record_fields():
    body = _function_body()
    doc_marker = "IF TG_TABLE_NAME = 'ttl_iis_report_documents_v2' THEN"
    artifact_marker = "ELSIF TG_TABLE_NAME = 'ttl_iis_report_artifacts_v2' THEN"
    assert doc_marker in body
    assert artifact_marker in body
    doc_branch = body.split(doc_marker, 1)[1].split(artifact_marker, 1)[0]
    assert "NEW.document_id" in doc_branch
    assert "NEW.document_sha256" in doc_branch
    assert "NEW.artifact_id" not in doc_branch
    assert "NEW.content_sha256" not in doc_branch
    assert "NEW.artifact_status" not in doc_branch


def test_artifact_branch_checks_artifact_specific_fields_and_document_lineage():
    body = _function_body()
    artifact_branch = body.split("ELSIF TG_TABLE_NAME = 'ttl_iis_report_artifacts_v2' THEN", 1)[1]
    for required in (
        "NEW.artifact_id",
        "NEW.content_sha256",
        "NEW.artifact_status",
        "NEW.document_id",
        "NEW.document_sha256",
        "NEW.contract_hash",
        "NEW.source_snapshot_sha256",
        "NEW.idempotency_key",
        "INVESTIGATION_REPORT_ARTIFACT_RENDERED",
        "INTERNAL_REVIEW_COPY",
    ):
        assert required in artifact_branch


def test_both_paths_preserve_exact_actor_case_report_version_and_event_binding():
    body = _function_body()
    doc_branch = body.split("IF TG_TABLE_NAME = 'ttl_iis_report_documents_v2' THEN", 1)[1].split(
        "ELSIF TG_TABLE_NAME = 'ttl_iis_report_artifacts_v2' THEN", 1
    )[0]
    artifact_branch = body.split("ELSIF TG_TABLE_NAME = 'ttl_iis_report_artifacts_v2' THEN", 1)[1]
    common = (
        "NEW.workspace_id",
        "NEW.investigation_id",
        "NEW.created_by_user_id",
        "NEW.report_id",
        "NEW.version_number",
        "NEW.document_id",
        "NEW.document_sha256",
        "NEW.contract_hash",
        "NEW.source_snapshot_sha256",
        "NEW.idempotency_key",
    )
    for field in common:
        assert field in doc_branch
        assert field in artifact_branch
    assert "INVESTIGATION_REPORT_DOCUMENT_ASSEMBLED" in doc_branch
    assert "INVESTIGATION_REPORT_ARTIFACT_RENDERED" in artifact_branch
    assert "RETURN NULL;" in body


def test_preflight_is_read_only_and_checks_both_deferred_triggers():
    source = PREFLIGHT.read_text(encoding="utf-8")
    assert "SET TRANSACTION READ ONLY;" in source
    assert "READY_FOR_018_REPORT_EVENT_PAIR_GUARD_FIX" in source
    assert "trg_iis0803_document_event_pair" in source
    assert "trg_iis0803_artifact_event_pair" in source
    assert "tgdeferrable" in source and "tginitdeferred" in source
    assert source.rstrip().endswith("COMMIT;")


def test_postcheck_is_read_only_and_checks_branch_separation_and_rls_posture():
    source = POSTCHECK.read_text(encoding="utf-8")
    assert "SET TRANSACTION READ ONLY;" in source
    assert "document_branch_uses_document_fields_only" in source
    assert "artifact_branch_checks_exact_artifact_fields" in source
    assert "rls_enabled" in source and "policy_count" in source
    assert source.rstrip().endswith("COMMIT;")
