from __future__ import annotations

from typing import Any

from .exceptions import (
    ConfigurationError,
    ProviderReportingConnectionError,
)


class ProviderConnectionResolver:
    """
    Resolve the existing TTL Provider Connections domain.

    Provider Reporting never creates or owns a second ProviderConnection registry.
    Resolution first uses the canonical process-local registry when available,
    then falls back to the canonical Provider Connections persistence service.
    That fallback is important after application reloads where the runtime
    registry may not yet have been repopulated even though the connection is
    durably available to the Provider Connections application service.
    """

    def __init__(
        self,
        registry: Any | None = None,
        provider_connections_service: Any | None = None,
    ) -> None:
        self.registry = registry
        self.provider_connections_service = provider_connections_service

    def _registry(self):
        """Return the existing canonical Provider Connections registry."""
        if self.registry is None:
            try:
                from app.services.provider_connections import registry as registry_module
            except Exception as exc:
                raise ProviderReportingConnectionError(
                    "Canonical Provider Connections registry is unavailable."
                ) from exc

            canonical = getattr(registry_module, "connection_registry", None)
            if canonical is None:
                canonical = getattr(
                    registry_module,
                    "provider_connection_registry",
                    None,
                )

            if canonical is not None:
                self.registry = canonical

        return self.registry

    def _provider_connections_service(self):
        """Return the existing canonical Provider Connections application service."""
        if self.provider_connections_service is None:
            try:
                from app.services.provider_connections.service import (
                    provider_connections_service,
                )
            except Exception as exc:
                raise ProviderReportingConnectionError(
                    "Canonical Provider Connections service is unavailable."
                ) from exc
            self.provider_connections_service = provider_connections_service
        return self.provider_connections_service

    def _resolve_from_persistence(self, connection_id: str):
        """
        Resolve through the canonical Provider Connections persistence boundary.

        This does not create a second store. It uses the exact persistence
        service already used by the Provider Connections domain.
        """
        service = self._provider_connections_service()
        persistence = getattr(service, "persistence", None)
        if persistence is None:
            return None

        try:
            connection = persistence.get(connection_id)
        except Exception as exc:
            raise ProviderReportingConnectionError(
                f"Unable to resolve Provider Connection '{connection_id}' "
                "through the canonical persistence service."
            ) from exc

        return connection

    def resolve(self, connection_id: str):
        if not connection_id:
            raise ConfigurationError("connection_id is required")

        registry = self._registry()

        # Fast path: use the canonical runtime registry when it is populated.
        if registry is not None:
            try:
                if registry.exists(connection_id):
                    runtime = registry.get(connection_id)
                    return getattr(runtime, "connection", runtime)
            except Exception:
                # Persistence remains the authoritative fallback. Do not turn a
                # stale/partially initialized runtime registry into a false 404.
                pass

        # Durable path: resolve the same connection through Provider Connections'
        # own persistence service. This is still the canonical connection domain,
        # not a reporting-owned registry or credential store.
        connection = self._resolve_from_persistence(connection_id)
        if connection is not None:
            return connection

        raise KeyError(
            f"Provider connection '{connection_id}' does not exist."
        )

    @staticmethod
    def account_id(connection) -> str | None:
        configuration = (
            connection.configuration
            if isinstance(connection.configuration, dict)
            else {}
        )
        credentials = configuration.get("credentials", {})
        if not isinstance(credentials, dict):
            return None

        for key in (
            "account_id",
            "account",
            "login",
            "account_number",
            "user",
        ):
            value = credentials.get(key)
            if value not in (None, ""):
                return str(value)
        return None
