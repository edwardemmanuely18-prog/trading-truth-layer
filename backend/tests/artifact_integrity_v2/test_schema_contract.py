from pathlib import Path


def test_sql_install_creates_only_new_v2_objects_and_forces_rls():
    sql = (
        Path(__file__).parents[2]
        / "app" / "services" / "artifact_integrity_v2" / "sql"
        / "01_install_artifact_integrity_v2.sql"
    ).read_text(encoding="utf-8")
    expected = (
        "ttl_artifact_integrity_records_v2",
        "ttl_artifact_integrity_components_v2",
        "ttl_artifact_integrity_events_v2",
        "ttl_artifact_integrity_signing_keys_v2",
        "ttl_artifact_integrity_signing_key_events_v2",
    )
    for table in expected:
        assert f"CREATE TABLE public.{table}" in sql
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY" in sql
        assert f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY" in sql
    assert "GRANT SELECT, INSERT ON TABLE" in sql
    assert "GRANT UPDATE" not in sql
    assert "GRANT DELETE" not in sql
    assert "SECURITY DEFINER" not in sql
    assert "TTL_ARTIFACT_INTEGRITY_RUNTIME_EXCESS_PRIVILEGE" in sql
    assert "has_table_privilege('ttl_app_runtime'" in sql


def test_sql_install_has_immutable_guards_and_workspace_scope():
    sql = (
        Path(__file__).parents[2]
        / "app" / "services" / "artifact_integrity_v2" / "sql"
        / "01_install_artifact_integrity_v2.sql"
    ).read_text(encoding="utf-8")
    assert "BEFORE UPDATE OR DELETE" in sql
    assert "current_setting('ttl.workspace_id', true)" in sql
    assert "ON DELETE RESTRICT" in sql
    assert "manifest_signature_base64 ~ '^[A-Za-z0-9+/]{86}==$'" in sql
    assert "public_key_bytes BYTEA NOT NULL" in sql
    assert "FOREIGN KEY (signing_key_id)" in sql
    assert "REFERENCES public.ttl_artifact_integrity_signing_keys_v2(key_id)" in sql
    assert "workspace_id.*expected public.workspaces.id INTEGER" in sql or "expected public.workspaces.id INTEGER" in sql
    assert "private\n-- signing material remains in the approved secret/key-management provider" in sql.lower()
