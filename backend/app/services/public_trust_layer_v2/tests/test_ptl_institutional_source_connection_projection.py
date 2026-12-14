from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.public_trust_layer_v2.institutional_source_projection import (
    safe_system_connection_projection,
)


def test_safe_system_connection_projection_returns_only_allowlisted_metadata():
    tested_at = datetime(2026, 10, 21, 8, 52, tzinfo=timezone.utc)
    discovered_at = datetime(2026, 10, 21, 8, 39, tzinfo=timezone.utc)
    connection = SimpleNamespace(
        system_name="Synthetic Identity Systems API",
        vendor_name="Synthetic provider",
        source_role="DILIGENCE",
        state="CAPABILITIES_DISCOVERED",
        environment="TEST",
        transport_type="HTTP_JSON_API",
        auth_mode="NONE",
        last_http_status=200,
        last_test_at=tested_at,
        last_discovery_at=discovered_at,
        # These values must never cross the PTL safe projection boundary.
        base_url="https://private.example.invalid",
        credential_reference="credential-ref-private",
        declared_fields_json=["private_field"],
        discovered_capabilities_json={"private": True},
        last_error_code="PRIVATE_ERROR_DETAIL",
    )

    projected = safe_system_connection_projection(
        connection,
        source_node_state="DECLARED",
    )

    assert projected == {
        "system_name": "Synthetic Identity Systems API",
        "vendor_name": "Synthetic provider",
        "source_role": "DILIGENCE",
        "state": "CAPABILITIES_DISCOVERED",
        "environment": "TEST",
        "transport_type": "HTTP_JSON_API",
        "auth_mode": "NONE",
        "source_node_state": "DECLARED",
        "last_http_status": 200,
        "last_test_at": "2026-10-21T08:52:00+00:00",
        "last_discovery_at": "2026-10-21T08:39:00+00:00",
    }
    assert "base_url" not in projected
    assert "credential_reference" not in projected
    assert "declared_fields_json" not in projected
    assert "discovered_capabilities_json" not in projected
    assert "last_error_code" not in projected


def test_safe_system_connection_projection_preserves_unknown_and_missing_states():
    connection = SimpleNamespace(
        system_name="System",
        vendor_name="Vendor",
        source_role=None,
        state=None,
        environment=None,
        transport_type=None,
        auth_mode=None,
        last_http_status=None,
        last_test_at=None,
        last_discovery_at=None,
    )

    projected = safe_system_connection_projection(connection)

    assert projected["source_role"] == "UNKNOWN"
    assert projected["state"] == "UNKNOWN"
    assert projected["environment"] == "UNKNOWN"
    assert projected["transport_type"] == "UNKNOWN"
    assert projected["auth_mode"] == "UNKNOWN"
    assert projected["source_node_state"] == "UNKNOWN"
    assert projected["last_http_status"] is None
    assert projected["last_test_at"] is None
    assert projected["last_discovery_at"] is None
