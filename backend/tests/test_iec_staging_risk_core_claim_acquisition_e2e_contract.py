"""Static and import-free safety-contract tests for the risk-core staging E2E harness."""
from pathlib import Path
import re

BACKEND = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND.parent
RUNNER = BACKEND / "tests" / "iec_staging_risk_core_claim_acquisition_e2e.py"
PARENT = BACKEND / "scripts" / "run_iec_staging_risk_core_claim_acquisition_e2e.ps1"
LEGACY_MIGRATION = BACKEND / "scripts" / "run_iec_checkpoint_migration_staging.ps1"
LEGACY_HELPER = BACKEND / "scripts" / "iec_staging_checkpoint_migration.py"
SQL_ROOT = REPO_ROOT / "database" / "neon" / "iec"
AUDIT_SQL = SQL_ROOT / "01_iec_checkpoint_schema_audit.sql"
APPLY_SQL = SQL_ROOT / "02_create_iec_institutional_acquisition_checkpoints.sql"
VERIFY_SQL = SQL_ROOT / "03_verify_iec_checkpoint_schema.sql"


def test_risk_runner_is_exact_fixture_only_and_two_page_contract():
    source = RUNNER.read_text(encoding="utf-8")
    assert 'FIXTURE_BASE_URL = "http://127.0.0.1:8877"' in source
    assert 'SYSTEM_ID = "risk-core"' in source
    assert 'SCHEMA_VERSION = "risk-v1"' in source
    assert '"record_types": ["RISK_SNAPSHOT"]' in source
    assert '"source_metric_keys": ["var_99_1d"]' in source
    assert '"source_snapshot_id": self.source_snapshot_id' in source
    assert "self.cursor_page_2" in source


def test_risk_runner_requires_direct_sql_schema_and_managed_cursor_key_before_tenant_creation():
    source = RUNNER.read_text(encoding="utf-8")
    assert "FernetCursorProtector.from_environment()" in source
    assert 'CHECKPOINT_TABLE = "iec_institutional_acquisition_checkpoints"' in source
    assert '"registered_evidence_refs_json"' in source
    assert '"registered_source_metric_refs_json"' in source
    assert "CHECKPOINT_REQUIRED_INDEXES" in source
    assert "CHECKPOINT_REQUIRED_CONSTRAINTS" in source
    assert "DIRECT_SQL_CHECKPOINT_SCHEMA_CONTRACT: PASS" in source
    assert "alembic_version" not in source.lower()
    assert source.index("_staging_checkpoint_preflight(engine)") < source.index("SYNTHETIC_RISK_OWNER_AND_WORKSPACE_CREATED")


def test_risk_runner_proves_durable_raw_metric_lineage_and_replay():
    source = RUNNER.read_text(encoding="utf-8")
    for marker in (
        "CANONICAL_RAW_PAYLOAD_READBACK: PASS",
        "CANONICAL_SOURCE_METRIC_READBACK: PASS",
        "TYPED_INPUT_LINEAGE_TO_SAME_PAGE_RAW_EVIDENCE: PASS",
        "COMPLETED_RISK_REQUEST_IDEMPOTENT_REPLAY: PASS",
        "SYNTHETIC_RISK_TENANT_CLEANUP: PASS",
        "RISK_CHECKPOINT_BASELINE_RESTORED: True",
    ):
        assert marker in source


def test_risk_runner_keeps_verification_and_claim_lifecycle_out_of_scope():
    source = RUNNER.read_text(encoding="utf-8")
    assert '"claim_sufficiency_evaluated") is False' in source
    assert '"tvs_verdict") is None' in source
    assert '"claim_lifecycle_mutated") is False' in source
    assert "materialization" in source.lower()


def test_risk_parent_has_explicit_consent_hidden_database_url_and_exact_target_guard():
    source = PARENT.read_text(encoding="utf-8")
    assert "RUN_SYNTHETIC_RISK_CORE_STAGING_E2E" in source
    assert "-AsSecureString" in source
    assert "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech" in source
    assert "neondb" in source
    assert "TTL_IEC_CLAIM_ACQUISITION_ENABLED" in source
    assert "TTL_IEC_CURSOR_ENCRYPTION_KEY" in source
    assert "iec_staging_risk_core_claim_acquisition_e2e.py" in source


def test_direct_sql_apply_is_transactional_guarded_and_includes_checkpoint_contract():
    source = APPLY_SQL.read_text(encoding="utf-8").lower()
    assert source.lstrip().startswith("-- ttl iec checkpoint table")
    assert "begin;" in source and "commit;" in source
    assert "current_database() <> 'neondb'" in source
    assert "to_regclass('public.v2_evidence_registry') is null" in source
    assert "uq_v2_evidence_registry_workspace_hash" in source
    assert "to_regclass('public.iec_institutional_acquisition_checkpoints') is not null" in source
    assert "registered_evidence_refs_json json not null" in source
    assert "registered_source_metric_refs_json json not null" in source
    assert "ix_iec_checkpoint_scope_state" in source
    assert "ix_iec_checkpoint_lease" in source
    assert "ix_iec_checkpoint_expiry" in source


def test_direct_sql_audit_is_read_only_and_does_not_use_alembic_revision():
    source = AUDIT_SQL.read_text(encoding="utf-8").lower()
    assert "current_database()" in source
    assert "information_schema.columns" in source
    assert "pg_indexes" in source
    assert "pg_constraint" in source
    assert not re.search(r"\b(create|alter|insert|update|delete|drop|truncate)\s+(table|index|into|public|from|column)\b", source)


def test_post_apply_verification_contains_all_critical_columns_and_indexes():
    source = VERIFY_SQL.read_text(encoding="utf-8").lower()
    for token in (
        "registered_evidence_refs_json", "registered_source_metric_refs_json",
        "checkpoint_key", "cursor_ciphertext", "seen_cursor_fingerprints_json",
        "ck_iec_checkpoint_state", "ck_iec_checkpoint_counters_nonnegative",
        "ck_iec_checkpoint_version_positive", "ix_iec_checkpoint_scope_state",
        "ix_iec_checkpoint_lease", "ix_iec_checkpoint_expiry",
        "uq_v2_evidence_registry_workspace_hash",
    ):
        assert token in source


def test_old_alembic_migration_entrypoints_fail_closed_for_direct_sql_project():
    ps1 = LEGACY_MIGRATION.read_text(encoding="utf-8").lower()
    helper = LEGACY_HELPER.read_text(encoding="utf-8").lower()
    assert "direct sql" in ps1 and "disabled" in ps1
    assert "direct sql" in helper and "disabled" in helper
    assert "command.upgrade" not in helper
    assert "alembic_version" not in helper


def test_risk_claim_window_is_bounded_to_fixture_advertised_history():
    source = RUNNER.read_text(encoding="utf-8")
    # Capabilities advertise history through self.now. The request window must not
    # extend five minutes beyond that bound or route planning correctly rejects it.
    assert "end = _iso(self.now)" in source
    assert re.search(r"^\s*end = now\s*$", source, re.MULTILINE)
    assert "end = now + timedelta(minutes=5)" not in source
