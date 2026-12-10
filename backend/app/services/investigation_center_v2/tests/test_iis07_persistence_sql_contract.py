from __future__ import annotations

import os
import re
from pathlib import Path

import pytest


SERVICE_ROOT = Path(__file__).resolve().parents[1]

TABLES = {
    "ttl_iis_findings_v2",
    "ttl_iis_finding_versions_v2",
    "ttl_iis_finding_evidence_relationships_v2",
    "ttl_iis_finding_materiality_assessments_v2",
    "ttl_iis_conclusions_v2",
    "ttl_iis_conclusion_versions_v2",
    "ttl_iis_conclusion_finding_refs_v2",
    "ttl_iis_conclusion_materiality_assessments_v2",
}


def _package_root() -> Path | None:
    value = os.environ.get("IIS07_0702_PACKAGE_ROOT")
    if not value:
        return None
    root = Path(value).resolve()
    if not root.is_dir():
        pytest.fail(f"IIS07_0702_PACKAGE_ROOT does not exist: {root}")
    return root


def _read_migration() -> str:
    path = SERVICE_ROOT / "sql" / "008_iis_findings_conclusions_foundation.sql"
    assert path.is_file(), f"Missing canonical IIS-07-02 migration source: {path}"
    return path.read_text(encoding="utf-8")


def _read_release_artifact(relative: str) -> str:
    package = _package_root()
    if package is None:
        pytest.skip("IIS07-02 release-package artifacts are optional; set IIS07_0702_PACKAGE_ROOT to validate the extracted release package")
    path = package / relative
    assert path.is_file(), f"Missing IIS-07-02 release artifact: {path}"
    return path.read_text(encoding="utf-8")


def _without_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"--[^\n]*", " ", sql)
    return sql


def test_migration_has_expected_eight_additive_persistence_tables() -> None:
    sql = _read_migration()
    found = set(re.findall(r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+(\w+)", sql, flags=re.I))
    assert found == TABLES
    assert "BEGIN;" in sql.upper()
    assert "SET LOCAL search_path TO public;" in sql
    assert re.search(r"\bCOMMIT\s*;\s*$", sql, flags=re.I)


def test_migration_uses_exact_case_and_scope_composite_foreign_keys() -> None:
    sql = _read_migration()
    assert "REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id)" in sql
    assert "REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number)" in sql
    assert "uq_iis07_scope_version_ref" in sql
    assert "workspace_id INTEGER NOT NULL" in sql
    assert "investigation_id TEXT NOT NULL" in sql


def test_finding_and_conclusion_versions_are_explicitly_chained() -> None:
    sql = _read_migration()
    for constraint in (
        "ck_iis07_finding_version_chain",
        "fk_iis07_finding_version_supersedes",
        "ck_iis07_conclusion_version_chain",
        "fk_iis07_conclusion_version_supersedes",
    ):
        assert constraint in sql
    assert "supersedes_version=finding_version-1" in sql
    assert "supersedes_version=conclusion_version-1" in sql


def test_substantive_outcomes_workflow_states_and_evidence_semantics_are_separate() -> None:
    sql = _read_migration()
    for value in (
        "ESTABLISHED_WITHIN_SCOPE",
        "PARTIALLY_ESTABLISHED",
        "NOT_ESTABLISHED",
        "INCONCLUSIVE",
        "UNABLE_TO_ASSESS",
        "DRAFT",
        "UNDER_REVIEW",
        "APPROVED",
        "SUPERSEDED",
        "WITHDRAWN",
        "OBSERVED",
        "CALCULATED",
        "CORROBORATED",
        "INFERRED",
        "NOT_ESTABLISHED",
        "COMPLETE",
        "PARTIAL",
        "GAP",
        "CONFLICT",
        "STALE",
        "REVISED",
        "UNAVAILABLE",
    ):
        assert value in sql


def test_canonical_relationships_and_exact_finding_references_are_enforced() -> None:
    sql = _read_migration()
    for value in ("SUPPORTS", "CONTRADICTS", "DERIVED_FROM", "LIMITS", "CORROBORATES"):
        assert value in sql
    assert "fk_iis07_finding_relationship_version" in sql
    assert "fk_iis07_conclusion_finding_ref_finding" in sql
    assert "fk_iis07_conclusion_finding_ref_conclusion" in sql


def test_iis_does_not_create_a_competing_claim_verification_verdict() -> None:
    sql = _read_migration()
    assert "claim_verification_reference_json" in sql
    assert "domain'='TVS'" in sql
    assert "object_type'='VERIFICATION_CERTIFICATE'" in sql
    assert "CREATE TABLE IF NOT EXISTS ttl_iis_claim_verifications_v2" not in sql


def test_materiality_assessments_are_scoped_policy_versioned_and_immutable() -> None:
    sql = _read_migration()
    for value in (
        "scope_version_id",
        "scope_version_number",
        "reason_codes_json",
        "policy_code",
        "policy_version",
        "assessed_at",
        "trg_iis07_finding_materiality_immutable",
        "trg_iis07_conclusion_materiality_immutable",
    ):
        assert value in sql
    assert "REFERENCES ttl_iis_finding_versions_v2" in sql
    assert "REFERENCES ttl_iis_conclusion_versions_v2" in sql


def test_versions_only_allow_controlled_workflow_mutations() -> None:
    sql = _read_migration()
    assert "ttl_iis07_finding_version_guard" in sql
    assert "ttl_iis07_conclusion_version_guard" in sql
    assert "NEW.workflow_status IS DISTINCT FROM OLD.workflow_status" in sql
    assert "Invalid IIS-07 finding workflow transition" in sql
    assert "Invalid IIS-07 conclusion workflow transition" in sql
    assert "IIS-07 finding content is immutable" in sql
    assert "IIS-07 conclusion content is immutable" in sql


def test_deferred_integrity_guards_require_finding_relationships_and_conclusion_refs() -> None:
    sql = _read_migration()
    assert "CREATE CONSTRAINT TRIGGER trg_iis07_finding_requires_relationships" in sql
    assert "CREATE CONSTRAINT TRIGGER trg_iis07_conclusion_requires_finding_refs" in sql
    assert "DEFERRABLE INITIALLY DEFERRED" in sql
    assert "at least one canonical evidence relationship" in sql
    assert "at least one exact finding-version reference" in sql


def test_migration_has_no_destructive_table_or_column_operations() -> None:
    sql = _without_comments(_read_migration())
    assert not re.search(r"\bDROP\s+TABLE\b|\bDROP\s+COLUMN\b|\bTRUNCATE\b", sql, flags=re.I)
    assert not re.search(r"\bDELETE\s+FROM\b", sql, flags=re.I)
    assert "ttl_investigation_findings_v2" not in sql


def test_preflight_is_read_only_and_checks_parent_identity_and_existing_targets() -> None:
    sql = _without_comments(_read_release_artifact("sql/IIS07_NEON_PREFLIGHT.sql"))
    assert "ttl_investigation_cases_v2" in sql
    assert "ttl_iis_scope_versions_v2" in sql
    assert "ttl_iis_analysis_workpapers_v2" in sql
    assert "data_type='integer'" in sql
    assert "data_type='text'" in sql
    assert "READY_FOR_IIS07_0702_MIGRATION" in sql
    assert "i.indisunique" in sql
    assert "tbl.relname='ttl_investigation_cases_v2'" in sql
    assert "tbl.relname='ttl_iis_scope_versions_v2'" in sql
    assert not re.search(r"\bCREATE\s+(TABLE|INDEX|TRIGGER|FUNCTION)\b|\bALTER\s+TABLE\b|\bINSERT\s+INTO\b|\bUPDATE\s+\w+\s+SET\b|\bDELETE\s+FROM\b|\bDROP\s+(TABLE|INDEX|COLUMN)\b", sql, flags=re.I)


def test_postcheck_is_read_only_and_checks_all_tables_indexes_triggers_and_key_constraints() -> None:
    sql = _without_comments(_read_release_artifact("sql/IIS07_NEON_POSTCHECK.sql"))
    for table in TABLES:
        assert table in sql
    for trigger in (
        "trg_iis07_finding_anchor_immutable",
        "trg_iis07_finding_version_delete_guard",
        "trg_iis07_finding_version_update_guard",
        "trg_iis07_finding_relationship_immutable",
        "trg_iis07_finding_materiality_immutable",
        "trg_iis07_conclusion_anchor_immutable",
        "trg_iis07_conclusion_version_delete_guard",
        "trg_iis07_conclusion_version_update_guard",
        "trg_iis07_conclusion_refs_immutable",
        "trg_iis07_conclusion_materiality_immutable",
        "trg_iis07_finding_requires_relationships",
        "trg_iis07_conclusion_requires_finding_refs",
    ):
        assert trigger in sql
    assert "IIS07_0702_POSTCHECK_PASSED" in sql
    assert "fk_iis07_finding_version_supersedes" in sql
    assert "fk_iis07_finding_materiality_version" in sql
    assert "fk_iis07_conclusion_finding_ref_finding" in sql
    assert "ck_iis07_conclusion_materiality_reasons" in sql
    assert "c.conrelid=to_regclass('public.' || expected.table_name)" in sql
    assert "t.tgrelid=to_regclass('public.' || expected.table_name)" in sql
    assert "i.tablename=expected.table_name" in sql
    assert not re.search(r"\bCREATE\s+(TABLE|INDEX|TRIGGER|FUNCTION)\b|\bALTER\s+TABLE\b|\bINSERT\s+INTO\b|\bUPDATE\s+\w+\s+SET\b|\bDELETE\s+FROM\b|\bDROP\s+(TABLE|INDEX|COLUMN)\b", sql, flags=re.I)


def test_iis07_0702_artifacts_do_not_use_alembic_or_touch_router_and_service() -> None:
    package = _package_root()
    if package is None:
        pytest.skip("IIS-07-02 release payload manifest is optional; set IIS07_0702_PACKAGE_ROOT to validate the extracted release package")
    migration = (package / "payload/backend/app/services/investigation_center_v2/sql/008_iis_findings_conclusions_foundation.sql").read_text(encoding="utf-8").lower()
    assert "alembic_version" not in migration
    assert not (package / "payload/backend/app/api/routes/investigation_center_v2.py").exists()
    assert not (package / "payload/backend/app/services/investigation_center_v2/service.py").exists()
