"""Static contract checks for G0-P0-B authentication/session remediation.

These tests intentionally avoid importing the application so they can run in a
source environment without a live database or external services. They do not
replace runtime/API/browser acceptance tests.
"""
from __future__ import annotations

import ast
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
FRONTEND_ROOT = PROJECT_ROOT / "frontend"


def read_backend(relative: str) -> str:
    return (BACKEND_ROOT / relative).read_text(encoding="utf-8")


def read_frontend(relative: str) -> str:
    return (FRONTEND_ROOT / relative).read_text(encoding="utf-8")


def test_session_model_uses_hashed_opaque_tokens_and_expiry_fields() -> None:
    source = read_backend("app/models/user_session.py")
    for expected in (
        '__tablename__ = "user_sessions"',
        'token_hash = Column(String(64)',
        'idle_expires_at = Column(DateTime(timezone=True)',
        'absolute_expires_at = Column(DateTime(timezone=True)',
        'revoked_at = Column(DateTime(timezone=True)',
        'mfa_verified_at = Column(DateTime(timezone=True)',
    ):
        assert expected in source


def test_session_cookie_is_host_scoped_http_only_secure_in_production() -> None:
    source = read_backend("app/services/authentication_v2/sessions.py")
    assert 'SESSION_COOKIE_NAME_PROD = "__Host-ttl_session"' in source
    assert "httponly=True" in source
    assert "samesite=\"lax\"" in source
    assert "path=\"/\"" in source
    assert "secure=cookie_secure()" in source
    assert "sha256_hex(raw_token)" in source


def test_browser_identity_uses_cookie_session_and_rejects_legacy_bearer_jwt() -> None:
    source = read_backend("app/api/deps.py")
    assert "request.cookies.get(session_cookie_name())" in source
    assert 'payload.get("auth_type") != "service"' in source
    assert "token_version != current_version" in source
    assert "user_requires_mfa(db, user.id)" in source


def test_privileged_mfa_checks_global_roles_memberships_and_sensitive_grants() -> None:
    source = read_backend("app/services/authentication_v2/mfa.py")
    assert '"institutional_governor"' in source
    assert '"evidence_officer"' in source
    assert '"owner"' in source
    assert "WorkspaceMembership.role.in_(privileged_roles)" in source
    assert 'AuthorizationV2Grant.principal_kind == "internal_user"' in source
    assert 'value.endswith((".manage", ".approve", ".publish", ".lock", ".revoke", ".delete"))' in source


def test_mfa_secrets_are_aes_gcm_encrypted_and_recovery_codes_are_hashed() -> None:
    source = read_backend("app/services/authentication_v2/mfa.py")
    assert "AESGCM(_encryption_key())" in source
    assert "hashlib.sha256(raw.encode(\"ascii\")).hexdigest()" in source
    assert "with_for_update()" in source
    assert "challenge.attempts >= 5" in source


def test_password_hashing_uses_argon2_and_legacy_bcrypt_can_be_verified() -> None:
    source = read_backend("app/core/security.py")
    assert 'schemes=["argon2", "bcrypt"]' in source
    assert 'deprecated=["bcrypt"]' in source
    assert "len(password) < 12" in source
    auth = read_backend("app/api/routes/auth.py")
    assert "len(payload.password) >= 12" in auth
    assert "password_hash_needs_upgrade" in auth


def test_new_auth_challenges_and_throttle_tables_are_registered() -> None:
    source = read_backend("app/models/__init__.py")
    for model in (
        "UserSession",
        "UserMFAAuthenticator",
        "UserMFARecoveryCode",
        "UserAuthChallenge",
        "UserAuthThrottle",
    ):
        assert model in source
    for table in (
        "user_sessions",
        "user_mfa_authenticators",
        "user_mfa_recovery_codes",
        "user_auth_challenges",
        "user_auth_throttles",
    ):
        assert f'__tablename__ = "{table}"' in "\n".join(
            (BACKEND_ROOT / "app/models" / name).read_text(encoding="utf-8")
            for name in (
                "user_session.py",
                "user_mfa_authenticator.py",
                "user_mfa_recovery_code.py",
                "user_auth_challenge.py",
                "user_auth_throttle.py",
            )
        )


def test_auth_routes_do_not_return_browser_bearer_tokens() -> None:
    source = read_backend("app/api/routes/auth.py")
    assert 'router = APIRouter(prefix="/auth"' in source
    assert '"access_token"' not in source
    assert "issue_browser_session" in source
    assert "@router.post(\"/logout\")" in source
    assert "@router.get(\"/csrf\")" in source


def test_registration_does_not_auto_accept_pending_invites() -> None:
    source = read_backend("app/api/routes/auth.py")
    register_source = source.split('@router.post("/register")', 1)[1].split('@router.get("/verify-email")', 1)[0]
    assert "Pending invitations are intentionally not consumed" in register_source
    assert "accept_invite" not in register_source
    assert "email_verified=False" in register_source
    assert "_generic_registration_response()" in register_source


def test_email_verification_get_is_preview_and_post_requires_expiry() -> None:
    source = read_backend("app/api/routes/auth.py")
    assert '@router.get("/verify-email")' in source
    assert "confirmation_required" in source
    assert '@router.post("/verify-email")' in source
    assert "expiry is None or expiry <= datetime.utcnow()" in source


def test_password_reset_increments_auth_version_and_revokes_sessions() -> None:
    source = read_backend("app/api/routes/auth.py")
    assert 'user.auth_version = int(getattr(user, "auth_version", 1) or 1) + 1' in source
    assert '"password_reset"' in source
    assert "db.query(UserSession)" in source
    assert "db.query(UserAuthChallenge)" in source
    assert "invalidated_mfa_challenges" in source


def test_email_templates_escape_user_controlled_html() -> None:
    source = read_backend("app/services/email_service.py")
    assert "html.escape(name or \"there\", quote=True)" in source
    assert "html.escape(verification_url, quote=True)" in source
    assert "Email delivery failed (provider=resend, exception_type=%s, status_code=%s)" in source
    assert "EmailDeliveryResult" in source


def test_invite_tokens_are_hashed_and_never_logged_or_listed() -> None:
    source = read_backend("app/api/routes/invites.py")
    security = read_backend("app/core/security.py")

    # The acceptance route normalizes the supplied token and hashes it
    # before passing it to the protected database acceptance function.
    assert 'normalized_token = str(token or "").strip()' in source
    assert 'if not normalized_token or len(normalized_token) > 512:' in source
    assert 'text("SELECT public.ttl_accept_workspace_invite(:token_hash, :dry_run)")' in source
    assert '{"token_hash": hash_token(normalized_token), "dry_run": False}' in source

    # The token hashing primitive is SHA-256.
    assert 'hashlib.sha256(token.encode("utf-8")).hexdigest()' in security

    # New and renewed invitations do not retain plaintext tokens.
    assert "existing_pending.token = None" in source
    assert "token=None" in source
    assert "token_hash=hash_token(raw_token)" in source

    # Ordinary serialization omits tokens. Only immediate issuance
    # responses may carry the newly generated one-time token.
    assert "def serialize_invite(invite: WorkspaceInvite, *, issued_token: str | None = None)" in source
    assert 'if issued_token:' in source
    assert 'result["token"] = issued_token' in source
    assert source.count("issued_token=raw_token") == 2

    # The invitation route must not print or log raw token material.
    assert "print(" not in source
    assert "logger." not in source
    assert "logging." not in source

def test_canonical_invite_router_precedes_legacy_duplicate_workspace_routes() -> None:
    source = read_backend("app/main.py")
    secure = source.index('app.include_router(invites_router, prefix="/api")')
    legacy = source.index('app.include_router(workspaces_router, prefix="/api")')
    assert secure < legacy


def test_cookie_mutations_are_origin_and_csrf_protected() -> None:
    source = read_backend("app/main.py")
    assert "p0b_cookie_csrf_guard" in source
    assert "verify_csrf_token" in source
    assert "is_valid_session_cookie(csrf_db, raw_session_token)" in source
    assert "A stale/expired cookie must not block a new login" in source
    assert "Untrusted request origin" in source
    assert "A trusted origin is required for session requests" in source


def test_startup_fails_closed_when_p0b_database_schema_is_incomplete() -> None:
    source = read_backend("app/main.py")
    assert "_assert_p0b_database_schema_ready()" in source
    for column in (
        '"auth_version"',
        '"token_hash"',
        '"absolute_expires_at"',
        '"secret_ciphertext"',
        '"code_hash"',
        '"metadata_json"',
        '"blocked_until"',
    ):
        assert column in source


def test_frontend_auth_no_longer_persists_or_sends_browser_bearer_token() -> None:
    forbidden = (
        "ttl_access_token",
        "getStoredAccessToken",
        "setStoredAccessToken",
        "Authorization: `Bearer",
    )
    hits: list[str] = []
    for path in (FRONTEND_ROOT / "src").rglob("*"):
        if path.suffix not in {".ts", ".tsx", ".js", ".jsx"} or not path.is_file():
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        for marker in forbidden:
            if marker in content:
                hits.append(f"{path.relative_to(FRONTEND_ROOT)} contains {marker}")
    assert not hits, "\n".join(hits)


def test_frontend_uses_same_origin_proxy_for_auth_api_and_aurum() -> None:
    source = read_frontend("next.config.ts")
    assert 'source: "/auth/:path*"' in source
    assert 'source: "/api/aurum/:path*"' in source
    assert source.index('source: "/api/aurum/:path*"') < source.index('source: "/api/:path*"')
    api_source = read_frontend("src/lib/api.ts")
    assert "credentials: init?.credentials ?? \"same-origin\"" in api_source
    assert 'fetch("/auth/csrf"' in api_source
    aurum_source = read_frontend("src/lib/aurum.ts")
    assert '"/api/aurum/overview"' in aurum_source
    assert '"/aurum/overview"' not in aurum_source


def test_invitation_pages_require_an_explicit_user_action() -> None:
    page = read_frontend("src/app/invites/accept/page.tsx")
    component = read_frontend(
        "src/components/administration-access-v2/invitations/WorkspaceInvitationAcceptance.tsx"
    )

    # The route delegates to the canonical shared acceptance component.
    assert "WorkspaceInvitationAcceptance" in page
    assert "return <WorkspaceInvitationAcceptance />;" in page

    # Acceptance requires an explicit user action.
    assert "async function handleAccept()" in component
    assert "onClick={() => void handleAccept()}" in component
    assert "Confirm and accept invitation" in component

    # The recipient must be authenticated and email-verified.
    assert "if (!isAuthenticated)" in component
    assert "user?.email_verified !== true" in component
    assert "api.acceptWorkspaceInvite(token)" in component

    # The token is consumed only after the server confirms active
    # V2 access and active membership.
    assert 'accepted.v2_access_activation !== "active"' in component
    assert 'accepted.membership?.membership_status !== "active"' in component

    acceptance_index = component.index("api.acceptWorkspaceInvite(token)")
    consumption_index = component.index(
        "window.sessionStorage.removeItem(PENDING_INVITE_KEY)"
    )
    assert acceptance_index < consumption_index

    # Remove token-bearing fragments from the visible browser URL.
    assert "window.history.replaceState" in component

def test_invitation_ledgers_do_not_display_tokens() -> None:
    for relative in (
        "src/components/WorkspaceInvitesPanel.tsx",
        "src/components/WorkspaceInvitesTable.tsx",
    ):
        source = read_frontend(relative)
        assert "invite.token" not in source
        assert "row.token" not in source
        assert "invite_link" not in source


def test_argon2_qr_dependencies_and_database_scripts_exist() -> None:
    requirements = (BACKEND_ROOT / "requirements.txt").read_bytes().decode("utf-16")
    assert "argon2-cffi==25.1.0" in requirements
    assert "qrcode[pil]==8.2" in requirements
    assert (PROJECT_ROOT / "sql/000_preflight_read_only.sql").exists()
    assert (PROJECT_ROOT / "sql/001_g0_p0_b_auth_mfa_sessions.sql").exists()
    assert (PROJECT_ROOT / "sql/002_postcheck_read_only.sql").exists()


def test_changed_python_files_parse_without_syntax_errors() -> None:
    for path in (BACKEND_ROOT / "app").rglob("*.py"):
        # Local bootstrap snapshots are preserved by the project and are not
        # importable application modules. Do not treat them as live source.
        if path.name.endswith(".local-bootstrap-version.py"):
            continue
        # utf-8-sig accepts UTF-8 source files with or without a BOM.
        ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
