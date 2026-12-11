from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import create_engine, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from app.models.provider_connection import ProviderConnectionModel
from app.services.provider_connections.models import (
    ConnectionEnvironment,
    ConnectionHealth,
    ConnectionStatus,
    ProviderConnection,
)
from app.services.provider_connections.persistence.database import DatabaseConnectionPersistence
from app.services.provider_connections.persistence.memory import MemoryConnectionPersistence
from app.services.provider_connections.service import ProviderConnectionsService


class _NoAutoflush:
    def __init__(self):
        self.entered = False

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


class _Query:
    def __init__(self, rows):
        self.rows = rows
        self.filters = []
        self.ordering = []

    def filter(self, *values):
        self.filters.extend(values)
        return self

    def order_by(self, *values):
        self.ordering.extend(values)
        return self

    def all(self):
        return self.rows


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.columns = None
        self.query_obj = None
        self.no_autoflush = _NoAutoflush()

    def query(self, *columns):
        self.columns = columns
        self.query_obj = _Query(self.rows)
        return self.query_obj


def _connection(connection_id, workspace_id, provider, engine, configuration):
    return ProviderConnection(
        id=connection_id,
        workspace_id=workspace_id,
        connection_name=connection_id,
        provider=provider,
        engine=engine,
        environment=ConnectionEnvironment.DEMO,
        configuration=configuration,
        status=ConnectionStatus.DISCONNECTED,
        health=ConnectionHealth.UNKNOWN,
        connected=False,
        verified=False,
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )


def test_memory_readonly_listing_is_workspace_scoped_and_redacts_credentials():
    persistence = MemoryConnectionPersistence()
    persistence.save(_connection(
        "ibkr-gateway", 41, "IBKR", "gateway_trading_engine",
        {
            "credentials": {"password": "must-not-leak", "api_secret": "must-not-leak"},
            "provider_source_context_id": "psc-41",
            "bridge": {"mode": "local_bridge", "name": "TTL IBKR Bridge", "version": "1.0"},
        },
    ))
    persistence.save(_connection("other-tenant", 42, "IBKR", "gateway_trading_engine", {}))

    rows = persistence.workspace_connections_readonly(41)

    assert len(rows) == 1
    assert rows[0]["id"] == "ibkr-gateway"
    assert rows[0]["provider_source_context_id"] == "psc-41"
    assert rows[0]["bridge_required"] is True
    assert rows[0]["bridge_pairing_state"] == "not_applicable"
    assert "credentials" not in rows[0]
    assert "must-not-leak" not in str(rows)


def test_database_readonly_listing_uses_request_session_and_selects_only_safe_columns():
    row = SimpleNamespace(
        id="ibkr-gateway",
        workspace_id=41,
        connection_name="IBKR Gateway",
        provider="IBKR",
        engine="gateway_trading_engine",
        environment="demo",
        status="disconnected",
        health="unknown",
        connected=False,
        verified=False,
        provider_source_context_id="psc-41",
        bridge_mode="local_bridge",
        bridge_name="TTL IBKR Bridge",
        bridge_version="1.0",
        bridge_pairing_state=None,
    )
    session = _Session([row])
    persistence = DatabaseConnectionPersistence(
        session_factory=lambda: (_ for _ in ()).throw(AssertionError("independent Session must not be created"))
    )

    result = persistence.workspace_connections_readonly(41, db=session)

    assert result == [{
        "id": "ibkr-gateway",
        "workspace_id": 41,
        "connection_name": "IBKR Gateway",
        "provider": "IBKR",
        "engine": "gateway_trading_engine",
        "environment": "demo",
        "status": "disconnected",
        "health": "unknown",
        "connected": False,
        "verified": False,
        "provider_source_context_id": "psc-41",
        "bridge_required": True,
        "bridge_mode": "local_bridge",
        "bridge_name": "TTL IBKR Bridge",
        "bridge_version": "1.0",
        "bridge_pairing_state": "not_applicable",
    }]
    assert len(session.columns) == 15
    assert all(column is not ProviderConnectionModel.configuration for column in session.columns)
    assert session.query_obj.filters
    assert session.query_obj.ordering
    assert session.no_autoflush.entered

    statement = select(*session.columns).where(ProviderConnectionModel.workspace_id == 41)
    postgres_sql = str(statement.compile(dialect=postgresql.dialect()))
    sqlite_sql = str(statement.compile(dialect=sqlite.dialect()))
    assert "provider_connections.configuration" in postgres_sql
    assert "JSON_EXTRACT" in sqlite_sql
    assert "credentials" not in postgres_sql.lower()


def test_database_readonly_listing_executes_with_nested_json_on_sqlite():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    ProviderConnectionModel.__table__.create(engine)
    with Session(engine) as db:
        db.add(ProviderConnectionModel(
            id="ibkr-gateway",
            workspace_id=41,
            connection_name="IBKR Gateway",
            provider="IBKR",
            engine="gateway_trading_engine",
            environment="demo",
            configuration={
                "credentials": {"password": "must-not-leak"},
                "provider_source_context_id": "psc-41",
                "bridge": {"mode": "local_bridge", "name": "TTL IBKR Bridge", "version": "1.0"},
            },
            status="disconnected",
            health="unknown",
            connected=False,
            verified=False,
            statistics={},
        ))
        db.commit()
        rows = DatabaseConnectionPersistence().workspace_connections_readonly(41, db=db)

    assert len(rows) == 1
    assert rows[0]["bridge_mode"] == "local_bridge"
    assert rows[0]["bridge_name"] == "TTL IBKR Bridge"
    assert rows[0]["provider_source_context_id"] == "psc-41"
    assert "must-not-leak" not in str(rows)


def test_service_readonly_listing_never_invokes_runtime_loader():
    marker_db = object()

    class _Persistence:
        def __init__(self):
            self.calls = []

        def workspace_connections_readonly(self, workspace_id, *, db):
            self.calls.append((workspace_id, db))
            return [{"id": "ibkr-gateway", "provider": "IBKR"}]

    service = object.__new__(ProviderConnectionsService)
    service.persistence = _Persistence()
    service._load_workspace_connections = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("read-only listing must not hydrate provider runtimes")
    )

    rows = service.workspace_connections_readonly(41, db=marker_db)
    assert rows == [{"id": "ibkr-gateway", "provider": "IBKR"}]
    assert service.persistence.calls == [(41, marker_db)]
    try:
        service.workspace_connections_readonly(True, db=marker_db)
    except ValueError as exc:
        assert "positive integer" in str(exc)
    else:
        raise AssertionError("Boolean workspace ID must be rejected")
    assert service.persistence.calls == [(41, marker_db)]


def test_provider_connections_route_helper_uses_readonly_rows(monkeypatch):
    from app.api.routes import provider_connections as routes

    marker_db = object()
    expected = [{"id": "ibkr-gateway", "provider": "IBKR", "engine": "gateway_trading_engine"}]
    calls = []

    class _Service:
        def workspace_connections_readonly(self, workspace_id, *, db):
            calls.append((workspace_id, db))
            return expected

        def connections(self, _workspace_id):
            raise AssertionError("route helper must not invoke runtime-backed connections()")

    monkeypatch.setattr(routes, "entitlements_v2_enabled", lambda: False)
    result = routes._filtered_connections(_Service(), marker_db, 41)

    assert result == expected
    assert calls == [(41, marker_db)]


def test_readonly_overview_and_engines_do_not_hydrate_gateway_adapters():
    service = object.__new__(ProviderConnectionsService)
    service._load_workspace_connections = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("read-only overview must not hydrate provider runtimes")
    )
    service._desktop_runtime = lambda: SimpleNamespace(
        statistics={"providers": 17}, initialized=False, running=False, healthy=True
    )
    rows = [{
        "id": "ibkr-gateway",
        "workspace_id": 41,
        "provider": "IBKR",
        "engine": "gateway_trading_engine",
        "status": "disconnected",
        "health": "unknown",
        "connected": False,
        "verified": False,
    }]

    overview = service.overview(41, connections=rows)
    engines = service.engines(41, connections=rows)

    assert overview.summary["configured_connections"] == 1
    assert overview.engines["gateway"].configured_connections == 1
    assert overview.engines["gateway"].active_connections == 0
    gateway_row = next(item for item in engines if item["id"] == "gateway")
    assert gateway_row["configured_connections"] == 1