from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.rls_context import (
    RLS_CONTEXT_INFO_KEY,
    apply_rls_context_after_begin,
    clear_rls_context,
    context_values,
    set_rls_context,
    set_rls_user_context,
    set_rls_workspace_context,
)


class _FakeSession:
    def __init__(self, dialect: str = "postgresql") -> None:
        self.info: dict = {}
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        self.executed: list[tuple[object, dict]] = []

    def get_bind(self):
        return self.bind

    def execute(self, statement, parameters):
        self.executed.append((statement, dict(parameters)))
        return None


class _FakeConnection:
    def __init__(self, dialect: str = "postgresql") -> None:
        self.dialect = SimpleNamespace(name=dialect)
        self.executed: list[tuple[object, dict]] = []

    def execute(self, statement, parameters):
        self.executed.append((statement, dict(parameters)))
        return None


def test_context_is_transaction_local_and_sets_verified_user_and_workspace():
    session = _FakeSession()

    values = set_rls_context(
        session,
        user_id=17,
        workspace_id=42,
        session_token_hash="a" * 64,
    )

    assert values["user_id"] == "17"
    assert values["workspace_id"] == "42"
    assert values["session_token_hash"] == "a" * 64
    assert values["auth_email"] == ""
    assert values["auth_challenge_token_hash"] == ""
    assert len(session.executed) == 1
    assert session.executed[0][1] == values


def test_workspace_context_preserves_browser_session_scope():
    session = _FakeSession()
    set_rls_context(session, user_id=17, workspace_id=None, session_token_hash="b" * 64)

    values = set_rls_workspace_context(session, 17, 42)

    assert values["user_id"] == "17"
    assert values["workspace_id"] == "42"
    assert values["session_token_hash"] == "b" * 64


def test_user_context_clears_stale_workspace_context():
    session = _FakeSession()
    set_rls_context(session, user_id=17, workspace_id=42)

    values = set_rls_user_context(session, 17)

    assert values["user_id"] == "17"
    assert values["workspace_id"] == ""


def test_context_rejects_invalid_ids_and_session_hashes():
    session = _FakeSession()

    with pytest.raises(ValueError):
        set_rls_context(session, user_id=0)
    with pytest.raises(ValueError):
        set_rls_context(session, workspace_id="42; SELECT 1")
    with pytest.raises(ValueError):
        set_rls_context(session, session_token_hash="not-a-sha256-hash")


def test_after_begin_reapplies_context_only_for_outer_postgres_transaction():
    session = _FakeSession()
    values = set_rls_context(session, user_id=17, workspace_id=42)
    connection = _FakeConnection()

    apply_rls_context_after_begin(
        session,
        SimpleNamespace(parent=None),
        connection,
    )

    assert len(connection.executed) == 1
    assert connection.executed[0][1] == values

    nested_connection = _FakeConnection()
    apply_rls_context_after_begin(
        session,
        SimpleNamespace(parent=object()),
        nested_connection,
    )
    assert nested_connection.executed == []


def test_after_begin_is_noop_for_non_postgresql_connections():
    session = _FakeSession("sqlite")
    set_rls_context(session, user_id=17, workspace_id=42)
    connection = _FakeConnection("sqlite")

    apply_rls_context_after_begin(
        session,
        SimpleNamespace(parent=None),
        connection,
    )

    assert connection.executed == []


def test_context_is_stored_on_session_not_global_state_and_can_be_cleared():
    first = _FakeSession()
    second = _FakeSession()

    set_rls_context(first, user_id=17, workspace_id=42)

    assert context_values(first)["workspace_id"] == "42"
    assert all(value == "" for value in context_values(second).values())

    clear_rls_context(first)
    assert RLS_CONTEXT_INFO_KEY not in first.info


def test_user_and_workspace_transitions_clear_native_connector_rls_scope():
    connector_id = "123e4567-e89b-12d3-a456-426614174000"

    user_session = _FakeSession()
    set_rls_context(
        user_session,
        user_id=None,
        workspace_id=42,
        provider_connector_id=connector_id,
    )
    user_values = set_rls_user_context(user_session, 17)
    assert user_values["user_id"] == "17"
    assert user_values["workspace_id"] == ""
    assert user_values["provider_connector_id"] == ""
    assert user_values["provider_connector_pairing_challenge_hash"] == ""
    assert user_values["provider_connector_credential_token_hash"] == ""

    workspace_session = _FakeSession()
    set_rls_context(
        workspace_session,
        user_id=None,
        workspace_id=None,
        provider_connector_id=None,
        provider_connector_pairing_challenge_hash="a" * 64,
        provider_connector_credential_token_hash="b" * 64,
    )
    workspace_values = set_rls_workspace_context(workspace_session, 17, 42)
    assert workspace_values["user_id"] == "17"
    assert workspace_values["workspace_id"] == "42"
    assert workspace_values["provider_connector_id"] == ""
    assert workspace_values["provider_connector_pairing_challenge_hash"] == ""
    assert workspace_values["provider_connector_credential_token_hash"] == ""

