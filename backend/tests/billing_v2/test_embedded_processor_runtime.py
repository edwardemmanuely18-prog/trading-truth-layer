from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.billing_v2.processor import worker
from app.services.billing_v2.processor import embedded_runtime


class _FakeCursor:
    def __init__(self, role: str):
        self.role = role

    def execute(self, _sql):
        return None

    def fetchone(self):
        return (self.role,)

    def close(self):
        return None


class _FakeDbapiConnection:
    def __init__(self, role: str):
        self.role = role

    def cursor(self):
        return _FakeCursor(self.role)

    def rollback(self):
        return None


class _FakeConnection:
    def __init__(self, callback, role: str):
        self.callback = callback
        self.role = role

    def __enter__(self):
        self.callback(_FakeDbapiConnection(self.role), None)
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, _statement):
        return None


class _FakeEngine:
    def __init__(self, role: str):
        self.role = role
        self.callback = None
        self.disposed = False

    def connect(self):
        return _FakeConnection(self.callback, self.role)

    def dispose(self):
        self.disposed = True


def _enable_processor(monkeypatch):
    monkeypatch.setattr(worker.settings, "TTL_DATABASE_SERVICE", "api", raising=False)
    monkeypatch.setattr(worker.settings, "TTL_BILLING_V2_ENABLED", True, raising=False)
    monkeypatch.setattr(worker.settings, "TTL_BILLING_PROCESSOR_ENABLED", True, raising=False)


def _reset_processor_globals(monkeypatch):
    monkeypatch.setattr(worker, "_PROCESSOR_SESSION_FACTORY", None)
    monkeypatch.setattr(worker, "_PROCESSOR_ENGINE", None)
    monkeypatch.setattr(worker, "_EMBEDDED_PROCESSOR_ACTIVE", False)


def test_embedded_processor_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED", raising=False)
    assert embedded_runtime.start_embedded_billing_processor(SimpleNamespace()) is False


def test_embedded_processor_requires_separate_database_url(monkeypatch):
    monkeypatch.setenv("TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED", "true")
    monkeypatch.delenv("TTL_BILLING_PROCESSOR_DATABASE_URL", raising=False)
    _enable_processor(monkeypatch)

    with pytest.raises(RuntimeError, match="BILLING_PROCESSOR_DATABASE_URL_REQUIRED"):
        embedded_runtime.start_embedded_billing_processor(SimpleNamespace())


def test_embedded_processor_fails_closed_when_billing_processor_flag_is_off(monkeypatch):
    monkeypatch.setenv("TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED", "true")
    monkeypatch.setenv("TTL_BILLING_PROCESSOR_DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(worker.settings, "TTL_BILLING_V2_ENABLED", True, raising=False)
    monkeypatch.setattr(worker.settings, "TTL_BILLING_PROCESSOR_ENABLED", False, raising=False)

    with pytest.raises(RuntimeError, match="TTL_BILLING_PROCESSOR_ENABLED"):
        embedded_runtime.start_embedded_billing_processor(SimpleNamespace())


def test_embedded_processor_uses_a_separate_pool_and_verifies_role(monkeypatch):
    _enable_processor(monkeypatch)
    _reset_processor_globals(monkeypatch)
    monkeypatch.setattr(worker, "SessionLocal", lambda: "api-session")
    captured = {}
    engine = _FakeEngine("ttl_billing_processor_worker")

    def fake_create_engine(url, **kwargs):
        captured["url"] = str(url)
        captured["kwargs"] = kwargs
        return engine

    def fake_listen(_engine, event_name, callback):
        assert event_name == "connect"
        engine.callback = callback

    monkeypatch.setattr(worker, "create_engine", fake_create_engine)
    monkeypatch.setattr(worker.event, "listen", fake_listen)

    worker.configure_embedded_processor_database(
        "postgresql://ttl_billing_processor_worker:secret@ep-example.neon.tech/neondb"
    )

    assert captured["url"].startswith("postgresql+psycopg://")
    assert captured["kwargs"]["pool_size"] == 1
    assert captured["kwargs"]["max_overflow"] == 1
    assert worker._EMBEDDED_PROCESSOR_ACTIVE is True
    assert worker._PROCESSOR_ENGINE is engine
    assert worker._session() is not "api-session"
    assert worker.SessionLocal() == "api-session"

    worker.dispose_embedded_processor_database()
    assert engine.disposed is True
    assert worker._EMBEDDED_PROCESSOR_ACTIVE is False
    assert worker._PROCESSOR_ENGINE is None


def test_embedded_processor_rejects_wrong_database_role(monkeypatch):
    _enable_processor(monkeypatch)
    _reset_processor_globals(monkeypatch)
    engine = _FakeEngine("ttl_app_runtime")
    monkeypatch.setattr(worker, "create_engine", lambda *_args, **_kwargs: engine)
    monkeypatch.setattr(worker.event, "listen", lambda _engine, _name, callback: setattr(engine, "callback", callback))

    with pytest.raises(RuntimeError, match="BILLING_PROCESSOR_DATABASE_ROLE_MISMATCH"):
        worker.configure_embedded_processor_database(
            "postgresql://ttl_billing_processor_worker:secret@ep-example.neon.tech/neondb"
        )

    assert engine.disposed is True
    assert worker._PROCESSOR_ENGINE is None
    assert worker._EMBEDDED_PROCESSOR_ACTIVE is False


def test_embedded_processor_rejects_non_postgres_database_url(monkeypatch):
    _enable_processor(monkeypatch)
    _reset_processor_globals(monkeypatch)

    with pytest.raises(RuntimeError, match="BILLING_PROCESSOR_DATABASE_MUST_BE_POSTGRESQL"):
        worker.configure_embedded_processor_database("sqlite:///not-allowed.db")


def test_embedded_processor_supervisor_stops_cleanly(monkeypatch):
    _enable_processor(monkeypatch)
    monkeypatch.setenv("TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED", "true")
    monkeypatch.setenv("TTL_BILLING_PROCESSOR_DATABASE_URL", "postgresql://worker:secret@host/db")
    monkeypatch.setattr(worker, "configure_embedded_processor_database", lambda _url: None)
    monkeypatch.setattr(worker, "dispose_embedded_processor_database", lambda: None)

    def blocking_run_forever(*, stop_event, **_kwargs):
        stop_event.wait()

    monkeypatch.setattr(worker, "run_forever", blocking_run_forever)
    app = SimpleNamespace(state=SimpleNamespace())

    assert embedded_runtime.start_embedded_billing_processor(app) is True
    thread = app.state.ttl_billing_v2_processor_thread
    assert thread.is_alive()
    assert app.state.ttl_billing_v2_processor_status == "running"

    embedded_runtime.stop_embedded_billing_processor(app)

    assert not thread.is_alive()
    assert app.state.ttl_billing_v2_processor_status == "stopped"
