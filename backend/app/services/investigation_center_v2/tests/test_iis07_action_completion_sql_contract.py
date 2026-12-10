from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = SERVICE_ROOT / "sql" / "011_iis_action_completion_evidence_validation_resolution.sql"
PACKAGE_ROOT = Path(os.environ["IIS07_0706_PACKAGE_ROOT"]).resolve() if os.environ.get("IIS07_0706_PACKAGE_ROOT") else None


def _maps(sql: str):
    tables = []
    for table, body in re.findall(r"CREATE TABLE\s+(\w+)\s*\((.*?)\n\);", sql, re.S | re.I):
        tables.append((table, re.findall(r"\bCONSTRAINT\s+(\w+)", body)))
    indexes = [(table, name) for name, table in re.findall(r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(\w+)\s+ON\s+(\w+)", sql, re.I)]
    triggers = []
    for match in re.finditer(r"CREATE\s+(?:CONSTRAINT\s+)?TRIGGER\s+(\w+)(.*?)FOR EACH ROW", sql, re.S | re.I):
        owner = re.search(r"\bON\s+(\w+)", match.group(0), re.I)
        if owner:
            triggers.append((owner.group(1), match.group(1)))
    functions = re.findall(r"CREATE OR REPLACE FUNCTION\s+(\w+)\s*\(", sql, re.I)
    columns = []
    for table, body in re.findall(r"CREATE TABLE\s+(\w+)\s*\((.*?)\n\);", sql, re.S | re.I):
        for line in body.splitlines():
            m = re.match(r"\s*([a-z_][a-z0-9_]*)\s+(?:TEXT|INTEGER|VARCHAR\(\d+\)|CHAR\(\d+\)|JSONB|TIMESTAMPTZ)(?:\s|,|$)", line, re.I)
            if m:
                columns.append((table, m.group(1)))
    return tables, columns, indexes, triggers, functions


def test_migration_is_additive_transactional_and_has_four_completion_ledgers():
    sql = MIGRATION.read_text(encoding="utf-8")
    tables, *_ = _maps(sql)
    assert {table for table, _ in tables} == {
        "ttl_iis_action_completion_submissions_v2",
        "ttl_iis_action_completion_evidence_v2",
        "ttl_iis_action_completion_validations_v2",
        "ttl_iis_action_resolution_assessments_v2",
    }
    upper = sql.upper()
    assert upper.lstrip().startswith("--")
    assert "BEGIN;" in upper and "SET LOCAL SEARCH_PATH TO PUBLIC;" in upper and upper.rstrip().endswith("COMMIT;")
    assert "DROP TABLE" not in upper and "TRUNCATE" not in upper
    assert not re.search(r"ALTER\s+TABLE\s+\w+\s+DROP\s+COLUMN", upper)


def test_completion_evidence_persists_only_canonical_reference_identity_not_payload():
    sql = MIGRATION.read_text(encoding="utf-8")
    evidence_table = re.search(r"CREATE TABLE ttl_iis_action_completion_evidence_v2\s*\((.*?)\n\);", sql, re.S).group(1)
    assert "canonical_evidence_id" in evidence_table
    assert "evidence_version" in evidence_table
    assert "evidence_hash" in evidence_table
    assert "evidence_identity_snapshot_json" in evidence_table
    for forbidden in ("canonical_payload", "artifact_bytes", "raw_content", "source_payload"):
        assert forbidden not in evidence_table
    assert "Evidence payloads remain canonical in Evidence Registry" in sql


def test_submission_and_validation_bind_exact_action_version_and_case_evidence_link():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "fk_iis07_06_submission_action_scope" in sql
    assert "fk_iis07_06_completion_evidence_registry_link" in sql
    assert "uq_iis_evidence_link_case_identity" in sql
    assert "NEW.canonical_evidence_id IS DISTINCT FROM v_link.canonical_evidence_id" in sql
    assert "NEW.evidence_version IS DISTINCT FROM v_link.evidence_version" in sql
    assert "NEW.evidence_hash) IS DISTINCT FROM lower(v_link.evidence_hash)" in sql


def test_independent_validation_requires_reviewer_assignment_and_separation():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "'REVIEWER','REVIEW',NEW.validated_at" in sql
    assert "NEW.validator_user_id IN" in sql
    assert "case initiator, action creator, owner and evidence submitter" in sql
    assert "ttl_iis07_has_active_conflict" in sql


def test_issue_resolution_requires_exact_accepted_validation_for_exact_action_version():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "NEW.resolution_status='RESOLVED'" in sql
    assert "v.decision='ACCEPT'" in sql
    assert "s.action_version=NEW.action_version" in sql
    assert "completion_validation_status<>'VALIDATED'" in sql
    assert "current_status<>'COMPLETED'" in sql
    assert "Issue resolution is a separate append-only assessment" in sql


def test_action_state_event_pair_requires_exact_ledger_identity():
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert "completion_submission_id" in sql
    assert "validation_id" in sql
    assert "resolution_assessment_id" in sql
    assert "create or replace function ttl_iis07_05_action_event_pair_guard" in sql
    previous_migration = SERVICE_ROOT / "sql/010_iis_recommendations_actions_lifecycle.sql"
    assert previous_migration.is_file(), f"Missing predecessor migration source: {previous_migration}"
    assert "trg_iis07_05_action_event_pair" in previous_migration.read_text(encoding="utf-8")


def test_0706_preflight_contains_prior_0705_action_event_trigger():
    if PACKAGE_ROOT is None:
        pytest.skip("IIS-07-06 release preflight is optional; set IIS07_0706_PACKAGE_ROOT to validate the extracted release package")
    if not PACKAGE_ROOT.is_dir():
        pytest.fail(f"IIS07_0706_PACKAGE_ROOT does not exist: {PACKAGE_ROOT}")
    preflight = PACKAGE_ROOT / "sql/IIS07_0706_NEON_PREFLIGHT.sql"
    assert preflight.is_file(), f"Missing IIS-07-06 preflight: {preflight}"
    assert "trg_iis07_05_action_event_pair" in preflight.read_text(encoding="utf-8")


def test_read_only_preflight_and_postcheck_match_all_expected_owners():
    if PACKAGE_ROOT is None:
        pytest.skip("IIS-07-06 release preflight/postcheck are optional; set IIS07_0706_PACKAGE_ROOT to validate the extracted release package")
    if not PACKAGE_ROOT.is_dir():
        pytest.fail(f"IIS07_0706_PACKAGE_ROOT does not exist: {PACKAGE_ROOT}")
    pre = (PACKAGE_ROOT / "sql/IIS07_0706_NEON_PREFLIGHT.sql").read_text(encoding="utf-8")
    post = (PACKAGE_ROOT / "sql/IIS07_0706_NEON_POSTCHECK.sql").read_text(encoding="utf-8")
    sql = MIGRATION.read_text(encoding="utf-8")
    tables, columns, indexes, triggers, functions = _maps(sql)
    constraints = [(table, name) for table, names in tables for name in names]
    assert pre.startswith("-- IIS-07 Batch 07-06 read-only")
    assert "BEGIN READ ONLY;" in pre and "READY_FOR_IIS07_0706_MIGRATION" in pre
    assert "BEGIN READ ONLY;" in post and "IIS07_0706_POSTCHECK_PASSED" in post
    for table, name in constraints + indexes + triggers:
        assert f"('{table}','{name}')" in post or f"('{table}', '{name}')" in post, (table, name)
    for function in functions:
        assert f"'{function}'" in post
    assert len(tables) == 4 and len(columns) == 52 and len(constraints) == 36
    assert len(indexes) == 4 and len(triggers) == 9 and len(functions) == 7


def test_preflight_stops_on_partial_deployment_and_checks_0705_event_trigger():
    if PACKAGE_ROOT is None:
        pytest.skip("IIS-07-06 release preflight is optional; set IIS07_0706_PACKAGE_ROOT to validate the extracted release package")
    if not PACKAGE_ROOT.is_dir():
        pytest.fail(f"IIS07_0706_PACKAGE_ROOT does not exist: {PACKAGE_ROOT}")
    pre = (PACKAGE_ROOT / "sql/IIS07_0706_NEON_PREFLIGHT.sql").read_text(encoding="utf-8")
    for target in (
        "ttl_iis_action_completion_submissions_v2", "ttl_iis_action_completion_evidence_v2",
        "ttl_iis_action_completion_validations_v2", "ttl_iis_action_resolution_assessments_v2",
    ):
        assert f"public.{target}" in pre
    assert "trg_iis07_05_action_event_pair" in pre
    assert "ttl_iis07_assignment_eligible" in pre
    assert "ttl_iis07_has_active_conflict" in pre


def test_case_identity_parent_key_is_checked_as_unique_index_not_pg_constraint():
    sql = MIGRATION.read_text(encoding="utf-8")
    # IIS-01 creates this as a standalone unique index; it is not a pg_constraint row.
    assert "FROM pg_index i" in sql
    assert "idx.relname='uq_iis_cases_workspace_investigation'" in sql
    assert "i.indnkeyatts=2" in sql
    assert "i.indkey[0]=" in sql and "i.indkey[1]=" in sql


def test_0706_preflight_checks_case_identity_parent_key_as_unique_index():
    if PACKAGE_ROOT is None:
        pytest.skip("IIS-07-06 release preflight is optional; set IIS07_0706_PACKAGE_ROOT to validate the extracted release package")
    if not PACKAGE_ROOT.is_dir():
        pytest.fail(f"IIS07_0706_PACKAGE_ROOT does not exist: {PACKAGE_ROOT}")
    preflight_path = PACKAGE_ROOT / "sql/IIS07_0706_NEON_PREFLIGHT.sql"
    assert preflight_path.is_file(), f"Missing IIS-07-06 preflight: {preflight_path}"
    preflight = preflight_path.read_text(encoding="utf-8")
    assert "FROM pg_index i" in preflight
    assert "pg_constraint WHERE conrelid='public.ttl_investigation_cases_v2'::regclass AND conname='uq_iis_cases_workspace_investigation'" not in preflight
    assert "UNIQUE INDEX" in preflight
