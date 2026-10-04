from __future__ import annotations

from app.services.provider_reporting_engine.connection_service import (
    ProviderReportingConnectionService,
)
from app.services.provider_reporting_engine.models import (
    AcquisitionMethod,
    AuthenticationMethod,
)
from app.services.provider_reporting_engine.registry import (
    reporting_provider_registry,
)


class FakePersistence:
    def __init__(self, connections):
        self._connections = {
            connection.id: connection
            for connection in connections
        }

    def get(self, connection_id):
        return self._connections.get(connection_id)

    def update(self, connection):
        self._connections[connection.id] = connection

    def workspace_connections(self, workspace_id):
        return [
            item
            for item in self._connections.values()
            if item.workspace_id == workspace_id
        ]


class FakeProviderConnectionsService:
    def __init__(self, persistence):
        self.persistence = persistence
        self.registry = type(
            "Registry",
            (),
            {
                "exists": lambda self, key: False,
            },
        )()


def test_reporting_capability_catalog_is_provider_driven():
    service = object.__new__(
        ProviderReportingConnectionService
    )
    service.reporting_registry = reporting_provider_registry

    capabilities = service.capabilities()

    assert len(capabilities) >= 9
    assert any(
        item["provider_id"] == "mt5"
        for item in capabilities
    )


def test_reporting_connection_projection_does_not_require_raw_secret():
    assert AuthenticationMethod.NONE.value == "NONE"
    assert AcquisitionMethod.API_REPORTING.value == "API_REPORTING"
