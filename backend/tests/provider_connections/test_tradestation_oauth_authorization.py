from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from app.services.provider_connections.tradestation_oauth_authorization import (
    AUTHORIZATION_ENDPOINT,
    DEFAULT_SCOPES,
    TradeStationOAuthError,
    build_authorization_url,
    create_signed_state,
    exchange_authorization_code,
    select_redirect_uri,
    validate_requested_scopes,
    verify_signed_state,
)


SIGNING_KEY = "test-state-signing-key-with-at-least-32-chars"


def test_signed_state_is_time_limited_and_verifiable():
    state = create_signed_state(signing_secret=SIGNING_KEY, now=1_000)
    claims = verify_signed_state(signing_secret=SIGNING_KEY, state=state, now=1_001)

    assert claims["iat"] == 1_000
    assert claims["exp"] == 1_600
    assert claims["nonce"]


def test_signed_state_rejects_tampering_and_expiry():
    state = create_signed_state(signing_secret=SIGNING_KEY, now=1_000)
    with pytest.raises(TradeStationOAuthError) as tampered:
        verify_signed_state(signing_secret=SIGNING_KEY, state=state + "x", now=1_001)
    assert tampered.value.code == "oauth_state_invalid"

    with pytest.raises(TradeStationOAuthError) as expired:
        verify_signed_state(signing_secret=SIGNING_KEY, state=state, now=1_600)
    assert expired.value.code == "oauth_state_expired"


def test_signed_state_requires_a_strong_server_signing_key():
    with pytest.raises(TradeStationOAuthError) as error:
        create_signed_state(signing_secret="short")
    assert error.value.code == "oauth_state_signing_unavailable"


def test_only_exact_read_only_scopes_are_accepted():
    assert validate_requested_scopes(DEFAULT_SCOPES) == DEFAULT_SCOPES
    assert validate_requested_scopes("openid profile offline_access ReadAccount MarketData") == (
        "openid", "profile", "offline_access", "ReadAccount", "MarketData"
    )

    for forbidden_scope in ("Trade", "TradeEquity", "TradeOptions", "AccountManagement", "readaccount"):
        with pytest.raises(TradeStationOAuthError) as forbidden:
            validate_requested_scopes(f"openid offline_access ReadAccount MarketData {forbidden_scope}")
        assert forbidden.value.code == "oauth_scope_not_readonly"

    with pytest.raises(TradeStationOAuthError) as missing:
        validate_requested_scopes("openid offline_access ReadAccount")
    assert missing.value.code == "oauth_read_scope_missing"


def test_redirect_uri_is_exact_origin_bound_and_uses_callback_path():
    selected = select_redirect_uri(
        redirect_uris="https://www.tradingtruthlayer.com/tradestation/oauth/callback,https://staging.tradingtruthlayer.com/tradestation/oauth/callback",
        fallback_redirect_uri=None,
        browser_origin="https://www.tradingtruthlayer.com",
        environment="production",
    )
    assert selected == "https://www.tradingtruthlayer.com/tradestation/oauth/callback"

    with pytest.raises(TradeStationOAuthError):
        select_redirect_uri(
            redirect_uris="https://www.tradingtruthlayer.com/tradestation/oauth/callback",
            fallback_redirect_uri=None,
            browser_origin="https://attacker.example",
            environment="production",
        )


def test_redirect_uri_rejects_http_in_production():
    with pytest.raises(TradeStationOAuthError):
        select_redirect_uri(
            redirect_uris="http://localhost:3001/tradestation/oauth/callback",
            fallback_redirect_uri=None,
            browser_origin="http://localhost:3001",
            environment="production",
        )


def test_authorization_url_requests_only_read_scopes_and_signed_state():
    state = create_signed_state(signing_secret=SIGNING_KEY, now=1_000)
    redirect_uri = "https://www.tradingtruthlayer.com/tradestation/oauth/callback"
    url = build_authorization_url(
        client_id="ttl-public-client",
        redirect_uri=redirect_uri,
        state=state,
    )
    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "signin.tradestation.com"
    assert parsed.path == "/authorize"
    assert url.startswith(AUTHORIZATION_ENDPOINT + "?")
    assert query["response_type"] == ["code"]
    assert query["redirect_uri"] == [redirect_uri]
    assert query["state"] == [state]
    assert "Trade" not in query["scope"][0].split()


def test_authorization_code_exchange_keeps_client_secret_server_side():
    class Response:
        ok = True
        status_code = 200

        @staticmethod
        def json():
            return {
                "access_token": "short-lived-access",
                "refresh_token": "rotating-refresh",
                "expires_in": 1200,
                "scope": "openid offline_access ReadAccount MarketData",
            }

    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    result = exchange_authorization_code(
        code="one-time-code",
        client_id="ttl-client",
        client_secret="server-secret",
        redirect_uri="https://www.tradingtruthlayer.com/tradestation/oauth/callback",
        http_post=fake_post,
    )

    assert result["access_token"] == "short-lived-access"
    assert result["refresh_token"] == "rotating-refresh"
    assert result["expires_in"] == 1200
    assert calls[0][1]["data"]["client_secret"] == "server-secret"
    assert calls[0][1]["timeout"] > 0


def test_authorization_code_exchange_rejects_a_grant_with_trade_scope():
    class Response:
        ok = True
        status_code = 200

        @staticmethod
        def json():
            return {
                "access_token": "access",
                "refresh_token": "refresh",
                "expires_in": 1200,
                "scope": "openid offline_access ReadAccount Trade",
            }

    with pytest.raises(TradeStationOAuthError) as error:
        exchange_authorization_code(
            code="one-time-code",
            client_id="ttl-client",
            client_secret="server-secret",
            redirect_uri="https://www.tradingtruthlayer.com/tradestation/oauth/callback",
            http_post=lambda *_args, **_kwargs: Response(),
        )
    assert error.value.code == "oauth_scope_not_readonly"


def test_authorization_code_exchange_uses_stored_requested_scopes_when_response_omits_scope():
    class Response:
        ok = True
        status_code = 200

        @staticmethod
        def json():
            return {
                "access_token": "access",
                "refresh_token": "refresh",
                "expires_in": 1200,
            }

    result = exchange_authorization_code(
        code="one-time-code",
        client_id="ttl-client",
        client_secret="server-secret",
        redirect_uri="https://www.tradingtruthlayer.com/tradestation/oauth/callback",
        expected_scopes="openid offline_access ReadAccount MarketData",
        http_post=lambda *_args, **_kwargs: Response(),
    )

    assert result["scopes"] == ["openid", "offline_access", "ReadAccount", "MarketData"]


def test_authorization_code_exchange_fails_closed_without_explicit_scopes():
    class Response:
        ok = True
        status_code = 200

        @staticmethod
        def json():
            return {
                "access_token": "access",
                "refresh_token": "refresh",
                "expires_in": 1200,
            }

    with pytest.raises(TradeStationOAuthError) as error:
        exchange_authorization_code(
            code="one-time-code",
            client_id="ttl-client",
            client_secret="server-secret",
            redirect_uri="https://www.tradingtruthlayer.com/tradestation/oauth/callback",
            http_post=lambda *_args, **_kwargs: Response(),
        )
    assert error.value.code == "oauth_read_scope_missing"
