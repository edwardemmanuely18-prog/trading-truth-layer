from __future__ import annotations

import ast
from types import SimpleNamespace

import pytest

from app.core.rls_context import (
    context_values,
    set_rls_auth_email_context,
    set_rls_email_verification_context,
    set_rls_password_reset_context,
    set_rls_auth_challenge_context,
    set_rls_auth_throttle_context,
    set_rls_user_context,
    set_rls_platform_user_directory_context,
)


class FakeSession:
    def __init__(self, dialect="sqlite"):
        self.info = {}
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        self.executed = []

    def get_bind(self):
        return self.bind

    def execute(self, statement, parameters):
        self.executed.append(dict(parameters))
        return None


def test_email_bootstrap_is_exact_normalized_and_clears_other_scopes():
    session = FakeSession()
    set_rls_auth_email_context(session, "  ALLOCATOR@EXAMPLE.COM ")
    values = context_values(session)
    assert values["auth_email"] == "allocator@example.com"
    assert values["user_id"] == ""
    assert values["workspace_id"] == ""
    assert values["session_token_hash"] == ""
    assert values["email_verification_token_hash"] == ""


def test_email_bootstrap_rejects_invalid_email():
    with pytest.raises(ValueError):
        set_rls_auth_email_context(FakeSession(), "not-an-email")


def test_verification_and_reset_contexts_accept_only_sha256_hashes():
    session = FakeSession()
    set_rls_email_verification_context(session, "a" * 64)
    assert context_values(session)["email_verification_token_hash"] == "a" * 64
    set_rls_password_reset_context(session, "b" * 64)
    values = context_values(session)
    assert values["password_reset_token_hash"] == "b" * 64
    assert values["email_verification_token_hash"] == ""
    with pytest.raises(ValueError):
        set_rls_password_reset_context(session, "raw-token")


def test_challenge_bootstrap_promotes_to_user_and_clears_token():
    session = FakeSession()
    set_rls_auth_challenge_context(session, "c" * 64)
    assert context_values(session)["auth_challenge_token_hash"] == "c" * 64
    set_rls_user_context(session, 19)
    values = context_values(session)
    assert values["user_id"] == "19"
    assert values["auth_challenge_token_hash"] == ""


def test_user_promotion_preserves_session_hash_but_clears_auth_throttle_keys():
    session = FakeSession()
    # Seed the browser session scope, then add a user identity.
    from app.core.rls_context import set_rls_session_token_context
    set_rls_session_token_context(session, "d" * 64)
    set_rls_user_context(session, 23)
    values = context_values(session)
    assert values["session_token_hash"] == "d" * 64
    assert values["user_id"] == "23"
    assert values["auth_throttle_email_key_hash"] == ""
    assert values["auth_throttle_ip_key_hash"] == ""


def test_throttle_context_is_limited_to_two_sha256_keys():
    session = FakeSession()
    set_rls_auth_throttle_context(session, ["e" * 64, "f" * 64])
    values = context_values(session)
    assert values["auth_throttle_email_key_hash"] == "e" * 64
    assert values["auth_throttle_ip_key_hash"] == "f" * 64
    with pytest.raises(ValueError):
        set_rls_auth_throttle_context(session, ["a" * 64] * 3)


def test_platform_directory_context_is_explicit():
    session = FakeSession()
    set_rls_user_context(session, 1)
    values = set_rls_platform_user_directory_context(session)
    assert values["user_id"] == "1"
    assert values["platform_user_directory"] == "true"


def test_workspace_member_route_requires_authenticated_user_and_membership():
    from pathlib import Path
    route = Path(__file__).parents[1] / "app" / "api" / "routes" / "workspace_members.py"
    source = route.read_text(encoding="utf-8")
    assert "current_user: User = Depends(get_current_user)" in source
    assert "require_workspace_member(workspace_id, current_user, db)" in source
    assert "Internal workspace restricted" in source


def test_auth_routes_use_bootstrap_context_before_sensitive_lookups():
    from pathlib import Path
    route = Path(__file__).parents[1] / "app" / "api" / "routes" / "auth.py"
    source = route.read_text(encoding="utf-8")
    assert "set_rls_auth_email_context(db, normalized_email)" in source
    assert "set_rls_email_verification_context(db, token_hash)" in source
    assert "set_rls_password_reset_context(db, token_hash)" in source
    assert "set_rls_auth_challenge_context(db, token_hash)" in source
    assert "UserAuthSecret" in source
    assert "UserEmailVerificationToken" in source
    assert "UserPasswordResetToken" in source


def test_auth_secret_models_separate_password_and_one_time_tokens():
    from pathlib import Path

    model_root = Path(__file__).parents[1] / "app" / "models"
    password_source = (model_root / "user_auth_secret.py").read_text(encoding="utf-8")
    email_source = (model_root / "user_email_verification_token.py").read_text(encoding="utf-8")
    reset_source = (model_root / "user_password_reset_token.py").read_text(encoding="utf-8")

    assert '__tablename__ = "user_auth_secrets"' in password_source
    assert 'password_hash = Column(String, nullable=True)' in password_source
    assert "token_hash" not in password_source
    assert '__tablename__ = "user_email_verification_tokens"' in email_source
    assert 'token_hash = Column(String(64), nullable=True, unique=True, index=True)' in email_source
    assert "password_hash" not in email_source
    assert '__tablename__ = "user_password_reset_tokens"' in reset_source
    assert 'token_hash = Column(String(64), nullable=True, unique=True, index=True)' in reset_source
    assert "password_hash" not in reset_source


def test_user_and_workspace_promotion_clear_platform_directory_scope():
    from app.core.rls_context import set_rls_workspace_context

    session = FakeSession()
    set_rls_user_context(session, 7)
    set_rls_platform_user_directory_context(session)
    values = set_rls_user_context(session, 7)
    assert values["platform_user_directory"] == ""

    set_rls_platform_user_directory_context(session)
    values = set_rls_workspace_context(session, 7, 81)
    assert values["workspace_id"] == "81"
    assert values["platform_user_directory"] == ""


def test_platform_directory_scope_requires_verified_user_context():
    from app.core.rls_context import set_rls_platform_user_directory_context

    with pytest.raises(RuntimeError):
        set_rls_platform_user_directory_context(FakeSession())


def test_postgres_startup_requires_c23b_tables_without_runtime_ddl():
    from pathlib import Path

    main_source = (Path(__file__).parents[1] / "app" / "main.py").read_text(encoding="utf-8")
    required = (
        '"user_auth_secrets": {"user_id", "password_hash"}',
        '"user_email_verification_tokens": {"user_id", "token_hash", "expires_at"}',
        '"user_password_reset_tokens": {"user_id", "token_hash", "expires_at"}',
    )
    for marker in required:
        assert marker in main_source
    assert 'getattr(engine.dialect, "name", None) == "postgresql"' in main_source

    tree = ast.parse(main_source)
    startup = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "on_startup"
    )
    startup_source = ast.get_source_segment(main_source, startup)
    assert "_assert_p0b_database_schema_ready()" in startup_source
    assert "Base.metadata.create_all" not in main_source
    assert "ALTER TABLE" not in startup_source.upper()
