"""
Trading Truth Layer (TTL)

Financial Infrastructure Engine

Connection-scoped runtime adapters used by Provider Connections.

This module is intentionally Financial-engine-local. It does not modify the
shared acquisition runtime, UEA, Desktop Engine, or Gateway Engine contracts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from .connectors import (
    ConnectionConfiguration,
    ConnectionState,
    FinancialConnector,
)
from .provider import (
    FinancialProvider,
    ProviderCapability,
    ProviderDescriptor,
)


class ProviderConnectionFinancialConnector(FinancialConnector):
    """Connection-scoped Financial connector owned by one ProviderConnection."""

    def __init__(
        self,
        *,
        provider_name: str,
        endpoint: str,
        timeout_seconds: int = 30,
        metadata: dict[str, str] | None = None,
    ) -> None:
        self._provider_name = str(provider_name).strip().upper()
        self._authenticator: Callable[[], Any] | None = None

        super().__init__(
            ConnectionConfiguration(
                endpoint=endpoint,
                timeout_seconds=timeout_seconds,
                metadata=dict(metadata or {}),
            )
        )

    def provider_name(self) -> str:
        return self._provider_name

    def set_authenticator(
        self,
        authenticator: Callable[[], Any],
    ) -> None:
        if not callable(authenticator):
            raise TypeError("Financial authenticator must be callable.")
        self._authenticator = authenticator

    def connect(self) -> None:
        if self.connected:
            return

        self.connection.state = ConnectionState.CONNECTING
        try:
            self.connection.state = ConnectionState.CONNECTED
            self.connection.connected_at = datetime.utcnow()
        except Exception:
            self.connection.state = ConnectionState.FAILED
            raise

    def authenticate(self) -> None:
        if not self.connected:
            self.connect()

        if self.authenticated:
            return

        if self._authenticator is None:
            raise RuntimeError(
                f"No authenticator configured for financial provider '{self.provider_name()}'."
            )

        self.connection.state = ConnectionState.AUTHENTICATING
        try:
            self._authenticator()
            self.connection.state = ConnectionState.AUTHENTICATED
            self.connection.authenticated_at = datetime.utcnow()
        except Exception:
            self.connection.state = ConnectionState.FAILED
            raise

    def disconnect(self) -> None:
        self.connection.state = ConnectionState.DISCONNECTED
        self.connection.connected_at = None
        self.connection.authenticated_at = None

    def health_check(self) -> bool:
        return self.connection.state in {
            ConnectionState.CONNECTED,
            ConnectionState.AUTHENTICATED,
        }

    def ping(self) -> float:
        raise NotImplementedError(
            "Provider-specific latency measurement is not defined at the generic connection boundary."
        )


class AdapterBackedFinancialProvider(FinancialProvider):
    """FinancialProvider facade backed by one concrete FinancialAdapter."""

    def __init__(
        self,
        *,
        descriptor: ProviderDescriptor,
        capability: ProviderCapability,
        adapter: Any,
        connector: ProviderConnectionFinancialConnector,
        connection_id: str | None,
        workspace_id: int,
        environment: str,
    ) -> None:
        super().__init__(connector)
        self._descriptor = descriptor
        self._capability = capability
        self.adapter = adapter
        self.connection_id = connection_id
        self.workspace_id = workspace_id
        self.environment = environment

    def descriptor(self) -> ProviderDescriptor:
        return self._descriptor

    def capability(self) -> ProviderCapability:
        return self._capability

    def acquire(self) -> list[object]:
        if not self.authenticated():
            raise RuntimeError(
                f"Financial provider '{self.name()}' is not authenticated."
            )
        return list(self.adapter.acquire())

    def connect(self) -> None:
        self.connector.connect()

    def authenticate(self) -> None:
        self.connector.authenticate()

    def disconnect(self) -> None:
        self.connector.disconnect()


__all__ = [
    "ProviderConnectionFinancialConnector",
    "AdapterBackedFinancialProvider",
]
