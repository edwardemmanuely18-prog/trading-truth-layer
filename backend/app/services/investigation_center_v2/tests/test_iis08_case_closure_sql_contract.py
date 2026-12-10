from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "sql"
MIGRATION = SQL / "017_iis_case_closure_final_snapshots_reopening.sql"
PREFLIGHT = SQL / "IIS08_07_NEON_PREFLIGHT.sql"
POSTCHECK = SQL / "IIS08_07_NEON_POSTCHECK.sql"


def test_migration_adds_immutable_snapshots_and_append_only_lifecycle_events():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert sql.strip().startswith("-- IIS-08-07")
    assert sql.rstrip().endswith("COMMIT;")
    assert "CREATE TABLE ttl_iis_case_final_snapshots_v2" in sql
    assert "CREATE TABLE ttl_iis_case_lifecycle_events_v2" in sql
    assert "CREATE TRIGGER trg_iis0807_snapshot_append_only" in sql
    assert "CREATE TRIGGER trg_iis0807_event_append_only" in sql
    assert "DEFERRABLE INITIALLY DEFERRED" in sql
    assert "canonical_evidence_payloads_copied" in sql
    assert "previous_event_sha256" in sql
    assert "APPROVER" in sql and "APPROVE_REPORTS" in sql
    assert "NEW.approved_by_user_id=NEW.requested_by_user_id" in sql
    assert "CREATE OR REPLACE FUNCTION ttl_iis0807_case_status_transition_guard" in sql
    assert "CREATE TRIGGER trg_iis0807_case_status_transition_guard" in sql
    assert "NEW.status='REOPENED' THEN" in sql
    assert "REOPENED status can only follow an approved reopening" in sql


def test_preflight_and_postcheck_are_read_only_and_have_explicit_markers():
    pre = PREFLIGHT.read_text(encoding="utf-8")
    post = POSTCHECK.read_text(encoding="utf-8")
    for sql in (pre, post):
        normalized = sql.upper()
        lines = [line.strip().upper() for line in sql.splitlines() if line.strip() and not line.lstrip().startswith("--")]
        assert lines[0] == "BEGIN;"
        assert lines[1] == "SET TRANSACTION READ ONLY;"
        assert lines[2].startswith("WITH ")
        assert lines[-1] == "COMMIT;"
        assert "DO $$" not in normalized
        assert "CREATE TABLE" not in normalized
        assert "ALTER TABLE" not in normalized
        assert "INSERT INTO" not in normalized
        assert "UPDATE " not in normalized
        assert "DELETE FROM" not in normalized
    assert "READY_FOR_IIS08_07_MIGRATION" in pre
    assert "IIS08_07_POSTCHECK_PASSED" in post
    assert "SET TRANSACTION READ ONLY" in pre and "SET TRANSACTION READ ONLY" in post
    assert pre.rstrip().endswith("COMMIT;") and post.rstrip().endswith("COMMIT;")
    assert "report_distribution_history" in pre + post + MIGRATION.read_text(encoding="utf-8")
    assert "contype <> 't'" in post
    assert "INDEPENDENT_REVIEW" in post and "ACTIVE_INVESTIGATION" in post
    assert "named_triggers=6" in post
    assert "guard_functions=6" in post
    assert "trg_iis0807_event_pair_guard" in post
