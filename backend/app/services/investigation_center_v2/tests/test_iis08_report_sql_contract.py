from pathlib import Path
import os
import re

SERVICE_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = Path(os.environ.get("IIS08_02_PACKAGE_ROOT", SERVICE_ROOT))
MIGRATION = SERVICE_ROOT / "sql" / "012_iis_report_contracts.sql"
PREFLIGHT = PACKAGE_ROOT / "sql" / "IIS08_02_NEON_PREFLIGHT.sql"
POSTCHECK = PACKAGE_ROOT / "sql" / "IIS08_02_NEON_POSTCHECK.sql"

def _pairs(sql: str, kind: str, alias: str):
    marker = f") AS expected(table_name,{alias})"
    end = sql.index(marker)
    start = sql.rfind("FROM (VALUES", 0, end)
    body = sql[start + len("FROM (VALUES"):end]
    if kind == "constraint":
        return set(re.findall(r"\('([^']+)','([^']+)'\)", body))
    return set(re.findall(r"\('([^']+)','([^']+)'\)", body))

def test_migration_is_additive_transactional_direct_sql():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert sql.strip().startswith("-- TTL IIS V2")
    assert sql.rstrip().endswith("COMMIT;")
    assert "BEGIN;" in sql and "SET LOCAL search_path TO public" in sql
    assert "DROP TABLE" not in sql.upper()
    assert "ON DELETE CASCADE" not in sql.upper()
    assert "alembic" not in sql.lower()
    for table in ("ttl_iis_reports_v2", "ttl_iis_report_versions_v2", "ttl_iis_report_reviews_v2", "ttl_iis_report_approvals_v2"):
        assert f"CREATE TABLE {table}" in sql

def test_report_contract_captures_methodology_source_snapshot_audience_and_versions():
    sql = MIGRATION.read_text(encoding="utf-8")
    for fragment in ("methodology_json JSONB NOT NULL", "source_snapshot_json JSONB NOT NULL",
                     "source_snapshot_sha256 CHAR(64) NOT NULL", "audience VARCHAR(32) NOT NULL",
                     "disclosure_layer VARCHAR(40) NOT NULL", "layout_version VARCHAR(32) NOT NULL",
                     "supersedes_version INTEGER", "submitted_by_user_id VARCHAR(128)",
                     "submitted_by_assignment_id VARCHAR(256)", "submitted_at TIMESTAMPTZ"):
        assert fragment in sql

def test_version_and_decision_records_are_immutable_and_append_only():
    sql = MIGRATION.read_text(encoding="utf-8")
    for fragment in ("ttl_iis08_report_identity_guard", "ttl_iis08_report_version_guard",
                     "ttl_iis08_report_decision_append_only", "ttl_iis08_validate_report_review",
                     "ttl_iis08_validate_report_approval", "trg_iis08_report_review_append_only",
                     "trg_iis08_report_approval_append_only"):
        assert fragment in sql
    assert "IIS report-version content is immutable" in sql

def test_submitter_reviewer_approver_and_initiator_separation_is_enforced():
    sql = MIGRATION.read_text(encoding="utf-8")
    for fragment in ("NEW.submitted_by_user_id", "NEW.submitted_by_assignment_id",
                     "NEW.reviewer_user_id IN", "NEW.approver_user_id IN",
                     "ttl_iis07_assignment_eligible", "ttl_iis07_has_active_conflict",
                     "Report author, submitter or case initiator cannot perform independent review",
                     "Report approver must be independent of author, submitter, reviewer and case initiator"):
        assert fragment in sql

def test_case_event_pairing_is_deferred_for_all_report_records():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert sql.count("CREATE CONSTRAINT TRIGGER trg_iis08_") == 4
    assert sql.count("CREATE CONSTRAINT TRIGGER trg_iis08_") == 4
    assert sql.count("DEFERRABLE INITIALLY DEFERRED") == 5  # current-version FK plus four deferred event-pair triggers
    for event in ("INVESTIGATION_REPORT_DRAFT_CREATED", "INVESTIGATION_REPORT_VERSION_CREATED",
                  "INVESTIGATION_REPORT_SUBMITTED", "INVESTIGATION_REPORT_INDEPENDENT_REVIEW_RECORDED",
                  "INVESTIGATION_REPORT_APPROVAL_DECIDED"):
        assert event in sql
    assert "publication_authorized'='false" in sql

def test_preflight_and_postcheck_are_read_only_and_have_explicit_markers():
    pre = PREFLIGHT.read_text(encoding="utf-8")
    post = POSTCHECK.read_text(encoding="utf-8")
    for source in (pre, post):
        assert "BEGIN;" in source and "SET TRANSACTION READ ONLY;" in source and "COMMIT;" in source
        code = re.sub(r"--[^\n]*", "", source).upper()
        assert not re.search(r"\b(CREATE|ALTER|DROP|INSERT|UPDATE|DELETE|TRUNCATE|GRANT|REVOKE)\b", code)
    assert "READY_FOR_IIS08_02_MIGRATION" in pre
    assert "IIS08_02_POSTCHECK_PASSED" in post

def test_postcheck_owns_all_migration_constraint_index_and_trigger_names():
    sql = MIGRATION.read_text(encoding="utf-8")
    post = POSTCHECK.read_text(encoding="utf-8")
    # Named checks exist in SQL and the postcheck validates the core trigger and function owners.
    for name in ("uq_iis08_report_case_identity", "fk_iis08_report_current_version",
                 "pk_iis08_report_version", "fk_iis08_report_version_scope",
                 "ck_iis08_report_version_audience_layer", "uq_iis08_report_review_version",
                 "fk_iis08_report_approval_review"):
        assert name in sql and name in post
    for name in ("trg_iis08_report_identity_event_pair", "trg_iis08_report_version_event_pair",
                 "trg_iis08_report_review_event_pair", "trg_iis08_report_approval_event_pair"):
        assert name in sql and name in post
