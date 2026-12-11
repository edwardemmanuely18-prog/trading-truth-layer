from __future__ import annotations

import base64

from urllib.parse import parse_qs, urlparse
from datetime import datetime, timedelta, timezone

import pytest

from app.services.provider_connections.ctrader_oauth_authorization import (
    CTraderOAuthAuthorizationError,
    build_ctrader_authorization_url,
    create_signed_oauth_state,
    exchange_ctrader_authorization_code,
    normalize_authorized_accounts,
    oauth_state_digest,
    oauth_state_cookie_name,
    verify_signed_oauth_state,
)


SIGNING_SECRET = "test-only-signing-secret-that-is-at-least-32-bytes-long"


def _state(**overrides):
    values = {
        "signing_secret": SIGNING_SECRET,
        "now": 1_800_000_000,
    }
    values.update(overrides)
    return create_signed_oauth_state(**values)


def test_signed_state_is_opaque_short_lived_and_contains_no_tenant_identifiers():
    state = _state()
    claims = verify_signed_oauth_state(signing_secret=SIGNING_SECRET, state=state, now=1_800_000_010)
    assert claims["exp"] - claims["iat"] == 600
    assert claims["nonce"]
    assert not {"workspace_id", "connection_id", "user_id"}.intersection(claims)
    assert len(oauth_state_digest(state)) == 64


def test_state_signature_tampering_is_rejected():
    state = _state()
    encoded, signature = state.split(".", 1)
    replacement = "A" if signature[0] != "A" else "B"
    tampered = f"{encoded}.{replacement}{signature[1:]}"
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        verify_signed_oauth_state(signing_secret=SIGNING_SECRET, state=tampered, now=1_800_000_010)
    assert caught.value.code == "oauth_state_invalid"


def test_noncanonical_signature_base64url_alias_is_rejected():
    state = _state()
    encoded, signature = state.split(".", 1)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    final_index = alphabet.index(signature[-1])

    # A 32-byte SHA-256 signature has two unused low bits in its final
    # Base64url character. Flip one unused bit: ordinary decoding produces
    # identical bytes, but the textual representation is non-canonical.
    assert len(signature) % 4 == 3
    assert final_index & 0b11 == 0
    alias_signature = signature[:-1] + alphabet[final_index | 0b01]
    assert base64.urlsafe_b64decode(signature + "=") == base64.urlsafe_b64decode(alias_signature + "=")

    tampered = f"{encoded}.{alias_signature}"
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        verify_signed_oauth_state(signing_secret=SIGNING_SECRET, state=tampered, now=1_800_000_010)
    assert caught.value.code == "oauth_state_invalid"


def test_state_expiry_is_rejected():
    state = _state()
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        verify_signed_oauth_state(signing_secret=SIGNING_SECRET, state=state, now=1_800_000_601)
    assert caught.value.code == "oauth_state_expired"


def test_state_requires_strong_signing_secret():
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        create_signed_oauth_state(signing_secret="short", now=1)
    assert caught.value.code == "oauth_state_signing_unavailable"


def test_authorization_url_requests_accounts_only_and_carries_callback_state():
    state = _state()
    url = build_ctrader_authorization_url(
        client_id="application-123",
        redirect_uri="https://tradingtruthlayer.com/ctrader/oauth/callback",
        state=state,
    )
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "id.ctrader.com"
    assert query["client_id"] == ["application-123"]
    assert query["scope"] == ["accounts"]
    assert query["product"] == ["web"]
    assert query["redirect_uri"] == ["https://tradingtruthlayer.com/ctrader/oauth/callback"]
    assert query["state"] == [state]


def test_authorization_url_rejects_non_https_redirect():
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        build_ctrader_authorization_url(client_id="app", redirect_uri="http://localhost/callback", state="s")
    assert caught.value.code == "oauth_redirect_uri_invalid"


class _Response:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError("provider failure")

    def json(self):
        return self.payload


def test_authorization_code_exchange_sends_required_values_to_server_side_token_endpoint():
    observed = {}

    def fake_get(url, *, params, timeout):
        observed["url"] = url
        observed["params"] = dict(params)
        observed["timeout"] = timeout
        return _Response({
            "accessToken": "access-secret",
            "refreshToken": "refresh-secret",
            "expiresIn": 2628000,
            "errorCode": None,
        })

    result = exchange_ctrader_authorization_code(
        code="one-time-code",
        client_id="app-id",
        client_secret="app-secret",
        redirect_uri="https://tradingtruthlayer.com/ctrader/oauth/callback",
        http_get=fake_get,
    )
    assert observed["url"] == "https://openapi.ctrader.com/apps/token"
    assert observed["params"] == {
        "grant_type": "authorization_code",
        "code": "one-time-code",
        "redirect_uri": "https://tradingtruthlayer.com/ctrader/oauth/callback",
        "client_id": "app-id",
        "client_secret": "app-secret",
    }
    assert result == {
        "access_token": "access-secret",
        "refresh_token": "refresh-secret",
        "expires_in": 2628000,
        "scope": "accounts",
    }


def test_token_exchange_rejects_incomplete_token_pair():
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        exchange_ctrader_authorization_code(
            code="code",
            client_id="app",
            client_secret="secret",
            redirect_uri="https://example.com/callback",
            http_get=lambda *_args, **_kwargs: _Response({"accessToken": "only-access", "expiresIn": 120}),
        )
    assert caught.value.code == "oauth_exchange_incomplete"


def test_token_exchange_never_returns_provider_error_description():
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        exchange_ctrader_authorization_code(
            code="code",
            client_id="app",
            client_secret="secret",
            redirect_uri="https://example.com/callback",
            http_get=lambda *_args, **_kwargs: _Response({"errorCode": "invalid_grant", "description": "raw private response"}),
        )
    assert caught.value.code == "oauth_code_expired"
    assert "raw private response" not in str(caught.value)


def test_authorized_account_normalization_enforces_environment_and_deduplicates():
    rows = normalize_authorized_accounts([
        {"ctidTraderAccountId": 1001, "isLive": False, "traderLogin": 90001, "brokerTitleShort": "Demo Broker"},
        {"account_id": "1001", "is_live": False},
        {"ctidTraderAccountId": 2002, "isLive": True, "traderLogin": 90002},
        {"ctidTraderAccountId": 3003, "isLive": None},
        {"traderLogin": 90004},
    ], environment="demo")
    assert len(rows) == 3
    assert rows[0]["account_id"] == "1001"
    assert rows[0]["eligible"] is True
    assert rows[1]["eligible"] is False
    assert rows[2]["eligible"] is False
    assert "access_token" not in rows[0]
    assert "refresh_token" not in rows[0]


def test_account_environment_is_strictly_demo_or_live():
    rows = normalize_authorized_accounts([
        {"account_id": "11", "is_live": False},
        {"account_id": "12", "is_live": True},
    ], environment="live")
    assert [row["eligible"] for row in rows] == [False, True]


def test_state_cookie_name_is_deterministic_and_connection_scoped():
    first = oauth_state_cookie_name("17:cTrader:Demo")
    same = oauth_state_cookie_name("17:cTrader:Demo")
    other = oauth_state_cookie_name("18:cTrader:Demo")
    assert first == same
    assert first != other
    assert first.startswith("ttl_ctrader_oauth_state_")

# Service-level contract tests run in the complete TTL backend repository. The
# isolated package-authoring environment intentionally lacks the wider desktop
# engine; the user's integrated repository supplies those service dependencies.
from threading import RLock
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse


class _WorkspacePersistence:
    def __init__(self, connection):
        self.connection = connection
        self.lock = RLock()

    def workspace_connections(self, workspace_id):
        if int(self.connection.workspace_id) != int(workspace_id):
            return []
        return [self.connection]

    def transform_configuration_for_workspace(self, *, workspace_id, connection_id, transform):
        with self.lock:
            if int(self.connection.workspace_id) != int(workspace_id) or str(self.connection.id) != str(connection_id):
                raise KeyError("Provider connection was not found in the requested workspace.")
            current = dict(self.connection.configuration or {})
            updated, result = transform(dict(current))
            self.connection.configuration = dict(updated)
            return self.connection, result

    def update(self, connection):
        self.connection = connection


def _service_fixture(monkeypatch, *, configuration=None, environment="demo", owner=None):
    from cryptography.fernet import Fernet
    from app.services.provider_connections import service as service_module
    from app.services.provider_connections.service import ProviderConnectionsService

    connection = SimpleNamespace(
        id="17:cTrader:Research Demo",
        workspace_id=17,
        provider="cTrader",
        engine="desktop_trading_engine",
        environment=SimpleNamespace(value=environment),
        configuration=dict(configuration or {}),
        status=None,
        health=None,
        connected=False,
        verified=False,
        updated_at=None,
    )
    persistence = _WorkspacePersistence(connection)
    service = object.__new__(ProviderConnectionsService)
    service.persistence = persistence
    service.registry = SimpleNamespace(exists=lambda _connection_id: True, unregister=lambda _connection_id: None)
    service._load_workspace_connections = lambda _workspace_id, connect=False: None
    encryption_key = Fernet.generate_key().decode("ascii")
    service._ctrader_token_encryption_key = lambda: encryption_key
    service._ctrader_application_credentials = lambda: ("ttl-app-id", "ttl-app-secret")
    service._ctrader_oauth_signing_secret = lambda: "test-oauth-state-signing-secret-48-characters-long"
    monkeypatch.setattr(service_module.settings, "CTRADER_OAUTH_REDIRECT_URIS", None, raising=False)
    monkeypatch.setattr(service_module.settings, "CTRADER_OAUTH_REDIRECT_URI", "https://ttl.example/ctrader/oauth/callback")
    return service_module, service, persistence, connection, encryption_key


def _state_from_authorization_url(result):
    return parse_qs(urlparse(result["authorization_url"]).query)["state"][0]


def test_service_start_binds_pending_state_to_workspace_connection_and_user(monkeypatch):
    _module, service, persistence, _connection, key = _service_fixture(monkeypatch)
    result = service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    state = _state_from_authorization_url(result)
    claims = verify_signed_oauth_state(
        signing_secret=service._ctrader_oauth_signing_secret(), state=state
    )
    pending = persistence.connection.configuration["ctrader_oauth_pending"]
    assert claims["nonce"]
    assert not {"workspace_id", "connection_id", "user_id"}.intersection(claims)
    assert pending["workspace_id"] == 17
    assert pending["connection_id"] == persistence.connection.id
    assert pending["initiated_by_user_id"] == 501
    assert persistence.connection.configuration["ctrader_oauth_authorization"]["authorized_by_user_id"] == 501
    assert pending["state_hash"] == oauth_state_digest(state)
    assert state not in repr(pending)
    assert "Research Demo" not in state
    assert '"workspace_id"' not in state
    assert key not in repr(pending)


def test_service_same_member_can_restart_and_supersede_pending_oauth(monkeypatch):
    _module, service, persistence, _connection, _key = _service_fixture(monkeypatch)
    first = service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    second = service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    first_state = _state_from_authorization_url(first)
    second_state = _state_from_authorization_url(second)
    assert first_state != second_state
    assert persistence.connection.configuration["ctrader_oauth_pending"]["state_hash"] == oauth_state_digest(second_state)


def test_service_prevents_another_member_from_superseding_pending_oauth(monkeypatch):
    _module, service, _persistence, _connection, _key = _service_fixture(monkeypatch)
    service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    with pytest.raises(PermissionError):
        service.begin_ctrader_oauth_authorization(
            workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=777
        )


def test_service_prevents_another_member_from_replacing_connection_owner(monkeypatch):
    _module, service, _persistence, _connection, _key = _service_fixture(
        monkeypatch,
        configuration={"ctrader_oauth_authorization": {"status": "ACTIVE", "authorized_by_user_id": 501}},
    )
    with pytest.raises(PermissionError):
        service.begin_ctrader_oauth_authorization(
            workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=777
        )


def test_service_callback_exchanges_code_and_stores_only_encrypted_customer_tokens(monkeypatch):
    from app.services.provider_connections import service as service_module

    _module, service, persistence, _connection, _key = _service_fixture(monkeypatch)
    started = service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    state = _state_from_authorization_url(started)
    observed = {}

    def fake_exchange(**kwargs):
        observed.update(kwargs)
        return {
            "access_token": "access-token-customer-501",
            "refresh_token": "refresh-token-customer-501",
            "expires_in": 2628000,
            "scope": "accounts",
        }

    monkeypatch.setattr(service_module, "exchange_ctrader_authorization_code", fake_exchange)
    result = service.complete_ctrader_oauth_authorization(
        workspace_id=17,
        connection_id="17:cTrader:Research Demo",
        user_id=501,
        code="short-lived-code",
        state=state,
    )
    config = persistence.connection.configuration
    assert result["status"] == "ACCOUNT_SELECTION_REQUIRED"
    assert observed["code"] == "short-lived-code"
    assert observed["redirect_uri"] == "https://ttl.example/ctrader/oauth/callback"
    assert "ctrader_oauth_pending" not in config
    assert config["ctrader_oauth_authorization"]["authorized_by_user_id"] == 501
    assert config["ctrader_oauth"]["ciphertext"]
    assert "access-token-customer-501" not in repr(config)
    assert "refresh-token-customer-501" not in repr(config)


def test_service_failed_authorization_keeps_original_owner(monkeypatch):
    from app.services.provider_connections import service as service_module

    _module, service, persistence, _connection, _key = _service_fixture(monkeypatch)
    started = service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    state = _state_from_authorization_url(started)

    def fail_exchange(**_kwargs):
        raise CTraderOAuthAuthorizationError("oauth_exchange_rejected", "authorization rejected")

    monkeypatch.setattr(service_module, "exchange_ctrader_authorization_code", fail_exchange)
    with pytest.raises(CTraderOAuthAuthorizationError):
        service.complete_ctrader_oauth_authorization(
            workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501, code="code", state=state
        )
    auth = persistence.connection.configuration["ctrader_oauth_authorization"]
    assert auth["status"] == "REAUTHORIZATION_REQUIRED"
    assert auth["authorized_by_user_id"] == 501
    with pytest.raises(PermissionError):
        service.begin_ctrader_oauth_authorization(
            workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=777
        )


def test_service_callback_rejects_cross_user_state_before_exchange(monkeypatch):
    from app.services.provider_connections import service as service_module

    _module, service, _persistence, _connection, _key = _service_fixture(monkeypatch)
    started = service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    state = _state_from_authorization_url(started)
    called = {"exchange": False}
    monkeypatch.setattr(
        service_module,
        "exchange_ctrader_authorization_code",
        lambda **_kwargs: called.__setitem__("exchange", True),
    )
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        service.complete_ctrader_oauth_authorization(
            workspace_id=17,
            connection_id="17:cTrader:Research Demo",
            user_id=777,
            code="code",
            state=state,
        )
    assert caught.value.code == "oauth_state_replayed"
    assert called["exchange"] is False


def test_service_callback_rejects_cross_workspace_connection_before_exchange(monkeypatch):
    from app.services.provider_connections import service as service_module

    _module, service, _persistence, _connection, _key = _service_fixture(monkeypatch)
    started = service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    state = _state_from_authorization_url(started)
    called = {"exchange": False}
    monkeypatch.setattr(
        service_module,
        "exchange_ctrader_authorization_code",
        lambda **_kwargs: called.__setitem__("exchange", True),
    )
    with pytest.raises(KeyError):
        service.complete_ctrader_oauth_authorization(
            workspace_id=18,
            connection_id="17:cTrader:Research Demo",
            user_id=501,
            code="code",
            state=state,
        )
    assert called["exchange"] is False


def test_service_callback_state_is_one_time_and_cannot_be_replayed(monkeypatch):
    from app.services.provider_connections import service as service_module

    _module, service, _persistence, _connection, _key = _service_fixture(monkeypatch)
    started = service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    state = _state_from_authorization_url(started)
    monkeypatch.setattr(
        service_module,
        "exchange_ctrader_authorization_code",
        lambda **_kwargs: {
            "access_token": "one-access",
            "refresh_token": "one-refresh",
            "expires_in": 2628000,
            "scope": "accounts",
        },
    )
    service.complete_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501, code="code", state=state
    )
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        service.complete_ctrader_oauth_authorization(
            workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501, code="replay", state=state
        )
    assert caught.value.code == "oauth_state_replayed"


def test_service_account_discovery_is_restricted_to_authorizing_member(monkeypatch):
    _module, service, _persistence, connection, _key = _service_fixture(
        monkeypatch,
        configuration={
            "ctrader_oauth": {"version": 1, "status": "ACTIVE", "ciphertext": "encrypted"},
            "ctrader_oauth_authorization": {
                "status": "ACCOUNT_SELECTION_REQUIRED",
                "authorized_by_user_id": 501,
                "scope": "accounts",
            },
        },
    )
    with pytest.raises(PermissionError):
        service.list_ctrader_authorized_accounts(
            workspace_id=17, connection_id=connection.id, user_id=777
        )


def test_service_account_selection_binds_only_an_authorized_environment_matching_ctid(monkeypatch):
    from app.services.provider_connections import service as service_module

    _module, service, persistence, connection, _key = _service_fixture(
        monkeypatch,
        configuration={
            "ctrader_oauth": {"version": 1, "status": "ACTIVE", "ciphertext": "encrypted"},
            "ctrader_oauth_authorization": {
                "status": "ACCOUNT_SELECTION_REQUIRED",
                "authorized_by_user_id": 501,
                "scope": "accounts",
            },
        },
    )
    accounts = [
        {"account_id": "1001001", "ctid_trader_account_id": "1001001", "environment": "demo", "eligible": True, "trader_login": "998877", "broker_title_short": "Demo Broker"},
        {"account_id": "2002002", "ctid_trader_account_id": "2002002", "environment": "live", "eligible": False, "trader_login": "887766", "broker_title_short": "Live Broker"},
    ]
    service.list_ctrader_authorized_accounts = lambda **_kwargs: accounts
    result = service.select_ctrader_authorized_account(
        workspace_id=17, connection_id=connection.id, user_id=501, account_id="1001001"
    )
    config = persistence.connection.configuration
    assert result["account_id"] == "1001001"
    assert config["ctrader_account"]["ctid_trader_account_id"] == "1001001"
    assert config["ctrader_account"]["selected_by_user_id"] == 501
    assert config["ctrader_oauth_authorization"]["status"] == "ACTIVE"
    assert config["ctrader_oauth"]["ciphertext"] == "encrypted"


def test_service_account_selection_rejects_ungranted_and_wrong_environment_accounts(monkeypatch):
    _module, service, _persistence, connection, _key = _service_fixture(
        monkeypatch,
        configuration={
            "ctrader_oauth": {"version": 1, "status": "ACTIVE", "ciphertext": "encrypted"},
            "ctrader_oauth_authorization": {"status": "ACCOUNT_SELECTION_REQUIRED", "authorized_by_user_id": 501},
        },
    )
    service.list_ctrader_authorized_accounts = lambda **_kwargs: [
        {"account_id": "1001001", "environment": "demo", "eligible": True},
        {"account_id": "2002002", "environment": "live", "eligible": False},
    ]
    with pytest.raises(CTraderOAuthAuthorizationError) as ungranted:
        service.select_ctrader_authorized_account(
            workspace_id=17, connection_id=connection.id, user_id=501, account_id="9999999"
        )
    assert ungranted.value.code == "oauth_account_not_granted"
    with pytest.raises(CTraderOAuthAuthorizationError) as mismatch:
        service.select_ctrader_authorized_account(
            workspace_id=17, connection_id=connection.id, user_id=501, account_id="2002002"
        )
    assert mismatch.value.code == "oauth_account_environment_mismatch"


def test_service_workspace_lookup_cannot_cross_workspace(monkeypatch):
    _module, service, _persistence, _connection, _key = _service_fixture(monkeypatch)
    with pytest.raises(KeyError):
        service.begin_ctrader_oauth_authorization(
            workspace_id=18, connection_id="17:cTrader:Research Demo", user_id=501
        )


def test_service_reads_c_trader_application_credentials_from_typed_settings(monkeypatch):
    from pydantic import SecretStr
    from app.services.provider_connections.service import ProviderConnectionsService
    from app.services.provider_connections import service as service_module

    monkeypatch.setattr(service_module.settings, "CTRADER_CLIENT_ID", "typed-app-id")
    monkeypatch.setattr(service_module.settings, "CTRADER_CLIENT_SECRET", SecretStr("typed-app-secret"))
    monkeypatch.setattr(service_module.os, "getenv", lambda _name: None)
    assert ProviderConnectionsService._ctrader_application_credentials() == (
        "typed-app-id", "typed-app-secret"
    )



def test_service_refuses_token_use_while_initial_authorization_is_pending(monkeypatch):
    from types import SimpleNamespace
    from app.services.provider_connections import service as service_module
    from app.services.provider_connections.service import ProviderConnectionsService

    service = object.__new__(ProviderConnectionsService)
    connection = SimpleNamespace(
        provider="cTrader", workspace_id=17, id="17:cTrader:Research Demo",
        configuration={"ctrader_oauth_authorization": {"status": "AUTHORIZATION_PENDING"}},
    )
    with pytest.raises(service_module.CTraderReauthorizationRequired):
        ProviderConnectionsService._ensure_ctrader_oauth_fresh(service, connection)


def test_service_active_connection_remains_active_while_owner_reauthorizes(monkeypatch):
    _module, service, persistence, _connection, _key = _service_fixture(
        monkeypatch,
        configuration={
            "ctrader_oauth": {"version": 1, "status": "ACTIVE", "ciphertext": "existing-ciphertext"},
            "ctrader_account": {"ctid_trader_account_id": "1001001"},
            "ctrader_oauth_authorization": {"status": "ACTIVE", "authorized_by_user_id": 501},
        },
    )
    service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    assert persistence.connection.configuration["ctrader_oauth_authorization"]["status"] == "ACTIVE"
    assert persistence.connection.configuration["ctrader_oauth_pending"]["status"] == "PENDING"


def test_service_creator_is_owner_before_first_oauth_authorization(monkeypatch):
    _module, service, _persistence, _connection, _key = _service_fixture(
        monkeypatch,
        configuration={"ctrader_oauth_authorization": {
            "status": "NOT_AUTHORIZED",
            "connection_created_by_user_id": 501,
            "authorized_by_user_id": 501,
        }},
    )
    with pytest.raises(PermissionError):
        service.begin_ctrader_oauth_authorization(
            workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=777
        )


def test_service_superseded_callback_cannot_overwrite_newer_pending_authorization(monkeypatch):
    from app.services.provider_connections import service as service_module

    _module, service, persistence, _connection, _key = _service_fixture(monkeypatch)
    started = service.begin_ctrader_oauth_authorization(
        workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501
    )
    state = _state_from_authorization_url(started)

    def exchange_and_supersede(**_kwargs):
        # Simulate a newer pending state appearing between code exchange and
        # token persistence. The old callback must not write its pair or clear
        # the new pending authorization.
        persistence.connection.configuration["ctrader_oauth_pending"] = {
            "status": "PENDING",
            "state_hash": "newer-state-digest",
            "workspace_id": 17,
            "connection_id": persistence.connection.id,
            "initiated_by_user_id": 501,
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        }
        return {
            "access_token": "superseded-access",
            "refresh_token": "superseded-refresh",
            "expires_in": 2628000,
            "scope": "accounts",
        }

    monkeypatch.setattr(service_module, "exchange_ctrader_authorization_code", exchange_and_supersede)
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        service.complete_ctrader_oauth_authorization(
            workspace_id=17, connection_id="17:cTrader:Research Demo", user_id=501,
            code="short-lived-code", state=state,
        )

    assert caught.value.code == "oauth_state_superseded"
    configuration = persistence.connection.configuration
    assert configuration["ctrader_oauth_pending"]["state_hash"] == "newer-state-digest"
    assert "ctrader_oauth" not in configuration
    assert "superseded-access" not in repr(configuration)
    assert "superseded-refresh" not in repr(configuration)


def test_service_selects_origin_bound_callback_and_persists_it_for_code_exchange(monkeypatch):
    from app.services.provider_connections import service as service_module

    _module, service, persistence, _connection, _key = _service_fixture(monkeypatch)
    local_callback = "http://localhost:3001/ctrader/oauth/callback"
    hosted_callback = "https://ttl.example/ctrader/oauth/callback"
    monkeypatch.setattr(service_module.settings, "APP_ENV", "development", raising=False)
    monkeypatch.setattr(service_module.settings, "ENVIRONMENT", None, raising=False)
    monkeypatch.setattr(
        service_module.settings,
        "CTRADER_OAUTH_REDIRECT_URIS",
        f"{local_callback},{hosted_callback}",
        raising=False,
    )

    started = service.begin_ctrader_oauth_authorization(
        workspace_id=17,
        connection_id="17:cTrader:Research Demo",
        user_id=501,
        browser_origin="http://localhost:3001",
    )
    state = _state_from_authorization_url(started)
    pending = persistence.connection.configuration["ctrader_oauth_pending"]
    assert pending["redirect_uri"] == local_callback
    assert started["_oauth_cookie_secure"] is False

    observed = {}
    def fake_exchange(**kwargs):
        observed.update(kwargs)
        return {
            "access_token": "origin-bound-access",
            "refresh_token": "origin-bound-refresh",
            "expires_in": 2628000,
            "scope": "accounts",
        }

    monkeypatch.setattr(service_module, "exchange_ctrader_authorization_code", fake_exchange)
    completed = service.complete_ctrader_oauth_authorization(
        workspace_id=17,
        connection_id="17:cTrader:Research Demo",
        user_id=501,
        code="short-lived-code",
        state=state,
    )
    assert observed["redirect_uri"] == local_callback
    assert completed["_oauth_cookie_secure"] is False
    assert completed["status"] == "ACCOUNT_SELECTION_REQUIRED"
    assert "origin-bound-access" not in repr(persistence.connection.configuration)
    assert "origin-bound-refresh" not in repr(persistence.connection.configuration)


def test_service_rejects_unapproved_origin_before_creating_pending_state(monkeypatch):
    from app.services.provider_connections import service as service_module

    _module, service, persistence, _connection, _key = _service_fixture(monkeypatch)
    monkeypatch.setattr(service_module.settings, "CTRADER_OAUTH_REDIRECT_URIS", "https://ttl.example/ctrader/oauth/callback,https://www.ttl.example/ctrader/oauth/callback", raising=False)
    with pytest.raises(CTraderOAuthAuthorizationError) as caught:
        service.begin_ctrader_oauth_authorization(
            workspace_id=17,
            connection_id="17:cTrader:Research Demo",
            user_id=501,
            browser_origin="https://attacker.example",
        )
    assert caught.value.code == "oauth_redirect_origin_not_allowed"
    assert "ctrader_oauth_pending" not in persistence.connection.configuration
