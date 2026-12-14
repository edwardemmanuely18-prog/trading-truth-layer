from __future__ import annotations

import ast
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"
FRONTEND_ROOT = PROJECT_ROOT / "frontend"


def test_totp_rfc6238_sha1_six_digit_vector_and_drift_window():
    import importlib.util
    totp_path = BACKEND_ROOT / "app/services/authentication_v2/totp.py"
    spec = importlib.util.spec_from_file_location("ttl_p0b_totp_test", totp_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    totp_for_step = module.totp_for_step
    verify_totp_code = module.verify_totp_code

    # RFC 6238 SHA-1 test vector: Unix time 59 seconds => counter 1 => 287082.
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert totp_for_step(secret, 1) == "287082"
    assert verify_totp_code(secret, "287082", at_time=59, last_used_step=0) == 1
    assert verify_totp_code(secret, "287082", at_time=59, last_used_step=1) is None
    assert verify_totp_code(secret, "abcdef", at_time=59) is None


def test_totp_setup_response_does_not_return_manual_secret_or_otpauth_uri():
    source = (BACKEND_ROOT / "app/api/routes/auth.py").read_text(encoding="utf-8")
    setup = source.split('@router.post("/mfa/setup")', 1)[1].split('@router.post("/mfa/setup/manual-key")', 1)[0]
    assert '"qr_data_url"' in setup
    assert '"secret": secret' not in setup
    assert '"otpauth_uri": uri' not in setup
    assert '@router.post("/mfa/setup/manual-key")' in source
    assert '@router.post("/mfa/setup/rotate")' in source
    assert 'event_type="mfa_manual_key_revealed"' in source
    assert 'event_type="mfa_pending_secret_rotated"' in source


def test_webauthn_challenges_are_short_lived_and_bound_to_parent_mfa_challenge():
    source = (BACKEND_ROOT / "app/api/routes/auth.py").read_text(encoding="utf-8")
    assert '"webauthn_register"' in source
    assert '"webauthn_login"' in source
    assert '"parent_challenge_id": parent_challenge_id' in source
    assert 'parent.consumed_at = utc_now()' in source
    assert 'secrets.compare_digest(str(parent.token_hash), supplied_parent_hash)' in source
    service = (BACKEND_ROOT / "app/services/authentication_v2/webauthn.py").read_text(encoding="utf-8")
    assert 'require_user_verification=True' in service
    assert 'expected_rp_id=rp_id' in service
    assert 'options_to_json,' in service.split('from webauthn import (', 1)[1].split(')', 1)[0]
    assert 'from webauthn.helpers import options_to_json' not in service
    assert 'expected_origin=origin' in service
    assert 'AuthenticatorTransport' in service
    assert 'transports=transports or None' in service


def test_passkey_model_and_management_routes_exist():
    model = (BACKEND_ROOT / "app/models/user_webauthn_credential.py").read_text(encoding="utf-8")
    assert '__tablename__ = "user_webauthn_credentials"' in model
    assert "credential_public_key" in model
    assert "revoked_at" in model
    auth = (BACKEND_ROOT / "app/api/routes/auth.py").read_text(encoding="utf-8")
    for route in (
        '@router.post("/passkeys/registration/options")',
        '@router.post("/passkeys/registration/verify")',
        '@router.get("/passkeys")',
        '@router.delete("/passkeys/{passkey_id}")',
        '@router.post("/mfa/passkey/options")',
        '@router.post("/mfa/passkey/verify")',
    ):
        assert route in auth


def test_privileged_user_cannot_revoke_last_mfa_factor():
    source = (BACKEND_ROOT / "app/api/routes/auth.py").read_text(encoding="utf-8")
    assert "Cannot remove the last active MFA factor from a privileged account" in source
    assert "other_passkeys == 0" in source
    assert "not totp_enabled" in source


def test_frontend_hides_manual_key_until_explicit_reveal_and_has_passkey_flows():
    page = (FRONTEND_ROOT / "src/app/mfa/page.tsx").read_text(encoding="utf-8")
    assert "Reveal manual key" in page
    assert "manualKeyVisible" in page
    assert "setManualKey(\"\")" in page
    assert "Use a passkey instead" in page
    assert "Register a passkey" in page
    passkey_page = (FRONTEND_ROOT / "src/app/security/passkeys/page.tsx").read_text(encoding="utf-8")
    assert "Register this device" in passkey_page
    assert "Revoke" in passkey_page
    helper = (FRONTEND_ROOT / "src/lib/webauthn.ts").read_text(encoding="utf-8")
    assert "navigator.credentials.create" in helper
    assert "navigator.credentials.get" in helper
    assert "ttl_mfa_passkey_available" in (FRONTEND_ROOT / "src/app/login/page.tsx").read_text(encoding="utf-8")
    assert "Generate a new QR code" in page
    assert "await navigateToApplication()" in page
    assert "resolvePostAuthenticationDestination" in page
    assert "router.replace(destination.href)" in page
    assert "setStoredActiveWorkspaceId(destination.workspaceId)" in page
    post_auth_helper = (FRONTEND_ROOT / "src/lib/active-workspace-context.ts").read_text(encoding="utf-8")
    assert "href: `/workspace/${workspaceId}/dashboard`" in post_auth_helper
    assert 'reason: "single_workspace"' in post_auth_helper


def test_migration_is_additive_and_has_read_only_gates():
    migration = (PROJECT_ROOT / "sql/003_g0_p0_b_webauthn_passkeys.sql").read_text(encoding="utf-8")
    assert migration.startswith("-- TTL G0-P0-B.2")
    assert "BEGIN;" in migration and "COMMIT;" in migration
    assert "CREATE TABLE public.user_webauthn_credentials" in migration
    assert "ON DELETE CASCADE" in migration
    assert "DROP TABLE" not in migration.upper()
    assert (PROJECT_ROOT / "sql/003_preflight_webauthn_read_only.sql").exists()
    assert (PROJECT_ROOT / "sql/004_postcheck_webauthn_read_only.sql").exists()



def test_passkey_dependency_is_pinned_and_factor_flags_are_returned():
    requirements = (BACKEND_ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "webauthn==3.0.1" in requirements
    auth = (BACKEND_ROOT / "app/api/routes/auth.py").read_text(encoding="utf-8")
    assert '"passkey_available": passkey_enabled' in auth
    assert '"totp_available": mfa_enabled' in auth
    assert '"status": "mfa_required" if mfa_configured else "mfa_setup_required"' in auth


def test_webauthn_origin_and_relying_party_are_explicitly_bound():
    auth = (BACKEND_ROOT / "app/api/routes/auth.py").read_text(encoding="utf-8")
    assert 'TTL_WEBAUTHN_RP_ID' in auth
    assert 'TTL_WEBAUTHN_ORIGINS' in auth
    assert 'origin not in allowed_origins' in auth
    service = (BACKEND_ROOT / "app/services/authentication_v2/webauthn.py").read_text(encoding="utf-8")
    assert 'expected_rp_id=rp_id' in service
    assert 'expected_origin=origin' in service
    assert 'AuthenticatorTransport' in service
    assert 'transports=transports or None' in service


def test_institutional_role_policy_and_step_up_controls_are_preserved():
    mfa = (BACKEND_ROOT / "app/services/authentication_v2/mfa.py").read_text(encoding="utf-8")
    for role in (
        "institutional_governor", "evidence_officer", "claim_operations_officer",
        "verification_officer", "intelligence_analyst", "independent_reviewer",
    ):
        assert f'"{role}"' in mfa
    assert "observer" not in mfa
    auth = (BACKEND_ROOT / "app/api/routes/auth.py").read_text(encoding="utf-8")
    assert "_require_recent_mfa(browser_session)" in auth
    assert "Cannot remove the last active MFA factor" in auth

def test_changed_python_files_parse_with_utf8_bom_support():
    changed = [
        BACKEND_ROOT / "app/api/routes/auth.py",
        BACKEND_ROOT / "app/models/__init__.py",
        BACKEND_ROOT / "app/models/user_webauthn_credential.py",
        BACKEND_ROOT / "app/services/authentication_v2/mfa.py",
        BACKEND_ROOT / "app/services/authentication_v2/totp.py",
        BACKEND_ROOT / "app/services/authentication_v2/webauthn.py",
    ]
    for path in changed:
        assert path.is_file(), f"Expected changed source file is missing: {path}"
        ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
