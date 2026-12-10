from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.currency import currency_sync_worker as worker


class FakeDB:
    def __init__(self):
        self.executed = []
        self.closed = False
        self.rolled_back = False

    def execute(self, statement):
        self.executed.append(str(statement))

    def close(self):
        self.closed = True

    def rollback(self):
        self.rolled_back = True


class FakeEngine:
    def __init__(self):
        self.disposed = False

    def dispose(self):
        self.disposed = True


def test_worker_uses_dedicated_url_and_transaction_local_rls_context(monkeypatch):
    db = FakeDB()
    engine = FakeEngine()
    monkeypatch.setattr(worker, "create_engine", lambda url, **kwargs: engine)
    monkeypatch.setattr(worker, "sessionmaker", lambda **kwargs: (lambda: db))
    monkeypatch.setattr(worker.CurrencySynchronizationService, "synchronize", lambda db: 31)

    count = worker.run_once("postgresql://ttl_test_user:ttl_test_password@db/neondb")

    assert count == 31
    assert "ttl.currency_sync_access" in db.executed[0]
    assert db.closed is True
    assert engine.disposed is True
    assert db.rolled_back is False


def test_worker_refuses_to_run_without_dedicated_connection(monkeypatch):
    monkeypatch.setattr(worker, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.delenv("CURRENCY_SYNC_DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="CURRENCY_SYNC_DATABASE_URL"):
        worker.run_once(None)
