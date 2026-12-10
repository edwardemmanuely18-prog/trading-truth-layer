from pathlib import Path


def test_iis02_sql_is_additive_and_creates_authority_scope_ledger():
    sql_path = Path(__file__).resolve().parents[1] / "sql" / "003_iis_authority_mandate_scope.sql"
    sql = sql_path.read_text(encoding="utf-8").upper()
    assert "ALTER TABLE TTL_INVESTIGATION_CASES_V2" in sql
    assert "ADD COLUMN IF NOT EXISTS AUTHORITY_STATUS" in sql
    assert "CREATE TABLE IF NOT EXISTS TTL_IIS_MANDATES_V2" in sql
    assert "CREATE TABLE IF NOT EXISTS TTL_IIS_JURISDICTION_ASSESSMENTS_V2" in sql
    assert "CREATE TABLE IF NOT EXISTS TTL_IIS_SCOPE_VERSIONS_V2" in sql
    assert "CREATE TABLE IF NOT EXISTS TTL_IIS_AUTHORITY_DECISIONS_V2" in sql
    assert "DROP TABLE" not in sql
    assert "TRUNCATE" not in sql


def test_sql_has_database_guards_for_immutable_authority_records():
    sql_path = Path(__file__).resolve().parents[1] / "sql" / "003_iis_authority_mandate_scope.sql"
    sql = sql_path.read_text(encoding="utf-8").upper()
    assert "TRG_TTL_IIS_MANDATE_PAYLOAD_IMMUTABLE" in sql
    assert "TRG_TTL_IIS_SCOPE_PAYLOAD_IMMUTABLE" in sql
    assert "TRG_TTL_IIS_AUTHORITY_DECISIONS_IMMUTABLE" in sql


def test_authority_state_and_scope_versions_are_governed():
    sql_path = Path(__file__).resolve().parents[1] / "sql" / "003_iis_authority_mandate_scope.sql"
    sql = sql_path.read_text(encoding="utf-8").upper()
    assert "AUTHORITY_STATUS IN ('PENDING', 'DRAFT', 'SUBMITTED', 'AUTHORIZED', 'REJECTED')" in sql
    assert "UNIQUE INDEX IF NOT EXISTS UQ_IIS_SCOPE_ONE_APPROVED_CURRENT" in sql
    assert "TRG_TTL_IIS_JURISDICTION_IMMUTABLE" in sql
    assert "TRG_TTL_IIS_AUTHORITY_DECISIONS_IMMUTABLE" in sql


def test_sql_enforces_workspace_case_and_mandate_consistency():
    sql_path = Path(__file__).resolve().parents[1] / "sql" / "003_iis_authority_mandate_scope.sql"
    sql = sql_path.read_text(encoding="utf-8").upper()
    for constraint in (
        "FK_IIS_JURISDICTION_MANDATE_CASE",
        "FK_IIS_SCOPE_MANDATE_CASE",
        "FK_IIS_DECISION_MANDATE_CASE",
        "FK_IIS_DECISION_SCOPE_CASE",
    ):
        assert constraint in sql
    assert "UQ_IIS_MANDATE_REFERENCE" in sql
    assert "UQ_IIS_SCOPE_REFERENCE" in sql

