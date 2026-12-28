"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

Desktop Trading Engine

Canonical Desktop Connector
"""

from __future__ import annotations

from typing import Any

from .adapters.base_adapter import BaseDesktopAdapter
from .connectors import (
    BaseConnector,
    ConnectorConfiguration,
)
from .exceptions import ConnectionError as UEAConnectionError
from .translators import BaseTranslator


class DesktopConnector(BaseConnector):
    """
    Universal connector for every supported desktop trading platform.

    A DesktopConnector is composed of:

        • Adapter
        • Translator
        • Configuration

    making it capable of synchronizing any supported broker
    without requiring provider-specific connector classes.

    Responsibilities
    ----------------

    • Manage adapter lifecycle
    • Acquire native platform evidence
    • Delegate translation to BaseConnector

    Never performs:

    • Translation
    • Validation
    • Verification
    • Business logic
    """

    def __init__(
        self,
        *,
        adapter: BaseDesktopAdapter,
        translator: BaseTranslator,
        configuration: ConnectorConfiguration,
    ) -> None:

        super().__init__(
            configuration=configuration,
            translator=translator,
        )

        self.adapter = adapter

        self.provider_name = adapter.provider_name
        self.provider_version = adapter.provider_version

    # ==============================================================
    # Lifecycle
    # ==============================================================

    def connect(self) -> None:
        self.adapter.connect()
        self._connected = True

    def disconnect(self) -> None:
        self.adapter.disconnect()
        self._connected = False

    def is_connected(self) -> bool:
        return self.adapter.is_connected()

    # ==============================================================
    # Acquisition
    # ==============================================================

    def acquire(self) -> Any:
        """
        Acquire native provider evidence.

        The adapter returns the canonical acquisition payload.
        BaseConnector subsequently performs translation.
        """

        return self.adapter.acquire()

    def synchronize(self):
        """
        Synchronize with one bounded MT5 stale-session recovery.

        BaseConnector checks liveness immediately before acquisition. A
        transiently stale MT5 heartbeat clears the bridge's cached session
        and causes that preflight check to raise ConnectionError. For MT5
        only, perform one fresh client handshake using the adapter's existing
        connection-scoped bridge credential, then retry synchronization once.

        The bridge handshake can only reattach to an already-active EA session
        for this Provider Connection. It does not create a terminal session,
        perform broker login, or accept/store broker credentials. All other
        providers and all non-liveness failures retain the base behavior.
        """

        try:
            return super().synchronize()
        except UEAConnectionError as exc:
            provider = "".join(str(self.provider_name or "").casefold().split())
            stale_preflight = str(exc) == f"{self.provider_name} connector is not connected."
            if provider not in {"metatrader5", "mt5"} or not stale_preflight:
                raise

            # MT5Bridge.connect() performs a connection-scoped handshake.
            # The server returns the existing live EA session, if available.
            self.connect()

            # Deliberately outside the try block: no second reconnect attempt
            # is possible if the retried preflight check still reports stale.
            return super().synchronize()

    # ==============================================================
    # Convenience
    # ==============================================================

    @property
    def connected(self) -> bool:
        return self.is_connected()

    @property
    def adapter_name(self) -> str:
        return self.adapter.provider_name

    @property
    def adapter_version(self) -> str:
        return self.adapter.provider_version

    def reconnect(self) -> None:
        self.disconnect()
        self.connect()

    def __repr__(self) -> str:

        return (
            f"{self.__class__.__name__}("
            f"provider={self.provider_name!r}, "
            f"version={self.provider_version!r})"
        )
