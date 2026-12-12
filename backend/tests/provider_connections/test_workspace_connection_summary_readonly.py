from __future__ import annotations

from types import SimpleNamespace

from app.services.provider_connections.models import (
    ConnectionEnvironment,
    ConnectionHealth,
    ConnectionStatus,
    ProviderConnection,
)
from app.services.provider_connections.persistence.database import DatabaseConnectionPersistence
from app.services.provider_connections.persistence.memory import MemoryConnectionPersistence
from app.services.provider_connections.service import ProviderConnectionsService


class _Query:
    def __init__(self, rows):
        self.rows = rows
        self.filters = []
        self.grouping = []
        self.ordering = []

    def filter(self, *values):
        self.filters.extend(values)
        return self

    def group_by(self, *values):
        self.grouping.extend(values)
        return self

    def order_by(self, *values):
        self.ordering.extend(values)
        return self

    def all(self):
        return self.rows


class _NoAutoflush:
    def __init__(self):
        self.entered = False

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.query_columns = None
        self.query_obj = None
        self.no_autoflush = _NoAutoflush()

    def query(self, *columns):
        self.query_columns = columns
        self.query_obj = _Query(self.rows)
        return self.query_obj


def _connection(*, connection_id, workspace_id, engine, provider, connected, healthy, verified, updated_at):
    return ProviderConnection(
        id=connection_id,
        workspace_id=workspace_id,
        connection_name=connection_id,
        provider=provider,
        engine=engine,
        environment=ConnectionEnvironment.DEMO,
        configuration={},
        status=ConnectionStatus.CONNECTED if connected else ConnectionStatus.DISCONNECTED,
        health=ConnectionHealth.HEALTHY if healthy else ConnectionHealth.UNKNOWN,
        connected=connected,
        verified=verified,
        updated_at=updated_at,
    )


def test_memory_summary_is_workspace_scoped_and_groups_by_engine_and_provider():
    persistence = MemoryConnectionPersistence()
    from datetime import datetime, timezone
    updated = datetime(2026, 12, 7, tzinfo=timezone.utc)
    persistence.save(_connection(
        connection_id="desktop-1", workspace_id=10, engine="desktop_trading_engine",
        provider="IBKR", connected=True, healthy=True, verified=True, updated_at=updated,
    ))
    persistence.save(_connection(
        connection_id="desktop-2", workspace_id=10, engine="desktop_trading_engine",
        provider="IBKR", connected=False, healthy=False, verified=False, updated_at=updated,
    ))
    persistence.save(_connection(
        connection_id="gateway-1", workspace_id=10, engine="gateway_trading_engine",
        provider="IBKR", connected=True, healthy=True, verified=False, updated_at=updated,
    ))
    persistence.save(_connection(
        connection_id="other-workspace", workspace_id=11, engine="desktop_trading_engine",
        provider="IBKR", connected=True, healthy=True, verified=True, updated_at=updated,
    ))

    rows = persistence.workspace_connection_summary(10)

    assert len(rows) == 2
    assert rows[0]["engine"] == "desktop_trading_engine"
    assert rows[0]["provider"] == "ibkr"
    assert rows[0]["configured_connections"] == 2
    assert rows[0]["connected_connections"] == 1
    assert rows[0]["healthy_connections"] == 1
    assert rows[0]["verified_connections"] == 1
    assert rows[1]["engine"] == "gateway_trading_engine"
    assert rows[1]["configured_connections"] == 1


def test_database_summary_uses_request_session_and_selects_aggregates_only():
    row = SimpleNamespace(
        engine="desktop_trading_engine",
        provider="IBKR",
        configured_connections=3,
        connected_connections=2,
        healthy_connections=1,
        synchronizing_connections=1,
        failed_connections=0,
        verified_connections=2,
        synchronization_count=12,
        successful_synchronizations=9,
        failed_synchronizations=3,
        evidence_packages=7,
        latest_synchronization="2026-12-07T10:00:00+00:00",
        latest_connection_record_updated_at=None,
    )
    session = _Session([row])
    persistence = DatabaseConnectionPersistence(session_factory=lambda: (_ for _ in ()).throw(AssertionError("unexpected independent Session")))

    result = persistence.workspace_connection_summary(10, db=session)

    assert result == [{
        "engine": "desktop_trading_engine",
        "provider": "IBKR",
        "configured_connections": 3,
        "connected_connections": 2,
        "healthy_connections": 1,
        "synchronizing_connections": 1,
        "failed_connections": 0,
        "verified_connections": 2,
        "synchronization_count": 12,
        "successful_synchronizations": 9,
        "failed_synchronizations": 3,
        "evidence_packages": 7,
        "latest_synchronization": "2026-12-07T10:00:00+00:00",
        "latest_connection_record_updated_at": None,
    }]
    assert session.query_obj is not None
    assert len(session.query_columns) == 14
    assert session.query_obj.filters
    assert session.query_obj.grouping
    assert session.query_obj.ordering
    assert session.no_autoflush.entered


def test_persistence_rejects_boolean_workspace_id():
    persistence = DatabaseConnectionPersistence(session_factory=lambda: (_ for _ in ()).throw(AssertionError("unexpected independent Session")))
    try:
        persistence.workspace_connection_summary(True, db=_Session([]))
    except ValueError as exc:
        assert "positive integer" in str(exc)
    else:
        raise AssertionError("Boolean workspace ID must be rejected")


def test_provider_service_readonly_summary_does_not_call_runtime_connection_loader():
    class _Persistence:
        def __init__(self):
            self.calls = []

        def workspace_connection_summary(self, workspace_id, *, db):
            self.calls.append((workspace_id, db))
            return []

    persistence = _Persistence()
    service = object.__new__(ProviderConnectionsService)
    service.persistence = persistence
    service._load_workspace_connections = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("runtime hydration must not run"))
    marker_db = object()

    assert service.workspace_connection_summary_readonly(10, db=marker_db) == []
    assert persistence.calls == [(10, marker_db)]

    try:
        service.workspace_connection_summary_readonly(True, db=marker_db)
    except ValueError as exc:
        assert "positive integer" in str(exc)
    else:
        raise AssertionError("Boolean workspace ID must be rejected")
    assert persistence.calls == [(10, marker_db)]
