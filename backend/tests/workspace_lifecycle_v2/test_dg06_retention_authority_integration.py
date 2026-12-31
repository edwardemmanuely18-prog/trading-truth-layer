from __future__ import annotations

import re
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
MIGRATION_DIR = REPO / "backend/sql/workspace_lifecycle_v2/batch_4"
APPLY = MIGRATION_DIR / "01_DG06_WLC_RETENTION_AUTHORITY_APPLY.sql"
PREFLIGHT = MIGRATION_DIR / "00_DG06_WLC_RETENTION_AUTHORITY_PREFLIGHT_READ_ONLY.sql"
POSTCHECK = MIGRATION_DIR / "02_DG06_WLC_RETENTION_AUTHORITY_POSTCHECK_READ_ONLY.sql"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def test_dg06_migration_is_one_additive_read_only_collector_replacement():
    sql = _read(APPLY)
    upper = sql.upper()
    assert upper.count("CREATE OR REPLACE FUNCTION PUBLIC.TTL_WLC_COLLECT_DISPOSITION_EVIDENCE_V2") == 1
    assert re.search(r"(?s)END;\s*\$dg06_wlc_guard\$;", sql)
    assert "$function$;" in sql
    for forbidden in (
        "CREATE TABLE", "ALTER TABLE", "DROP TABLE", "DROP CONSTRAINT",
        "CREATE POLICY", "DROP POLICY", "DELETE FROM", "TRUNCATE TABLE",
    ):
        assert forbidden not in upper
    assert not re.search(r"(?im)^\s*(?:GRANT|REVOKE)\b", sql)
    assert "UPDATE PUBLIC.TTL_DG_RETENTION_POLICY_VERSIONS_V2" not in upper
    assert "SET STATUS = 'APPROVED'" not in upper
    assert "ck_ttl_dg_retention_status" in sql
    assert "neondb_owner" in sql and "ttl_app_runtime" in sql


def test_dg06_wlc_uses_exact_dg05_current_approval_chain():
    sql = _read(APPLY)
    body = sql.split("CREATE OR REPLACE FUNCTION public.ttl_wlc_collect_disposition_evidence_v2", 1)[1]
    body = body.split("$function$;", 1)[0]
    for required in (
        "ttl_dg_retention_policy_current_v2",
        "ttl_dg_retention_policy_activation_events_v2",
        "ttl_dg_retention_policy_submissions_v2",
        "ttl_dg_retention_policy_decisions_v2",
        "ttl_dg_retention_policy_versions_v2",
        "current_policy.workspace_id = p_workspace_id",
        "current_policy.activation_event_id",
        "activation.activation_event_id = current_policy.activation_event_id",
        "submission.submission_id = activation.submission_id",
        "decision.decision_id = activation.decision_id",
        "decision.decision_code = 'APPROVED'",
        "activation.decision_code = 'APPROVED'",
        "v.effective_from IS NOT NULL",
        "v.effective_from <= statement_timestamp()",
    ):
        assert required in body
    assert "v.status='APPROVED'" not in body
    assert "immutable DRAFT records" in body


def test_dg06_preflight_and_postcheck_are_read_only_and_assert_the_draft_contract():
    preflight = _read(PREFLIGHT)
    postcheck = _read(POSTCHECK)
    for sql in (preflight, postcheck):
        upper = sql.upper()
        assert "BEGIN READ ONLY" in upper
        assert "ROLLBACK;" in upper
        assert "UPDATE " not in upper
        assert "INSERT INTO " not in upper
        assert "DELETE FROM " not in upper
    assert "ck_ttl_dg_retention_status" in preflight
    assert "((status)::text = ''DRAFT''::text)" in preflight
    assert "legacy_status_approved_check_absent" in postcheck
    assert "public_execute" in postcheck
    assert "uses_current_policy_projection" in postcheck
