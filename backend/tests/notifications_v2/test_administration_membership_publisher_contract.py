from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.services.notifications_v2 import administration_membership_publisher as publisher


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _DB:
    def __init__(self, *, dialect="postgresql", result="00000000-0000-0000-0000-000000000001", fail=False):
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        self.result = result
        self.fail = fail
        self.events = []
        self.statements = []

    def get_bind(self):
        return self.bind

    @contextmanager
    def begin_nested(self):
        self.events.append("savepoint_begin")
        try:
            yield
        except Exception:
            self.events.append("savepoint_error")
            raise
        else:
            self.events.append("savepoint_release")

    def execute(self, statement, parameters):
        self.statements.append((str(statement), dict(parameters)))
        self.events.append("execute")
        if self.fail:
            raise RuntimeError("synthetic append failure")
        return _Result(self.result)

    def commit(self):
        self.events.append("commit")

    def rollback(self):
        self.events.append("rollback")


@pytest.mark.parametrize(
    "function,expected_sql,parameters,source_id",
    [
        (
            publisher.publish_workspace_invitation_accepted_best_effort,
            "ttl_notifications_administration_append_invitation_accepted_v2",
            {"invite_id": 41},
            41,
        ),
        (
            publisher.publish_workspace_member_lifecycle_changed_best_effort,
            "ttl_notifications_administration_append_membership_lifecycle_v2",
            {"audit_event_id": 42},
            42,
        ),
        (
            publisher.publish_workspace_access_profile_assigned_best_effort,
            "ttl_notifications_administration_append_access_profile_assigned",
            {"audit_event_id": 43},
            43,
        ),
        (
            publisher.publish_elevated_permission_decision_best_effort,
            "ttl_notifications_administration_append_elevated_permission_dec",
            {"audit_event_id": 44},
            44,
        ),
    ],
)
def test_typed_publishers_pass_only_stable_source_id(function, expected_sql, parameters, source_id):
    db = _DB()
    assert function(db, **parameters) is True
    assert len(db.statements) == 1
    sql, passed = db.statements[0]
    assert expected_sql in sql
    assert passed == parameters
    assert db.events == ["savepoint_begin", "execute", "savepoint_release", "commit"]


@pytest.mark.parametrize("bad_id", [None, 0, -1, True, False, "41", 1.5])
def test_typed_publishers_reject_non_positive_integer_ids(bad_id):
    db = _DB()
    with pytest.raises(ValueError):
        publisher.publish_workspace_invitation_accepted_best_effort(db, invite_id=bad_id)
    assert not db.statements
    assert not db.events


def test_non_postgresql_database_skips_source_outbox_call():
    db = _DB(dialect="sqlite")
    assert publisher.publish_workspace_invitation_accepted_best_effort(db, invite_id=41) is False
    assert db.statements == []
    assert db.events == []


def test_missing_event_id_rolls_back_and_returns_false():
    db = _DB(result=None)
    assert publisher.publish_workspace_member_lifecycle_changed_best_effort(
        db, audit_event_id=42
    ) is False
    assert db.events == ["savepoint_begin", "execute", "savepoint_error", "rollback"]


def test_sql_error_is_best_effort_and_source_transaction_is_not_replayed(caplog):
    db = _DB(fail=True)
    assert publisher.publish_elevated_permission_decision_best_effort(
        db, audit_event_id=44
    ) is False
    assert db.events == ["savepoint_begin", "execute", "savepoint_error", "rollback"]
    assert "source_id=44" in caplog.text
    assert "decision reason" not in caplog.text.lower()


def test_after_commit_adapter_restores_actor_scope_before_append(monkeypatch):
    events = []
    db = _DB()

    def set_context(_db, *, user_id, workspace_id):
        events.append(("set_rls_context", user_id, workspace_id))

    def publish(_db, *, audit_event_id):
        events.append(("publish", audit_event_id))
        return True

    monkeypatch.setattr(publisher, "set_rls_context", set_context)
    monkeypatch.setattr(
        publisher, "publish_workspace_access_profile_assigned_best_effort", publish
    )
    result = publisher.publish_workspace_access_profile_assigned_after_commit(
        db,
        workspace_id=7,
        actor_user_id=19,
        audit_event_id=91,
    )
    assert result is True
    assert events == [("set_rls_context", 19, 7), ("publish", 91)]


def test_after_commit_adapter_swallows_context_restore_failure(monkeypatch):
    events = []
    db = _DB()

    def fail_context(*_args, **_kwargs):
        events.append("context_failed")
        raise RuntimeError("synthetic scope restore failure")

    monkeypatch.setattr(publisher, "set_rls_context", fail_context)
    monkeypatch.setattr(
        publisher,
        "publish_elevated_permission_decision_best_effort",
        lambda *_args, **_kwargs: pytest.fail("publisher must not run without restored RLS context"),
    )
    assert publisher.publish_elevated_permission_decision_after_commit(
        db, workspace_id=7, actor_user_id=19, audit_event_id=92
    ) is False
    assert events == ["context_failed"]
    assert db.events == ["rollback"]
