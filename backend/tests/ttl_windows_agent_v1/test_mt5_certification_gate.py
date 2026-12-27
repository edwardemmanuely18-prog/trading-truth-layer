from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response

from app.api import acquisition_entitlement
from app.api.routes import ttl_windows_agent_v1 as agent_routes
from app.api.routes import provider_connections as provider_routes


def _payload(*, provider_connection_id: str | None):
    return agent_routes.MT5AgentCommandCreatePayload(
        installation_id="a" * 64,
        account_ref="b" * 64,
        inventory_sha256="c" * 64,
        environment="demo",
        evidence_categories=["trades", "deals"],
        history_days=30,
        provider_connection_id=provider_connection_id,
    )


class _FakeDb:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_mt5_acquire_is_blocked_before_enqueue_when_adapter_is_not_certified(monkeypatch):
    gate_calls = []
    enqueue_calls = []

    def _deny(db, *, workspace_id, engine_key, provider_code, adapter_key):
        gate_calls.append((db, workspace_id, engine_key, provider_code, adapter_key))
        raise HTTPException(
            status_code=503,
            detail={"code": "acquisition_adapter_not_certified"},
        )

    monkeypatch.setattr(
        acquisition_entitlement,
        "ensure_acquisition_adapter_access",
        _deny,
    )
    monkeypatch.setattr(
        agent_routes,
        "_mt5_command_selection",
        lambda **_kwargs: {"provider_key": "mt5"},
    )
    monkeypatch.setattr(
        agent_routes,
        "_execute_scalar",
        lambda *_args, **_kwargs: enqueue_calls.append(True),
    )

    db = _FakeDb()
    with pytest.raises(HTTPException) as exc_info:
        agent_routes.enqueue_workspace_mt5_agent_command(
            workspace_id=41,
            agent_id=uuid4(),
            operation="acquire",
            payload=_payload(provider_connection_id="mt5-connection-1"),
            response=Response(),
            db=db,
            access=SimpleNamespace(workspace_id=41, user_id=7),
        )

    assert exc_info.value.status_code == 503
    assert gate_calls == [(
        db, 41, "desktop_trading", "mt5",
        acquisition_entitlement.MT5_WINDOWS_AGENT_ADAPTER_KEY,
    )]
    assert enqueue_calls == []
    assert db.commits == 0


def test_mt5_precreate_verify_does_not_require_adapter_certification(monkeypatch):
    gate_calls = []
    command_id = uuid4()
    monkeypatch.setattr(
        acquisition_entitlement,
        "ensure_acquisition_adapter_access",
        lambda *_args, **_kwargs: gate_calls.append(True),
    )
    monkeypatch.setattr(
        agent_routes,
        "_mt5_command_selection",
        lambda **_kwargs: {"provider_key": "mt5"},
    )
    monkeypatch.setattr(
        agent_routes,
        "_execute_scalar",
        lambda *_args, **_kwargs: SimpleNamespace(
            command_id=command_id,
            command_status="queued",
            expires_at=datetime.now(timezone.utc),
        ),
    )

    db = _FakeDb()
    result = agent_routes.enqueue_workspace_mt5_agent_command(
        workspace_id=41,
        agent_id=uuid4(),
        operation="verify",
        payload=_payload(provider_connection_id=None),
        response=Response(),
        db=db,
        access=SimpleNamespace(workspace_id=41, user_id=7),
    )

    assert result["command_type"] == "mt5.verify"
    assert result["status"] == "queued"
    assert gate_calls == []
    assert db.commits == 1

def test_live_provider_connections_mounts_only_the_mt5_agent_surface():
    from pathlib import Path

    mounted_agent_names = {
        route.name for route in agent_routes.mt5_live_router.routes
    }
    assert {
        "begin_device_authorization",
        "poll_device_authorization",
        "lookup_device_authorization",
        "approve_device_authorization",
        "get_workspace_agent_inventory",
        "enqueue_workspace_mt5_agent_command",
        "get_workspace_mt5_agent_command_status",
        "get_next_agent_command",
        "submit_agent_command_result",
        "create_agent_pairing_code",
        "list_workspace_agents",
        "revoke_workspace_agent",
        "redeem_agent_pairing_code",
        "issue_agent_stream_challenge",
        "agent_stream",
    } == mounted_agent_names
    assert not any(
        "/provider-connectors/" in route.path
        for route in agent_routes.mt5_live_router.routes
    )

    provider_paths = {route.path for route in provider_routes.router.routes}
    assert any(path.endswith("/desktop-agent-binding") for path in provider_paths)
    assert hasattr(provider_routes, "_enqueue_mt5_agent_acquisition")

    main_source = (
        Path(__file__).resolve().parents[2] / "app" / "main.py"
    ).read_text(encoding="utf-8")
    assert "ttl_windows_agent_mt5_live_router" in main_source
    assert 'prefix="/api"' in main_source
    assert "provider_connector_agent.router" not in main_source


def test_backend_mt5_category_contract_contains_exactly_fifteen_supported_categories():
    from app.mt5_evidence_scope import MT5_EVIDENCE_CATEGORIES

    assert len(MT5_EVIDENCE_CATEGORIES) == 15
    assert "user" not in MT5_EVIDENCE_CATEGORIES
    assert "activity" not in MT5_EVIDENCE_CATEGORIES


def test_mt5_command_selection_uses_select_only_agent_table_privileges(monkeypatch):
    """The runtime role must not need UPDATE just to queue a verification command."""

    class _MappingResult:
        def mappings(self):
            return self

        def first(self):
            return {
                "agent_id": uuid4(),
                "agent_label": "Approved computer",
                "agent_status": "active",
                "last_seen_at": datetime.now(timezone.utc),
                "inventory_sha256": "c" * 64,
                "collected_at": datetime.now(timezone.utc),
                "received_at": datetime.now(timezone.utc),
                "inventory_payload": {"providers": []},
            }

    class _SelectOnlyDb:
        statement = ""

        def execute(self, statement, _parameters):
            self.statement = str(statement)
            return _MappingResult()

    monkeypatch.setattr(
        agent_routes,
        "build_desktop_agent_binding",
        lambda **_kwargs: {
            "provider_readiness": {"status": "native_session_attached"},
            "account": {"connection_state": "connected", "environment": "demo"},
        },
    )
    db = _SelectOnlyDb()

    selection = agent_routes._mt5_command_selection(
        workspace_id=41,
        agent_id=uuid4(),
        payload=_payload(provider_connection_id=None),
        db=db,
        user_id=7,
    )

    assert selection["provider_key"] == "mt5"
    assert "FOR SHARE" not in db.statement.upper()
    assert "FOR UPDATE" not in db.statement.upper()


