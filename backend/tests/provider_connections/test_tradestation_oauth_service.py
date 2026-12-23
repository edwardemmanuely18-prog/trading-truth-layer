from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from cryptography.fernet import Fernet
import pytest

from app.services.provider_connections import service as service_module
from app.services.provider_connections.credential_references import resolve_connection_credentials
from app.services.provider_connections.models import ConnectionEnvironment, ProviderConnection
from app.services.provider_connections.persistence.memory import MemoryConnectionPersistence
from app.services.provider_connections.service import ProviderConnectionsService
from app.services.provider_connections.tradestation_oauth_authorization import TradeStationOAuthError


WORKSPACE_ID = 41
CONNECTION_ID = "ts-oauth-service-connection"
USER_ID = 7001
REDIRECT_URI = "https://ttl-preview.example/tradestation/oauth/callback"
SIGNING_SECRET = "test-tradestation-oauth-signing-key-which-is-long-enough"


def _service(monkeypatch):
    persistence = MemoryConnectionPersistence()
    persistence.save(
        ProviderConnection(
            id=CONNECTION_ID,
            workspace_id=WORKSPACE_ID,
            connection_name="TradeStation demo",
            provider="TradeStation",
            engine="desktop_trading_engine",
            environment=ConnectionEnvironment.DEMO,
            configuration={},
        )
    )
    service = ProviderConnectionsService(persistence=persistence)
    monkeypatch.setattr(service_module.settings, "TRADESTATION_PUBLIC_SAAS_APPROVED", True)
    monkeypatch.setattr(service, "_tradestation_application_credentials", lambda: ("ttl-client", "ttl-client-secret"))
    monkeypatch.setattr(service, "_tradestation_oauth_redirect_uri", lambda browser_origin=None: REDIRECT_URI)
    monkeypatch.setattr(service, "_tradestation_oauth_signing_secret", lambda: SIGNING_SECRET)
    monkeypatch.setattr(service_module, "ensure_provider_credential_override_encryption_ready", lambda: None)
    return service, persistence


def _state_from_start(result: dict) -> str:
    parsed = urlparse(result["authorization_url"])
    assert parsed.scheme == "https"
    assert parsed.netloc == "signin.tradestation.com"
    return parse_qs(parsed.query)["state"][0]


def test_start_authorization_binds_workspace_member_and_readonly_scopes(monkeypatch):
    service, persistence = _service(monkeypatch)

    result = service.begin_tradestation_oauth_authorization(
        workspace_id=WORKSPACE_ID,
        connection_id=CONNECTION_ID,
        user_id=USER_ID,
        browser_origin="https://ttl-preview.example",
    )

    query = parse_qs(urlparse(result["authorization_url"]).query)
    assert result["status"] == "PENDING"
    assert query["redirect_uri"] == [REDIRECT_URI]
    assert query["scope"] == ["openid offline_access ReadAccount MarketData"]
    assert "Trade" not in query["scope"][0].split()

    stored = persistence.get(CONNECTION_ID, workspace_id=WORKSPACE_ID).configuration
    pending = stored["tradestation_oauth_pending"]
    authorization = stored["tradestation_oauth_authorization"]
    assert pending["status"] == "PENDING"
    assert pending["initiated_by_user_id"] == USER_ID
    assert pending["workspace_id"] == WORKSPACE_ID
    assert pending["connection_id"] == CONNECTION_ID
    assert authorization["authorized_by_user_id"] == USER_ID
    assert authorization["status"] == "AUTHORIZATION_PENDING"

    with pytest.raises(PermissionError):
        service.begin_tradestation_oauth_authorization(
            workspace_id=WORKSPACE_ID,
            connection_id=CONNECTION_ID,
            user_id=USER_ID + 1,
            browser_origin="https://ttl-preview.example",
        )


def test_complete_authorization_consumes_state_once_and_encrypts_refresh_token(monkeypatch):
    service, persistence = _service(monkeypatch)
    monkeypatch.setenv("TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))

    started = service.begin_tradestation_oauth_authorization(
        workspace_id=WORKSPACE_ID,
        connection_id=CONNECTION_ID,
        user_id=USER_ID,
        browser_origin="https://ttl-preview.example",
    )
    state = _state_from_start(started)
    calls = []

    def exchange(**kwargs):
        calls.append(kwargs)
        return {
            "access_token": "short-lived-access-token",
            "refresh_token": "provider-issued-refresh-token",
            "expires_in": 1200,
            "scopes": ["openid", "offline_access", "ReadAccount", "MarketData"],
        }

    monkeypatch.setattr(service_module, "exchange_tradestation_authorization_code", exchange)

    completed = service.complete_tradestation_oauth_authorization(
        workspace_id=WORKSPACE_ID,
        connection_id=CONNECTION_ID,
        user_id=USER_ID,
        code="one-time-authorization-code",
        state=state,
    )

    assert completed["status"] == "ACCOUNT_SELECTION_REQUIRED"
    assert completed["scope"] == ["openid", "offline_access", "ReadAccount", "MarketData"]
    assert len(calls) == 1
    assert calls[0]["client_secret"] == "ttl-client-secret"
    assert calls[0]["redirect_uri"] == REDIRECT_URI

    configuration = persistence.get(CONNECTION_ID, workspace_id=WORKSPACE_ID).configuration
    assert "tradestation_oauth_pending" not in configuration
    assert configuration["tradestation_oauth_authorization"]["status"] == "ACCOUNT_SELECTION_REQUIRED"
    assert configuration["provider_credential_override_v1"]["algorithm"] == "fernet"
    assert "provider-issued-refresh-token" not in str(configuration)
    assert resolve_connection_credentials(configuration)["refresh_token"] == "provider-issued-refresh-token"

    with pytest.raises(TradeStationOAuthError) as replay:
        service.complete_tradestation_oauth_authorization(
            workspace_id=WORKSPACE_ID,
            connection_id=CONNECTION_ID,
            user_id=USER_ID,
            code="replayed-authorization-code",
            state=state,
        )
    assert replay.value.code == "oauth_state_replayed"
    assert len(calls) == 1
