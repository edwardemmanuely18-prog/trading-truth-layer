from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.provider_connections.models import ConnectionStatus
from app.services.provider_connections.service import ProviderConnectionsService


class FakeDB:
    def __init__(self, events: list[str], *, fail_commit: bool = False):
        self.events = events
        self.fail_commit = fail_commit

    def commit(self) -> None:
        self.events.append("db.commit")
        if self.fail_commit:
            raise RuntimeError("injected_commit_failure")

    def rollback(self) -> None:
        self.events.append("db.rollback")


class FakePersistence:
    def __init__(self, events: list[str], *, existing=None, delete_result=True):
        self.events = events
        self.existing = existing
        self.delete_result = delete_result

    def get_for_workspace_in_session(self, db, *, workspace_id: int, connection_id: str):
        assert workspace_id == 7
        assert connection_id == "pc-7-a"
        self.events.append("persistence.get")
        return self.existing

    def delete_for_workspace_in_session(self, db, *, workspace_id: int, connection_id: str):
        assert workspace_id == 7
        assert connection_id == "pc-7-a"
        self.events.append("persistence.delete")
        return self.delete_result


def _service(persistence: FakePersistence, events: list[str]) -> ProviderConnectionsService:
    service = object.__new__(ProviderConnectionsService)
    service.persistence = persistence
    service._synchronization_sessions = {}
    service.registry = SimpleNamespace()
    return service


def _patch_psc_cleanup(monkeypatch, events: list[str], callback):
    from app.services.provider_source_context.service import provider_source_context_service

    def cleanup(**kwargs):
        events.append("psc.cleanup")
        return callback(**kwargs)

    monkeypatch.setattr(provider_source_context_service, "deactivate_connection_bindings", cleanup)


def _patch_topology_cleanup(monkeypatch, events: list[str], callback):
    from app.services.institutional_source_topology.service import institutional_account_topology_service

    def cleanup(**kwargs):
        events.append("topology.cleanup")
        return callback(**kwargs)

    monkeypatch.setattr(institutional_account_topology_service, "deactivate_connection_bindings", cleanup)
def test_synchronization_session_accessor_returns_session_and_none():
    service = _service(FakePersistence([]), [])
    active = {"status": "running", "worker_id": "worker-1"}
    service._synchronization_sessions["pc-7-a"] = active

    assert service._get_synchronization_session("pc-7-a") is active
    assert service._get_synchronization_session("missing") is None


def test_delete_blocks_in_process_running_synchronization_before_database_access():
    events: list[str] = []
    service = _service(FakePersistence(events), events)
    service._synchronization_sessions["pc-7-a"] = {"status": "running", "workspace_id": 7}
    db = FakeDB(events)

    with pytest.raises(RuntimeError, match="provider_connection_synchronization_in_progress"):
        service.delete_connection(workspace_id=7, connection_id="pc-7-a", db=db, actor_user_id=41)

    assert events == []


def test_delete_blocks_persisted_synchronizing_state_and_rolls_back():
    events: list[str] = []
    existing = SimpleNamespace(status=ConnectionStatus.SYNCHRONIZING)
    persistence = FakePersistence(events, existing=existing, delete_result=True)
    service = _service(persistence, events)
    db = FakeDB(events)

    with pytest.raises(RuntimeError, match="provider_connection_synchronization_in_progress"):
        service.delete_connection(workspace_id=7, connection_id="pc-7-a", db=db, actor_user_id=41)

    assert events == ["persistence.get", "db.rollback"]


def test_successful_delete_commits_resource_removal_before_external_cleanup(monkeypatch):
    events: list[str] = []
    existing = SimpleNamespace(status=ConnectionStatus.CONNECTED)
    persistence = FakePersistence(events, existing=existing, delete_result=True)
    service = _service(persistence, events)
    db = FakeDB(events)

    _patch_psc_cleanup(
        monkeypatch,
        events,
        lambda **kwargs: 2,
    )
    _patch_topology_cleanup(
        monkeypatch,
        events,
        lambda **kwargs: {"bindings_deactivated": 3, "accounts_staled": 1},
    )
    service._cleanup_connection_runtime = lambda *, workspace_id, connection_id: events.append("runtime.cleanup") or True

    result = service.delete_connection(workspace_id=7, connection_id="pc-7-a", db=db, actor_user_id=41)

    assert events == [
        "persistence.get",
        "persistence.delete",
        "db.commit",
        "psc.cleanup",
        "runtime.cleanup",
        "topology.cleanup",
    ]
    assert result["deleted"] is True
    assert result["capacity_released"] is True
    assert result["provider_source_context_cleanup_complete"] is True
    assert result["provider_source_context_bindings_deactivated"] == 2
    assert result["runtime_cleanup_complete"] is True
    assert result["institutional_account_topology_cleanup_complete"] is True
    assert result["institutional_account_bindings_deactivated"] == 3
    assert result["institutional_accounts_marked_stale"] == 1


def test_repeat_delete_does_not_claim_second_capacity_release_and_retries_cleanup(monkeypatch):
    events: list[str] = []
    persistence = FakePersistence(events, existing=None, delete_result=False)
    service = _service(persistence, events)
    db = FakeDB(events)
    psc_attempts = {"count": 0}
    runtime_attempts = {"count": 0}

    def psc_callback(**kwargs):
        psc_attempts["count"] += 1
        if psc_attempts["count"] == 1:
            raise RuntimeError("injected_psc_cleanup_failure")
        return 1

    _patch_psc_cleanup(monkeypatch, events, psc_callback)
    _patch_topology_cleanup(
        monkeypatch,
        events,
        lambda **kwargs: {"bindings_deactivated": 1, "accounts_staled": 0},
    )

    def runtime_cleanup(*, workspace_id, connection_id):
        assert workspace_id == 7
        assert connection_id == "pc-7-a"
        runtime_attempts["count"] += 1
        events.append("runtime.cleanup")
        return runtime_attempts["count"] > 1

    service._cleanup_connection_runtime = runtime_cleanup

    first = service.delete_connection(workspace_id=7, connection_id="pc-7-a", db=db, actor_user_id=41)
    second = service.delete_connection(workspace_id=7, connection_id="pc-7-a", db=db, actor_user_id=41)

    assert first["deleted"] is False
    assert first["capacity_released"] is False
    assert first["provider_source_context_cleanup_complete"] is False
    assert first["runtime_cleanup_complete"] is False
    assert second["deleted"] is False
    assert second["capacity_released"] is False
    assert second["provider_source_context_cleanup_complete"] is True
    assert second["provider_source_context_bindings_deactivated"] == 1
    assert second["runtime_cleanup_complete"] is True
    assert psc_attempts["count"] == 2
    assert runtime_attempts["count"] == 2


def test_database_commit_failure_rolls_back_and_skips_external_cleanup(monkeypatch):
    events: list[str] = []
    existing = SimpleNamespace(status=ConnectionStatus.CONNECTED)
    persistence = FakePersistence(events, existing=existing, delete_result=True)
    service = _service(persistence, events)
    db = FakeDB(events, fail_commit=True)

    def forbidden_cleanup(**kwargs):
        pytest.fail("PSC cleanup must not run before durable delete commit")

    _patch_psc_cleanup(monkeypatch, events, forbidden_cleanup)
    service._cleanup_connection_runtime = lambda **kwargs: pytest.fail(
        "runtime cleanup must not run when database commit fails"
    )

    with pytest.raises(RuntimeError, match="injected_commit_failure"):
        service.delete_connection(workspace_id=7, connection_id="pc-7-a", db=db, actor_user_id=41)

    assert events == [
        "persistence.get",
        "persistence.delete",
        "db.commit",
        "db.rollback",
    ]
