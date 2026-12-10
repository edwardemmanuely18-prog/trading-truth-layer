from __future__ import annotations

import hashlib

import pytest
from fastapi import HTTPException

from app.api.routes import invites as invite_routes


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value


class _FakeSession:
    def __init__(self, result):
        self.result = result
        self.statement = None
        self.params = None
        self.commits = 0
        self.rollbacks = 0

    def execute(self, statement, params):
        self.statement = statement
        self.params = params
        return _ScalarResult(self.result)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class _User:
    id = 17
    email = "member@example.test"
    email_verified = True


def _success_result(code="accepted"):
    return {
        "result_code": code,
        "response": {
            "message": "Invite accepted" if code == "accepted" else "Invite already accepted",
            "invite": {"id": 9, "workspace_id": 3, "status": "accepted"},
            "user": {"id": 17, "email": "member@example.test"},
            "membership": {"workspace_id": 3, "user_id": 17, "role": "member"},
        },
    }


def test_accept_uses_hashed_token_and_narrow_definer_function(monkeypatch):
    token = "raw-one-time-invite-token"
    db = _FakeSession(_success_result())
    context_calls = []
    monkeypatch.setattr(
        invite_routes,
        "set_rls_user_context",
        lambda session, user_id: context_calls.append((session, user_id)),
    )

    result = invite_routes.accept_invite_by_token(token, _User(), db)

    assert result["message"] == "Invite accepted"
    assert context_calls == [(db, 17)]
    assert "ttl_accept_workspace_invite" in str(db.statement)
    assert db.params == {
        "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
        "dry_run": False,
    }
    assert token not in db.params["token_hash"]
    assert db.commits == 1
    assert db.rollbacks == 0


@pytest.mark.parametrize(
    ("result_code", "status_code", "detail"),
    [
        ("not_found", 404, "Invite not found"),
        ("email_mismatch", 403, "Invite email does not match authenticated user"),
        ("email_unverified", 403, "Email verification is required before accepting an invitation"),
        ("already_used", 409, "Invitation has already been used"),
        ("expired", 400, "Invite has expired"),
        ("not_pending", 400, "Invite is revoked"),
        ("workspace_not_found", 404, "Workspace not found"),
        (
            "member_limit_reached",
            403,
            "The workspace member limit has been reached. Review the workspace plan before adding another member.",
        ),
        ("auth_context_missing", 401, "Authenticated user context is unavailable"),
    ],
)
def test_accept_maps_database_result_codes_to_stable_http_errors(
    monkeypatch, result_code, status_code, detail
):
    result = {"result_code": result_code}
    if result_code == "not_pending":
        result["invite_status"] = "revoked"
    db = _FakeSession(result)
    monkeypatch.setattr(invite_routes, "set_rls_user_context", lambda *_: None)

    with pytest.raises(HTTPException) as captured:
        invite_routes.accept_invite_by_token("raw-token", _User(), db)

    assert captured.value.status_code == status_code
    assert captured.value.detail == detail
    # Expiration is committed by the database function before HTTP translation;
    # all other result statuses are harmless no-op transactions.
    assert db.commits == 1
    assert db.rollbacks == 0


def test_rejects_unverified_user_before_database_call(monkeypatch):
    class UnverifiedUser(_User):
        email_verified = False

    db = _FakeSession(_success_result())
    monkeypatch.setattr(invite_routes, "set_rls_user_context", lambda *_: None)

    with pytest.raises(HTTPException) as captured:
        invite_routes.accept_invite_by_token("raw-token", UnverifiedUser(), db)

    assert captured.value.status_code == 403
    assert db.statement is None
    assert db.commits == 0


def test_rejects_empty_and_oversized_tokens_before_database_call(monkeypatch):
    db = _FakeSession(_success_result())
    monkeypatch.setattr(invite_routes, "set_rls_user_context", lambda *_: None)

    for token in ("", " " * 513, "x" * 513):
        with pytest.raises(HTTPException) as captured:
            invite_routes.accept_invite_by_token(token, _User(), db)
        assert captured.value.status_code == 400

    assert db.statement is None
    assert db.commits == 0


def test_invalid_database_payload_does_not_claim_acceptance(monkeypatch):
    db = _FakeSession(None)
    monkeypatch.setattr(invite_routes, "set_rls_user_context", lambda *_: None)

    with pytest.raises(HTTPException) as captured:
        invite_routes.accept_invite_by_token("raw-token", _User(), db)

    assert captured.value.status_code == 500
    assert captured.value.detail == "Invitation acceptance returned an invalid result"
    # A malformed database payload must not be committed as an acceptance.
    assert db.commits == 0
    assert db.rollbacks == 1
