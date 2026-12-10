from pathlib import Path


TESTS_DIR = Path(__file__).parent
HARNESS = TESTS_DIR / "iec_general_acquisition_local_ui_test_server.py"
WRAPPER = TESTS_DIR.parent / "scripts" / "run_iec_general_acquisition_local_ui_test_server.ps1"


def test_wave18_provisions_temporary_staging_login_without_printing_password():
    source = HARNESS.read_text(encoding="utf-8")
    assert "def _provision_temporary_ui_test_login" in source
    assert "from getpass import getpass" in source
    assert "password = getpass(" in source
    assert "if len(password) < 12" in source
    assert "password_hash=hash_password(password)" in source
    assert "email_verified=True" in source
    assert 'role="owner"' in source
    assert "workspace_id=1" in source
    assert "WAVE18_UI_TEST_LOGIN_EMAIL" in source
    assert "WAVE18_UI_TEST_LOGIN_PASSWORD: ENTERED_HIDDEN_NOT_LOGGED" in source
    assert "print(password)" not in source
    assert 'print(f"WAVE18_UI_TEST_LOGIN_PASSWORD: {password}' not in source


def test_temporary_login_is_created_after_baseline_and_cleanup_covers_auth_rows():
    source = HARNESS.read_text(encoding="utf-8")
    baseline = source.index("baseline_verified = True")
    provision = source.index("_provision_temporary_ui_test_login(workspace_id=1)")
    assert baseline < provision
    cleanup_start = source.index("CLEANUP_ORDER = (")
    cleanup_end = source.index("\n)\n", cleanup_start)
    cleanup = source[cleanup_start:cleanup_end]
    assert '"workspace_memberships"' in cleanup
    assert '"users"' in cleanup
    assert "def _cleanup_new_rows" in source


def test_temporary_login_uses_normal_auth_and_process_local_mapping_only():
    source = HARNESS.read_text(encoding="utf-8")
    wrapper = WRAPPER.read_text(encoding="utf-8")
    assert "hash_password(password)" in source
    assert "email_verified=True" in source
    assert "GENERAL_SOURCE_MAPPING_BINDINGS != ()" in source
    assert "resolve_general_mapping_binding_for_runtime" in source
    assert "WAVE18_APPLICATION_TEST_MAPPING_RESOLVER: PASS" in source
    assert "general_route.approved_general_mapping_binding_for = local_test_lookup" not in source
    assert "WAVE18_PRODUCTION_MAPPING_BINDINGS: UNCHANGED_EMPTY" in source
    assert "A temporary staging owner login will be created" in wrapper
    assert "uvicorn.run(app, host=\"127.0.0.1\", port=8001" in source
