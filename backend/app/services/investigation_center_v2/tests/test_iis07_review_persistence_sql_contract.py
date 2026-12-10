import os
from pathlib import Path


SERVICE_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = Path(os.environ["IIS07_0704_PACKAGE_ROOT"]).resolve() if os.environ.get("IIS07_0704_PACKAGE_ROOT") else None
SQL = SERVICE_ROOT / "sql" / "009_iis_finding_review_and_approval.sql"
PREFLIGHT = PACKAGE_ROOT / "sql" / "IIS07_0704_NEON_PREFLIGHT.sql" if PACKAGE_ROOT else None
POSTCHECK = PACKAGE_ROOT / "sql" / "IIS07_0704_NEON_POSTCHECK.sql" if PACKAGE_ROOT else None


def _require_release_package() -> None:
    if PACKAGE_ROOT is None:
        import pytest
        pytest.skip("IIS-07-04 release preflight/postcheck are optional; set IIS07_0704_PACKAGE_ROOT to validate the extracted release package")
    if not PACKAGE_ROOT.is_dir():
        raise AssertionError(f"IIS07_0704_PACKAGE_ROOT does not exist: {PACKAGE_ROOT}")


def test_migration_has_four_separate_immutable_record_ledgers():
    sql = SQL.read_text(encoding="utf-8")
    expected = (
        "ttl_iis_finding_reviews_v2", "ttl_iis_finding_decisions_v2",
        "ttl_iis_conclusion_reviews_v2", "ttl_iis_conclusion_decisions_v2",
    )
    for table in expected:
        assert f"CREATE TABLE {table}" in sql
    assert "CREATE OR REPLACE FUNCTION ttl_iis07_review_append_only_guard" in sql
    assert sql.count("EXECUTE FUNCTION ttl_iis07_review_append_only_guard()") == 4


def test_final_decisions_require_exact_recommendation_review_foreign_key():
    sql = SQL.read_text(encoding="utf-8")
    assert "fk_iis07_finding_decision_review" in sql
    assert "fk_iis07_conclusion_decision_review" in sql
    assert "review_decision='RECOMMEND'" in sql
    assert "uq_iis07_finding_one_decision" in sql
    assert "uq_iis07_conclusion_one_decision" in sql


def test_review_records_preserve_exact_record_payload_hash():
    sql = SQL.read_text(encoding="utf-8")
    assert sql.count("record_payload_hash CHAR(64) NOT NULL") == 4
    assert "NEW.record_payload_hash" in sql
    assert "r_hash IS DISTINCT FROM v_hash" in sql


def test_deferred_validators_bind_reviewer_and_approver_to_case_assignments():
    sql = SQL.read_text(encoding="utf-8")
    assert "'REVIEWER', 'REVIEW'" in sql
    assert "'APPROVER', 'APPROVE'" in sql
    assert "NEW.reviewer_user_id IN" in sql
    assert "NEW.approver_user_id IN" in sql
    assert "ttl_iis07_assignment_eligible" in sql
    assert "ttl_iis07_has_active_conflict" in sql
    assert "a.access_boundary_json->'subject_reference' = v_case.subject_reference_json" in sql
    assert "Finding review record must be paired with its case event" in sql
    assert "Conclusion review record must be paired with its case event" in sql
    assert "Finding final decision must be paired with its case event" in sql
    assert "Conclusion final decision must be paired with its case event" in sql
    assert sql.count("An exact version submission event is required before independent review or approval") == 4
    assert "COALESCE(x->>'reference_type','') <> 'EVIDENCE_RELATIONSHIP'" in sql
    assert "COALESCE(x->>'reference_type','') <> 'FINDING_VERSION'" in sql
    assert sql.count("CREATE CONSTRAINT TRIGGER trg_iis07_") == 4


def test_preflight_is_read_only_and_checks_expected_dependencies():
    _require_release_package()
    sql = PREFLIGHT.read_text(encoding="utf-8")
    assert "READY_FOR_IIS07_0704_MIGRATION" in sql
    assert "CREATE TABLE" not in sql.upper()
    for name in ("ttl_iis_case_access_v2", "ttl_investigation_events_v2",
                 "ttl_iis_finding_versions_v2", "ttl_iis_conclusion_versions_v2"):
        assert name in sql


def test_postcheck_maps_constraints_and_triggers_to_expected_tables():
    _require_release_package()
    sql = POSTCHECK.read_text(encoding="utf-8")
    assert "IIS07_0704_POSTCHECK_PASSED" in sql
    assert "c.conrelid=('public.' || expected.table_name)::regclass" in sql
    assert "t.tgrelid=('public.' || expected.table_name)::regclass" in sql
    assert "ix_iis07_finding_reviews_version_time" in sql
    assert "idx.relname=expected.index_name" in sql
    assert "ttl_iis_finding_decisions_v2" in sql
    assert "ttl_iis07_finding_decisions_v2" not in sql
    assert "ttl_iis07_assignment_eligible" in sql


def test_migration_is_direct_transactional_sql_not_alembic():
    sql = SQL.read_text(encoding="utf-8")
    assert sql.strip().startswith("-- TTL IIS V2")
    assert "BEGIN;" in sql and "COMMIT;" in sql
    assert "SET LOCAL search_path TO public" in sql
    assert "alembic" not in sql.lower()


def _postcheck_pairs(alias: str) -> set[tuple[str, str]]:
    _require_release_package()
    sql = POSTCHECK.read_text(encoding="utf-8")
    marker = f") AS expected(table_name,{alias})"
    end = sql.index(marker)
    start = sql.rfind("FROM (VALUES", 0, end)
    assert start >= 0
    body = sql[start + len("FROM (VALUES"):end]
    import re
    return set(re.findall(r"\('([^']+)','([^']+)'\)", body))


def test_postcheck_ownership_maps_cover_every_declared_constraint_index_and_trigger():
    import re

    sql = SQL.read_text(encoding="utf-8")
    constraints = set()
    for match in re.finditer(r"CREATE TABLE\s+(\w+)\s*\((.*?)\n\);", sql, re.I | re.S):
        constraints.update((match.group(1), name) for name in re.findall(
            r"^\s*CONSTRAINT\s+(\w+)", match.group(2), re.I | re.M
        ))
    indexes = set((match.group(2), match.group(1)) for match in re.finditer(
        r"^CREATE (?:UNIQUE )?INDEX\s+(\w+)\s+ON\s+(\w+)", sql, re.I | re.M
    ))
    triggers = set((match.group(2), match.group(1)) for match in re.finditer(
        r"^CREATE (?:CONSTRAINT )?TRIGGER\s+(\w+).*?\bON\s+(\w+)",
        sql, re.I | re.M | re.S
    ))
    assert constraints == _postcheck_pairs("constraint_name")
    assert indexes == _postcheck_pairs("index_name")
    assert triggers == _postcheck_pairs("trigger_name")


def test_case_composite_index_validation_uses_zero_based_catalog_key_positions():
    _require_release_package()
    preflight = PREFLIGHT.read_text(encoding="utf-8")
    migration = SQL.read_text(encoding="utf-8")
    for text in (preflight, migration):
        assert "i.indnkeyatts = 2" in text
        assert "i.indkey[0] = (SELECT attnum" in text
        assert "i.indkey[1] = (SELECT attnum" in text
        assert "i.indkey::smallint[] = ARRAY[" not in text
    assert "zero-based" in preflight.lower()
    assert "zero-based" in migration.lower()

def test_catalog_queries_order_by_source_expressions_not_cast_output_aliases():
    _require_release_package()
    preflight = PREFLIGHT.read_text(encoding="utf-8")
    postcheck = POSTCHECK.read_text(encoding="utf-8")

    assert "ORDER BY conrelid::regclass::text, conname;" in preflight
    assert "ORDER BY c.conrelid::regclass::text, c.conname;" in postcheck
    assert "ORDER BY t.tgrelid::regclass::text, t.tgname;" in postcheck

    # PostgreSQL resolves an output alias only as a standalone ORDER BY item;
    # wrapping it in ::text causes it to be treated as an input column.
    for sql in (preflight, postcheck):
        assert "ORDER BY owning_table::text" not in sql
