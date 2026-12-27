from __future__ import annotations

from app.services.provider_connections.models import DesktopConnectionCreateResponse
from app.services.provider_connections.service import _mt4_connection_bridge_endpoint


def test_mt4_bridge_endpoint_prefers_explicit_branded_origin_over_backend_origin(monkeypatch):
    monkeypatch.setenv("MT4_BRIDGE_PUBLIC_BASE_URL", "https://www.tradingtruthlayer.com")
    monkeypatch.setenv("PUBLIC_BACKEND_URL", "https://trading-truth-layer.onrender.com")
    monkeypatch.delenv("TTL_PUBLIC_API_BASE_URL", raising=False)
    monkeypatch.delenv("TTL_BASE_URL", raising=False)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)

    assert _mt4_connection_bridge_endpoint(
        workspace_id=7,
        connection_id="7:MetaTrader 4:MT4 Demo Primary",
    ) == "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt4-bridge"


def test_mt4_bridge_endpoint_prefers_frontend_domain_when_explicit_override_is_absent(monkeypatch):
    from app.services.provider_connections import service as provider_service

    monkeypatch.delenv("MT4_BRIDGE_PUBLIC_BASE_URL", raising=False)
    monkeypatch.setenv("PUBLIC_BACKEND_URL", "https://trading-truth-layer.onrender.com")
    monkeypatch.delenv("TTL_PUBLIC_API_BASE_URL", raising=False)
    monkeypatch.delenv("TTL_BASE_URL", raising=False)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    monkeypatch.setattr(provider_service.settings, "FRONTEND_BASE_URL", "https://www.tradingtruthlayer.com")

    assert _mt4_connection_bridge_endpoint(
        workspace_id=7,
        connection_id="7:MetaTrader 4:MT4 Demo Primary",
    ) == "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt4-bridge"


def test_create_response_exposes_public_mt4_endpoint_but_not_pairing_secret():
    response = DesktopConnectionCreateResponse(
        id="7:MetaTrader 4:MT4 Demo Primary",
        provider="MetaTrader 4",
        connection_name="MT4 Demo Primary",
        status="waiting_for_bridge",
        synchronization_profile="complete_verification",
        created_at="2026-12-27T00:00:00Z",
        bridge_required=True,
        bridge_pairing_state="pending",
        bridge_download_url="/api/workspaces/7/provider-connections/7%3AMetaTrader%204%3AMT4%20Demo%20Primary/bridge/download",
        bridge_endpoint="https://www.tradingtruthlayer.com/api/evidence-acquisition/mt4-bridge",
        bridge_pairing_token=None,
    )

    assert response.bridge_endpoint == "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt4-bridge"
    assert response.bridge_pairing_token is None
