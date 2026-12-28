from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges import (
    mt5_persistent_bridge as bridge,
)


class _Query:
    def __init__(self, record):
        self.record = record

    def filter(self, *args, **kwargs):
        return self

    def with_for_update(self):
        return self

    def first(self):
        return self.record


class _DB:
    def __init__(self, record):
        self.record = record
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    def query(self, _model):
        return _Query(self.record)

    def flush(self):
        self.flushes += 1

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _store(*, provider="MetaTrader 5", environment="demo", token="t" * 48, state="pending"):
    record = SimpleNamespace(
        id="41:MetaTrader 5:Demo",
        workspace_id=41,
        provider=provider,
        environment=environment,
        configuration={
            "bridge": {
                "pairing_state": state,
                "pairing_token_sha256": hashlib.sha256(token.encode()).hexdigest(),
            }
        },
        status="disconnected",
        health="unknown",
        connected=False,
        updated_at=None,
    )
    db = _DB(record)
    store = bridge.MT5BridgeStateStore(
        db=db,
        workspace_id=41,
        connection_id=record.id,
        authorization=f"Bearer {token}",
    )
    return store, db, record


def _heartbeat(*, account="12345678", server="Broker-Demo", environment="development"):
    return {
        "protocol_version": "1.0",
        "role": "terminal",
        "request_id": "heartbeat-1",
        "operation": "heartbeat",
        "session_id": None,
        "payload": {
            "account": account,
            "server": server,
            "environment": environment,
            "terminal": "MetaTrader 5",
            "terminal_build": "5000",
            "terminal_path": "C:/Program Files/MetaTrader 5/terminal64.exe",
        },
    }


def test_mt5_store_accepts_only_mt5_provider_and_connection_scoped_token():
    store, db, _record = _store()
    result = store.mutate(lambda *_: ({"ok": True}, False))
    assert result == {"ok": True}
    assert db.commits == 1

    mt4, mt4_db, _ = _store(provider="MetaTrader 4")
    with pytest.raises(bridge.MT5BridgeAuthorizationError):
        mt4.mutate(lambda *_: (None, False))
    assert mt4_db.rollbacks == 1

    wrong, wrong_db, _ = _store(token="a" * 48)
    wrong.token_hash = hashlib.sha256(("b" * 48).encode()).hexdigest()
    with pytest.raises(bridge.MT5BridgeAuthorizationError):
        wrong.mutate(lambda *_: (None, False))
    assert wrong_db.rollbacks == 1


def test_mt5_terminal_heartbeat_pairs_account_and_persists_runtime_state():
    store, db, record = _store()
    response = bridge._terminal_heartbeat(_heartbeat(), store, "heartbeat-1")

    assert response["ok"] is True
    assert response["data"]["account"] == "12345678"
    assert response["data"]["server"] == "Broker-Demo"
    assert response["data"]["environment"] == "development"
    assert record.configuration["bridge"]["pairing_state"] == "paired"
    assert record.configuration["mt5_terminal_binding"]["account"] == "12345678"
    assert record.status == "connected"
    assert record.health == "healthy"
    assert record.connected is True
    assert db.flushes == 1


@pytest.mark.parametrize(
    ("payload", "expected_code"),
    [
        ({"account": "", "server": "Broker-Demo", "environment": "development"}, "MT5_TERMINAL_IDENTITY_MISSING"),
        ({"account": "12345678", "server": "", "environment": "development"}, "MT5_TERMINAL_IDENTITY_MISSING"),
        ({"account": "12345678", "server": "Broker-Demo", "environment": "production"}, "MT5_ENVIRONMENT_MISMATCH"),
    ],
)
def test_mt5_heartbeat_rejects_incomplete_or_wrong_environment(payload, expected_code):
    store, _db, record = _store()
    message = _heartbeat(**payload)
    response = bridge._terminal_heartbeat(message, store, "heartbeat-bad")
    assert response["ok"] is False
    assert response["error"]["code"] == expected_code
    assert "mt5_terminal_binding" not in record.configuration


def test_mt5_terminal_binding_cannot_be_taken_over_by_another_account():
    store, _db, record = _store()
    assert bridge._terminal_heartbeat(_heartbeat(), store, "first")["ok"] is True

    changed = _heartbeat(account="99999999")
    response = bridge._terminal_heartbeat(changed, store, "second")
    assert response["ok"] is False
    assert response["error"]["code"] == "MT5_ACCOUNT_MISMATCH"
    assert record.configuration["mt5_terminal_binding"]["account"] == "12345678"


def test_mt5_bridge_rejects_revoked_pairing_before_state_mutation():
    store, db, record = _store(state="revoked")
    response = bridge.handle_mt5_persistent_bridge_message(
        _heartbeat(),
        authorization=f"Bearer {'t' * 48}",
        db=db,
        workspace_id=41,
        connection_id=record.id,
    )
    assert response["ok"] is False
    assert response["error"]["code"] == "MT5_BRIDGE_UNAUTHORIZED"
    assert db.rollbacks >= 1


def test_authenticated_idle_terminal_poll_refreshes_session_liveness(monkeypatch):
    store, db, record = _store()
    monkeypatch.setattr(bridge.time, "time", lambda: 1000.0)
    heartbeat = bridge._terminal_heartbeat(_heartbeat(), store, "heartbeat-1")
    assert heartbeat["ok"] is True

    session = record.configuration["bridge"]["runtime_state"]["session"]
    session["last_seen"] = 984.0
    monotonic_values = iter([0.0, 9.0])
    monkeypatch.setattr(bridge.time, "monotonic", lambda: next(monotonic_values))
    monkeypatch.setattr(bridge.time, "sleep", lambda _seconds: None)

    poll = {
        "protocol_version": "1.0",
        "role": "terminal",
        "request_id": "poll-1",
        "operation": "poll",
        "session_id": session["session_id"],
        "payload": {},
    }
    result = bridge._terminal_poll(poll, store, "poll-1")

    assert result["ok"] is True
    assert result["data"] is None
    refreshed = record.configuration["bridge"]["runtime_state"]["session"]
    assert refreshed["last_seen"] == 1000.0
    assert db.flushes == 2


def test_authenticated_idle_terminal_poll_throttles_liveness_writes(monkeypatch):
    store, db, record = _store()
    monkeypatch.setattr(bridge.time, "time", lambda: 1000.0)
    heartbeat = bridge._terminal_heartbeat(_heartbeat(), store, "heartbeat-1")
    assert heartbeat["ok"] is True

    session = record.configuration["bridge"]["runtime_state"]["session"]
    session["last_seen"] = 990.0
    monotonic_values = iter([0.0, 9.0])
    monkeypatch.setattr(bridge.time, "monotonic", lambda: next(monotonic_values))
    monkeypatch.setattr(bridge.time, "sleep", lambda _seconds: None)

    poll = {
        "protocol_version": "1.0",
        "role": "terminal",
        "request_id": "poll-2",
        "operation": "poll",
        "session_id": session["session_id"],
        "payload": {},
    }
    result = bridge._terminal_poll(poll, store, "poll-2")

    assert result["ok"] is True
    retained = record.configuration["bridge"]["runtime_state"]["session"]
    assert retained["last_seen"] == 990.0
    assert db.flushes == 1
