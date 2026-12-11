from pathlib import Path


def _sql(name: str) -> str:
    root = Path(__file__).resolve().parents[1]
    path = root / "sql" / "public_report_verification_v2_slice_2" / name
    return path.read_text(encoding="utf-8")


def test_slice2_preflight_is_read_only_and_target_locked():
    sql = _sql("00_preflight_publication_authorization_hash_v2.sql")
    assert "br-round-dust-al1pfdjf" in sql
    assert "current_database() <> 'neondb'" in sql
    assert "current_user <> 'neondb_owner'" in sql
    assert "EXISTING_PUBLISHED_EVENTS_REQUIRE_RECONCILIATION" in sql
    assert "ALTER TABLE" not in sql.upper()
    assert "CREATE TABLE" not in sql.upper()


def test_slice2_install_is_additive_and_binds_authorization_hash_to_published_event():
    sql = _sql("01_install_publication_authorization_hash_v2.sql")
    assert "ADD COLUMN publication_authorization_sha256 CHAR(64)" in sql
    assert "ADD CONSTRAINT ck_ttl_public_report_event_authorization_sha256_v2" in sql
    assert "CREATE OR REPLACE FUNCTION public.ttl_prv2_validate_report_event()" in sql
    assert "NEW.publication_authorization_sha256 IS NULL" in sql
    assert "publication_authorization_sha256 !~ '^[0-9a-f]{64}$'" in sql
    assert "REVOKE SELECT (publication_authorization_sha256)" in sql
    assert "DROP TABLE" not in sql.upper()
    assert "TRUNCATE" not in sql.upper()
    assert "DELETE FROM" not in sql.upper()


def test_slice2_postcheck_keeps_private_authorization_hash_unreadable():
    sql = _sql("02_verify_publication_authorization_hash_v2.sql")
    assert "has_column_privilege('ttl_app_runtime'" in sql
    assert "publication_authorization_sha256" in sql
    assert "c.relrowsecurity" in sql
    assert "c.relforcerowsecurity" in sql
    assert "ttl_prv2_%" in sql
