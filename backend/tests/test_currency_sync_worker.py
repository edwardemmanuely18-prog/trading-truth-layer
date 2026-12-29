from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.currency import currency_sync_worker as worker


class FakeResult:
    def __init__(self, value=None):
        self.value = value

    def scalar(self):
        return self.value


class FakeQuery:
    def __init__(self, db):
        self.db = db

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self.db.run


class FakeDB:
    def __init__(self, role="ttl_currency_writer"):
        self.role = role
        self.run = None
        self.executed = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def execute(self, statement):
        sql = str(statement)
        self.executed.append(sql)
        return FakeResult(self.role if "current_user" in sql else None)

    def add(self, value):
        self.run = value

    def query(self, model):
        return FakeQuery(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class FakeEngine:
    def __init__(self):
        self.disposed = False

    def dispose(self):
        self.disposed = True


def _summary():
    return SimpleNamespace(
        expected_publication_date=date(2026, 12, 28),
        latest_publication_date=date(2026, 12, 28),
        publication_dates_seen=18,
        rows_received=540,
        rows_inserted=270,
        rows_updated=30,
        rows_unchanged=240,
    )


def _install_fakes(monkeypatch, db):
    engine = FakeEngine()
    monkeypatch.setattr(worker, "create_engine", lambda url, **kwargs: engine)
    monkeypatch.setattr(worker, "sessionmaker", lambda **kwargs: (lambda: db))
    monkeypatch.setattr(worker, "register_temporal_session_hook", lambda: None)
    monkeypatch.setattr(
        worker,
        "_utc_now",
        lambda: datetime(2026, 12, 29, 13, 0, tzinfo=timezone.utc),
    )
    return engine


def test_worker_uses_dedicated_writer_and_commits_rates_with_success(monkeypatch):
    db = FakeDB()
    engine = _install_fakes(monkeypatch, db)
    monkeypatch.setattr(
        worker.CurrencySynchronizationService,
        "synchronize_history",
        lambda **kwargs: _summary(),
    )

    result = worker.run_once("postgresql://writer@db/neondb")

    assert result["status"] == "SUCCESS"
    assert result["rows_inserted"] == 270
    assert db.run.status == "SUCCESS"
    assert db.commits == 2  # RUNNING, then rates + SUCCESS atomically.
    assert db.rollbacks == 0
    assert any("ttl.currency_sync_access" in sql for sql in db.executed)
    assert db.closed is True
    assert engine.disposed is True


def test_worker_persists_failure_without_leaking_exception_text(monkeypatch):
    db = FakeDB()
    _install_fakes(monkeypatch, db)

    def fail(**kwargs):
        raise RuntimeError("password=must-not-be-persisted")

    monkeypatch.setattr(
        worker.CurrencySynchronizationService,
        "synchronize_history",
        fail,
    )

    with pytest.raises(RuntimeError, match="must-not-be-persisted"):
        worker.run_once("postgresql://writer@db/neondb")

    assert db.run.status == "FAILED"
    assert db.run.error_code == "RUNTIMEERROR"
    assert "must-not-be-persisted" not in db.run.error_message
    assert db.commits == 2
    assert db.rollbacks == 1


def test_worker_refuses_wrong_database_role_before_any_run(monkeypatch):
    db = FakeDB(role="ttl_app_runtime")
    engine = _install_fakes(monkeypatch, db)

    with pytest.raises(RuntimeError, match="WRITER_ROLE_MISMATCH"):
        worker.run_once("postgresql://app@db/neondb")

    assert db.run is None
    assert db.commits == 0
    assert db.closed is True
    assert engine.disposed is True


def test_worker_refuses_async_driver(monkeypatch):
    with pytest.raises(RuntimeError, match="synchronous PostgreSQL driver"):
        worker.run_once("postgresql+asyncpg://writer@db/neondb")


def test_worker_refuses_to_run_without_dedicated_connection(monkeypatch):
    monkeypatch.setattr(worker, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.delenv("CURRENCY_SYNC_DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="CURRENCY_SYNC_DATABASE_URL"):
        worker.run_once(None)
