from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import HTTPException

from app.api import workspace_rls_scope
from app.api.routes import provider_connections as routes
from app.services.provider_source_context.models.domain import SourceProvenance
from app.services.provider_source_context.service import provider_source_context_service


WORKSPACE_ID = 42
CONNECTION_ID = "42:MetaTrader 5:MT5 Demo"
AGENT_ID = UUID("a5d2f4b2-6149-4a4c-8fc4-24c522deed10")
INSTALLATION_ID = "1" * 64
ACCOUNT_REF = "2" * 64
INVENTORY_SHA = "3" * 64
RAW_ACCOUNT_ID = "BROKER-LOGIN-MUST-NOT-LEAK"


def _inventory_row() -> dict:
    now = datetime.now(timezone.utc)
    return {
        "agent_id": AGENT_ID,
        "agent_label": "Trading Computer",
        "agent_status": "active",
        "last_seen_at": now,
        "inventory_sha256": INVENTORY_SHA,
        "collected_at": now,
        "received_at": now,
        "inventory_payload": {
            "schema_version": 1,
            "platform": "windows",
            "discovered_at": now.isoformat(),
            "providers": [
                {
                    "provider_key": "mt5",
                    "status": "running",
                    "installations": [
                        {
                            "installation_id": INSTALLATION_ID,
                            "display_name": "MetaTrader 5",
                            "publisher": "MetaQuotes Ltd.",
                            "display_version": "5.00",
                            "local_path": "C:/private/trading/terminal64.exe",
                        }
                    ],
                    "accounts": [
                        {
                            "account_ref": ACCOUNT_REF,
                            "installation_ref": INSTALLATION_ID,
                            "account_label": "Account ••••7654",
                            "broker_name": "Example Broker",
                            "server_name": "Example-Demo",
                            "environment": "demo",
                            "currency": "USD",
                            "connection_state": "connected",
                            "source": "provider_native",
                            "native_account_id": RAW_ACCOUNT_ID,
                        }
                    ],
                    "readiness": {
                        "status": "ready",
                        "reason_code": "terminal_detected",
                        "checked_at": now.isoformat(),
                    },
                }
            ],
        },
    }


class _QueryResult:
    def __init__(self, row: dict):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _RequestDB:
    def __init__(self, row: dict, *, events: list[str] | None = None):
        self.row = row
        self.events = events if events is not None else []
        self.commit_count = 0
        self.rollback_count = 0
        self.executed_params: list[dict] = []

    def execute(self, statement, params=None):
        self.events.append("agent_inventory.select")
        self.executed_params.append(dict(params or {}))
        return _QueryResult(self.row)

    def commit(self):
        self.events.append("db.commit")
        self.commit_count += 1

    def rollback(self):
        self.events.append("db.rollback")
        self.rollback_count += 1


class _ConnectionService:
    def __init__(self, events: list[str]):
        self.events = events
        self.connection: dict | None = None
        self.create_calls: list[dict] = []

    def create_desktop_connection(self, **kwargs):
        self.events.append("connection.create")
        self.create_calls.append(kwargs)
        self.connection = {
            "id": CONNECTION_ID,
            "workspace_id": WORKSPACE_ID,
            "connection_name": "MT5 Demo",
            "provider": "MetaTrader 5",
            "engine": "desktop_trading_engine",
            "environment": "demo",
            "status": "created",
            "health": "unknown",
            "verified": False,
            "connected": False,
        }
        return {
            "id": CONNECTION_ID,
            "provider": "MetaTrader 5",
            "connection_name": "MT5 Demo",
            "status": "created",
            "synchronization_profile": "complete_verification",
        }

    def get_connection(self, *, workspace_id: int, connection_id: str, db=None):
        assert workspace_id == WORKSPACE_ID
        assert connection_id == CONNECTION_ID
        assert self.connection is not None
        return dict(self.connection)


class _ProviderSourceContextDouble:
    def __init__(self, *, existing_binding: dict | None = None):
        self.context = SimpleNamespace(
            psc_id="psc:mt5-demo",
            provenance=SourceProvenance(connection_reference=CONNECTION_ID),
            state=SimpleNamespace(value="DRAFT"),
            current_version=1,
        )
        self.existing_binding = existing_binding
        self.binding_id = "psc-binding:mt5-demo"
        self.bind_calls: list[dict] = []

    def get_for_provider_connection(self, **kwargs):
        assert kwargs["workspace_id"] == WORKSPACE_ID
        assert kwargs["provider_connection_id"] == CONNECTION_ID
        return self.context

    def create_from_provider_connection(self, **kwargs):
        pytest.fail("Existing Provider Source Context should be reused")

    def bind_desktop_agent_with_provenance(self, **kwargs):
        self.bind_calls.append(kwargs)
        incoming = kwargs["authorization"]["desktop_agent_binding"]
        if self.existing_binding is not None and not kwargs["replace_existing"]:
            existing_agent = self.existing_binding.get("agent") or {}
            incoming_agent = incoming.get("agent") or {}
            existing_installation = self.existing_binding.get("installation") or {}
            incoming_installation = incoming.get("installation") or {}
            existing_account = self.existing_binding.get("account") or {}
            incoming_account = incoming.get("account") or {}
            same_target = (
                existing_agent.get("agent_id") == incoming_agent.get("agent_id")
                and existing_installation.get("installation_id") == incoming_installation.get("installation_id")
                and existing_account.get("account_ref") == incoming_account.get("account_ref")
            )
            if not same_target:
                raise RuntimeError("desktop_agent_binding_already_exists")
        self.existing_binding = incoming
        return self.context, SimpleNamespace(binding_id=self.binding_id)

    def get_connection_binding(self, **kwargs):
        assert kwargs["workspace_id"] == WORKSPACE_ID
        assert kwargs["provider_connection_id"] == CONNECTION_ID
        return {
            "authorization": {
                "desktop_agent_binding": self.existing_binding,
                "unrelated_provider_authorization": "MUST_NOT_LEAK",
            },
            "credential_reference": "PSC-CREDENTIAL-MUST-NOT-LEAK",
            "notes": "PRIVATE-PSC-NOTES-MUST-NOT-LEAK",
        }


def _install_route_doubles(monkeypatch, *, existing_binding: dict | None = None):
    events: list[str] = []
    db = _RequestDB(_inventory_row(), events=events)
    service = _ConnectionService(events)
    psc = _ProviderSourceContextDouble(existing_binding=existing_binding)

    @contextmanager
    def verified_scope(_db, *, workspace_id: int):
        assert _db is db
        assert workspace_id == WORKSPACE_ID
        yield

    monkeypatch.setattr(workspace_rls_scope, "verified_workspace_rls_scope", verified_scope)
    monkeypatch.setattr(routes, "_validate_new_provider_identity", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(routes, "ensure_acquisition_engine_entitlement", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(routes, "entitlements_v2_enabled", lambda: False)
    monkeypatch.setattr(provider_source_context_service, "get_for_provider_connection", psc.get_for_provider_connection)
    monkeypatch.setattr(provider_source_context_service, "create_from_provider_connection", psc.create_from_provider_connection)
    monkeypatch.setattr(provider_source_context_service, "bind_desktop_agent_with_provenance", psc.bind_desktop_agent_with_provenance)
    monkeypatch.setattr(provider_source_context_service, "get_connection_binding", psc.get_connection_binding)
    return db, service, psc, events


def _create_connection(db, service):
    user = SimpleNamespace(id=17)
    return routes.create_desktop_connection(
        workspace_id=WORKSPACE_ID,
        request=routes.DesktopConnectionRequest(
            provider="MetaTrader 5",
            connection_name="MT5 Demo",
            environment="demo",
            synchronization_profile="complete_verification",
            evidence_categories=["trades", "positions"],
            credentials={},
        ),
        service=service,
        db=db,
        _route_policy=None,
        current_user=user,
    )


def _bind_selection(db, service, *, replace_existing: bool = False):
    return routes.bind_desktop_agent_connection(
        workspace_id=WORKSPACE_ID,
        connection_id=CONNECTION_ID,
        payload=routes.DesktopAgentBindingRequest(
            agent_id=AGENT_ID,
            installation_id=INSTALLATION_ID,
            account_ref=ACCOUNT_REF,
            inventory_sha256=INVENTORY_SHA,
            replace_existing=replace_existing,
        ),
        service=service,
        db=db,
        current_user=SimpleNamespace(id=17),
        _route_policy=None,
    )


def test_create_bind_and_detail_routes_share_the_canonical_connection_and_safe_psc_projection(monkeypatch):
    db, service, psc, events = _install_route_doubles(monkeypatch)

    created = _create_connection(db, service)
    assert created["id"] == CONNECTION_ID
    assert service.connection is not None
    assert service.create_calls[0]["db"] is db
    assert service.create_calls[0]["actor_user_id"] == 17
    assert events == ["connection.create"]

    bound = _bind_selection(db, service)
    assert bound["connection_id"] == CONNECTION_ID
    assert bound["bound"] is True
    assert bound["binding"]["binding_status"] == "discovery_bound"
    assert bound["binding"]["provider_verification_status"] == "not_verified"
    assert psc.bind_calls[0]["provider_connection_id"] == CONNECTION_ID
    assert psc.bind_calls[0]["db_session"] is db
    assert psc.bind_calls[0]["replace_existing"] is False
    assert db.executed_params == [{"workspace_id": WORKSPACE_ID, "agent_id": str(AGENT_ID)}]
    assert db.commit_count == 1
    assert events == ["connection.create", "agent_inventory.select", "db.commit"]

    detail = routes.get_connection(
        workspace_id=WORKSPACE_ID,
        connection_id=CONNECTION_ID,
        service=service,
        db=db,
        _route_policy=None,
    )
    assert detail["desktop_agent_binding"] == psc.existing_binding
    assert detail["desktop_agent_binding"]["agent"]["agent_id"] == str(AGENT_ID)
    assert RAW_ACCOUNT_ID not in repr(detail)
    assert "local_path" not in repr(detail)
    assert "PSC-CREDENTIAL-MUST-NOT-LEAK" not in repr(detail)
    assert "MUST_NOT_LEAK" not in repr(detail)
    assert "PRIVATE-PSC-NOTES-MUST_NOT_LEAK" not in repr(detail)


def test_binding_route_conflict_rolls_back_until_explicit_replacement_is_requested(monkeypatch):
    existing = {
        "agent": {"agent_id": "old-agent"},
        "installation": {"installation_id": "9" * 64},
        "account": {"account_ref": "8" * 64},
    }
    db, service, psc, events = _install_route_doubles(monkeypatch, existing_binding=existing)
    created = _create_connection(db, service)
    assert created["id"] == CONNECTION_ID

    with pytest.raises(HTTPException) as conflict:
        _bind_selection(db, service, replace_existing=False)

    assert conflict.value.status_code == 409
    assert conflict.value.detail["code"] == "desktop_agent_binding_already_exists"
    assert psc.existing_binding == existing
    assert db.commit_count == 0
    assert db.rollback_count == 1
    assert events == ["connection.create", "agent_inventory.select", "db.rollback"]

    replaced = _bind_selection(db, service, replace_existing=True)
    assert replaced["bound"] is True
    assert replaced["binding"]["agent"]["agent_id"] == str(AGENT_ID)
    assert psc.existing_binding == replaced["binding"]
    assert psc.bind_calls[-1]["replace_existing"] is True
    assert db.commit_count == 1
    assert db.rollback_count == 1
    assert events[-2:] == ["agent_inventory.select", "db.commit"]


def test_binding_route_rejects_non_desktop_connection_before_agent_inventory_read(monkeypatch):
    db, service, psc, events = _install_route_doubles(monkeypatch)
    _create_connection(db, service)
    service.connection["engine"] = "gateway_trading_engine"

    with pytest.raises(HTTPException) as mismatch:
        _bind_selection(db, service)

    assert mismatch.value.status_code == 409
    assert mismatch.value.detail["code"] == "desktop_agent_binding_engine_mismatch"
    assert db.executed_params == []
    assert db.commit_count == 0
    assert db.rollback_count == 1
    assert psc.bind_calls == []
    assert events == ["connection.create", "db.rollback"]


def test_binding_route_rejects_missing_inventory_and_preserves_existing_psc_binding(monkeypatch):
    existing = {
        "agent": {"agent_id": "existing-agent"},
        "installation": {"installation_id": "9" * 64},
        "account": {"account_ref": "8" * 64},
    }
    db, service, psc, events = _install_route_doubles(monkeypatch, existing_binding=existing)
    _create_connection(db, service)
    db.row = None

    with pytest.raises(HTTPException) as unavailable:
        _bind_selection(db, service)

    assert unavailable.value.status_code == 409
    assert unavailable.value.detail["code"] == "desktop_agent_inventory_unavailable"
    assert psc.existing_binding == existing
    assert psc.bind_calls == []
    assert db.commit_count == 0
    assert db.rollback_count == 1
    assert events == ["connection.create", "agent_inventory.select", "db.rollback"]
