from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.notifications_v2 import iean_publisher


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeSession:
    def __init__(self, dialect: str = "postgresql", *, execute_error: Exception | None = None):
        self._bind = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        self.execute_error = execute_error
        self.executed = []
        self.commits = 0
        self.rollbacks = 0
        self.nested_transactions = 0

    def get_bind(self):
        return self._bind

    def begin_nested(self):
        self.nested_transactions += 1
        return nullcontext()

    def execute(self, statement, parameters):
        self.executed.append((str(statement), parameters))
        if self.execute_error is not None:
            raise self.execute_error
        return _ScalarResult(uuid4())

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_registration_uses_only_stable_source_identifier_and_commits_append():
    db = _FakeSession()
    result = iean_publisher.publish_iean_submission_registered_best_effort(
        db,
        submission_id="  sub-registered-001  ",
    )

    assert result is True
    assert db.nested_transactions == 1
    assert db.commits == 1
    assert db.rollbacks == 0
    sql, parameters = db.executed[0]
    assert "ttl_notifications_iean_append_submission_v2" in sql
    assert parameters == {"submission_id": "sub-registered-001"}


def test_review_uses_committed_audit_identifier_not_user_supplied_payload():
    db = _FakeSession()
    result = iean_publisher.publish_iean_submission_review_best_effort(
        db,
        audit_event_id=907,
    )

    assert result is True
    assert db.commits == 1
    sql, parameters = db.executed[0]
    assert "ttl_notifications_iean_append_review_v2" in sql
    assert parameters == {"audit_event_id": 907}


def test_non_postgresql_dialect_is_a_safe_noop():
    db = _FakeSession("sqlite")

    assert iean_publisher.publish_iean_submission_registered_best_effort(
        db,
        submission_id="sub-1",
    ) is False
    assert db.executed == []
    assert db.commits == 0
    assert db.rollbacks == 0


def test_append_failure_is_best_effort_and_rolls_back_notification_transaction(caplog):
    db = _FakeSession(execute_error=RuntimeError("test append failure"))

    result = iean_publisher.publish_iean_submission_review_best_effort(
        db,
        audit_event_id=12,
    )

    assert result is False
    assert db.commits == 0
    assert db.rollbacks == 1
    assert "IEAN notification append failed" in caplog.text
    assert "review" in caplog.text
    assert "12" in caplog.text


@pytest.mark.parametrize("value", [None, "", "  ", "x" * 65])
def test_registration_rejects_invalid_identifiers(value):
    db = _FakeSession()
    with pytest.raises(ValueError, match="IEAN_SUBMISSION_ID_INVALID"):
        iean_publisher.publish_iean_submission_registered_best_effort(
            db,
            submission_id=value,
        )
    assert db.executed == []


@pytest.mark.parametrize("value", [0, -1, True, False, "1", 1.5, None])
def test_review_rejects_non_positive_or_non_integer_audit_identifiers(value):
    db = _FakeSession()
    with pytest.raises(ValueError, match="IEAN_AUDIT_EVENT_ID_INVALID"):
        iean_publisher.publish_iean_submission_review_best_effort(
            db,
            audit_event_id=value,
        )
    assert db.executed == []


def test_sql_apply_is_additive_and_keeps_reconciliation_dormant():
    sql_path = Path(__file__).parents[2] / "app" / "services" / "notifications_v2" / "sql" / "010_notifications_v2_iean_source_publishers_apply.sql"
    sql = sql_path.read_text(encoding="utf-8").lower()

    assert "create function public.ttl_notifications_iean_append_event_internal_v2" in sql
    assert "create function public.ttl_notifications_iean_append_submission_v2" in sql
    assert "create function public.ttl_notifications_iean_append_review_v2" in sql
    assert "create function public.ttl_notifications_iean_reconcile_v2" in sql
    assert "create or replace" not in sql
    assert "alter table" not in sql
    assert "create table" not in sql
    assert "drop function" not in sql
    assert "cascade" not in sql
    assert "grant execute on function public.ttl_notifications_iean_append_submission_v2" in sql
    assert "grant execute on function public.ttl_notifications_iean_append_review_v2" in sql
    assert "grant execute on function public.ttl_notifications_iean_reconcile_v2" in sql
    assert "alter role" not in sql
    assert "create role" not in sql
    assert "alter role" not in sql
    assert "password" not in sql
    assert "for update of s skip locked" in sql
    assert "for update of a skip locked" in sql
    assert "join public.iean_submission_sessions ss" in sql
    assert "join public.iean_invitations i" in sql
    assert "ss.status='completed'" in sql
    assert "ss.completed_at is not null" in sql


def test_review_decision_contract_is_finite_and_note_is_not_in_notification_sql():
    route_path = Path(__file__).parents[2] / "app" / "api" / "routes" / "administration_v2.py"
    route = route_path.read_text(encoding="utf-8")
    sql_path = Path(__file__).parents[2] / "app" / "services" / "notifications_v2" / "sql" / "010_notifications_v2_iean_source_publishers_apply.sql"
    sql = sql_path.read_text(encoding="utf-8")

    for decision in ("ACCEPTED", "REJECTED", "MORE_INFORMATION_REQUIRED"):
        assert decision in route
        assert decision in sql
    assert "Literal[\"ACCEPTED\", \"REJECTED\", \"MORE_INFORMATION_REQUIRED\"]" in route
    assert "v_decision" in sql
    assert "new_state::jsonb->>'note'" not in sql
    assert "payload.note" in route  # note remains in authoritative audit, not notification payload
    assert sql.count("v_severity := 'INFO';") == 2
    assert "v_severity := 'MEDIUM';" not in sql and "v_severity := 'LOW';" not in sql
    assert "publish_iean_submission_review_best_effort" in route


def test_registration_publisher_is_after_irreversible_source_commit():
    service_path = Path(__file__).parents[2] / "app" / "services" / "administration_v2" / "iean" / "submission_service.py"
    source = service_path.read_text(encoding="utf-8")

    publish_anchor = "publish_iean_submission_registered_best_effort("
    publish_index = source.index(publish_anchor)
    commit_index = source.rfind("self.db.commit()", 0, publish_index)
    refresh_index = source.rfind("self.db.refresh(submission)", 0, publish_index)
    assert commit_index >= 0
    assert refresh_index > commit_index
    assert publish_index > refresh_index


def test_registration_restores_verified_session_id_before_notification_append():
    service_path = Path(__file__).parents[2] / "app" / "services" / "administration_v2" / "iean" / "submission_service.py"
    source = service_path.read_text(encoding="utf-8")

    assert "    set_rls_context," in source
    publish_index = source.rfind("publish_iean_submission_registered_best_effort(")
    refresh_index = source.rfind("self.db.refresh(submission)", 0, publish_index)
    scope_index = source.rfind(
        "set_rls_context(\n            self.db,\n            iean_session_id=session.session_id,\n        )",
        0,
        publish_index,
    )

    assert refresh_index >= 0
    assert scope_index > refresh_index
    assert publish_index > scope_index
