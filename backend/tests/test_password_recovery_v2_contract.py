"""Source-level contracts for TTL Password Recovery V2.

These tests intentionally do not import the FastAPI application or contact Resend.
They guard the security boundaries and UI/API contract without requiring Neon.
"""
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent


def backend(relative: str) -> str:
    return (BACKEND_ROOT / relative).read_text(encoding="utf-8")


def frontend(relative: str) -> str:
    return (PROJECT_ROOT / "frontend" / relative).read_text(encoding="utf-8")


def test_recovery_only_targets_canonical_verified_account_email() -> None:
    source = backend("app/api/routes/auth.py")
    route = source.split('@router.post("/forgot-password")', 1)[1].split(
        '@router.post("/reset-password")', 1
    )[0]
    assert "user.email_verified is True" in route
    assert "User.email == normalized_email" in route
    assert "User.email.ilike(normalized_email)" not in route
    assert "send_password_reset_email(user.email, user.name, reset_url)" in route
    assert "send_password_reset_email(payload.email" not in route
    assert "eligible account exists" in route


def test_active_recovery_token_is_not_replaced_by_new_requests() -> None:
    source = backend("app/api/routes/auth.py")
    route = source.split('@router.post("/forgot-password")', 1)[1].split(
        '@router.post("/reset-password")', 1
    )[0]
    assert "active_token" in route
    assert "if not active_token and not recently_requested" in route
    assert "PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS" in route
    assert "token_row.requested_at = now" in route


def test_provider_result_is_recorded_without_logging_personal_data_or_tokens() -> None:
    source = backend("app/services/email_service.py")
    assert "class EmailDeliveryResult" in source
    assert "provider_message_id" in source
    assert "resend.Emails.send" in source
    assert "Email provider accepted message" in source
    assert "Never log provider payloads, tokens, or recipient addresses" in source


def test_provider_failure_does_not_leave_an_unusable_active_reset_token() -> None:
    source = backend("app/api/routes/auth.py")
    route = source.split('@router.post("/forgot-password")', 1)[1].split(
        '@router.post("/reset-password")', 1
    )[0]
    assert "if delivery.accepted" in route
    failure = route.split("else:", 1)[1]
    assert "token_row.token_hash = None" in failure
    assert 'token_row.delivery_status = "failed"' in failure


def test_reset_requires_confirmation_and_notifies_account_owner() -> None:
    source = backend("app/api/routes/auth.py")
    assert "password_confirmation: str" in source
    assert "@model_validator(mode=\"after\")" in source
    assert "if self.password != self.password_confirmation" in source
    assert "send_password_reset_confirmation_email(user.email, user.name)" in source


def test_existing_session_and_mfa_revocation_guards_are_preserved() -> None:
    source = backend("app/api/routes/auth.py")
    reset_route = source.split('@router.post("/reset-password")', 1)[1].split(
        '@router.post("/login")', 1
    )[0]
    assert "user.auth_version = int(getattr(user, \"auth_version\", 1) or 1) + 1" in reset_route
    assert "UserSession.revoked_at.is_(None)" in reset_route
    assert "UserAuthChallenge.consumed_at.is_(None)" in reset_route
    assert 'token_row.delivery_status = "consumed"' in reset_route
    assert 'token_row.requested_at = None' in reset_route


def test_frontend_prefills_identifier_without_putting_it_in_the_url() -> None:
    login = frontend("src/app/login/page.tsx")
    forgot = frontend("src/app/forgot-password/page.tsx")
    assert 'sessionStorage.setItem("ttl_password_recovery_email"' in login
    assert 'sessionStorage.getItem(RECOVERY_EMAIL_KEY)' in forgot
    assert "sessionStorage.removeItem(RECOVERY_EMAIL_KEY)" in forgot
    assert "cannot redirect a reset link to another email address" in forgot


def test_reset_form_requires_confirmed_password_and_no_referrer_policy() -> None:
    reset = frontend("src/app/reset-password/page.tsx")
    head = frontend("src/app/reset-password/head.tsx")
    assert "password_confirmation: passwordConfirmation" in reset
    assert "password !== passwordConfirmation" in reset
    assert 'name="referrer" content="no-referrer"' in head


def test_password_reset_token_model_has_request_and_delivery_fields() -> None:
    source = backend("app/models/user_password_reset_token.py")
    for field in (
        "requested_at = Column(DateTime",
        "delivery_status = Column(String(24)",
        "provider_message_id = Column(String(128)",
        "delivery_error_type = Column(String(80)",
    ):
        assert field in source


def test_neon_migration_adds_only_observability_columns_and_preserves_rls() -> None:
    source = backend("sql/TTL_PASSWORD_RECOVERY_V2_NEON_MIGRATION.sql")
    assert "ADD COLUMN IF NOT EXISTS requested_at" in source
    assert "ADD COLUMN IF NOT EXISTS delivery_status" in source
    assert "ADD COLUMN IF NOT EXISTS provider_message_id" in source
    assert "ADD COLUMN IF NOT EXISTS delivery_error_type" in source
    assert "RLS must already be enabled" in source
    assert "cutover_invalidated" in source
    assert "WHERE delivery_status IS NULL" in source
    assert "ENABLE ROW LEVEL SECURITY" not in source
    assert "CREATE POLICY" not in source
