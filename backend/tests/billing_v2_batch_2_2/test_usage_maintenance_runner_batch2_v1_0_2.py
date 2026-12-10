from __future__ import annotations

import argparse
from types import SimpleNamespace

import pytest

from app.scripts import run_entitlement_usage_maintenance as runner


class _Session:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self.info = {"ttl_rls_context": {"workspace_id": "2"}}

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def _valid_flags(monkeypatch):
    monkeypatch.setattr(runner, "service_name", "billing_processor")
    monkeypatch.setattr(runner.settings, "TTL_DATABASE_SERVICE", "billing_processor", raising=False)
    for name in runner._REQUIRED_FLAGS:
        monkeypatch.setattr(runner.settings, name, True, raising=False)


def test_runner_uses_fresh_session_and_closes_after_maintenance(monkeypatch):
    session = _Session()
    result = runner._run_maintenance_batch(
        batch_size=25,
        session_factory=lambda: session,
        maintenance_fn=lambda db, *, batch_size: {"aggregates_refreshed": batch_size},
    )
    assert result == {"aggregates_refreshed": 25}
    assert session.closed is True
    assert session.rollbacks == 0
    assert "ttl_rls_context" not in session.info


def test_runner_rolls_back_and_closes_on_maintenance_error():
    session = _Session()
    def fail(*_args, **_kwargs):
        raise RuntimeError("maintenance_acceptance_probe")
    with pytest.raises(RuntimeError, match="maintenance_acceptance_probe"):
        runner._run_maintenance_batch(
            batch_size=25, session_factory=lambda: session, maintenance_fn=fail
        )
    assert session.rollbacks == 1
    assert session.closed is True
    assert "ttl_rls_context" not in session.info


def test_snapshot_rebuild_uses_committed_keyset_pages_and_advances_cursor():
    sessions = [_Session(), _Session()]
    calls = []
    results = iter([
        {"snapshot_workspaces_seen": 25, "snapshots_rebuilt": 20, "snapshots_unchanged": 5,
         "next_after_workspace_id": 40},
        {"snapshot_workspaces_seen": 2, "snapshots_rebuilt": 1, "snapshots_unchanged": 1,
         "next_after_workspace_id": None},
    ])
    def rebuild(db, *, limit, after_workspace_id):
        calls.append((db, limit, after_workspace_id))
        return next(results)
    summary = runner._rebuild_all_snapshots(
        batch_size=25, session_factory=lambda: sessions.pop(0), rebuild_fn=rebuild
    )
    assert [(limit, after) for _db, limit, after in calls] == [(25, None), (25, 40)]
    assert summary == {"snapshot_pages": 2, "snapshot_workspaces_seen": 27,
                       "snapshots_rebuilt": 21, "snapshots_unchanged": 6}
    assert all(db.commits == 1 and db.closed for db, _limit, _after in calls)


def test_snapshot_rebuild_caps_page_size_at_service_limit():
    session = _Session()
    limits = []
    def rebuild(_db, *, limit, after_workspace_id):
        limits.append(limit)
        return {"snapshot_workspaces_seen": 0, "snapshots_rebuilt": 0,
                "snapshots_unchanged": 0, "next_after_workspace_id": None}
    runner._rebuild_all_snapshots(batch_size=1500, session_factory=lambda: session, rebuild_fn=rebuild)
    assert limits == [1000]
    assert session.commits == 1


def test_snapshot_rebuild_rejects_non_advancing_cursor():
    session = _Session()
    results = iter([
        {"snapshot_workspaces_seen": 10, "snapshots_rebuilt": 10, "snapshots_unchanged": 0,
         "next_after_workspace_id": 10},
        {"snapshot_workspaces_seen": 10, "snapshots_rebuilt": 0, "snapshots_unchanged": 10,
         "next_after_workspace_id": 10},
    ])
    with pytest.raises(RuntimeError, match="snapshot_rebuild_pagination_did_not_advance"):
        runner._rebuild_all_snapshots(
            batch_size=10, session_factory=lambda: session, rebuild_fn=lambda *_a, **_k: next(results)
        )


def test_snapshot_rebuild_requires_one_shot_mode():
    parser = argparse.ArgumentParser()
    args = SimpleNamespace(once=False, rebuild_snapshots=True)
    monkeypatch = pytest.MonkeyPatch()
    _valid_flags(monkeypatch)
    try:
        with pytest.raises(SystemExit):
            runner._validate_process(args, parser)
    finally:
        monkeypatch.undo()


@pytest.mark.parametrize("once", [True, False])
def test_all_four_existing_feature_flags_are_required_in_every_mode(once):
    parser = argparse.ArgumentParser()
    args = SimpleNamespace(once=once, rebuild_snapshots=False)
    monkeypatch = pytest.MonkeyPatch()
    _valid_flags(monkeypatch)
    monkeypatch.setattr(runner.settings, "TTL_BILLING_PROCESSOR_ENABLED", False, raising=False)
    try:
        with pytest.raises(SystemExit):
            runner._validate_process(args, parser)
    finally:
        monkeypatch.undo()


def test_runner_requires_dedicated_billing_processor_database_service():
    parser = argparse.ArgumentParser()
    args = SimpleNamespace(once=True, rebuild_snapshots=False)
    monkeypatch = pytest.MonkeyPatch()
    _valid_flags(monkeypatch)
    monkeypatch.setattr(runner, "service_name", "api")
    try:
        with pytest.raises(SystemExit):
            runner._validate_process(args, parser)
    finally:
        monkeypatch.undo()


@pytest.mark.parametrize("batch,poll", [(0, 30), (2001, 30), (10, 4.99), (10, 600.01)])
def test_runner_rejects_out_of_bounds_batch_and_poll_values(batch, poll):
    parser = runner._build_parser()
    args = SimpleNamespace(batch_size=batch, poll_seconds=poll)
    with pytest.raises(SystemExit):
        runner._resolve_limits(args, parser)
