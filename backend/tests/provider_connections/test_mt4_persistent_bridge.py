from __future__ import annotations

from types import SimpleNamespace
from datetime import datetime
from pathlib import Path

import pytest

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges import (
    mt4_persistent_bridge as bridge,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt4_bridge import MT4Bridge
from app.services.provider_connections.bridge_artifact_generator import render_mql4_bridge
from app.services.provider_connections.models import DesktopConnectionCreateResponse
from app.services.provider_connections.service import (
    ProviderConnectionsService,
    _mt4_connection_bridge_endpoint,
)


class _Store:
    """Small deterministic store double that preserves the JSON state mutations."""

    def __init__(self):
        self.state = {}
        self.configuration = {
            "credentials": {},
            "bridge": {"pairing_state": "pending"},
        }
        self.record = SimpleNamespace(
            provider="MetaTrader 4",
            environment="demo",
            status="waiting_for_bridge",
            health="unknown",
            connected=False,
            updated_at=None,
        )

    def mutate(self, callback):
        result, changed = callback(self.state, self.configuration, self.record)
        return result


def _terminal_heartbeat(*, request_id="hb-1", account="12345678", server="Broker-Demo"):
    return {
        "protocol_version": "1.0",
        "role": "terminal",
        "request_id": request_id,
        "operation": "heartbeat",
        "session_id": None,
        "payload": {
            "account": account,
            "server": server,
            "environment": "development",
            "terminal": "MetaTrader 4",
            "terminal_build": "1415",
            "terminal_path": "C:\\Program Files\\Broker MT4",
        },
    }


def _live_session():
    return {
        "session_id": "mt4-session-1",
        "account": "12345678",
        "server": "Broker-Demo",
        "environment": "development",
        "terminal": {"terminal": "MetaTrader 4"},
        "connected": True,
        "last_seen": bridge.time.time(),
        "pending": [],
        "responses": {},
    }


def test_first_valid_terminal_heartbeat_binds_account_and_marks_connection_paired():
    store = _Store()

    response = bridge._terminal_heartbeat(
        _terminal_heartbeat(),
        store,
        "hb-1",
    )

    assert response["ok"] is True
    assert response["operation"] == "heartbeat"
    assert response["data"]["account"] == "12345678"
    assert response["data"]["server"] == "Broker-Demo"
    assert store.configuration["mt4_terminal_binding"]["account"] == "12345678"
    assert store.configuration["mt4_terminal_binding"]["server"] == "Broker-Demo"
    assert store.configuration["mt4_terminal_binding"]["environment"] == "development"
    assert store.configuration["bridge"]["pairing_state"] == "paired"
    assert store.record.status == "connected"
    assert store.record.health == "healthy"
    assert store.record.connected is True


def test_terminal_heartbeat_rejects_account_change_after_first_pairing():
    store = _Store()
    first = bridge._terminal_heartbeat(_terminal_heartbeat(), store, "hb-1")
    assert first["ok"] is True

    changed_account = _terminal_heartbeat(
        request_id="hb-2",
        account="99999999",
    )
    response = bridge._terminal_heartbeat(changed_account, store, "hb-2")

    assert response["ok"] is False
    assert response["error"]["code"] == "MT4_ACCOUNT_MISMATCH"
    assert store.state["session"]["account"] == "12345678"
    assert store.configuration["mt4_terminal_binding"]["account"] == "12345678"


def test_terminal_heartbeat_rejects_environment_mismatch_before_binding():
    store = _Store()
    message = _terminal_heartbeat()
    message["payload"]["environment"] = "production"

    response = bridge._terminal_heartbeat(message, store, "hb-live")

    assert response["ok"] is False
    assert response["error"]["code"] == "MT4_ENVIRONMENT_MISMATCH"
    assert "mt4_terminal_binding" not in store.configuration
    assert "session" not in store.state


def test_terminal_heartbeat_requires_account_and_server_identity():
    store = _Store()
    message = _terminal_heartbeat()
    message["payload"]["server"] = ""

    response = bridge._terminal_heartbeat(message, store, "hb-incomplete")

    assert response["ok"] is False
    assert response["error"]["code"] == "MT4_TERMINAL_IDENTITY_MISSING"
    assert "mt4_terminal_binding" not in store.configuration


def test_client_handshake_uses_the_authenticated_paired_session():
    store = _Store()
    store.state["session"] = _live_session()
    message = {
        "protocol_version": "1.0",
        "role": "client",
        "request_id": "handshake-1",
        "operation": "handshake",
        "session_id": None,
        "payload": {},
    }

    response = bridge._client_request(message, store, "handshake-1", "handshake")

    assert response["ok"] is True
    assert response["data"]["session_id"] == "mt4-session-1"
    assert response["data"]["account"] == "12345678"


def test_terminal_poll_returns_a_pending_command(monkeypatch):
    store = _Store()
    store.state["session"] = _live_session()
    store.state["session"]["pending"] = [{
        "request": {
            "request_id": "account-request-1",
            "operation": "account",
            "payload": {},
        },
        "claimed_at": None,
        "attempts": 0,
        "queued_at": bridge.time.time(),
    }]

    response = bridge._terminal_poll(
        {
            "request_id": "poll-1",
            "session_id": "mt4-session-1",
        },
        store,
        "poll-1",
    )

    assert response["ok"] is True
    assert response["data"]["request_id"] == "account-request-1"
    assert store.state["session"]["pending"][0]["attempts"] == 1
    assert store.state["session"]["pending"][0]["claimed_at"] is not None


def test_terminal_response_must_match_an_active_command_and_operation():
    store = _Store()
    store.state["session"] = _live_session()
    store.state["session"]["pending"] = [{
        "request": {
            "request_id": "account-request-1",
            "operation": "account",
            "payload": {},
        },
        "claimed_at": bridge.time.time(),
        "attempts": 1,
        "queued_at": bridge.time.time(),
    }]

    mismatched = bridge._terminal_response(
        {
            "session_id": "mt4-session-1",
            "payload": {
                "request_id": "account-request-1",
                "operation": "history",
                "ok": True,
                "data": [],
                "error": None,
            },
        },
        store,
        "response-1",
    )
    assert mismatched["ok"] is False
    assert mismatched["error"]["code"] == "MT4_OPERATION_MISMATCH"

    accepted = bridge._terminal_response(
        {
            "session_id": "mt4-session-1",
            "payload": {
                "request_id": "account-request-1",
                "operation": "account",
                "ok": True,
                "data": {"broker_account_id": "12345678"},
                "error": None,
            },
        },
        store,
        "response-2",
    )
    assert accepted["ok"] is True
    assert accepted["data"]["accepted"] is True
    assert "account-request-1" not in {
        (item.get("request") or {}).get("request_id")
        for item in store.state["session"]["pending"]
    }
    assert store.state["session"]["responses"]["account-request-1"]["data"]["broker_account_id"] == "12345678"


@pytest.mark.parametrize(
    "environment,expected",
    [
        ("demo", "development"),
        ("sandbox", "development"),
        ("paper", "development"),
        ("live", "production"),
        ("production", "production"),
    ],
)
def test_environment_normalization_matches_provider_connection_values(environment, expected):
    assert bridge.normalize_mt4_environment(environment) == expected




def test_mql4_terminal_envelopes_use_valid_json_field_separators():
    source_path = (
        Path(__file__).resolve().parents[2]
        / "app"
        / "assets"
        / "bridges"
        / "mt4"
        / "TTLBridge.mq4"
    )
    source = source_path.read_text(encoding="utf-8")

    # A trailing escaped quote here creates a doubled quote before the next
    # JSON key (e.g. ," "connection_id"), which FastAPI rejects at body[88].
    assert r'+ "\",\""' not in source
    assert source.count(r'+ "\","') >= 6


def test_personalized_ea_includes_only_connection_scoped_pairing_and_identity():
    template = """#property strict
input string BridgeURL = "";
input string Environment = "";
input string BridgeToken = "";
input string WorkspaceId = "";
input string ConnectionId = "";
input string ConnectionName = "";
"""
    rendered = render_mql4_bridge(
        template=template,
        token="pairing-token-with-more-than-thirty-two-characters",
        environment="live",
        endpoint="https://trading-truth-layer.onrender.com/api/evidence-acquisition/mt4-bridge",
        workspace_id=41,
        connection_id="41:MetaTrader 4:Live Main",
        connection_name="MT4 Live",
    )

    assert 'input string BridgeURL = "https://trading-truth-layer.onrender.com/api/evidence-acquisition/mt4-bridge";' in rendered
    assert 'input string Environment = "production";' in rendered
    assert 'input string WorkspaceId = "41";' in rendered
    assert 'input string ConnectionId = "41:MetaTrader 4:Live Main";' in rendered
    assert 'input string ConnectionName = "MT4 Live";' in rendered
    assert 'input string BridgeToken = "pairing-token-with-more-than-thirty-two-characters";' in rendered
    assert "password" not in rendered.lower()


def test_mt4_client_transport_carries_exact_connection_identity_without_broker_secrets():
    client = MT4Bridge(
        endpoint="https://trading-truth-layer.onrender.com/api/evidence-acquisition/mt4-bridge",
        environment="live",
        pairing_token="pairing-token-with-more-than-thirty-two-characters",
        workspace_id=41,
        connection_id="41:MetaTrader 4:Live Main",
    )

    message = client._build_request(operation="handshake", payload={})

    assert message["workspace_id"] == 41
    assert message["connection_id"] == "41:MetaTrader 4:Live Main"
    assert message["payload"] == {}
    assert "password" not in message["payload"]




def test_mt4_create_replay_resolves_corrected_display_name_to_existing_immutable_id():
    existing = SimpleNamespace(
        id="2:MetaTrader 4:MT4 Deno",
        workspace_id=2,
        provider="MetaTrader 4",
        connection_name="MT4 Demo",
        engine="desktop_trading_engine",
        environment=SimpleNamespace(value="demo"),
        configuration={
            "synchronization_profile": "complete_verification",
            "evidence_categories": ["trades", "positions", "account"],
            "provider_source_context_id": "psc:existing-mt4-source",
        },
        status="connected",
    )

    inactive_duplicate = SimpleNamespace(
        id="2:MetaTrader 4:MT4 Demo",
        workspace_id=2,
        provider="MetaTrader 4",
        connection_name="MT4 Demo (Unpaired)",
        engine="desktop_trading_engine",
        environment=SimpleNamespace(value="demo"),
        configuration={
            "synchronization_profile": "complete_verification",
            "evidence_categories": ["trades", "positions", "account"],
        },
        status="waiting_for_bridge",
    )

    class _Persistence:
        def workspace_connections(self, workspace_id):
            assert workspace_id == 2
            return [inactive_duplicate, existing]

    service = object.__new__(ProviderConnectionsService)
    service.persistence = _Persistence()

    resolved = service._find_existing_connection_for_create(
        workspace_id=2,
        connection_id="2:MetaTrader 4:MT4 Demo",
        provider="MetaTrader 4",
        connection_name="MT4 Demo",
        engine="desktop_trading_engine",
        environment="demo",
        synchronization_profile="complete_verification",
        evidence_categories=["trades", "positions", "account"],
    )

    assert resolved is existing
    assert resolved.id == "2:MetaTrader 4:MT4 Deno"
    assert resolved.connection_name == "MT4 Demo"

def test_mt4_display_name_is_separate_from_immutable_connection_identity():
    template = """#property strict
input string BridgeURL = "";
input string Environment = "";
input string BridgeToken = "";
input string WorkspaceId = "";
input string ConnectionId = "";
input string ConnectionName = "";
"""
    rendered = render_mql4_bridge(
        template=template,
        token="pairing-token-with-more-than-thirty-two-characters",
        environment="demo",
        endpoint="https://www.tradingtruthlayer.com/api/evidence-acquisition/mt4-bridge",
        workspace_id=2,
        connection_id="2:MetaTrader 4:MT4 Deno",
        connection_name="MT4 Demo",
    )

    assert 'input string Environment = "development";' in rendered
    assert 'input string ConnectionId = "2:MetaTrader 4:MT4 Deno";' in rendered
    assert 'input string ConnectionName = "MT4 Demo";' in rendered

def test_public_mt4_bridge_url_is_exposed_without_pairing_secret(monkeypatch):
    from app.services.provider_connections import service as provider_service

    monkeypatch.setattr(provider_service.settings, "FRONTEND_BASE_URL", None)
    monkeypatch.setenv("PUBLIC_BACKEND_URL", "https://api.tradingtruthlayer.com")
    endpoint = _mt4_connection_bridge_endpoint(
        workspace_id=41,
        connection_id="mt4-demo-primary",
    )

    response = DesktopConnectionCreateResponse(
        id="mt4-demo-primary",
        provider="MetaTrader 4",
        connection_name="MT4 Demo Primary",
        status="waiting_for_bridge",
        synchronization_profile="complete_verification",
        created_at=datetime.utcnow(),
        bridge_required=True,
        bridge_pairing_state="pending",
        bridge_download_url="/api/workspaces/41/provider-connections/mt4-demo-primary/bridge/download",
        bridge_endpoint=endpoint,
        bridge_pairing_token=None,
    )

    assert response.bridge_endpoint == "https://api.tradingtruthlayer.com/api/evidence-acquisition/mt4-bridge"
    assert response.bridge_pairing_token is None
    assert "token" not in response.bridge_endpoint.lower()
    assert response.model_dump()["bridge_endpoint"] == endpoint
