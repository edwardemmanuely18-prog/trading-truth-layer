from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.rls_context import (
    RLS_CONTEXT_INFO_KEY,
    context_values,
    set_rls_context,
    set_rls_feedback_context,
    set_rls_feedback_access_audit_context,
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



def test_feedback_access_audit_context_is_distinct_from_platform_owner_audit_and_feedback_access():
    session = _verified_platform_session()

    values = set_rls_feedback_access_audit_context(session)

    assert values["feedback_access_audit"] == "true"
    assert values["platform_audit_access"] == ""
    assert values["feedback_platform_access"] == ""
    assert values["feedback_access_manage"] == ""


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
