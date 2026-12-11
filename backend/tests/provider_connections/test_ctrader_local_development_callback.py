from __future__ import annotations

import pytest

from app.services.provider_connections import service as service_module
from app.services.provider_connections.service import ProviderConnectionsService
from app.services.provider_connections.ctrader_oauth_authorization import CTraderOAuthAuthorizationError


@pytest.fixture
def service_instance():
    return object.__new__(ProviderConnectionsService)


def set_redirect(monkeypatch, *, environment: str, uri: str) -> None:
    monkeypatch.setattr(service_module.settings, "CTRADER_OAUTH_REDIRECT_URIS", None, raising=False)
    monkeypatch.setattr(service_module.settings, "APP_ENV", environment, raising=False)
    monkeypatch.setattr(service_module.settings, "ENVIRONMENT", None, raising=False)
    monkeypatch.setattr(service_module.settings, "CTRADER_OAUTH_REDIRECT_URI", uri, raising=False)


def test_development_allows_exact_localhost_http_callback(monkeypatch, service_instance) -> None:
    uri = "http://localhost:3001/ctrader/oauth/callback"
    set_redirect(monkeypatch, environment="development", uri=uri)
    assert service_instance._ctrader_oauth_redirect_uri() == uri


@pytest.mark.parametrize("host", ["127.0.0.1", "[::1]"])
def test_development_allows_loopback_http_callback(monkeypatch, service_instance, host: str) -> None:
    uri = f"http://{host}:3001/ctrader/oauth/callback"
    set_redirect(monkeypatch, environment="local", uri=uri)
    assert service_instance._ctrader_oauth_redirect_uri() == uri


def test_production_rejects_localhost_http_callback(monkeypatch, service_instance) -> None:
    set_redirect(monkeypatch, environment="production", uri="http://localhost:3001/ctrader/oauth/callback")
    with pytest.raises(CTraderOAuthAuthorizationError):
        service_instance._ctrader_oauth_redirect_uri()


def test_development_rejects_non_loopback_http_callback(monkeypatch, service_instance) -> None:
    set_redirect(monkeypatch, environment="development", uri="http://tradingtruthlayer.com/ctrader/oauth/callback")
    with pytest.raises(CTraderOAuthAuthorizationError):
        service_instance._ctrader_oauth_redirect_uri()


def test_development_rejects_wrong_callback_path(monkeypatch, service_instance) -> None:
    set_redirect(monkeypatch, environment="development", uri="http://localhost:3001/callback")
    with pytest.raises(CTraderOAuthAuthorizationError):
        service_instance._ctrader_oauth_redirect_uri()


def test_development_rejects_query_or_fragment_in_callback(monkeypatch, service_instance) -> None:
    set_redirect(monkeypatch, environment="development", uri="http://localhost:3001/ctrader/oauth/callback?next=/x")
    with pytest.raises(CTraderOAuthAuthorizationError):
        service_instance._ctrader_oauth_redirect_uri()


def test_production_accepts_registered_https_callback(monkeypatch, service_instance) -> None:
    uri = "https://tradingtruthlayer.com/ctrader/oauth/callback"
    set_redirect(monkeypatch, environment="production", uri=uri)
    assert service_instance._ctrader_oauth_redirect_uri() == uri
