from __future__ import annotations

import hashlib
import time
from types import SimpleNamespace

import pytest

from app.services.evidence_acquisition.gateway_engine import (
    ibkr_paired_adapter as adapter_module,
)
from app.services.evidence_acquisition.gateway_engine import (
    ibkr_persistent_bridge as bridge,
)


TOKEN = "ibkr-bridge-pairing-token-that-is-long-enough"


class _Query:
    def __init__(self, record):
        self.record = record

    def filter(self, *_conditions):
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


def _record(
    *,
    provider="interactive_brokers",
    engine="gateway_trading_engine",
    environment="demo",
    pairing_state="pending",
    token=TOKEN,
    runtime_state=None,
):
    return SimpleNamespace(
        id="41:interactive_brokers:IBKR Paper",
        workspace_id=41,
        provider=provider,
        engine=engine,
        environment=environment,
        configuration={
            "ibkr_bridge": {
                "mode": "paired_https",
                "pairing_state": pairing_state,
                "pairing_token_sha256": hashlib.sha256(token.encode("utf-8")).hexdigest(),
                "local_port": 4002,
                "client_id": 1,
                "runtime_state": runtime_state or {},
            }
        },
        status="waiting_for_bridge",
        health="unknown",
        connected=False,
        verified=False,
        updated_at=None,
    )


def _store(monkeypatch, record=None, *, token=TOKEN):
    monkeypatch.setattr(bridge, "set_rls_context", lambda *_args, **_kwargs: None)
    selected_record = record or _record()
    db = _DB(selected_record)
    store = bridge.IBKRBridgeStateStore(
        db=db,
        workspace_id=41,
        connection_id=selected_record.id,
        authorization=f"Bearer {token}",
    )
    return store, db, selected_record


def _heartbeat(
    *,
    request_id="heartbeat-1",
    session_id="local-ibkr-session",
    environment="demo",
    local_port=4002,
    client_id=1,
    gateway_connected=False,
    active_request_id=None,
):
    return {
        "protocol_version": "1.0",
        "workspace_id": 41,
        "connection_id": "41:interactive_brokers:IBKR Paper",
        "request_id": request_id,
        "operation": "heartbeat",
        "session_id": session_id,
        "payload": {
            "environment": environment,
            "local_port": local_port,
            "client_id": client_id,
            "gateway_connected": gateway_connected,
            "account_ids": [],
            "active_request_id": active_request_id,
            "bridge_version": "1.0.0",
            "gateway_api_version": "test-api",
        },
    }


def test_store_authenticates_connection_scoped_token_and_workspace(monkeypatch):
    store, db, _record_value = _store(monkeypatch)

    result = store.mutate(lambda *_args: ({"accepted": True}, False))

    assert result == {"accepted": True}
    assert db.commits == 1
    assert db.rollbacks == 0

    wrong_token, wrong_token_db, _ = _store(
        monkeypatch,
        record=_record(),
        token="another-token-that-is-also-long-enough",
    )
    with pytest.raises(bridge.IBKRBridgeAuthorizationError):
        wrong_token.mutate(lambda *_args: (None, False))
    assert wrong_token_db.rollbacks == 1

    wrong_provider_record = _record(provider="MetaTrader 5")
    wrong_provider, wrong_provider_db, _ = _store(monkeypatch, wrong_provider_record)
    with pytest.raises(bridge.IBKRBridgeAuthorizationError):
        wrong_provider.mutate(lambda *_args: (None, False))
    assert wrong_provider_db.rollbacks == 1


def test_heartbeat_pairs_bridge_without_claiming_gateway_verification(monkeypatch):
    store, db, record = _store(monkeypatch)

    response = bridge._bridge_heartbeat(
        _heartbeat(gateway_connected=False),
        store,
        "heartbeat-1",
    )

    assert response["ok"] is True
    assert response["data"]["gateway_connected"] is False
    assert record.configuration["ibkr_bridge"]["pairing_state"] == "paired"
    assert record.configuration["ibkr_bridge"]["runtime_state"]["session"]["connected"] is True
    assert record.connected is False
    assert record.verified is False
    assert record.status == "connecting"
    assert record.health == "warning"
    assert db.flushes == 1


@pytest.mark.parametrize(
    ("overrides", "expected_error"),
    [
        ({"environment": "live"}, "IBKR_ENVIRONMENT_MISMATCH"),
        ({"local_port": 4001}, "IBKR_LOCAL_PORT_MISMATCH"),
        ({"client_id": 9}, "IBKR_CLIENT_ID_MISMATCH"),
    ],
)
def test_heartbeat_rejects_wrong_environment_port_or_client_id(monkeypatch, overrides, expected_error):
    store, db, record = _store(monkeypatch)

    response = bridge._bridge_heartbeat(
        _heartbeat(**overrides),
        store,
        "heartbeat-bad",
    )

    assert response["ok"] is False
    assert response["error"]["code"] == expected_error
    assert record.configuration["ibkr_bridge"]["pairing_state"] == "pending"
    assert "session" not in record.configuration["ibkr_bridge"]["runtime_state"]
    assert db.flushes == 0


def test_heartbeat_renews_lease_for_active_long_running_command(monkeypatch):
    now = 10_000.0
    monkeypatch.setattr(bridge.time, "time", lambda: now)
    active_request_id = "snapshot-request-1"
    runtime_state = {
        "session": {
            "session_id": "local-ibkr-session",
            "connected": True,
            "last_seen": now - 5,
            "pending": [{
                "request": {
                    "request_id": active_request_id,
                    "operation": "acquire",
                    "payload": {},
                },
                "claimed_at": now - 45,
                "attempts": 1,
                "queued_at": now - 50,
            }],
            "responses": {},
        }
    }
    store, _db, record = _store(monkeypatch, _record(runtime_state=runtime_state))

    response = bridge._bridge_heartbeat(
        _heartbeat(active_request_id=active_request_id),
        store,
        "heartbeat-renew-lease",
    )

    pending = record.configuration["ibkr_bridge"]["runtime_state"]["session"]["pending"]
    assert response["ok"] is True
    assert pending[0]["claimed_at"] == now
    assert pending[0]["request"]["request_id"] == active_request_id


def test_poll_claims_one_pending_command_for_the_matching_session(monkeypatch):
    now = time.time()
    runtime_state = {
        "session": {
            "session_id": "local-ibkr-session",
            "connected": True,
            "last_seen": now,
            "pending": [{
                "request": {
                    "request_id": "discover-accounts-1",
                    "operation": "discover_accounts",
                    "payload": {},
                },
                "claimed_at": None,
                "attempts": 0,
                "queued_at": now,
            }],
            "responses": {},
        }
    }
    store, _db, record = _store(monkeypatch, _record(pairing_state="paired", runtime_state=runtime_state))

    response = bridge._bridge_poll(
        {"session_id": "local-ibkr-session"},
        store,
        "poll-1",
    )

    pending = record.configuration["ibkr_bridge"]["runtime_state"]["session"]["pending"]
    assert response["ok"] is True
    assert response["data"]["request_id"] == "discover-accounts-1"
    assert pending[0]["attempts"] == 1
    assert pending[0]["claimed_at"] == pytest.approx(time.time(), abs=2)


def test_response_requires_matching_request_and_operation_and_preserves_envelope(monkeypatch):
    now = time.time()
    runtime_state = {
        "session": {
            "session_id": "local-ibkr-session",
            "connected": True,
            "last_seen": now,
            "pending": [{
                "request": {
                    "request_id": "accounts-1",
                    "operation": "discover_accounts",
                    "payload": {},
                },
                "claimed_at": now,
                "attempts": 1,
                "queued_at": now,
            }],
            "responses": {},
        }
    }
    store, _db, record = _store(monkeypatch, _record(pairing_state="paired", runtime_state=runtime_state))

    mismatch = bridge._bridge_response(
        {
            "session_id": "local-ibkr-session",
            "payload": {
                "request_id": "accounts-1",
                "operation": "acquire",
                "ok": True,
                "data": {"account_ids": ["DU123456"]},
                "error": None,
            },
        },
        store,
        "response-mismatch",
    )
    assert mismatch["ok"] is False
    assert mismatch["error"]["code"] == "IBKR_OPERATION_MISMATCH"

    accepted = bridge._bridge_response(
        {
            "session_id": "local-ibkr-session",
            "payload": {
                "request_id": "accounts-1",
                "operation": "discover_accounts",
                "ok": True,
                "data": {"account_ids": ["DU123456"]},
                "error": None,
            },
        },
        store,
        "response-accepted",
    )
    session = record.configuration["ibkr_bridge"]["runtime_state"]["session"]
    assert accepted["ok"] is True
    assert accepted["data"]["accepted"] is True
    assert session["pending"] == []
    assert session["responses"]["accounts-1"]["data"]["account_ids"] == ["DU123456"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("demo", "demo"),
        ("paper", "demo"),
        ("sandbox", "demo"),
        ("live", "live"),
        ("production", "live"),
    ],
)
def test_ibkr_environment_normalization(value, expected):
    assert bridge.normalize_ibkr_environment(value) == expected


def test_paired_adapter_delegates_native_gateway_commands(monkeypatch):
    calls = []

    def request_operation(**kwargs):
        calls.append(kwargs)
        if kwargs["operation"] == "connect":
            return {"connected": True}
        if kwargs["operation"] == "discover_accounts":
            return {"account_ids": ["DU123456"]}
        if kwargs["operation"] == "acquire":
            return {"snapshot": {"accounts": [{"account_id": "DU123456"}], "positions": []}}
        if kwargs["operation"] == "health":
            return {"connected": True}
        return {}

    monkeypatch.setattr(adapter_module, "request_ibkr_bridge_operation", request_operation)
    adapter = adapter_module.IBKRPairedGatewayAdapter(
        workspace_id=41,
        connection_id="41:interactive_brokers:IBKR Paper",
        pairing_token=TOKEN,
        environment="demo",
        port=4002,
        client_id=1,
    )

    adapter.initialize()
    adapter.connect()
    assert adapter.is_connected is True
    assert adapter.discover_accounts() == ["DU123456"]
    snapshot = adapter.acquire()
    assert snapshot["accounts"][0]["account_id"] == "DU123456"
    assert adapter.health()["connected"] is True
    assert [call["operation"] for call in calls] == [
        "connect", "discover_accounts", "acquire", "health"
    ]
    assert all(call["workspace_id"] == 41 for call in calls)
    adapter.close()
    assert adapter.is_closed is True


def test_paired_adapter_rejects_empty_managed_account_discovery(monkeypatch):
    monkeypatch.setattr(
        adapter_module,
        "request_ibkr_bridge_operation",
        lambda **_kwargs: {"account_ids": []},
    )
    adapter = adapter_module.IBKRPairedGatewayAdapter(
        workspace_id=41,
        connection_id="41:interactive_brokers:IBKR Paper",
        pairing_token=TOKEN,
        environment="demo",
    )

    with pytest.raises(bridge.IBKRBridgeConnectionError, match="no managed accounts"):
        adapter.discover_accounts()


def test_heartbeat_requires_explicit_session_identity(monkeypatch):
    store, db, record = _store(monkeypatch)
    message = _heartbeat(session_id="")
    response = bridge._bridge_heartbeat(message, store, "heartbeat-missing-session")

    assert response["ok"] is False
    assert response["error"]["code"] == "IBKR_SESSION_ID_MISSING"
    assert record.configuration["ibkr_bridge"]["pairing_state"] == "pending"
    assert "session" not in record.configuration["ibkr_bridge"]["runtime_state"]
    assert db.flushes == 0


def test_heartbeat_rejects_replacement_of_a_live_session(monkeypatch):
    now = 20_000.0
    monkeypatch.setattr(bridge.time, "time", lambda: now)
    runtime_state = {
        "session": {
            "session_id": "existing-live-session",
            "connected": True,
            "last_seen": now - 5,
            "pending": [{
                "request": {"request_id": "pending-1", "operation": "acquire", "payload": {}},
                "claimed_at": now - 1,
                "attempts": 1,
                "queued_at": now - 10,
            }],
            "responses": {"completed-1": {"ok": True}},
        }
    }
    store, db, record = _store(monkeypatch, _record(runtime_state=runtime_state))

    response = bridge._bridge_heartbeat(
        _heartbeat(session_id="replacement-session"),
        store,
        "heartbeat-live-session-conflict",
    )

    session = record.configuration["ibkr_bridge"]["runtime_state"]["session"]
    assert response["ok"] is False
    assert response["error"]["code"] == "IBKR_BRIDGE_SESSION_ALREADY_ACTIVE"
    assert session["session_id"] == "existing-live-session"
    assert session["pending"][0]["claimed_at"] == now - 1
    assert session["responses"]["completed-1"] == {"ok": True}
    assert record.configuration["ibkr_bridge"]["pairing_state"] == "pending"
    assert db.flushes == 0


def test_heartbeat_recovers_stale_session_without_dropping_pending_work(monkeypatch):
    now = 30_000.0
    monkeypatch.setattr(bridge.time, "time", lambda: now)
    runtime_state = {
        "session": {
            "session_id": "expired-local-session",
            "connected": True,
            "last_seen": now - bridge.SESSION_TTL_SECONDS - 1,
            "pending": [{
                "request": {"request_id": "recover-acquire-1", "operation": "acquire", "payload": {}},
                "claimed_at": now - 40,
                "attempts": 2,
                "queued_at": now - 50,
            }],
            "responses": {"completed-1": {"ok": True, "data": {"retained": True}}},
        }
    }
    store, db, record = _store(monkeypatch, _record(runtime_state=runtime_state))

    response = bridge._bridge_heartbeat(
        _heartbeat(session_id="replacement-after-ttl"),
        store,
        "heartbeat-stale-session-recovery",
    )

    session = record.configuration["ibkr_bridge"]["runtime_state"]["session"]
    assert response["ok"] is True
    assert session["session_id"] == "replacement-after-ttl"
    assert session["connected"] is True
    assert session["pending"][0]["request"]["request_id"] == "recover-acquire-1"
    assert session["pending"][0]["claimed_at"] is None
    assert session["pending"][0]["attempts"] == 2
    assert session["responses"]["completed-1"]["data"]["retained"] is True
    assert record.configuration["ibkr_bridge"]["pairing_state"] == "paired"
    assert db.flushes == 1
