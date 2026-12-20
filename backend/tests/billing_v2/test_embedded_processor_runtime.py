from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import SecretStr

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
    monkeypatch.setattr(
        worker.settings,
        "TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "TTL_BILLING_PROCESSOR_DATABASE_URL",
        SecretStr("postgresql://ttl_billing_processor_worker:secret@host/db"),
        raising=False,
    )


def _reset_processor_globals(monkeypatch):
    monkeypatch.setattr(worker, "_PROCESSOR_SESSION_FACTORY", None)
    monkeypatch.setattr(worker, "_PROCESSOR_ENGINE", None)
    monkeypatch.setattr(worker, "_EMBEDDED_PROCESSOR_ACTIVE", False)
    monkeypatch.setattr(embedded_runtime, "_RUNTIME_READY", False)


def test_embedded_processor_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(
        embedded_runtime.settings,
        "TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED",
        False,
        raising=False,
    )
    app = SimpleNamespace(state=SimpleNamespace())
    assert embedded_runtime.start_embedded_billing_processor(app) is False
    assert app.state.ttl_billing_v2_processor_status == "disabled"


def test_embedded_processor_fails_closed_without_dedicated_database_url(monkeypatch):
    _enable_processor(monkeypatch)
    monkeypatch.setattr(
        embedded_runtime.settings,
        "TTL_BILLING_PROCESSOR_DATABASE_URL",
        None,
        raising=False,
    )
    app = SimpleNamespace(state=SimpleNamespace())

    assert embedded_runtime.start_embedded_billing_processor(app) is False
    assert app.state.ttl_billing_v2_processor_status == "blocked"
    assert embedded_runtime.is_embedded_processor_ready() is False


def test_embedded_processor_fails_closed_when_processor_flag_is_off(monkeypatch):
    _enable_processor(monkeypatch)
    monkeypatch.setattr(worker.settings, "TTL_BILLING_PROCESSOR_ENABLED", False, raising=False)
    app = SimpleNamespace(state=SimpleNamespace())

    assert embedded_runtime.start_embedded_billing_processor(app) is False
    assert app.state.ttl_billing_v2_processor_status == "blocked"


def test_embedded_processor_uses_separate_pool_and_verifies_role(monkeypatch):
    _enable_processor(monkeypatch)
    _reset_processor_globals(monkeypatch)
    api_session = object()
    monkeypatch.setattr(worker, "SessionLocal", lambda: api_session)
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
    assert captured["kwargs"]["max_overflow"] == 0
    assert worker._EMBEDDED_PROCESSOR_ACTIVE is True
    assert worker._PROCESSOR_ENGINE is engine
    assert worker._session() is not api_session
    assert worker.SessionLocal() is api_session

    worker.dispose_embedded_processor_database()
    assert engine.disposed is True
    assert worker._EMBEDDED_PROCESSOR_ACTIVE is False
    assert worker._PROCESSOR_ENGINE is None


def test_embedded_processor_rejects_wrong_database_role(monkeypatch):
    _enable_processor(monkeypatch)
    _reset_processor_globals(monkeypatch)
    engine = _FakeEngine("ttl_app_runtime")
    monkeypatch.setattr(worker, "create_engine", lambda *_args, **_kwargs: engine)
    monkeypatch.setattr(
        worker.event,
        "listen",
        lambda _engine, _name, callback: setattr(engine, "callback", callback),
    )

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
    _reset_processor_globals(monkeypatch)
    monkeypatch.setattr(worker, "configure_embedded_processor_database", lambda _url: None)
    monkeypatch.setattr(worker, "dispose_embedded_processor_database", lambda: None)
    monkeypatch.setattr(embedded_runtime, "PaddleV2Client", SimpleNamespace(from_settings=lambda _settings: SimpleNamespace(close=lambda: None)))

    def blocking_run_forever(*, stop_event, on_cycle, **_kwargs):
        on_cycle()
        stop_event.wait()

    monkeypatch.setattr(worker, "run_forever", blocking_run_forever)
    app = SimpleNamespace(state=SimpleNamespace())

    assert embedded_runtime.start_embedded_billing_processor(app) is True
    thread = app.state.ttl_billing_v2_processor_thread
    # The worker marks readiness only after its first completed processing cycle.
    import time
    deadline = time.monotonic() + 2
    while not embedded_runtime.is_embedded_processor_ready() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert embedded_runtime.is_embedded_processor_ready() is True

    embedded_runtime.stop_embedded_billing_processor(app)

    assert not thread.is_alive()
    assert app.state.ttl_billing_v2_processor_status == "stopped"
    assert embedded_runtime.is_embedded_processor_ready() is False
