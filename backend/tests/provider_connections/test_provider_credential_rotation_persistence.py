from __future__ import annotations

import json
from types import SimpleNamespace

from cryptography.fernet import Fernet
import pytest

from app.services.provider_connections.credential_references import (
    resolve_connection_credentials,
)
from app.services.provider_connections.service import ProviderConnectionsService


class _Persistence:
    def __init__(self):
        self.updated = []

    def update(self, connection):
        self.updated.append(connection)


def _runtime_provider(refresh_token):
    return SimpleNamespace(
        connector=SimpleNamespace(
            adapter=SimpleNamespace(refresh_token=refresh_token)
        )
    )


def _connection(configuration, provider="TradeStation"):
    return SimpleNamespace(
        provider=provider,
        configuration=configuration,
        updated_at=None,
    )


def _credential_env(monkeypatch, encryption_key=True):
    bundle = {
        "client_id": "synthetic-client-id",
        "client_secret": "synthetic-fixture-client-secret",
        "refresh_token": "synthetic-original-refresh-token",
    }
    monkeypatch.setenv("TTL_TEST_TRADE_STATION_BUNDLE", json.dumps(bundle))
    if encryption_key:
        monkeypatch.setenv(
            "TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY",
            Fernet.generate_key().decode("ascii"),
        )
    else:
        monkeypatch.delenv("TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY", raising=False)
    return bundle


def _reference_configuration():
    return {
        "credential_reference": "env://TTL_TEST_TRADE_STATION_BUNDLE",
        "provider_settings": {
            "api_base_url": "https://provider.example.invalid/api",
        },
    }


def test_gateway_rotation_is_persisted_only_as_encrypted_override(monkeypatch):
    _credential_env(monkeypatch)
    configuration = _reference_configuration()
    connection = _connection(configuration)
    persistence = _Persistence()
    rotated_token = "synthetic-rotated-refresh-token"

    ProviderConnectionsService._persist_gateway_runtime_credentials(
        connection,
        _runtime_provider(rotated_token),
        persistence,
    )

    serialized = json.dumps(connection.configuration)
    assert rotated_token not in serialized
    assert "provider_credential_override_v1" in connection.configuration
    assert persistence.updated == [connection]
    resolved = resolve_connection_credentials(connection.configuration)
    assert resolved["refresh_token"] == rotated_token
    assert resolved["client_secret"] == "synthetic-fixture-client-secret"


def test_gateway_rotation_fails_closed_without_encryption_key(monkeypatch):
    _credential_env(monkeypatch, encryption_key=False)
    configuration = _reference_configuration()
    original = json.loads(json.dumps(configuration))
    connection = _connection(configuration)
    persistence = _Persistence()

    with pytest.raises(RuntimeError, match="encrypted server-side persistence"):
        ProviderConnectionsService._persist_gateway_runtime_credentials(
            connection,
            _runtime_provider("synthetic-rotated-refresh-token"),
            persistence,
        )

    assert connection.configuration == original
    assert persistence.updated == []


def test_gateway_rotation_does_not_write_when_token_is_unchanged(monkeypatch):
    bundle = _credential_env(monkeypatch)
    configuration = _reference_configuration()
    connection = _connection(configuration)
    persistence = _Persistence()

    ProviderConnectionsService._persist_gateway_runtime_credentials(
        connection,
        _runtime_provider(bundle["refresh_token"]),
        persistence,
    )

    assert connection.configuration == configuration
    assert persistence.updated == []


def test_gateway_rotation_overrides_legacy_inline_refresh_token(monkeypatch):
    _credential_env(monkeypatch)
    configuration = {
        "credentials": {
            "client_id": "synthetic-legacy-client-id",
            "client_secret": "synthetic-legacy-client-secret",
            "refresh_token": "synthetic-legacy-original-refresh-token",
        }
    }
    connection = _connection(configuration)
    persistence = _Persistence()
    rotated_token = "synthetic-legacy-rotated-refresh-token"

    ProviderConnectionsService._persist_gateway_runtime_credentials(
        connection,
        _runtime_provider(rotated_token),
        persistence,
    )

    serialized = json.dumps(connection.configuration)
    assert rotated_token not in serialized
    resolved = resolve_connection_credentials(connection.configuration)
    assert resolved["refresh_token"] == rotated_token
    assert resolved["client_secret"] == "synthetic-legacy-client-secret"
    assert "refresh_token" not in connection.configuration["credentials"]
    assert "synthetic-legacy-original-refresh-token" not in serialized


def test_non_tradestation_provider_is_not_mutated(monkeypatch):
    _credential_env(monkeypatch)
    configuration = _reference_configuration()
    original = json.loads(json.dumps(configuration))
    connection = _connection(configuration, provider="Binance")
    persistence = _Persistence()

    ProviderConnectionsService._persist_gateway_runtime_credentials(
        connection,
        _runtime_provider("synthetic-rotated-refresh-token"),
        persistence,
    )

    assert connection.configuration == original
    assert persistence.updated == []
