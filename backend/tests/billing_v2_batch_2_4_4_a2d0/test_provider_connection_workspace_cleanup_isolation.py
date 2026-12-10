from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.provider_connections.service import ProviderConnectionsService


class FakeDB:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class FakePersistence:
    def __init__(self, expected_connection_id: str):
        self.expected_connection_id = expected_connection_id

    def get_for_workspace_in_session(self, db, *, workspace_id: int, connection_id: str):
        assert workspace_id == 7
        assert connection_id == self.expected_connection_id
        return None

    def delete_for_workspace_in_session(self, db, *, workspace_id: int, connection_id: str):
        assert workspace_id == 7
        assert connection_id == self.expected_connection_id
        return False


class FakeRegistry:
    def __init__(self, runtime):
        self.runtime = runtime
        self.unregistered = []

    def exists(self, connection_id):
        return self.runtime is not None

    def get(self, connection_id):
        return self.runtime

    def unregister(self, connection_id):
        self.unregistered.append(connection_id)
        self.runtime = None


def _bare_service(registry, connection_id="8:MT4:primary"):
    service = ProviderConnectionsService.__new__(ProviderConnectionsService)
    service.persistence = FakePersistence(connection_id)
    service.registry = registry
    service._synchronization_sessions = {}
    return service


def test_foreign_workspace_runtime_and_sync_state_are_not_touched(monkeypatch):
    events = []

    class Provider:
        def disconnect(self):
            events.append("foreign.disconnect")
            return True

    runtime = SimpleNamespace(
        connection=SimpleNamespace(workspace_id=8),
        provider=Provider(),
    )
    registry = FakeRegistry(runtime)
    service = _bare_service(registry)
    service._synchronization_sessions["8:MT4:primary"] = {
        "workspace_id": 8,
        "status": "running",
    }

    import importlib
    module = importlib.import_module("app.services.provider_connections.service")

    def bridge_cleanup(**kwargs):
        events.append(("bridge.cleanup", kwargs))

    monkeypatch.setattr(module, "unregister_mt4_pairing", bridge_cleanup)
    monkeypatch.setattr(module, "unregister_motivewave_pairing", bridge_cleanup)

    from app.services.provider_source_context.service import provider_source_context_service
    monkeypatch.setattr(
        provider_source_context_service,
        "deactivate_connection_bindings",
        lambda **kwargs: events.append(("psc.cleanup", kwargs)) or 0,
    )

    result = service.delete_connection(
        workspace_id=7,
        connection_id="8:MT4:primary",
        db=FakeDB(),
        actor_user_id=101,
    )

    assert result["deleted"] is False
    assert result["capacity_released"] is False
    assert result["runtime_cleanup_complete"] is True
    assert events[0][0] == "psc.cleanup"
    assert events[0][1]["workspace_id"] == 7
    assert "foreign.disconnect" not in events
    assert registry.unregistered == []
    assert registry.runtime is runtime
    assert service._synchronization_sessions["8:MT4:primary"]["workspace_id"] == 8
    assert any(item[0] == "bridge.cleanup" and item[1]["workspace_id"] == 7 for item in events if isinstance(item, tuple))


def test_same_workspace_orphan_runtime_cleanup_remains_retryable(monkeypatch):
    attempts = {"count": 0}

    class Provider:
        def disconnect(self):
            attempts["count"] += 1
            return attempts["count"] > 1

    runtime = SimpleNamespace(
        connection=SimpleNamespace(workspace_id=7),
        provider=Provider(),
    )
    registry = FakeRegistry(runtime)
    service = _bare_service(registry, connection_id="pc-7-orphan")
    service._synchronization_sessions["pc-7-orphan"] = {
        "workspace_id": 7,
        "status": "completed",
    }

    import importlib
    module = importlib.import_module("app.services.provider_connections.service")
    monkeypatch.setattr(module, "unregister_mt4_pairing", lambda **kwargs: None)
    monkeypatch.setattr(module, "unregister_motivewave_pairing", lambda **kwargs: None)

    from app.services.provider_source_context.service import provider_source_context_service
    psc_calls = []
    monkeypatch.setattr(
        provider_source_context_service,
        "deactivate_connection_bindings",
        lambda **kwargs: psc_calls.append(kwargs) or 0,
    )

    first = service.delete_connection(
        workspace_id=7,
        connection_id="pc-7-orphan",
        db=FakeDB(),
        actor_user_id=101,
    )
    assert first["deleted"] is False
    assert first["capacity_released"] is False
    assert first["runtime_cleanup_complete"] is False
    assert registry.unregistered == []
    assert registry.runtime is runtime
    assert service._synchronization_sessions["pc-7-orphan"]["workspace_id"] == 7

    second = service.delete_connection(
        workspace_id=7,
        connection_id="pc-7-orphan",
        db=FakeDB(),
        actor_user_id=101,
    )
    assert second["deleted"] is False
    assert second["capacity_released"] is False
    assert second["runtime_cleanup_complete"] is True
    assert registry.unregistered == ["pc-7-orphan"]
    assert registry.runtime is None
    assert "pc-7-orphan" not in service._synchronization_sessions
    assert len(psc_calls) == 2


def test_synchronization_session_registration_binds_workspace():
    service = _bare_service(FakeRegistry(None))
    categories = ["TRADING", "FINANCIAL"]
    session = service._register_synchronization_session(
        connection_id="shared-connection",
        workspace_id=8,
        provider="Example",
        synchronization_profile="institutional",
        evidence_categories=categories,
    )

    assert session["workspace_id"] == 8
    assert session["status"] == "running"
    assert service._get_synchronization_session(
        "shared-connection", workspace_id=7,
    ) is None
    assert service._get_synchronization_session(
        "shared-connection", workspace_id=8,
    ) is session
    categories.append("MUTATED")
    assert session["evidence_categories"] == ["TRADING", "FINANCIAL"]


def test_mt4_pairing_unregister_is_workspace_scoped():
    from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges import mt4_bridge

    mt4_bridge._MT4_PAIRINGS.clear()
    try:
        mt4_bridge.register_mt4_pairing(
            pairing_token="token-a", connection_id="shared-id", workspace_id=7, environment="demo",
        )
        mt4_bridge.register_mt4_pairing(
            pairing_token="token-b", connection_id="shared-id", workspace_id=8, environment="demo",
        )
        mt4_bridge.unregister_mt4_pairing(connection_id="shared-id", workspace_id=7)
        assert "token-a" not in mt4_bridge._MT4_PAIRINGS
        assert mt4_bridge._MT4_PAIRINGS["token-b"]["workspace_id"] == "8"
    finally:
        mt4_bridge._MT4_PAIRINGS.clear()


def test_motivewave_pairing_unregister_is_workspace_scoped():
    from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges import motivewave_bridge

    motivewave_bridge._MOTIVEWAVE_PAIRINGS.clear()
    try:
        motivewave_bridge.register_motivewave_pairing(
            pairing_token="token-a", connection_id="shared-id", workspace_id=7, environment="demo",
        )
        motivewave_bridge.register_motivewave_pairing(
            pairing_token="token-b", connection_id="shared-id", workspace_id=8, environment="demo",
        )
        motivewave_bridge.unregister_motivewave_pairing(connection_id="shared-id", workspace_id=7)
        assert "token-a" not in motivewave_bridge._MOTIVEWAVE_PAIRINGS
        assert motivewave_bridge._MOTIVEWAVE_PAIRINGS["token-b"]["workspace_id"] == "8"
    finally:
        motivewave_bridge._MOTIVEWAVE_PAIRINGS.clear()


def test_foreign_workspace_sync_session_does_not_block_stale_recovery():
    from app.services.provider_connections.models import ConnectionHealth, ConnectionStatus

    connection = SimpleNamespace(
        id="shared-connection",
        workspace_id=7,
        status=ConnectionStatus.SYNCHRONIZING,
        connected=True,
        health=ConnectionHealth.ERROR,
    )
    service = _bare_service(FakeRegistry(None), connection_id="shared-connection")
    updates = []
    service.persistence.update = lambda updated: updates.append(updated)
    service._synchronization_sessions["shared-connection"] = {
        "workspace_id": 8,
        "status": "running",
    }

    recovered = service._recover_stale_synchronization(connection)

    assert recovered is True
    assert connection.status == ConnectionStatus.CONNECTED
    assert connection.health == ConnectionHealth.WARNING
    assert updates == [connection]
    assert service._synchronization_sessions["shared-connection"]["workspace_id"] == 8


def test_unknown_runtime_workspace_is_preserved_and_cleanup_stays_pending(monkeypatch):
    events = []

    class Provider:
        def disconnect(self):
            events.append("unknown-owner.disconnect")
            return True

    runtime = SimpleNamespace(
        connection=SimpleNamespace(workspace_id=None),
        provider=Provider(),
    )
    registry = FakeRegistry(runtime)
    service = _bare_service(registry, connection_id="orphan-without-owner")

    import importlib
    module = importlib.import_module("app.services.provider_connections.service")
    monkeypatch.setattr(module, "unregister_mt4_pairing", lambda **kwargs: None)
    monkeypatch.setattr(module, "unregister_motivewave_pairing", lambda **kwargs: None)

    complete = service._cleanup_connection_runtime(
        workspace_id=7,
        connection_id="orphan-without-owner",
    )

    assert complete is False
    assert events == []
    assert registry.unregistered == []
    assert registry.runtime is runtime


def test_unknown_sync_session_workspace_is_preserved_and_cleanup_stays_pending(monkeypatch):
    service = _bare_service(FakeRegistry(None), connection_id="orphan-sync")
    service._synchronization_sessions["orphan-sync"] = {"status": "completed"}

    import importlib
    module = importlib.import_module("app.services.provider_connections.service")
    monkeypatch.setattr(module, "unregister_mt4_pairing", lambda **kwargs: None)
    monkeypatch.setattr(module, "unregister_motivewave_pairing", lambda **kwargs: None)

    complete = service._cleanup_connection_runtime(
        workspace_id=7,
        connection_id="orphan-sync",
    )

    assert complete is False
    assert service._synchronization_sessions["orphan-sync"] == {"status": "completed"}
