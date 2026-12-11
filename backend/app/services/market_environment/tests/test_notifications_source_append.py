from __future__ import annotations

from pathlib import Path

from app.services.market_environment.acquisition.notifications import (
    append_terminal_source_notification,
    capture_requester_notification_snapshot,
    reconcile_market_environment_source_notifications,
)


class _FakeSavepoint:
    def __init__(self):
        self.is_active = True
        self.committed = False
        self.rolled_back = False

    def commit(self):
        self.committed = True
        self.is_active = False

    def rollback(self):
        self.rolled_back = True
        self.is_active = False


class _FakeResult:
    def __init__(self, value=None, error=None):
        self.value = value
        self.error = error

    def scalar_one_or_none(self):
        if self.error:
            raise self.error
        return self.value


class _FakeSession:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.savepoints: list[_FakeSavepoint] = []
        self.executed = []
        self.flush_count = 0
        self.commit_count = 0
        self.rollback_count = 0

    def flush(self):
        self.flush_count += 1

    def begin_nested(self):
        sp = _FakeSavepoint()
        self.savepoints.append(sp)
        return sp

    def execute(self, statement, params):
        self.executed.append((str(statement), params))
        if self.error:
            raise self.error
        return _FakeResult(self.result)

    def commit(self):
        self.commit_count += 1

    def rollback(self):
        self.rollback_count += 1


def test_capture_requester_snapshot_commits_only_its_savepoint():
    snapshot = {
        "resolver_version": "me_original_requester_v1",
        "resolution": "ACTIVE_REQUESTER",
        "membership_id": 17,
        "membership_version": 3,
        "resolved_at_utc": "2026-11-26T09:00:00.000000Z",
    }
    db = _FakeSession(result=snapshot)

    actual = capture_requester_notification_snapshot(db, "run-1")

    assert actual == snapshot
    assert db.flush_count == 1
    assert len(db.savepoints) == 1 and db.savepoints[0].committed
    assert db.commit_count == 0
    assert db.rollback_count == 0


def test_capture_requester_snapshot_fails_closed_when_resolver_errors():
    db = _FakeSession(error=RuntimeError("test-only"))

    actual = capture_requester_notification_snapshot(db, "run-2")

    assert actual == {
        "resolver_version": "me_original_requester_v1",
        "resolution": "UNRESOLVED",
    }
    assert len(db.savepoints) == 1 and db.savepoints[0].rolled_back
    assert db.commit_count == 0


def test_terminal_append_failure_rolls_back_savepoint_not_outer_transaction():
    db = _FakeSession(error=RuntimeError("test-only"))

    succeeded = append_terminal_source_notification(db, 901)

    assert succeeded is False
    assert db.flush_count == 1
    assert len(db.savepoints) == 1 and db.savepoints[0].rolled_back
    assert db.commit_count == 0
    assert db.rollback_count == 0


def test_reconciliation_commits_recovered_outbox_independently():
    stats = {"batch_limit": 100, "scanned": 2, "appended_or_already_present": 2, "failed": 0}
    db = _FakeSession(result=stats)

    actual = reconcile_market_environment_source_notifications(db, limit=100)

    assert actual == stats
    assert len(db.savepoints) == 1 and db.savepoints[0].committed
    assert db.commit_count == 1
    assert db.rollback_count == 0


def test_reconciliation_rejects_an_unbounded_page():
    db = _FakeSession(result={})
    try:
        reconcile_market_environment_source_notifications(db, limit=101)
    except ValueError as exc:
        assert "LIMIT_INVALID" in str(exc)
    else:
        raise AssertionError("Expected page-size validation failure")
    assert db.savepoints == []


def test_source_terminal_paths_capture_attempt_identity_and_call_savepoint_appender():
    package_backend = Path(__file__).resolve().parents[4]
    execution = (package_backend / "app/services/market_environment/acquisition/execution.py").read_text(encoding="utf-8")
    assert execution.count("capture_requester_notification_snapshot(self.db, run.id)") == 2
    assert execution.count("append_terminal_source_notification(self.db, int(") == 2
    assert execution.count('"attempt_count": int(run.attempt_count)') == 2
    assert execution.count('"notification_recipient_snapshot": requester_snapshot') == 2


def test_worker_reconciles_before_claiming_the_next_run():
    package_backend = Path(__file__).resolve().parents[4]
    worker = (package_backend / "app/services/market_environment/tasks/worker.py").read_text(encoding="utf-8")
    assert "reconcile_market_environment_source_notifications(db, limit=100)" in worker
    assert worker.index("reconcile_market_environment_source_notifications(db, limit=100)") < worker.index("ttl_market_environment_next_pending_run()")


def test_publisher_does_not_call_actor_self_or_email_delivery_functions():
    source = Path(__file__).resolve().parents[1] / "acquisition" / "notifications.py"
    publisher = source.read_text(encoding="utf-8")
    assert "ttl_notifications_market_environment_resolve_requester_v2" in publisher
    assert "ttl_notifications_market_environment_append_v2" in publisher
    assert "ttl_notifications_market_environment_reconcile_v2" in publisher
    assert "ttl_notifications_enqueue_recipient_v2" not in publisher
    assert "ttl_notifications_claim_next_email_delivery_v2" not in publisher
    assert "email" not in publisher.lower()
