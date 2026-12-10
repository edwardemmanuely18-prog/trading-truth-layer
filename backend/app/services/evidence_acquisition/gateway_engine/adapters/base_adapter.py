"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

Gateway Engine

Base Adapter

Defines the canonical acquisition contract implemented by every
Gateway adapter.
"""

from __future__ import annotations

from abc import ABC
from abc import abstractmethod
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from enum import Enum
from typing import Any
from typing import Optional

from ..models import GatewayType


class AdapterState(str, Enum):
    CREATED = "created"
    INITIALIZED = "initialized"
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    FAILED = "failed"
    CLOSED = "closed"


@dataclass(slots=True)
class AdapterStatistics:
    created_at: datetime = field(
        default_factory=datetime.utcnow,
    )

    initialized_at: Optional[datetime] = None

    connected_at: Optional[datetime] = None

    disconnected_at: Optional[datetime] = None

    acquisitions: int = 0

    failures: int = 0

    last_error: Optional[str] = None


class BaseGatewayAdapter(ABC):
    """
    Canonical Gateway adapter contract.

    Adapters own provider-native acquisition only.

    Normalization, translation and evidence package assembly remain
    Gateway Engine responsibilities.
    """

    def __init__(
        self,
        *,
        provider_name: str,
        gateway_type: GatewayType,
    ) -> None:
        self.provider_name = str(
            provider_name
        ).strip()

        self.gateway_type = gateway_type

        self.state = AdapterState.CREATED

        self.statistics = AdapterStatistics()

    @property
    def provider_version(self) -> str:
        """
        Resolve the provider version from a descriptor when the concrete
        adapter exposes one.

        This avoids returning the generic "unknown" value when the adapter
        already owns a ProviderDescriptor.
        """

        descriptor = getattr(
            self,
            "descriptor",
            None,
        )

        version = getattr(
            descriptor,
            "provider_version",
            None,
        )

        if version:
            return str(version)

        return "unknown"

    @abstractmethod
    def initialize(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def connect(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def disconnect(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def acquire(self) -> Any:
        """
        Acquire provider-native or provider-snapshot data.

        Concrete adapters may return a snapshot dataclass or a mapping.

        GatewaySynchronizer owns normalization, translation and package
        assembly.
        """
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Lifecycle compatibility
    # ------------------------------------------------------------------

    def start(self) -> None:
        """
        Compatibility lifecycle entry point.

        GatewayEngine normally operates through BaseGatewayProvider, whose
        start() delegates to its connector. This method also allows direct
        concrete adapters to participate safely in legacy/direct engine
        registration paths.
        """

        if self.state == AdapterState.CLOSED:
            raise RuntimeError(
                f"Cannot start closed Gateway adapter "
                f"'{self.provider_name}'."
            )

        if not self.is_initialized:
            self.initialize()

        if self.is_connected:
            return

        try:
            self.connect()

            if self.state != AdapterState.CONNECTED:
                self.mark_connected()

        except Exception as exc:
            self.mark_failed(exc)
            raise

    def stop(self) -> None:
        """
        Compatibility lifecycle entry point for direct adapter use.
        """

        if self.state in (
            AdapterState.DISCONNECTED,
            AdapterState.CLOSED,
        ):
            return

        try:
            self.disconnect()

        except Exception as exc:
            self.mark_failed(exc)
            raise

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def mark_initialized(self) -> None:
        self.state = AdapterState.INITIALIZED

        self.statistics.initialized_at = (
            datetime.utcnow()
        )

    def mark_connected(self) -> None:
        self.state = AdapterState.CONNECTED

        self.statistics.connected_at = (
            datetime.utcnow()
        )

    def mark_disconnected(self) -> None:
        self.state = AdapterState.DISCONNECTED

        self.statistics.disconnected_at = (
            datetime.utcnow()
        )

    def mark_failed(
        self,
        error: Exception | str,
    ) -> None:
        self.state = AdapterState.FAILED

        self.statistics.failures += 1

        self.statistics.last_error = str(
            error
        )

    def mark_closed(self) -> None:
        self.state = AdapterState.CLOSED

    def record_acquisition(self) -> None:
        self.statistics.acquisitions += 1

    def record_failure(
        self,
        error: Exception | str,
    ) -> None:
        """
        Compatibility alias used by existing concrete adapters.
        """

        self.mark_failed(error)

    # ------------------------------------------------------------------
    # State properties
    # ------------------------------------------------------------------

    @property
    def is_initialized(self) -> bool:
        return self.state in (
            AdapterState.INITIALIZED,
            AdapterState.CONNECTED,
        )

    @property
    def is_connected(self) -> bool:
        return self.state == AdapterState.CONNECTED

    @property
    def is_closed(self) -> bool:
        return self.state == AdapterState.CLOSED

    @property
    def uptime(self):
        return (
            datetime.utcnow()
            - self.statistics.created_at
        )

    # ------------------------------------------------------------------
    # Statistics / Health
    # ------------------------------------------------------------------

    def statistics_summary(self) -> dict:
        return {
            "created_at": self.statistics.created_at,
            "initialized_at": self.statistics.initialized_at,
            "connected_at": self.statistics.connected_at,
            "disconnected_at": self.statistics.disconnected_at,
            "uptime_seconds": self.uptime.total_seconds(),
            "acquisitions": self.statistics.acquisitions,
            "failures": self.statistics.failures,
            "last_error": self.statistics.last_error,
        }

    def health(self) -> dict:
        return {
            "provider_name": self.provider_name,
            "gateway_type": self.gateway_type.value,
            "provider_version": self.provider_version,
            "state": self.state.value,
            "connected": self.is_connected,
            "acquisitions": self.statistics.acquisitions,
            "failures": self.statistics.failures,
            "last_error": self.statistics.last_error,
        }

    def capabilities(self) -> dict:
        return {
            "provider_name": self.provider_name,
            "gateway_type": self.gateway_type.value,
            "provider_version": self.provider_version,
            "streaming": False,
            "historical_data": False,
            "market_data": False,
            "orders": False,
            "positions": False,
            "trades": False,
            "account_information": False,
            "multi_account": False,
            "reconnection": False,
        }

    def diagnostics(self) -> dict:
        return {
            "health": self.health(),
            "statistics": self.statistics_summary(),
            "capabilities": self.capabilities(),
        }

    @property
    def adapter_name(self) -> str:
        return self.__class__.__name__

    @property
    def adapter_type(self) -> str:
        return self.adapter_name

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"provider={self.provider_name!r}, "
            f"gateway_type={self.gateway_type.value!r}, "
            f"state={self.state.value!r})"
        )


__all__ = [
    "AdapterState",
    "AdapterStatistics",
    "BaseGatewayAdapter",
]