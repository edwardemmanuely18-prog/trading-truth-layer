"""
Trading Truth Layer (TTL)

Financial Infrastructure Engine

Provider Connection Runtime Adapter
"""

from __future__ import annotations

from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Callable

from .adapters.base_adapter import FinancialAdapter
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
    """
    Connection-scoped Financial connector.

    Provider-native authentication is injected from the provider adapter.
    This class owns TTL connection state and does not acquire evidence.
    """

    def __init__(
        self,
        *,
        provider_name: str,
        endpoint: str,
        timeout_seconds: int = 30,
        metadata: dict[str, str] | None = None,
    ) -> None:
        self._provider = provider_name

        super().__init__(
            ConnectionConfiguration(
                endpoint=endpoint,
                timeout_seconds=timeout_seconds,
                metadata=metadata or {},
            )
        )

        self._authenticator: Callable[[], Any] | None = None

    def provider_name(self) -> str:
        return self._provider

    def set_authenticator(
        self,
        authenticator: Callable[[], Any],
    ) -> None:
        self._authenticator = authenticator

    def connect(self) -> None:
        self.connection.state = ConnectionState.CONNECTED
        self.connection.connected_at = self._utcnow()

    def authenticate(self) -> None:
        if not self.connected:
            self.connect()

        self.connection.state = ConnectionState.AUTHENTICATING

        started = perf_counter()

        try:
            if self._authenticator is not None:
                self._authenticator()

            self.connection.state = ConnectionState.AUTHENTICATED
            self.connection.authenticated_at = self._utcnow()
            self.connection.latency_ms = (
                perf_counter() - started
            ) * 1000.0

        except Exception:
            self.connection.state = ConnectionState.FAILED
            raise

    def disconnect(self) -> None:
        self.connection.state = ConnectionState.DISCONNECTED

    def health_check(self) -> bool:
        return self.connection.state in {
            ConnectionState.CONNECTED,
            ConnectionState.AUTHENTICATED,
        }

    def ping(self) -> float:
        started = perf_counter()

        latency_ms = (
            perf_counter() - started
        ) * 1000.0

        self.connection.latency_ms = latency_ms

        return latency_ms

    @staticmethod
    def _utcnow() -> datetime:
        return datetime.now(timezone.utc)


class AdapterBackedFinancialProvider(FinancialProvider):
    """
    FinancialProvider backed by a concrete FinancialAdapter.
    """

    def __init__(
        self,
        *,
        descriptor: ProviderDescriptor,
        capability: ProviderCapability,
        adapter: FinancialAdapter,
        connector: FinancialConnector,
    ) -> None:
        super().__init__(connector)
        self._descriptor = descriptor
        self._capability = capability
        self._adapter = adapter

    def descriptor(self) -> ProviderDescriptor:
        return self._descriptor

    def capability(self) -> ProviderCapability:
        return self._capability

    def acquire(self) -> list[object]:
        return self._adapter.acquire()

    def connect(self) -> None:
        self._adapter.connect()

    def disconnect(self) -> None:
        self._adapter.disconnect()

    def health(self) -> bool:
        return self._adapter.healthy

    @property
    def adapter(self) -> FinancialAdapter:
        return self._adapter


__all__ = [
    "ProviderConnectionFinancialConnector",
    "AdapterBackedFinancialProvider",
]
