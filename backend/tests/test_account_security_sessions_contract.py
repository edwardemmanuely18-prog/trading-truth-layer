from __future__ import annotations

import ast
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _source(relative: str) -> str:
    return (BACKEND_ROOT / relative).read_text(encoding="utf-8-sig")


def test_step_up_routes_are_session_bound_and_do_not_replace_the_cookie():
    source = _source("app/api/routes/auth.py")
    tree = ast.parse(source)
    names = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for name in (
        "mfa_step_up_challenge",
        "mfa_step_up_verify",
        "mfa_step_up_passkey_options",
        "mfa_step_up_passkey_verify",
    ):
        assert name in names
    verify_source = ast.get_source_segment(source, names["mfa_step_up_verify"])
    passkey_source = ast.get_source_segment(source, names["mfa_step_up_passkey_verify"])
    assert "require_browser_session" in verify_source
    assert "_step_up_challenge_matches_session" in verify_source
    assert "_complete_step_up" in verify_source
    assert "_session_response" not in verify_source
    assert "require_browser_session" in passkey_source
    assert "_step_up_challenge_matches_session" in passkey_source
    assert "mfa_verified_at" in passkey_source
    assert "_session_response" not in passkey_source
    helpers = ast.get_source_segment(source, names["_complete_step_up"])
    assert "live_session.mfa_verified_at = now" in helpers


def test_session_management_is_owned_by_the_current_user_and_preserves_current_session():
    source = _source("app/api/routes/auth.py")
    tree = ast.parse(source)
    names = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    listing = ast.get_source_segment(source, names["list_browser_sessions"])
    revoke = ast.get_source_segment(source, names["revoke_browser_session_by_id"])
    revoke_others = ast.get_source_segment(source, names["revoke_other_browser_sessions"])
    assert "require_browser_session" in listing
    assert "UserSession.user_id == browser_session.user_id" in listing
    assert "token_hash" not in listing
    assert "require_browser_session" in revoke
    assert "_require_recent_mfa" in revoke
    assert "session_id == browser_session.id" in revoke
    assert "UserSession.user_id == browser_session.user_id" in revoke
    assert "require_browser_session" in revoke_others
    assert "_require_recent_mfa" in revoke_others
    assert "UserSession.id != browser_session.id" in revoke_others


def test_account_security_reader_is_explicitly_scoped_to_the_authenticated_user():
    source = _source("app/api/routes/auth.py")
    tree = ast.parse(source)
    node = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "list_account_security_events"
    )
    body = ast.get_source_segment(source, node)
    assert "require_browser_session" in body
    assert 'AuditEvent.provenance_scope == "ACCOUNT_SECURITY"' in body
    assert 'AuditEvent.entity_type == "security"' in body
    assert "AuditEvent.entity_id == str(browser_session.user_id)" in body


def test_auth_challenge_service_supports_metadata_without_changing_default_callers():
    source = _source("app/services/authentication_v2/mfa.py")
    tree = ast.parse(source)
    node = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "create_auth_challenge"
    )
    body = ast.get_source_segment(source, node)
    assert "metadata: dict | None = None" in body
    assert "metadata_json=" in body
    assert '"mfa_step_up"' in _source("app/api/routes/auth.py")


def test_account_security_event_allowlist_contains_session_and_step_up_events():
    source = _source("app/services/security_audit.py")
    tree = ast.parse(source)
    assignment = next(
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "_ACCOUNT_SECURITY_EVENT_TYPES" for target in node.targets)
    )
    values = {item.value for item in assignment.value.args[0].elts}
    assert {
        "mfa_step_up_challenge_issued",
        "mfa_step_up_success",
        "mfa_step_up_failed",
        "session_revoked",
        "sessions_revoked_others",
    }.issubset(values)
