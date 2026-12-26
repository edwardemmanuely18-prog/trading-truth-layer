from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.services.provider_connections.ctrader_token_lifecycle import (
    CTraderReauthorizationRequired,
    CTraderTokenRefreshUnavailable,
    open_token_bundle,
    refresh_token_bundle,
    seal_token_bundle,
    seal_legacy_access_token,
    strip_inline_ctrader_tokens,
    token_bundle_due_for_refresh,
)


@pytest.fixture
def encryption_key() -> str:
    return Fernet.generate_key().decode("ascii")


def test_token_pair_round_trips_encrypted_and_is_connection_scoped(encryption_key: str) -> None:
    envelope = seal_token_bundle(
        encryption_key=encryption_key,
        workspace_id=7,
        connection_id="7:cTrader:Demo",
        access_token="access-secret-value",
        refresh_token="refresh-secret-value",
        expires_in=2_628_000,
    )

    assert "access-secret-value" not in str(envelope)
    assert "refresh-secret-value" not in str(envelope)
    opened = open_token_bundle(
        encryption_key=encryption_key,
        workspace_id=7,
        connection_id="7:cTrader:Demo",
        envelope=envelope,
    )
    assert opened == {
        "access_token": "access-secret-value",
        "refresh_token": "refresh-secret-value",
    }

    with pytest.raises(Exception):
        open_token_bundle(
            encryption_key=encryption_key,
            workspace_id=8,
            connection_id="7:cTrader:Demo",
            envelope=envelope,
        )

    with pytest.raises(Exception):
        open_token_bundle(
            encryption_key=encryption_key,
            workspace_id=7,
            connection_id="7:cTrader:Other",
            envelope=envelope,
        )


def test_access_only_legacy_token_is_preserved_only_as_encrypted_inactive_material(encryption_key: str) -> None:
    envelope = seal_legacy_access_token(
        encryption_key=encryption_key,
        workspace_id=7,
        connection_id="7:cTrader:Demo",
        access_token="expired-legacy-access",
    )
    assert envelope["status"] == "REAUTHORIZATION_REQUIRED"
    assert envelope["legacy_ciphertext"]
    assert "expired-legacy-access" not in str(envelope)
    assert envelope["ciphertext"] is None


def test_missing_or_invalid_encryption_key_fails_closed() -> None:
    with pytest.raises(Exception):
        seal_token_bundle(
            encryption_key=None,
            workspace_id=1,
            connection_id="1:cTrader:Demo",
            access_token="access",
            refresh_token="refresh",
            expires_in=2_628_000,
        )


def test_expiry_skew_refreshes_before_expiration() -> None:
    now = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    assert token_bundle_due_for_refresh(now + timedelta(minutes=4), now=now)
    assert not token_bundle_due_for_refresh(now + timedelta(minutes=6), now=now)
    assert token_bundle_due_for_refresh(None, now=now)


def test_refresh_uses_spotware_endpoint_and_persists_the_rotated_pair() -> None:
    calls = []

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {
                "accessToken": "replacement-access",
                "refreshToken": "replacement-refresh",
                "expiresIn": 2_628_000,
                "errorCode": None,
            }

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    result = refresh_token_bundle(
        client_id="app-id",
        client_secret="app-secret",
        refresh_token="single-use-refresh",
        post=fake_post,
    )
    assert len(calls) == 1
    assert calls[0][0] == "https://openapi.ctrader.com/apps/token"
    assert calls[0][1]["params"] == {
        "grant_type": "refresh_token",
        "refresh_token": "single-use-refresh",
        "client_id": "app-id",
        "client_secret": "app-secret",
    }
    assert calls[0][1]["allow_redirects"] is False
    assert result["access_token"] == "replacement-access"
    assert result["refresh_token"] == "replacement-refresh"
    assert result["expires_in"] == 2_628_000
    assert datetime.fromisoformat(result["expires_at"]).tzinfo is not None


def test_refresh_rejected_does_not_expose_request_credentials() -> None:
    class Response:
        status_code = 401

        @staticmethod
        def json():
            return {"errorCode": "invalid_grant", "description": "refresh-token rejected"}

    def fake_post(url, **kwargs):
        return Response()

    with pytest.raises(CTraderReauthorizationRequired) as caught:
        refresh_token_bundle(
            client_id="hidden-client-id",
            client_secret="hidden-client-secret",
            refresh_token="hidden-refresh-token",
            post=fake_post,
        )
    message = str(caught.value)
    assert "hidden-client-id" not in message
    assert "hidden-client-secret" not in message
    assert "hidden-refresh-token" not in message


def test_rate_limit_is_retryable_not_immediately_reauthorization() -> None:
    class Response:
        status_code = 429

    def fake_post(url, **kwargs):
        return Response()

    with pytest.raises(CTraderTokenRefreshUnavailable):
        refresh_token_bundle(
            client_id="app-id",
            client_secret="app-secret",
            refresh_token="refresh",
            post=fake_post,
        )


def test_inline_token_cleanup_preserves_account_metadata() -> None:
    cleaned = strip_inline_ctrader_tokens(
        {
            "access_token": "a",
            "refresh_token": "r",
            "expires_in": 2_628_000,
            "client_secret": "secret",
            "account_id": "12345678",
            "timeout": 15,
        }
    )
    assert cleaned == {"account_id": "12345678", "timeout": 15}


def _service_and_connection():
    from app.services.provider_connections.models import (
        ConnectionEnvironment,
        ProviderConnection,
    )
    from app.services.provider_connections.persistence.memory import MemoryConnectionPersistence
    from app.services.provider_connections.service import ProviderConnectionsService

    persistence = MemoryConnectionPersistence()
    connection = ProviderConnection(
        id="7:cTrader:Demo",
        workspace_id=7,
        connection_name="Demo",
        provider="cTrader",
        engine="desktop_trading_engine",
        environment=ConnectionEnvironment.DEMO,
        configuration={
            "credentials": {
                "access_token": "legacy-access",
                "refresh_token": "legacy-refresh",
                "account_id": "12345678",
            }
        },
    )
    persistence.save(connection)
    service = ProviderConnectionsService.__new__(ProviderConnectionsService)
    service.persistence = persistence
    return service, persistence, connection


def test_enrollment_encrypted_account_identity_satisfies_selected_account_guard(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module
    from app.services.provider_connections.credential_references import seal_provider_account_identity

    service, persistence, connection = _service_and_connection()
    # Account identity encryption uses its own at-rest key, separate from the
    # cTrader OAuth token-vault key configured below.
    monkeypatch.setattr(service_module.os, "getenv", lambda name: {
        "TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY": encryption_key,
        "CTRADER_CLIENT_ID": "app-id",
        "CTRADER_CLIENT_SECRET": "app-secret",
    }.get(name))
    account_identity = seal_provider_account_identity("12345678")
    connection.configuration = {
        # The ID is absent from the safe projection and ordinary credentials.
        # Enrollment V2 retains it only as server-side ciphertext.
        "credentials": {"expires_in": 30},
        service_module.CTRADER_OAUTH_VAULT_KEY: seal_token_bundle(
            encryption_key=encryption_key,
            workspace_id=7,
            connection_id=connection.id,
            access_token="enrollment-access",
            refresh_token="enrollment-refresh",
            expires_in=30,
        ),
        "ctrader_oauth_authorization": {"status": "ACTIVE"},
        "ctrader_account": {
            "account_ref": "a" * 64,
            "account_name": "Primary demo",
            "environment": "demo",
        },
        "ctrader_account_identity_ciphertext": account_identity,
        "ctrader_account_ref": "a" * 64,
        "ctrader_enrollment_id": "enrollment-123",
    }
    persistence.update(connection)
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))
    # Keep the distinct identity-encryption key available to both the
    # finalizer helper and token refresh code under the mocked environment.
    refresh_calls = []

    def fake_refresh(**kwargs):
        refresh_calls.append(kwargs["refresh_token"])
        now = datetime.now(UTC)
        return {
            "access_token": "rotated-enrollment-access",
            "refresh_token": "rotated-enrollment-refresh",
            "expires_in": 2_628_000,
            "expires_at": (now + timedelta(seconds=2_628_000)).isoformat(),
        }

    monkeypatch.setattr(service_module, "refresh_ctrader_token_bundle", fake_refresh)

    _updated, bundle, rotated = service._ensure_ctrader_oauth_fresh(
        connection,
        require_selected_account=True,
    )

    assert refresh_calls == ["enrollment-refresh"]
    assert rotated is True
    assert bundle["access_token"] == "rotated-enrollment-access"
    assert bundle["refresh_token"] == "rotated-enrollment-refresh"
    persisted = persistence.get(connection.id).configuration
    assert persisted["ctrader_account_identity_ciphertext"] == account_identity
    assert "12345678" not in str(persisted)
    assert "enrollment-access" not in str(persisted)
    assert "enrollment-refresh" not in str(persisted)

def test_service_migrates_legacy_pair_and_rotates_before_use(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module

    service, persistence, connection = _service_and_connection()
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))
    monkeypatch.setattr(service_module.os, "getenv", lambda name: {
        "CTRADER_CLIENT_ID": "app-id",
        "CTRADER_CLIENT_SECRET": "app-secret",
    }.get(name))
    calls = []

    def fake_refresh(**kwargs):
        calls.append(kwargs["refresh_token"])
        now = datetime.now(UTC)
        return {
            "access_token": "new-access",
            "refresh_token": "new-refresh",
            "expires_in": 2_628_000,
            "expires_at": (now + timedelta(seconds=2_628_000)).isoformat(),
        }

    monkeypatch.setattr(service_module, "refresh_ctrader_token_bundle", fake_refresh)
    updated, bundle, rotated = service._ensure_ctrader_oauth_fresh(connection)

    assert calls == ["legacy-refresh"]
    assert rotated is True
    assert bundle["access_token"] == "new-access"
    persisted = persistence.get(connection.id)
    assert "access_token" not in persisted.configuration["credentials"]
    assert "refresh_token" not in persisted.configuration["credentials"]
    assert persisted.configuration["credentials"]["account_id"] == "12345678"
    assert persisted.configuration["ctrader_oauth"]["ciphertext"]
    assert "new-access" not in str(persisted.configuration)
    assert updated.configuration == persisted.configuration


def test_access_only_legacy_connection_requires_one_time_pair_bootstrap(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module

    service, persistence, connection = _service_and_connection()
    connection.configuration["credentials"].pop("refresh_token")
    persistence.update(connection)
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))
    monkeypatch.setattr(service_module.os, "getenv", lambda name: {
        "CTRADER_CLIENT_ID": "app-id",
        "CTRADER_CLIENT_SECRET": "app-secret",
    }.get(name))

    with pytest.raises(CTraderReauthorizationRequired):
        service._ensure_ctrader_oauth_fresh(connection)

    persisted = persistence.get(connection.id)
    assert "access_token" not in persisted.configuration["credentials"]
    envelope = persisted.configuration["ctrader_oauth"]
    assert envelope["status"] == "REAUTHORIZATION_REQUIRED"
    assert envelope["legacy_ciphertext"]
    assert "legacy-access" not in str(persisted.configuration)


def test_two_parallel_operations_only_consume_one_refresh_token(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module

    service, persistence, connection = _service_and_connection()
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))
    monkeypatch.setattr(service_module.os, "getenv", lambda name: {
        "CTRADER_CLIENT_ID": "app-id",
        "CTRADER_CLIENT_SECRET": "app-secret",
    }.get(name))
    calls = []
    calls_lock = threading.Lock()

    def fake_refresh(**kwargs):
        with calls_lock:
            calls.append(kwargs["refresh_token"])
        time.sleep(0.05)
        now = datetime.now(UTC)
        return {
            "access_token": "rotated-access",
            "refresh_token": "rotated-refresh",
            "expires_in": 2_628_000,
            "expires_at": (now + timedelta(seconds=2_628_000)).isoformat(),
        }

    monkeypatch.setattr(service_module, "refresh_ctrader_token_bundle", fake_refresh)
    results = []
    errors = []

    def run():
        try:
            results.append(service._ensure_ctrader_oauth_fresh(connection))
        except Exception as exc:  # test captures worker-thread errors
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert not errors
    assert len(results) == 2
    assert calls == ["legacy-refresh"]
    assert all(result[1]["access_token"] == "rotated-access" for result in results)


def test_bootstrap_replaces_pair_and_encrypts_before_persistence(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module

    service, persistence, connection = _service_and_connection()
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))
    updated = service.set_ctrader_oauth_tokens(
        workspace_id=7,
        connection_id=connection.id,
        access_token="bootstrap-access",
        refresh_token="bootstrap-refresh",
        expires_in=2_628_000,
    )
    stored = persistence.get(connection.id)
    assert updated.configuration["ctrader_oauth"]["status"] == "ACTIVE"
    assert "access_token" not in stored.configuration["credentials"]
    assert "refresh_token" not in stored.configuration["credentials"]
    assert "bootstrap-access" not in str(stored.configuration)
    assert "bootstrap-refresh" not in str(stored.configuration)
    opened = open_token_bundle(
        encryption_key=encryption_key,
        workspace_id=7,
        connection_id=connection.id,
        envelope=stored.configuration["ctrader_oauth"],
    )
    assert opened == {
        "access_token": "bootstrap-access",
        "refresh_token": "bootstrap-refresh",
    }


def test_bootstrap_refuses_cross_workspace_connection(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module

    service, _persistence, connection = _service_and_connection()
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))
    with pytest.raises(KeyError):
        service.set_ctrader_oauth_tokens(
            workspace_id=8,
            connection_id=connection.id,
            access_token="access",
            refresh_token="refresh",
        )


def test_rotated_access_token_invalidates_existing_runtime_authorization_latch() -> None:
    from types import SimpleNamespace
    from app.services.provider_connections.service import ProviderConnectionsService

    authorized = threading.Event()
    authorized.set()
    client = SimpleNamespace(
        access_token="old-access",
        refresh_token="old-refresh",
        token_expires_at="old-expiry",
        _authorized=authorized,
    )
    adapter = SimpleNamespace(
        access_token="old-access",
        refresh_token="old-refresh",
        token_expires_at="old-expiry",
        client=client,
    )
    provider = SimpleNamespace(connector=SimpleNamespace(adapter=adapter))
    runtime = SimpleNamespace(provider=provider, connection=SimpleNamespace(configuration={"credentials": {}}))
    connection = SimpleNamespace(configuration={"ctrader_oauth": {"status": "ACTIVE"}})

    ProviderConnectionsService._apply_ctrader_tokens_to_runtime(
        runtime,
        connection,
        {
            "access_token": "new-access",
            "refresh_token": "new-refresh",
            "token_expires_at": "new-expiry",
        },
    )

    assert adapter.access_token == "new-access"
    assert client.refresh_token == "new-refresh"
    assert authorized.is_set() is False


def test_read_only_hydration_keeps_legacy_connection_visible_without_using_expired_tokens() -> None:
    service, _persistence, connection = _service_and_connection()
    captured = {}
    provider = object()

    def build_provider(**kwargs):
        captured.update(kwargs)
        return provider

    service._build_desktop_provider = build_provider
    runtime = service._hydrate_runtime_connection(connection, connect=False)

    assert runtime.provider is provider
    assert captured["credentials"]["_ttl_ctrader_reauthorization_required"] is True
    assert "access_token" not in captured["credentials"]
    assert "refresh_token" not in captured["credentials"]
    assert captured["credentials"]["account_id"] == "12345678"


def test_reauthorization_placeholder_becomes_native_client_after_bootstrap(monkeypatch) -> None:
    from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
        CTraderAdapter,
        CTraderAuthorizationError,
    )

    adapter = CTraderAdapter.from_connection_config(
        credentials={
            "client_id": "app-id",
            "client_secret": "app-secret",
            "account_id": "12345678",
            "_ttl_ctrader_reauthorization_required": True,
        },
        environment="demo",
    )
    assert getattr(adapter.client, "_ttl_reauthorization_placeholder", False)
    assert adapter.is_connected() is False
    with pytest.raises(CTraderAuthorizationError):
        adapter.connect()

    class NativeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.connected = False

        def connect(self):
            self.connected = True

    created = []

    def build_client(**kwargs):
        client = NativeClient(**kwargs)
        created.append(client)
        return client

    monkeypatch.setattr(CTraderAdapter, "_build_open_api_client", staticmethod(build_client))
    adapter.access_token = "fresh-access"
    adapter.refresh_token = "fresh-refresh"
    adapter.token_expires_at = "2026-12-29T00:00:00+00:00"
    adapter.connect()

    assert len(created) == 1
    assert created[0].connected is True
    assert created[0].kwargs["access_token"] == "fresh-access"
    assert created[0].kwargs["refresh_token"] == "fresh-refresh"
    assert adapter.client is created[0]


def test_legacy_environment_credential_reference_is_preserved_during_token_migration(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module

    service, persistence, connection = _service_and_connection()
    connection.configuration = {"credential_reference": "env://CTRADER_DEMO_CREDENTIALS"}
    persistence.update(connection)
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))
    monkeypatch.setattr(service_module.os, "getenv", lambda name: {
        "CTRADER_CLIENT_ID": "app-id",
        "CTRADER_CLIENT_SECRET": "app-secret",
    }.get(name))
    monkeypatch.setattr(
        service_module,
        "resolve_connection_credentials",
        lambda configuration: {
            "access_token": "legacy-access",
            "refresh_token": "legacy-refresh",
            "account_id": "12345678",
        },
    )

    def fake_refresh(**kwargs):
        now = datetime.now(UTC)
        return {
            "access_token": "new-access",
            "refresh_token": "new-refresh",
            "expires_in": 2_628_000,
            "expires_at": (now + timedelta(seconds=2_628_000)).isoformat(),
        }

    monkeypatch.setattr(service_module, "refresh_ctrader_token_bundle", fake_refresh)
    updated, bundle, rotated = service._ensure_ctrader_oauth_fresh(connection)

    assert rotated is True
    assert bundle["access_token"] == "new-access"
    persisted = persistence.get(connection.id)
    assert persisted.configuration["credential_reference"] == "env://CTRADER_DEMO_CREDENTIALS"
    assert "credentials" not in persisted.configuration
    assert persisted.configuration["ctrader_oauth"]["ciphertext"]


def test_uncommitted_rotated_pair_fails_closed_and_requires_reauthorization(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module

    service, delegate, connection = _service_and_connection()

    class CommitFailurePersistence:
        def transform_configuration_for_workspace(self, *, workspace_id, connection_id, transform):
            current = delegate.get(connection_id)
            updated, result = transform(dict(current.configuration))
            assert result.get("rotated") is True
            # Simulate a database commit failure after Spotware returned the
            # one-time replacement pair but before the updated envelope is durable.
            raise RuntimeError("simulated_commit_failure")

    service.persistence = CommitFailurePersistence()
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))
    monkeypatch.setattr(service_module.os, "getenv", lambda name: {
        "CTRADER_CLIENT_ID": "app-id",
        "CTRADER_CLIENT_SECRET": "app-secret",
    }.get(name))

    def fake_refresh(**kwargs):
        now = datetime.now(UTC)
        return {
            "access_token": "replacement-access",
            "refresh_token": "replacement-refresh",
            "expires_in": 2_628_000,
            "expires_at": (now + timedelta(seconds=2_628_000)).isoformat(),
        }

    monkeypatch.setattr(service_module, "refresh_ctrader_token_bundle", fake_refresh)
    with pytest.raises(CTraderReauthorizationRequired) as caught:
        service._ensure_ctrader_oauth_fresh(connection)
    assert "replacement-access" not in str(caught.value)
    assert "replacement-refresh" not in str(caught.value)



def test_connection_without_any_legacy_tokens_requires_bootstrap_without_placeholder(encryption_key: str, monkeypatch) -> None:
    from app.services.provider_connections import service as service_module

    service, persistence, connection = _service_and_connection()
    connection.configuration = {"credentials": {"account_id": "12345678"}}
    persistence.update(connection)
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))
    monkeypatch.setattr(service_module.os, "getenv", lambda name: {
        "CTRADER_CLIENT_ID": "app-id",
        "CTRADER_CLIENT_SECRET": "app-secret",
    }.get(name))

    with pytest.raises(CTraderReauthorizationRequired):
        service._ensure_ctrader_oauth_fresh(connection)

    stored = persistence.get(connection.id).configuration
    envelope = stored["ctrader_oauth"]
    assert envelope["status"] == "REAUTHORIZATION_REQUIRED"
    assert envelope["ciphertext"] is None
    assert envelope.get("legacy_ciphertext") is None
    assert all(value != "None" for value in envelope.values())


def test_bootstrap_preserves_reference_even_when_optional_reference_cannot_resolve(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module
    from app.services.provider_connections.credential_references import CredentialReferenceError

    service, persistence, connection = _service_and_connection()
    connection.configuration = {"credential_reference": "env://CTRADER_DEMO_CREDENTIALS"}
    persistence.update(connection)
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))

    def unavailable_reference(_configuration):
        raise CredentialReferenceError("Credential reference is unavailable.")

    monkeypatch.setattr(service_module, "resolve_connection_credentials", unavailable_reference)
    service.set_ctrader_oauth_tokens(
        workspace_id=7,
        connection_id=connection.id,
        access_token="bootstrap-access",
        refresh_token="bootstrap-refresh",
        expires_in=2_628_000,
    )

    stored = persistence.get(connection.id).configuration
    assert stored["credential_reference"] == "env://CTRADER_DEMO_CREDENTIALS"
    assert "credentials" not in stored
    assert stored["ctrader_oauth"]["status"] == "ACTIVE"
    assert "bootstrap-access" not in str(stored)
    assert "bootstrap-refresh" not in str(stored)



def test_bootstrap_refuses_mixed_reference_and_inline_credentials_without_deleting_either(monkeypatch, encryption_key: str) -> None:
    from app.services.provider_connections import service as service_module
    from app.services.provider_connections.ctrader_token_lifecycle import CTraderTokenLifecycleError

    service, persistence, connection = _service_and_connection()
    original = {
        "credential_reference": "env://CTRADER_DEMO_CREDENTIALS",
        "credentials": {"account_id": "12345678", "legacy_note": "preserve"},
    }
    connection.configuration = dict(original)
    persistence.update(connection)
    monkeypatch.setattr(service_module.settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(encryption_key))

    with pytest.raises(CTraderTokenLifecycleError):
        service.set_ctrader_oauth_tokens(
            workspace_id=7,
            connection_id=connection.id,
            access_token="bootstrap-access",
            refresh_token="bootstrap-refresh",
            expires_in=2_628_000,
        )

    stored = persistence.get(connection.id).configuration
    assert stored == original
