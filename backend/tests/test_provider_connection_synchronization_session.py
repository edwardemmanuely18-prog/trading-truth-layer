from __future__ import annotations

from datetime import datetime


def _bare_service():
    # Bypass service construction: registration is process-local and must not
    # require provider engines, persistence, or a database connection.
    from app.services.provider_connections.service import ProviderConnectionsService

    service = ProviderConnectionsService.__new__(ProviderConnectionsService)
    service._synchronization_sessions = {}
    return service


def test_register_synchronization_session_records_active_workspace_context():
    service = _bare_service()
    categories = ["CATEGORY_ALPHA", "CATEGORY_BETA"]

    session = service._register_synchronization_session(
        connection_id=" connection-123 ",
        workspace_id=42,
        provider="ExampleBroker",
        synchronization_profile="institutional",
        evidence_categories=categories,
    )

    assert session["connection_id"] == " connection-123 "
    assert session["workspace_id"] == 42
    assert session["provider"] == "ExampleBroker"
    assert session["synchronization_profile"] == "institutional"
    assert session["evidence_categories"] == categories
    assert session["status"] == "running"
    assert datetime.fromisoformat(session["registered_at"])
    assert service._get_synchronization_session(" connection-123 ") is session

    # Registration owns a copy, not the caller's mutable list.
    categories.append("CATEGORY_GAMMA")
    assert session["evidence_categories"] == ["CATEGORY_ALPHA", "CATEGORY_BETA"]


def test_get_synchronization_session_returns_none_when_not_registered():
    service = _bare_service()

    assert service._get_synchronization_session("missing-connection") is None
