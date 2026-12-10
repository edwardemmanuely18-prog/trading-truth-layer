"""
Trading Truth Layer (TTL)

Gateway Engine

Provider Contracts

Canonical provider compatibility boundary for Gateway adapters/connectors.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from enum import Enum
from typing import Any
from typing import Optional

from .gateway_connector import GatewayConnector
from .models import GatewayEvidencePackage
from .models import GatewayType
from .registry import ProviderDescriptor


class ProviderState(str, Enum):
    CREATED = "created"
    INITIALIZED = "initialized"
    READY = "ready"
    RUNNING = "running"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass(slots=True)
class ProviderStatistics:
    created_at: datetime = field(
        default_factory=datetime.utcnow,
    )

    initialized_at: Optional[datetime] = None

    started_at: Optional[datetime] = None

    stopped_at: Optional[datetime] = None

    synchronizations: int = 0

    acquisitions: int = 0

    failures: int = 0

    last_error: Optional[str] = None


class BaseGatewayProvider:
    """
    Canonical provider wrapper.

    Provider lifecycle is owned here.

    Provider-specific I/O remains inside the configured connector and adapter.

    GatewaySynchronizer owns the canonical:

        acquire -> normalize -> translate -> assemble

    pipeline.
    """

    def __init__(
        self,
        descriptor: ProviderDescriptor,
        connector: GatewayConnector,
    ) -> None:
        self.descriptor = descriptor

        self.connector = connector

        self.state = ProviderState.CREATED

        self.statistics = ProviderStatistics()

    @property
    def provider_name(self) -> str:
        return self.descriptor.provider_name

    @property
    def gateway_type(self) -> GatewayType:
        return self.descriptor.gateway_type

    @property
    def version(self) -> str:
        return self.descriptor.provider_version

    @property
    def provider_version(self) -> str:
        return self.descriptor.provider_version

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def initialize(self) -> None:
        if self.state in (
            ProviderState.INITIALIZED,
            ProviderState.READY,
            ProviderState.RUNNING,
        ):
            return

        try:
            self.connector.initialize()

            self.mark_initialized()

            self.mark_ready()

        except Exception as exc:
            self.mark_failed(exc)
            raise

    def connect(self) -> None:
        if self.state == ProviderState.RUNNING:
            return

        if self.state == ProviderState.CREATED:
            self.initialize()

        try:
            self.connector.connect()

            self.mark_ready()

        except Exception as exc:
            self.mark_failed(exc)
            raise

    def start(self) -> None:
        """
        Start the provider.

        Lifecycle:

            initialize
                ↓
            connector.connect
                ↓
            RUNNING
        """

        if self.state == ProviderState.RUNNING:
            return

        try:
            if self.state == ProviderState.CREATED:
                self.initialize()

            self.connector.connect()

            self.mark_running()

        except Exception as exc:
            self.mark_failed(exc)
            raise

    def disconnect(self) -> None:
        try:
            self.connector.disconnect()

        finally:
            self.mark_stopped()

    def stop(self) -> None:
        if self.state in (
            ProviderState.STOPPED,
            ProviderState.CREATED,
        ):
            return

        try:
            self.connector.disconnect()

        except Exception as exc:
            self.mark_failed(exc)
            raise

        finally:
            if self.state != ProviderState.FAILED:
                self.mark_stopped()

    def close(self) -> None:
        try:
            self.connector.close()

        except Exception as exc:
            self.mark_failed(exc)
            raise

        finally:
            self.state = ProviderState.STOPPED

    # ------------------------------------------------------------------
    # Canonical acquisition
    # ------------------------------------------------------------------

    def acquire(self) -> Any:
        """
        Acquire provider-native data for GatewaySynchronizer.

        The connector's acquire() method is intentionally provider-neutral;
        the configured adapter remains responsible for provider-native I/O.
        """

        try:
            method = getattr(
                self.connector,
                "acquire",
                None,
            )

            if callable(method):
                result = method()

            else:
                result = self.connector.synchronize()

            self.statistics.acquisitions += 1

            return result

        except Exception as exc:
            self.mark_failed(exc)
            raise

    # ------------------------------------------------------------------
    # Compatibility synchronization
    # ------------------------------------------------------------------

    def synchronize(
        self,
    ) -> GatewayEvidencePackage:
        """
        Backward-compatible canonical package acquisition.

        Retained for legacy callers.

        New Gateway Engine orchestration should use
        GatewayEngine.synchronize_provider().
        """

        try:
            result = self.connector.synchronize()

            if not isinstance(
                result,
                GatewayEvidencePackage,
            ):
                raise TypeError(
                    "Connector synchronize() must return "
                    "GatewayEvidencePackage."
                )

            self.statistics.synchronizations += 1

            return result

        except Exception as exc:
            self.mark_failed(exc)
            raise

    # ------------------------------------------------------------------
    # State management
    # ------------------------------------------------------------------

    def mark_initialized(self) -> None:
        self.state = ProviderState.INITIALIZED

        self.statistics.initialized_at = (
            datetime.utcnow()
        )

    def mark_ready(self) -> None:
        self.state = ProviderState.READY

    def mark_running(self) -> None:
        self.state = ProviderState.RUNNING

        self.statistics.started_at = (
            datetime.utcnow()
        )

    def mark_stopped(self) -> None:
        self.state = ProviderState.STOPPED

        self.statistics.stopped_at = (
            datetime.utcnow()
        )

    def mark_failed(
        self,
        error: Exception | str,
    ) -> None:
        self.state = ProviderState.FAILED

        self.statistics.failures += 1

        self.statistics.last_error = str(
            error
        )

    # ------------------------------------------------------------------
    # Runtime
    # ------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        connector_status = {}

        if hasattr(
            self.connector,
            "status",
        ):
            connector_status = (
                self.connector.status()
            )

        return {
            "provider_name": self.provider_name,
            "gateway_type": self.gateway_type.value,
            "version": self.version,
            "state": self.state.value,
            "connector": connector_status,
        }

    def health(self) -> dict[str, Any]:
        connector_health = {}

        if hasattr(
            self.connector,
            "health",
        ):
            connector_health = (
                self.connector.health()
            )

        return {
            "provider_name": self.provider_name,
            "state": self.state.value,
            "synchronizations": (
                self.statistics.synchronizations
            ),
            "acquisitions": (
                self.statistics.acquisitions
            ),
            "failures": self.statistics.failures,
            "last_error": self.statistics.last_error,
            "connector": connector_health,
        }

    def capabilities(self) -> dict[str, Any]:
        connector_capabilities = {}

        if hasattr(
            self.connector,
            "capabilities",
        ):
            connector_capabilities = (
                self.connector.capabilities()
            )

        return {
            "descriptor": self.descriptor.to_dict(),
            "connector": connector_capabilities,
        }

    def diagnostics(self) -> dict[str, Any]:
        return {
            "provider": {
                "name": self.provider_name,
                "gateway_type": self.gateway_type.value,
                "version": self.version,
                "state": self.state.value,
            },
            "statistics": {
                "created_at": self.statistics.created_at,
                "initialized_at": (
                    self.statistics.initialized_at
                ),
                "started_at": self.statistics.started_at,
                "stopped_at": self.statistics.stopped_at,
                "synchronizations": (
                    self.statistics.synchronizations
                ),
                "acquisitions": (
                    self.statistics.acquisitions
                ),
                "failures": self.statistics.failures,
                "last_error": (
                    self.statistics.last_error
                ),
            },
            "health": self.health(),
            "capabilities": self.capabilities(),
        }


__all__ = [
    "ProviderState",
    "ProviderStatistics",
    "BaseGatewayProvider",
]