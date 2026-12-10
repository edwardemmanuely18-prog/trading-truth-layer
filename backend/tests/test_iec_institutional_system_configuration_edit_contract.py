from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import institutional_evidence_connectivity as route
from app.services.institutional_evidence_connectivity.contracts.topology import SourceNode


WORKSPACE_ID = 1
PROFILE_ID = "institution:test-profile"
CONNECTION_ID = "iec-inst-api:test-connection"
SOURCE_NODE_ID = "iec-source:test-node"
PSC_ID = "psc:test-source"


def _existing_row():
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        workspace_id=WORKSPACE_ID,
        institutional_profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        source_node_id=SOURCE_NODE_ID,
        psc_id=PSC_ID,
        system_key="mcc-local-key",
        system_name="Meridian Crown API",
        vendor_name="Meridian Crown (Synthetic)",
        source_role="TRADING",
        environment="TEST",
        transport_type="HTTPS_JSON_API",
        base_url="https://api.example.test",
        health_path="/health",
        capabilities_path="/.well-known/ttl-capabilities",
        acquisition_path="/api/v1/ttl/acquire",
        auth_mode="NONE",
        credential_reference=None,
        expected_schema_version=None,
        discovered_capabilities_json={"system_id": "stale-api", "scope_catalog": {}},
        state="CAPABILITIES_DISCOVERED",
        last_test_at=now,
        last_discovery_at=now,
        last_http_status=200,
        last_error_code=None,
    )


def _install_route_fakes(monkeypatch, row):
    node = SourceNode(
        source_node_id=SOURCE_NODE_ID,
        workspace_id=WORKSPACE_ID,
        institutional_profile_id=PROFILE_ID,
        psc_id=PSC_ID,
        source_label="Meridian Crown API",
        source_category="INSTITUTIONAL_TRADING",
        connection_id=CONNECTION_ID,
        metadata={"transport_type": row.transport_type},
    )
    persisted = {}
    events = []
    nodes_written = []

    monkeypatch.setattr(route, "_authorized_and_release", lambda *a, **k: None)
    monkeypatch.setattr(route, "_profile_or_404", lambda *a, **k: object())
    monkeypatch.setattr(route, "_institutional_system_model_or_404", lambda *a, **k: row)
    monkeypatch.setattr(route, "normalize_base_url", lambda value: value.rstrip("/"))
    monkeypatch.setattr(route, "validate_relative_path", lambda value, **kwargs: value)
    monkeypatch.setattr(route, "_is_local_ui_test_http_payload", lambda *a, **k: False)
    monkeypatch.setattr(route.topology_repository, "get_node", lambda *a, **k: node)
    monkeypatch.setattr(route.topology_repository, "put_node", lambda value: nodes_written.append(value))
    monkeypatch.setattr(route, "_record_event", lambda **kwargs: events.append(kwargs))

    def update_configuration(workspace_id, profile_id, connection_id, *, values, updated_at=None):
        persisted["values"] = dict(values)
        persisted["updated_at"] = updated_at
        result = {
            "system_connection_id": CONNECTION_ID,
            "system_key": row.system_key,
            "system_name": row.system_name,
            "source_node_id": row.source_node_id,
            "psc_id": row.psc_id,
            "base_url": values["base_url"],
            "health_path": values["health_path"],
            "capabilities_path": values["capabilities_path"],
            "acquisition_path": values["acquisition_path"],
            "auth_mode": values["auth_mode"],
            "has_credential_reference": bool(values["credential_reference"]),
            "expected_schema_version": values["expected_schema_version"],
            "state": "DECLARED",
            "discovered_capabilities": {},
            "last_test_at": None,
            "last_discovery_at": None,
            "last_http_status": None,
            "last_error_code": None,
        }
        return result

    monkeypatch.setattr(route.institutional_system_repository, "update_configuration", update_configuration)
    monkeypatch.setattr(
        route.institutional_system_repository,
        "get",
        lambda *a, **k: {"system_connection_id": CONNECTION_ID, "system_key": row.system_key},
    )
    return persisted, events, nodes_written


def test_configuration_edit_preserves_identity_and_invalidates_prior_discovery(monkeypatch):
    row = _existing_row()
    persisted, events, nodes_written = _install_route_fakes(monkeypatch, row)
    request = route.InstitutionalSystemConfigurationUpdate(
        base_url="https://api.example.test",
        health_path="/health",
        capabilities_path="/api/v1/systems/meridian-crown-trading-api/capabilities",
        acquisition_path="/api/v1/systems/meridian-crown-trading-api/acquisitions",
        auth_mode="NONE",
        expected_schema_version="mcc-trading-v1",
        retain_schema_pin=True,
    )

    response = route.update_institutional_system_configuration(
        workspace_id=WORKSPACE_ID,
        profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        request=request,
        http_request=None,
        db=None,
        current_user=SimpleNamespace(id="operator-1"),
    )

    assert response["configuration_changed"] is True
    assert response["capabilities_invalidated"] is True
    assert response["required_next_steps"] == ["TEST_CONNECTION", "DISCOVER_CAPABILITIES"]
    assert response["system"]["discovered_capabilities"] == {}
    assert persisted["values"]["capabilities_path"] == "/api/v1/systems/meridian-crown-trading-api/capabilities"
    assert persisted["values"]["expected_schema_version"] == "mcc-trading-v1"
    assert "system_key" not in persisted["values"]
    assert "psc_id" not in persisted["values"]
    assert nodes_written[0].source_node_id == SOURCE_NODE_ID
    assert nodes_written[0].psc_id == PSC_ID
    assert events[0]["event_type"] == "INSTITUTIONAL_SYSTEM_CONFIGURATION_UPDATED"
    assert events[0]["after_state"]["capability_snapshot_invalidated"] is True
    assert events[0]["after_state"]["evidence_acquired"] is False
    assert "credential_reference" not in events[0]["after_state"]


def test_configuration_edit_rejects_http_https_scheme_change(monkeypatch):
    row = _existing_row()
    persisted, _, _ = _install_route_fakes(monkeypatch, row)
    request = route.InstitutionalSystemConfigurationUpdate(base_url="http://127.0.0.1:8878")

    with pytest.raises(HTTPException) as raised:
        route.update_institutional_system_configuration(
            workspace_id=WORKSPACE_ID,
            profile_id=PROFILE_ID,
            system_connection_id=CONNECTION_ID,
            request=request,
            http_request=None,
            db=None,
            current_user=SimpleNamespace(id="operator-1"),
        )

    assert raised.value.status_code == 422
    assert "Changing an existing connection between HTTP and HTTPS" in str(raised.value.detail)
    assert "values" not in persisted


def test_configuration_edit_requires_reference_when_enabling_bearer(monkeypatch):
    row = _existing_row()
    persisted, _, _ = _install_route_fakes(monkeypatch, row)
    request = route.InstitutionalSystemConfigurationUpdate(auth_mode="BEARER_ENV_REF")

    with pytest.raises(HTTPException) as raised:
        route.update_institutional_system_configuration(
            workspace_id=WORKSPACE_ID,
            profile_id=PROFILE_ID,
            system_connection_id=CONNECTION_ID,
            request=request,
            http_request=None,
            db=None,
            current_user=SimpleNamespace(id="operator-1"),
        )

    assert raised.value.status_code == 422
    assert "requires an existing server-side credential reference" in str(raised.value.detail)
    assert "values" not in persisted


def test_edit_payload_cannot_change_source_identity_or_role():
    with pytest.raises(Exception):
        route.InstitutionalSystemConfigurationUpdate(system_key="different-key")
    with pytest.raises(Exception):
        route.InstitutionalSystemConfigurationUpdate(source_role="RISK")

def test_configuration_edit_clears_stale_schema_pin_by_default_when_capability_path_changes(monkeypatch):
    row = _existing_row()
    row.expected_schema_version = "ttl-iec-wave16-v1"
    persisted, events, _ = _install_route_fakes(monkeypatch, row)
    request = route.InstitutionalSystemConfigurationUpdate(
        capabilities_path="/api/v1/systems/meridian-crown-trading-api/capabilities",
        # Simulate an old client resubmitting the unchanged pin from the prior path.
        expected_schema_version="ttl-iec-wave16-v1",
        retain_schema_pin=False,
    )

    response = route.update_institutional_system_configuration(
        workspace_id=WORKSPACE_ID,
        profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        request=request,
        http_request=None,
        db=None,
        current_user=SimpleNamespace(id="operator-1"),
    )

    assert response["configuration_changed"] is True
    assert persisted["values"]["expected_schema_version"] is None
    assert response["system"]["state"] == "DECLARED"
    assert events[0]["after_state"]["schema_pin_policy"] == "AUTO_DETECT_ON_NEXT_DISCOVERY"
    assert events[0]["after_state"]["capability_snapshot_invalidated"] is True


def test_configuration_edit_retains_only_explicitly_requested_schema_pin(monkeypatch):
    row = _existing_row()
    row.expected_schema_version = "ttl-iec-wave16-v1"
    persisted, events, _ = _install_route_fakes(monkeypatch, row)
    request = route.InstitutionalSystemConfigurationUpdate(
        capabilities_path="/api/v1/systems/meridian-crown-trading-api/capabilities",
        expected_schema_version="mcc-trading-v1",
        retain_schema_pin=True,
    )

    route.update_institutional_system_configuration(
        workspace_id=WORKSPACE_ID,
        profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        request=request,
        http_request=None,
        db=None,
        current_user=SimpleNamespace(id="operator-1"),
    )

    assert persisted["values"]["expected_schema_version"] == "mcc-trading-v1"
    assert events[0]["after_state"]["schema_pin_policy"] == "MANUAL_PIN"

