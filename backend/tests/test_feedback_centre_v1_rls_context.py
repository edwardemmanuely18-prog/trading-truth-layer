from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.rls_context import (
    RLS_CONTEXT_INFO_KEY,
    context_values,
    set_rls_context,
    set_rls_feedback_context,
    set_rls_feedback_access_audit_context,
    set_rls_feedback_platform_audit_context,
)


class _FakeSession:
    """Small PostgreSQL-context adapter matching set_rls_context's fallback API."""

    def __init__(self) -> None:
        self.info: dict = {}
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
        self.executed: list[tuple[object, dict]] = []

    def get_bind(self):
        return self.bind

    def execute(self, statement, parameters):
        self.executed.append((statement, dict(parameters)))
        return None


def _verified_platform_session() -> _FakeSession:
    session = _FakeSession()
    set_rls_context(session, user_id=17)
    return session


def test_feedback_record_management_requires_platform_context():
    session = _verified_platform_session()

    with pytest.raises(
        RuntimeError,
        match="FEEDBACK_RECORD_MANAGE_REQUIRES_PLATFORM_CONTEXT",
    ):
        set_rls_feedback_context(session, record_manage=True)

    assert context_values(session)["feedback_record_manage"] == ""


def test_feedback_response_access_requires_platform_context():
    session = _verified_platform_session()

    with pytest.raises(
        RuntimeError,
        match="FEEDBACK_RESPOND_ACCESS_REQUIRES_PLATFORM_CONTEXT",
    ):
        set_rls_feedback_context(session, respond_access=True)

    assert context_values(session)["feedback_respond_access"] == ""


def test_feedback_management_and_response_scopes_are_independent():
    session = _verified_platform_session()

    values = set_rls_feedback_context(
        session,
        platform_access=True,
        record_manage=True,
    )

    assert values["feedback_platform_access"] == "true"
    assert values["feedback_record_manage"] == "true"
    assert values["feedback_respond_access"] == ""
    assert values["feedback_security_access"] == ""
    assert values["feedback_access_manage"] == ""


def test_feedback_response_scope_can_be_enabled_without_record_management():
    session = _verified_platform_session()

    values = set_rls_feedback_context(
        session,
        platform_access=True,
        respond_access=True,
    )

    assert values["feedback_platform_access"] == "true"
    assert values["feedback_record_manage"] == ""
    assert values["feedback_respond_access"] == "true"


def test_disabling_feedback_platform_context_clears_all_feedback_operation_flags():
    session = _verified_platform_session()
    set_rls_feedback_context(
        session,
        platform_access=True,
        record_manage=True,
        respond_access=True,
        security_access=True,
        access_manage=True,
    )

    values = set_rls_feedback_context(session)

    assert values["feedback_platform_access"] == ""
    assert values["feedback_record_manage"] == ""
    assert values["feedback_respond_access"] == ""
    assert values["feedback_security_access"] == ""
    assert values["feedback_access_manage"] == ""


def test_feedback_context_flags_are_applied_as_transaction_local_sql_parameters():
    session = _verified_platform_session()
    values = set_rls_feedback_context(
        session,
        platform_access=True,
        record_manage=True,
        respond_access=True,
    )

    _, parameters = session.executed[-1]
    assert parameters["feedback_platform_access"] == "true"
    assert parameters["feedback_record_manage"] == "true"
    assert parameters["feedback_respond_access"] == "true"
    assert parameters == values
    assert RLS_CONTEXT_INFO_KEY in session.info



def test_feedback_access_audit_context_is_one_shot_and_not_persisted_in_session_context():
    session = _verified_platform_session()

    enabled = set_rls_feedback_access_audit_context(session, enabled=True)

    assert enabled == "true"
    statement, parameters = session.executed[-1]
    assert "set_config('ttl.feedback_access_audit', :value, true)" in str(statement)
    assert parameters == {"value": "true"}
    assert "feedback_access_audit" not in context_values(session)
    assert context_values(session)["platform_audit_access"] == ""
    assert context_values(session)["feedback_platform_access"] == ""
    assert context_values(session)["feedback_access_manage"] == ""

    disabled = set_rls_feedback_access_audit_context(session, enabled=False)

    assert disabled == ""
    _, clear_parameters = session.executed[-1]
    assert clear_parameters == {"value": ""}
    assert "feedback_access_audit" not in context_values(session)


def test_feedback_access_audit_context_requires_verified_internal_user():
    session = _FakeSession()
    with pytest.raises(RuntimeError, match="FEEDBACK_ACCESS_AUDIT_REQUIRES_VERIFIED_USER"):
        set_rls_feedback_access_audit_context(session)

    set_rls_context(session, user_id=17, api_client_id="00000000-0000-4000-8000-000000000001")
    with pytest.raises(RuntimeError, match="FEEDBACK_ACCESS_AUDIT_REQUIRES_INTERNAL_USER"):
        set_rls_feedback_access_audit_context(session)


def test_feedback_bootstrap_and_manager_contexts_are_mutually_exclusive():
    session = _verified_platform_session()
    with pytest.raises(
        RuntimeError,
        match="FEEDBACK_ACCESS_MANAGER_AND_BOOTSTRAP_SCOPES_ARE_MUTUALLY_EXCLUSIVE",
    ):
        set_rls_feedback_context(
            session,
            platform_access=True,
            access_manage=True,
            access_bootstrap=True,
        )



def test_feedback_platform_audit_context_is_one_shot_and_allowlisted():
    session = _verified_platform_session()
    set_rls_feedback_context(
        session,
        platform_access=True,
        respond_access=True,
        record_manage=True,
    )

    enabled = set_rls_feedback_platform_audit_context(
        session,
        event_type="FEEDBACK_CUSTOMER_RESPONSE_SENT",
        enabled=True,
    )

    assert enabled == "true"
    statement, parameters = session.executed[-1]
    assert "set_config('ttl.platform_audit_access', :value, true)" in str(statement)
    assert parameters == {"value": "true"}
    assert context_values(session)["platform_audit_access"] == ""
    assert "platform_audit_access" in context_values(session)

    cleared = set_rls_feedback_platform_audit_context(
        session,
        event_type="FEEDBACK_CUSTOMER_RESPONSE_SENT",
        enabled=False,
    )
    assert cleared == ""
    _, clear_parameters = session.executed[-1]
    assert clear_parameters == {"value": ""}


def test_feedback_platform_audit_context_requires_verified_feedback_operation_grant():
    session = _verified_platform_session()
    with pytest.raises(
        RuntimeError,
        match="FEEDBACK_PLATFORM_AUDIT_REQUIRES_FEEDBACK_PLATFORM_GRANT",
    ):
        set_rls_feedback_platform_audit_context(
            session, event_type="FEEDBACK_TRIAGED"
        )

    set_rls_feedback_context(session, platform_access=True)
    with pytest.raises(
        RuntimeError,
        match="FEEDBACK_PLATFORM_AUDIT_REQUIRES_OPERATION_GRANT",
    ):
        set_rls_feedback_platform_audit_context(
            session, event_type="FEEDBACK_TRIAGED"
        )


def test_feedback_platform_audit_response_event_requires_response_grant():
    session = _verified_platform_session()
    set_rls_feedback_context(session, platform_access=True, record_manage=True)
    with pytest.raises(
        RuntimeError,
        match="FEEDBACK_PLATFORM_AUDIT_REQUIRES_RESPONSE_GRANT",
    ):
        set_rls_feedback_platform_audit_context(
            session, event_type="FEEDBACK_CUSTOMER_RESPONSE_SENT"
        )


def test_feedback_platform_audit_internal_note_requires_investigation_grant():
    session = _verified_platform_session()
    set_rls_feedback_context(session, platform_access=True, record_manage=True)
    with pytest.raises(
        RuntimeError,
        match="FEEDBACK_PLATFORM_AUDIT_REQUIRES_INVESTIGATION_GRANT",
    ):
        set_rls_feedback_platform_audit_context(
            session, event_type="FEEDBACK_INTERNAL_NOTE_ADDED"
        )


def test_feedback_platform_audit_context_rejects_unapproved_event_types():
    session = _verified_platform_session()
    set_rls_feedback_context(
        session,
        platform_access=True,
        record_manage=True,
        respond_access=True,
    )
    with pytest.raises(
        RuntimeError,
        match="FEEDBACK_PLATFORM_AUDIT_EVENT_NOT_ALLOWED",
    ):
        set_rls_feedback_platform_audit_context(
            session, event_type="UNRELATED_PLATFORM_AUDIT"
        )
