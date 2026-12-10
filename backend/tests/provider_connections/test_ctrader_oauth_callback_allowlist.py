from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from app.services.provider_connections.ctrader_oauth_authorization import (
    CTraderOAuthAuthorizationError,
    build_ctrader_authorization_url,
    select_ctrader_redirect_uri,
    validate_ctrader_redirect_uri,
)


LOCAL_CALLBACK = "http://localhost:3001/ctrader/oauth/callback"
LOOPBACK_CALLBACK = "http://127.0.0.1:3001/ctrader/oauth/callback"
PRODUCTION_CALLBACK = "https://tradingtruthlayer.com/ctrader/oauth/callback"
WWW_CALLBACK = "https://www.tradingtruthlayer.com/ctrader/oauth/callback"


def _select(allowlist, origin, *, environment="development", fallback=PRODUCTION_CALLBACK):
    return select_ctrader_redirect_uri(
        redirect_uris=allowlist,
        fallback_redirect_uri=fallback,
        browser_origin=origin,
        environment=environment,
    )


def _error_code(callable_, code: str) -> None:
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        callable_()
    assert caught.value.code == code


def test_local_origin_selects_exact_loopback_callback():
    selected = _select(
        f"{LOCAL_CALLBACK},{PRODUCTION_CALLBACK}",
        "http://localhost:3001",
    )
    assert selected == LOCAL_CALLBACK


def test_ipv4_loopback_origin_selects_its_exact_callback():
    selected = _select(
        f"{LOCAL_CALLBACK},{LOOPBACK_CALLBACK},{PRODUCTION_CALLBACK}",
        "http://127.0.0.1:3001",
    )
    assert selected == LOOPBACK_CALLBACK


def test_production_ignores_loopback_http_entries_and_selects_https_callback():
    selected = _select(
        f"{LOCAL_CALLBACK},{LOOPBACK_CALLBACK},{PRODUCTION_CALLBACK},{WWW_CALLBACK}",
        "https://tradingtruthlayer.com",
        environment="production",
    )
    assert selected == PRODUCTION_CALLBACK


def test_origin_comparison_normalizes_host_case_and_default_https_port():
    selected = _select(
        "https://www.tradingtruthlayer.com/ctrader/oauth/callback",
        "HTTPS://WWW.TRADINGTRUTHLAYER.COM:443",
        environment="production",
    )
    assert selected == WWW_CALLBACK


def test_ipv6_loopback_http_is_allowed_only_in_local_development():
    callback = "http://[::1]:3001/ctrader/oauth/callback"
    assert validate_ctrader_redirect_uri(callback, environment="local") == ("http", "::1", 3001)
    assert validate_ctrader_redirect_uri(callback, environment="production") is None


def test_legacy_single_callback_fallback_remains_supported_without_origin():
    assert _select(None, None, environment="production") == PRODUCTION_CALLBACK


def test_origin_must_be_present_when_multiple_callbacks_are_configured():
    _error_code(
        lambda: _select(f"{LOCAL_CALLBACK},{PRODUCTION_CALLBACK}", None),
        "oauth_redirect_origin_required",
    )


def test_unknown_browser_origin_is_rejected():
    _error_code(
        lambda: _select(f"{LOCAL_CALLBACK},{PRODUCTION_CALLBACK}", "https://attacker.example"),
        "oauth_redirect_origin_not_allowed",
    )


def test_malformed_browser_origin_is_rejected():
    _error_code(
        lambda: _select(f"{LOCAL_CALLBACK},{PRODUCTION_CALLBACK}", "https://user@tradingtruthlayer.com"),
        "oauth_redirect_origin_invalid",
    )


def test_browser_origin_with_non_root_path_is_rejected():
    _error_code(
        lambda: _select(f"{LOCAL_CALLBACK},{PRODUCTION_CALLBACK}", "https://tradingtruthlayer.com/callback"),
        "oauth_redirect_origin_invalid",
    )


def test_duplicate_same_origin_entries_are_rejected_as_ambiguous():
    duplicate = "https://tradingtruthlayer.com:443/ctrader/oauth/callback"
    _error_code(
        lambda: _select(f"{PRODUCTION_CALLBACK},{duplicate}", "https://tradingtruthlayer.com"),
        "oauth_redirect_origin_ambiguous",
    )


@pytest.mark.parametrize(
    "callback",
    [
        "http://tradingtruthlayer.com/ctrader/oauth/callback",
        "http://example.com/ctrader/oauth/callback",
        "http://localhost/other-path",
        "https://user:password@tradingtruthlayer.com/ctrader/oauth/callback",
        "https://tradingtruthlayer.com/ctrader/oauth/callback?next=/x",
        "https://tradingtruthlayer.com/ctrader/oauth/callback#fragment",
        "https://tradingtruthlayer.com/other-path",
    ],
)
def test_ineligible_or_malformed_callback_is_rejected_in_development(callback: str):
    _error_code(
        lambda: validate_ctrader_redirect_uri(callback, environment="development"),
        "oauth_redirect_uri_invalid",
    )


def test_production_rejects_non_loopback_http_callback():
    _error_code(
        lambda: validate_ctrader_redirect_uri(
            "http://tradingtruthlayer.com/ctrader/oauth/callback",
            environment="production",
        ),
        "oauth_redirect_uri_invalid",
    )


def test_allowlist_empty_entry_is_rejected_instead_of_silently_ignored():
    _error_code(
        lambda: _select(f"{PRODUCTION_CALLBACK},", "https://tradingtruthlayer.com", environment="production"),
        "oauth_redirect_uri_invalid",
    )


def test_production_with_only_local_http_entries_has_no_eligible_callback():
    _error_code(
        lambda: _select(LOCAL_CALLBACK, "http://localhost:3001", environment="production"),
        "oauth_redirect_uri_invalid",
    )


def test_authorization_url_allows_loopback_http_only_when_service_explicitly_permits_it():
    with pytest.raises(CTraderOAuthAuthorizationError):
        build_ctrader_authorization_url(client_id="app", redirect_uri=LOCAL_CALLBACK, state="state")

    url = build_ctrader_authorization_url(
        client_id="app", redirect_uri=LOCAL_CALLBACK, state="state", allow_local_http=True
    )
    query = parse_qs(urlparse(url).query)
    assert query["redirect_uri"] == [LOCAL_CALLBACK]
    assert query["scope"] == ["accounts"]


def test_authorization_url_still_rejects_non_loopback_http_even_when_local_mode_enabled():
    _error_code(
        lambda: build_ctrader_authorization_url(
            client_id="app",
            redirect_uri="http://attacker.example/ctrader/oauth/callback",
            state="state",
            allow_local_http=True,
        ),
        "oauth_redirect_uri_invalid",
    )
