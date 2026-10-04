from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .connectors import (
    Connector,
    DelegatingCredentialConnector,
    ManualUploadConnector,
    PortalExportConnector,
)
from .models import AcquisitionMethod


@dataclass(frozen=True, slots=True)
class ProviderConnectorFactory:
    """
    Selects a connector from provider capability/acquisition method.

    Credentialed remote connectors remain an integration boundary until
    TTL's existing secure provider-connection storage is wired here.
    """

    remote_fetchers: dict[
        AcquisitionMethod, Callable
    ] | None = None

    def create(self, method: AcquisitionMethod) -> Connector:
        if method is AcquisitionMethod.PORTAL_EXPORT:
            return PortalExportConnector()
        if method is AcquisitionMethod.MANUAL_UPLOAD:
            return ManualUploadConnector()

        fetcher = None
        if self.remote_fetchers:
            fetcher = self.remote_fetchers.get(method)

        return DelegatingCredentialConnector(
            acquisition_method=method,
            fetcher=fetcher,
        )
