from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.services.evidence_acquisition.financial_engine.exceptions import (
    FinancialAuthenticationError,
)
from app.services.provider_connections.models import (
    ConnectionEnvironment,
    ConnectionHealth,
    ConnectionStatus,
    ProviderConnection,
)
from app.services.provider_connections.persistence.memory import (
    MemoryConnectionPersistence,
)
from app.services.provider_connections.registry import ConnectionRegistry
from app.services.provider_connections.service import ProviderConnectionsService


class FakeFinancialProvider:
    """Financial provider test double with an observable lifecycle."""

    def __init__(
        self,
        *,
        events: list[str],
        fail_authentication: bool = False,
        fail_connect: bool = False,
        authenticated_after_authenticate: bool = True,
        fail_disconnect_call: int | None = None,
        fail_cleanup_call: int | None = None,
    ) -> None:
        self.events = events
        self.fail_authentication = fail_authentication
        self.fail_connect = fail_connect
        self.authenticated_after_authenticate = authenticated_after_authenticate
        self.fail_disconnect_call = fail_disconnect_call
        self.fail_cleanup_call = fail_cleanup_call
        self.disconnect_calls = 0
        self._connected = True
        self._authenticated = True
        self.acquire_calls = 0
        self.connection_id: str | None = None
        self.workspace_id = 7
        self.environment = "sandbox"

    def disconnect(self) -> None:
        self.disconnect_calls += 1
        self.events.append("disconnect")
        if self.disconnect_calls == self.fail_disconnect_call:
            raise RuntimeError("reset secret must not escape")
        if self.disconnect_calls == self.fail_cleanup_call:
            raise RuntimeError("cleanup secret must not escape")
        self._connected = False
        self._authenticated = False

    def connect(self) -> None:
        self.events.append("connect")
        if self.fail_connect:
            raise RuntimeError("connection secret must not escape")
        self._connected = True

    def connected(self) -> bool:
        return self._connected

    def authenticate(self) -> None:
        self.events.append("authenticate")
        if self.fail_authentication:
            raise FinancialAuthenticationError(
                "provider rejected credentials; do-not-disclose-this-secret"
            )
        self._authenticated = self.authenticated_after_authenticate

    def authenticated(self) -> bool:
        return self._authenticated

    def acquire(self) -> list[object]:
        self.acquire_calls += 1
        return []


class _RecordingPersistence(MemoryConnectionPersistence):
    def __init__(self) -> None:
        super().__init__()
        self.update_calls = 0

    def update(self, connection: ProviderConnection) -> None:
        self.update_calls += 1
        super().update(connection)


def _build_service(
    monkeypatch: pytest.MonkeyPatch,
    *,
    engine: str = "financial_engine",
    fail_authentication: bool = False,
    fail_connect: bool = False,
    authenticated_after_authenticate: bool = True,
    fail_disconnect_call: int | None = None,
    fail_cleanup_call: int | None = None,
) -> tuple[ProviderConnectionsService, _RecordingPersistence, FakeFinancialProvider, list[str]]:
    events: list[str] = []
    persistence = _RecordingPersistence()
    registry = ConnectionRegistry()
    service = object.__new__(ProviderConnectionsService)
    service.persistence = persistence
    service.registry = registry
    service._synchronization_sessions = {}

    connection = ProviderConnection(
        id="financial-connection-7",
        workspace_id=7,
        connection_name="SWIFT Treasury",
        provider="swift",
        engine=engine,
        environment=ConnectionEnvironment.SANDBOX,
        configuration={
            "provider_source_context_id": "psc-test-7",
            "credentials": {
                "token_url": "https://swift.example.invalid/oauth/token",
                "client_id": "test-client",
                "client_secret": "test-secret",
                "api_base_url": "https://swift.example.invalid/api",
            },
        },
        status=ConnectionStatus.CONNECTED,
        health=ConnectionHealth.HEALTHY,
        connected=True,
        verified=True,
    )
    persistence.save(connection)

    provider = FakeFinancialProvider(
        events=events,
        fail_authentication=fail_authentication,
        fail_connect=fail_connect,
        authenticated_after_authenticate=authenticated_after_authenticate,
        fail_disconnect_call=fail_disconnect_call,
        fail_cleanup_call=fail_cleanup_call,
    )
    monkeypatch.setattr(
        service,
        "_build_financial_provider",
        lambda **kwargs: provider,
    )
    return service, persistence, provider, events


def test_success_forces_a_fresh_authentication_and_persists_verified_state(monkeypatch):
    service, persistence, provider, events = _build_service(monkeypatch)

    result = service.verify_financial_connection(
        workspace_id=7,
        connection_id="financial-connection-7",
    )

    assert events == ["disconnect", "connect", "authenticate"]
    assert result["verified"] is True
    assert result["connected"] is True
    assert result["authenticated"] is True
    assert result["status"] == ConnectionStatus.CONNECTED.value
    assert result["health"] == ConnectionHealth.HEALTHY.value
    assert result["error"] is None
    assert persistence.update_calls == 1
    saved = persistence.get("financial-connection-7")
    assert saved is not None
    assert saved.verified is True
    assert saved.connected is True
    assert saved.status == ConnectionStatus.CONNECTED
    assert saved.health == ConnectionHealth.HEALTHY
    assert provider.acquire_calls == 0
    assert "test-secret" not in repr(result)


def test_authentication_failure_is_persisted_without_exposing_provider_error_text(monkeypatch):
    service, persistence, provider, events = _build_service(
        monkeypatch,
        fail_authentication=True,
    )

    result = service.verify_financial_connection(
        workspace_id=7,
        connection_id="financial-connection-7",
    )

    assert events == ["disconnect", "connect", "authenticate", "disconnect"]
    assert result["verified"] is False
    assert result["connected"] is False
    assert result["authenticated"] is False
    assert result["error"] == "financial_provider_authenticate_failed"
    assert result["error_type"] == "FinancialAuthenticationError"
    assert "do-not-disclose-this-secret" not in repr(result)
    assert result["cleanup_complete"] is True
    assert result["status"] == ConnectionStatus.DISCONNECTED.value
    assert result["health"] == ConnectionHealth.ERROR.value
    assert persistence.update_calls == 1
    saved = persistence.get("financial-connection-7")
    assert saved is not None
    assert saved.verified is False
    assert saved.connected is False
    assert saved.status == ConnectionStatus.DISCONNECTED
    assert saved.health == ConnectionHealth.ERROR
    assert provider.acquire_calls == 0


def test_cleanup_failure_marks_connection_failed_and_fails_closed(monkeypatch):
    service, persistence, provider, _ = _build_service(
        monkeypatch,
        fail_authentication=True,
        fail_cleanup_call=2,
    )

    result = service.verify_financial_connection(
        workspace_id=7,
        connection_id="financial-connection-7",
    )

    assert result["verified"] is False
    assert result["cleanup_complete"] is False
    assert result["status"] == ConnectionStatus.FAILED.value
    assert result["health"] == ConnectionHealth.ERROR.value
    assert persistence.update_calls == 1
    saved = persistence.get("financial-connection-7")
    assert saved is not None
    assert saved.verified is False
    assert saved.connected is False
    assert saved.status == ConnectionStatus.FAILED
    assert provider.acquire_calls == 0



def test_connect_failure_is_not_reported_as_verified_and_exception_text_is_redacted(monkeypatch):
    service, persistence, provider, events = _build_service(
        monkeypatch,
        fail_connect=True,
    )

    result = service.verify_financial_connection(
        workspace_id=7,
        connection_id="financial-connection-7",
    )

    assert events == ["disconnect", "connect", "disconnect"]
    assert result["verified"] is False
    assert result["error"] == "financial_provider_connect_failed"
    assert result["error_type"] == "RuntimeError"
    assert "connection secret must not escape" not in repr(result)
    assert result["status"] == ConnectionStatus.DISCONNECTED.value
    assert result["health"] == ConnectionHealth.ERROR.value
    assert persistence.update_calls == 1
    assert provider.acquire_calls == 0



def test_runtime_reset_failure_is_redacted_and_does_not_attempt_connection(monkeypatch):
    service, persistence, provider, events = _build_service(
        monkeypatch,
        fail_disconnect_call=1,
    )

    result = service.verify_financial_connection(
        workspace_id=7,
        connection_id="financial-connection-7",
    )

    assert events == ["disconnect", "disconnect"]
    assert result["verified"] is False
    assert result["error"] == "financial_provider_reset_failed"
    assert result["error_type"] == "RuntimeError"
    assert "reset secret must not escape" not in repr(result)
    assert any(
        check["name"] == "runtime_state_reset" and not check["passed"]
        for check in result["checks"]
    )
    assert any(
        "Authentication was not attempted" in check["message"]
        for check in result["checks"]
    )
    assert result["status"] == ConnectionStatus.DISCONNECTED.value
    assert persistence.update_calls == 1
    assert provider.acquire_calls == 0


def test_authentication_state_must_be_confirmed_after_authenticate(monkeypatch):
    service, persistence, provider, events = _build_service(
        monkeypatch,
        authenticated_after_authenticate=False,
    )

    result = service.verify_financial_connection(
        workspace_id=7,
        connection_id="financial-connection-7",
    )

    assert events == ["disconnect", "connect", "authenticate", "disconnect"]
    assert result["verified"] is False
    assert result["error"] == "financial_provider_authenticate_failed"
    assert result["error_type"] == "FinancialAuthenticationError"
    assert result["status"] == ConnectionStatus.DISCONNECTED.value
    assert persistence.update_calls == 1
    assert provider.acquire_calls == 0


def test_persistence_failure_propagates_instead_of_returning_verification_success(monkeypatch):
    service, persistence, provider, events = _build_service(monkeypatch)

    def fail_update(_connection: ProviderConnection) -> None:
        raise RuntimeError("database persistence unavailable")

    monkeypatch.setattr(persistence, "update", fail_update)

    with pytest.raises(RuntimeError, match="database persistence unavailable"):
        service.verify_financial_connection(
            workspace_id=7,
            connection_id="financial-connection-7",
        )

    assert events == ["disconnect", "connect", "authenticate"]
    assert provider.acquire_calls == 0


def test_workspace_mismatch_does_not_build_provider_or_persist_changes(monkeypatch):
    service, persistence, provider, events = _build_service(monkeypatch)

    with pytest.raises(KeyError):
        service.verify_financial_connection(
            workspace_id=8,
            connection_id="financial-connection-7",
        )

    assert events == []
    assert persistence.update_calls == 0
    assert provider.acquire_calls == 0



def test_running_financial_synchronization_blocks_verification_without_disconnecting(monkeypatch):
    service, persistence, provider, events = _build_service(monkeypatch)
    service._synchronization_sessions["financial-connection-7"] = {"status": "running", "workspace_id": 7}

    with pytest.raises(RuntimeError, match="provider_connection_synchronization_in_progress"):
        service.verify_financial_connection(
            workspace_id=7,
            connection_id="financial-connection-7",
        )

    assert events == []
    assert persistence.update_calls == 0
    assert provider.acquire_calls == 0

def test_financial_engine_alias_hydrates_through_the_same_financial_adapter(monkeypatch):
    service, persistence, provider, events = _build_service(
        monkeypatch,
        engine="financial",
    )

    result = service.verify_financial_connection(
        workspace_id=7,
        connection_id="financial-connection-7",
    )

    assert result["verified"] is True
    assert result["engine"] == "financial"
    assert events == ["disconnect", "connect", "authenticate"]
    assert persistence.update_calls == 1
    assert provider.acquire_calls == 0


def test_route_keeps_workspace_authorization_and_dispatches_financial_verification():
    backend_root = Path(__file__).resolve().parents[2]
    service_path = backend_root / "app" / "services" / "provider_connections" / "service.py"
    route_path = backend_root / "app" / "api" / "routes" / "provider_connections.py"
    service_tree = ast.parse(service_path.read_text(encoding="utf-8"))
    service_class = next(
        node for node in service_tree.body
        if isinstance(node, ast.ClassDef) and node.name == "ProviderConnectionsService"
    )
    methods = {
        node.name: node
        for node in service_class.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert "verify_financial_connection" in methods
    verification_source = ast.unparse(methods["verify_financial_connection"])
    assert ".acquire(" not in verification_source
    assert "synchronize_connection(" not in verification_source

    route_tree = ast.parse(route_path.read_text(encoding="utf-8"))
    route = next(
        node for node in route_tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "verify_provider_connection"
    )
    rendered = ast.unparse(route)
    decorators = " ".join(ast.unparse(item) for item in route.decorator_list)
    assert "service.verify_financial_connection(" in rendered
    assert "with_workspace_rls_context" in decorators
    assert "_require_workspace_operator" in decorators
    assert "feature.evidence.acquisition.provider_connections.manage" in decorators
    assert "workspace.provider_connections.verify.manage" in rendered
    assert "status_code=409" in rendered
