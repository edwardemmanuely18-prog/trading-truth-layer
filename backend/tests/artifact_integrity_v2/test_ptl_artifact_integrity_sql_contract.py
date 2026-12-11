from __future__ import annotations

from pathlib import Path


def _sql_root() -> Path:
    return Path(__file__).resolve().parents[2] / "app" / "services" / "public_trust_layer_v2" / "sql"


def test_ptl_preflight_is_read_only_and_checks_runtime_rls_acl_and_collisions():
    sql = (_sql_root() / "014_ptl_artifact_integrity_link_v2_preflight.sql").read_text(encoding="utf-8")
    normalized = sql.upper()
    assert "BEGIN READ ONLY" in normalized
    assert "ROLLBACK;" in normalized
    assert "TTL_PT L" not in normalized
    assert "TTL_PT L" not in normalized
    assert "TTL_APP_RUNTIME" in normalized
    assert "AUDIT_EVENTS" in normalized
    assert "PG_POLICIES" in normalized
    assert "UNIQUE_INDEX_COLLISION" in normalized
    result_8 = normalized.split("-- RESULT 8:", 1)[1]
    assert "INTEGRITY_LINK_COLUMNS_PRESENT" in result_8
    assert "WHERE INTEGRITY_ARTIFACT_ID IS NULL" not in result_8
    assert "TTL_ARTIFACT_INTEGRITY_SIGNING_KEY_EVENTS_V2" in normalized


def test_ptl_install_is_additive_and_keeps_runtime_acl_and_rls_unchanged():
    sql = (_sql_root() / "014_ptl_artifact_integrity_link_v2_install.sql").read_text(encoding="utf-8")
    normalized = sql.upper()
    assert "ALTER TABLE PUBLIC.TTL_PTL_ARTIFACTS_V2" in normalized
    for column in ("INTEGRITY_ARTIFACT_ID", "INTEGRITY_ARTIFACT_VERSION", "INTEGRITY_MANIFEST_SHA256", "INTEGRITY_SIGNING_KEY_ID"):
        assert column in normalized
    assert "FOREIGN KEY (WORKSPACE_ID, INTEGRITY_ARTIFACT_ID, INTEGRITY_ARTIFACT_VERSION)" in normalized
    assert "CREATE UNIQUE INDEX UQ_TTL_PTL_ARTIFACT_INTEGRITY_RECORD_V2" in normalized
    assert "CREATE CONSTRAINT TRIGGER TRG_TTL_PTL_VALIDATE_ARTIFACT_INTEGRITY_LINK_V2" in normalized
    assert "DEFERRABLE INITIALLY DEFERRED" in normalized
    assert "INTEGRITY_MANIFEST_SHA256 IS NOT NULL" in normalized
    assert "SECURITY INVOKER" in normalized
    assert "SECURITY DEFINER" not in normalized
    assert "GRANT " not in normalized
    assert "REVOKE " not in normalized
    assert "ALTER TABLE PUBLIC.TTL_PTL_ARTIFACTS_V2 FORCE ROW LEVEL SECURITY" not in normalized
    assert "ALTER TABLE PUBLIC.AUDIT_EVENTS FORCE ROW LEVEL SECURITY" not in normalized
    assert "CREATE POLICY" not in normalized
    assert "DELETE FROM" not in normalized
    assert "UPDATE PUBLIC.TTL_PTL_ARTIFACTS_V2" not in normalized


def test_ptl_deferred_trigger_binds_exact_shared_record_and_same_transaction_audit_event():
    sql = (_sql_root() / "014_ptl_artifact_integrity_link_v2_install.sql").read_text(encoding="utf-8")
    for required in (
        "PUBLIC.TTL_ARTIFACT_INTEGRITY_RECORDS_V2",
        "NEW.INTEGRITY_MANIFEST_SHA256",
        "NEW.INTEGRITY_SIGNING_KEY_ID",
        "NEW.CONTENT_SHA256",
        "NEW.CREATED_BY_USER_ID",
        "PUBLIC.AUDIT_EVENTS",
        "INTEGRITY_ARTIFACT_ID",
        "INTEGRITY_ARTIFACT_VERSION",
        "INTEGRITY_MANIFEST_SHA256",
        "INTEGRITY_SIGNING_KEY_ID",
        "PUBLICATION_AUTHORIZED",
        "EXTERNAL_ACCESS_ENABLED",
    ):
        assert required.lower() in sql.lower()


def test_ptl_verify_is_read_only_and_checks_triggers_constraints_security_and_history():
    sql = (_sql_root() / "014_ptl_artifact_integrity_link_v2_verify.sql").read_text(encoding="utf-8")
    normalized = sql.upper()
    assert "BEGIN READ ONLY" in normalized
    assert "ROLLBACK;" in normalized
    assert "TRG_TTL_PTL_VALIDATE_ARTIFACT_INTEGRITY_LINK_V2" in normalized
    assert "TRG_TTL_PTL_INTEGRITY_LINK_IMMUTABLE_V2" in normalized
    assert "SECURITY_DEFINER" in normalized
    assert "LEGACY_UNLINKED_ARTIFACTS" in normalized
