from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .exceptions import (
    ConfigurationError,
    UnsupportedAcquisitionMethodError,
    UnsupportedReportError,
)
from .models import (
    AcquisitionMethod,
    AuthenticationMethod,
    ProviderReportingConnection,
    ReportRequest,
)
from .registry import (
    ReportingProviderRegistry,
    reporting_provider_registry,
)


REPORTING_CONFIG_KEY = "provider_reporting"
REPORTING_CONNECTIONS_KEY = "connections"


class ProviderReportingConnectionService:
    """
    Application service for Provider Reporting connections.

    The existing ProviderConnection remains the canonical authenticated
    provider connection. Reporting connections are a governed projection
    attached to that connection; they do not create a second credential store.

    Sensitive values are intentionally not accepted by this service.
    ``credential_reference`` is only a reference to an existing server-side
    secret/authorization record.
    """

    def __init__(
        self,
        *,
        provider_connections_service=None,
        reporting_registry: ReportingProviderRegistry = (
            reporting_provider_registry
        ),
        reporting_engine=None,
    ) -> None:
        if provider_connections_service is None:
            from app.services.provider_connections.service import (
                provider_connections_service,
            )
        if reporting_engine is None:
            from .engine import provider_reporting_engine
            reporting_engine = provider_reporting_engine

        self.provider_connections_service = provider_connections_service
        self.provider_connections_persistence = (
            provider_connections_service.persistence
        )
        self.reporting_registry = reporting_registry
        self.reporting_engine = reporting_engine

    # ------------------------------------------------------------------
    # Canonical Provider Connection
    # ------------------------------------------------------------------

    def _load_provider_connection(
        self,
        *,
        workspace_id: int,
        provider_connection_id: str,
    ):
        connection = self.provider_connections_persistence.get(
            provider_connection_id
        )

        if connection is None:
            # The runtime registry may contain a connection which is not yet
            # present in the current process' persistence adapter.
            registry = self.provider_connections_service.registry
            if registry.exists(provider_connection_id):
                runtime = registry.get(provider_connection_id)
                connection = getattr(
                    runtime,
                    "connection",
                    runtime,
                )

        if connection is None:
            raise ConfigurationError(
                f"Provider connection '{provider_connection_id}' does not exist."
            )

        if int(connection.workspace_id) != int(workspace_id):
            raise ConfigurationError(
                "Provider connection does not belong to the requested workspace."
            )

        return connection

    # ------------------------------------------------------------------
    # Reporting Connection Projection
    # ------------------------------------------------------------------

    @staticmethod
    def _reporting_state(
        connection
    ) -> dict[str, Any]:
        configuration = (
            connection.configuration
            if isinstance(connection.configuration, dict)
            else {}
        )
        reporting = configuration.get(
            REPORTING_CONFIG_KEY,
            {},
        )
        if not isinstance(reporting, dict):
            return {}
        connections = reporting.get(
            REPORTING_CONNECTIONS_KEY,
            {},
        )
        return {
            "connections": dict(connections)
            if isinstance(connections, dict)
            else {},
        }

    def _persist_reporting_state(
        self,
        connection,
        state: dict[str, Any],
    ) -> None:
        configuration = (
            deepcopy(connection.configuration)
            if isinstance(connection.configuration, dict)
            else {}
        )

        existing = configuration.get(
            REPORTING_CONFIG_KEY,
            {},
        )
        if not isinstance(existing, dict):
            existing = {}

        existing[REPORTING_CONNECTIONS_KEY] = dict(
            state.get(
                "connections",
                {},
            )
        )
        configuration[REPORTING_CONFIG_KEY] = existing

        connection.configuration = configuration
        connection.updated_at = datetime.now(timezone.utc)
        self.provider_connections_persistence.update(
            connection
        )

        # Keep the process-local runtime registry synchronized where present.
        registry = self.provider_connections_service.registry
        if registry.exists(connection.id):
            runtime = registry.get(connection.id)
            runtime.connection = connection

    # ------------------------------------------------------------------
    # Capability / Report Catalog
    # ------------------------------------------------------------------

    def capabilities(self) -> list[dict[str, Any]]:
        return [
            self._serialize_capability(adapter)
            for adapter in self._registered_adapters()
        ]

    def _registered_adapters(self):
        """
        Resolve the canonical Provider Reporting adapter catalog.

        The current registry exposes ``descriptors()``. Earlier development
        revisions exposed ``adapters()``. Supporting both here keeps the
        application-service boundary stable while we finish the V2 rollout.
        """
        descriptors = getattr(
            self.reporting_registry,
            "descriptors",
            None,
        )
        if callable(descriptors):
            return descriptors()

        adapters = getattr(
            self.reporting_registry,
            "adapters",
            None,
        )
        if callable(adapters):
            return adapters()

        raise ConfigurationError(
            "Provider Reporting adapter registry does not expose a "
            "supported adapter catalog method."
        )

    def capability(
        self,
        provider: str,
    ) -> dict[str, Any]:
        adapter = self.reporting_registry.get(
            provider
        )
        return self._serialize_capability(
            adapter
        )

    @staticmethod
    def _enum_value(value: Any) -> Any:
        """
        Normalize Enum-backed and plain-string values at the API boundary.

        The Reporting Engine models normally expose Enum instances, but the
        live adapter catalog may contain legacy/string-backed values during
        rollout. Serialization must remain stable without weakening the
        underlying capability model.
        """
        return getattr(value, "value", value)

    @classmethod
    def _value_list(cls, values) -> list[Any]:
        return [cls._enum_value(value) for value in (values or ())]

    @classmethod
    def _provider_aliases(cls, adapter) -> list[str]:
        aliases = getattr(adapter, "provider_aliases", ())
        if callable(aliases):
            aliases = aliases()
        if not aliases:
            aliases = getattr(
                adapter.capability,
                "provider_aliases",
                (),
            )
        return [
            str(alias)
            for alias in (aliases or ())
            if alias not in (None, "")
        ]

    @classmethod
    def _acquisition_support(cls, adapter, report) -> tuple[Any, ...]:
        """
        Resolve the adapter's effective acquisition support.

        Newer adapters may compute effective support dynamically, while older
        definitions may expose it directly on ReportDefinition.
        """
        resolver = getattr(
            adapter,
            "effective_acquisition_support",
            None,
        )
        if callable(resolver):
            support = resolver(report)
        else:
            support = getattr(
                report,
                "acquisition_support",
                (),
            )

        return tuple(support or ())

    @classmethod
    def _serialize_capability(cls, adapter) -> dict[str, Any]:
        return {
            "provider_id": adapter.provider_id,
            "provider_name": adapter.provider_name,
            "provider_aliases": cls._provider_aliases(adapter),
            "platform_kind": cls._enum_value(adapter.platform_kind),
            "read_only": bool(adapter.capability.read_only),
            "requires_existing_provider_connection": bool(
                adapter.capability.requires_existing_provider_connection
            ),
            "acquisition_methods": cls._value_list(
                adapter.capability.acquisition_methods
            ),
            "authentication_methods": cls._value_list(
                adapter.capability.authentication_methods
            ),
            "reports": [
                {
                    "report_id": report.report_id,
                    "display_name": report.display_name,
                    "status": cls._enum_value(report.status),
                    "source_authority": cls._enum_value(
                        report.source_authority
                    ),
                    "formats": cls._value_list(report.formats),
                    "acquisition_methods": cls._value_list(
                        report.acquisition_methods
                    ),
                    "evidence_types": list(
                        report.evidence_types
                        or ()
                    ),
                    "evidence_classes": cls._value_list(
                        report.evidence_classes
                    ),
                    "historical": bool(report.historical),
                    "machine_readable": bool(report.machine_readable),
                    "description": report.description,
                    "acquisition_support": [
                        {
                            "method": cls._enum_value(item.method),
                            "status": cls._enum_value(item.status),
                            "source_kind": item.source_kind,
                            "source_authority": item.source_authority,
                            "provider_generated_artifact": bool(
                                item.provider_generated_artifact
                            ),
                            "required_connection_fields": list(
                                item.required_connection_fields or ()
                            ),
                            "description": item.description,
                        }
                        for item in cls._acquisition_support(
                            adapter,
                            report,
                        )
                    ],
                }
                for report in adapter.reports
            ],
            "description": adapter.capability.description,
        }

    @staticmethod
    def _account_id(connection) -> str | None:
        configuration = (
            connection.configuration
            if isinstance(connection.configuration, dict)
            else {}
        )
        credentials = configuration.get("credentials", {})
        if not isinstance(credentials, dict):
            credentials = {}
        for key in (
            "account_id",
            "account",
            "login",
            "account_number",
            "user",
            "ctid_trader_account_id",
            "ctidTraderAccountId",
        ):
            value = credentials.get(key)
            if value not in (None, ""):
                return str(value)
        return None

    @staticmethod
    def _canonical_credential_reference(
        connection,
        authentication_method: AuthenticationMethod,
    ) -> str | None:
        """
        Resolve a reporting credential reference from the canonical Provider
        Connection without copying or returning raw provider secrets.

        Provider Reporting is a governed projection of the existing canonical
        provider connection. Therefore an OAuth/API reporting connection created
        from an already-configured provider connection may use a stable reference
        to that canonical credential authority instead of forcing the browser to
        submit a second credential reference.
        """
        credentialed = {
            AuthenticationMethod.OAUTH.value,
            AuthenticationMethod.API_KEY.value,
            AuthenticationMethod.API_SECRET.value,
            AuthenticationMethod.SFTP_KEY.value,
        }
        if str(ProviderReportingConnectionService._enum_value(authentication_method)) not in credentialed:
            return None

        configuration = (
            connection.configuration
            if isinstance(connection.configuration, dict)
            else {}
        )
        if not isinstance(configuration, dict):
            configuration = {}

        # Prefer an existing explicit reference if the canonical connection
        # already exposes one. Never copy a raw secret into the reporting
        # connection record.
        explicit_reference = (
            configuration.get("credential_reference")
            or configuration.get("secret_reference")
        )
        if explicit_reference:
            return str(explicit_reference)

        credentials = configuration.get("credentials")
        if not isinstance(credentials, dict) or not credentials:
            return None

        return f"provider-connection:{connection.id}"

    # ------------------------------------------------------------------
    # CRUD-like operations
    # ------------------------------------------------------------------

    def create(
        self,
        *,
        workspace_id: int,
        provider_connection_id: str,
        acquisition_method: AcquisitionMethod,
        authentication_method: AuthenticationMethod,
        provider_account_id: str | None = None,
        credential_reference: str | None = None,
        authorized_scopes: list[str] | None = None,
    ) -> ProviderReportingConnection:
        connection = self._load_provider_connection(
            workspace_id=workspace_id,
            provider_connection_id=provider_connection_id,
        )

        adapter = self.reporting_registry.get(
            connection.provider
        )

        supported_acquisition_methods = {
            str(self._enum_value(method))
            for method in (
                adapter.capability.acquisition_methods
                or ()
            )
        }
        if (
            str(self._enum_value(acquisition_method))
            not in supported_acquisition_methods
        ):
            raise UnsupportedAcquisitionMethodError(
                f"{adapter.provider_name} does not support "
                f"{self._enum_value(acquisition_method)}."
            )

        supported_authentication_methods = {
            str(self._enum_value(method))
            for method in (
                adapter.capability.authentication_methods
                or ()
            )
        }
        if (
            str(self._enum_value(authentication_method))
            not in supported_authentication_methods
        ):
            raise ConfigurationError(
                f"{adapter.provider_name} does not declare authentication "
                f"method '{self._enum_value(authentication_method)}'."
            )

        credentialed_authentication_values = {
            AuthenticationMethod.OAUTH.value,
            AuthenticationMethod.API_KEY.value,
            AuthenticationMethod.API_SECRET.value,
            AuthenticationMethod.SFTP_KEY.value,
        }
        effective_credential_reference = credential_reference
        if (
            str(self._enum_value(authentication_method))
            in credentialed_authentication_values
            and not effective_credential_reference
        ):
            effective_credential_reference = self._canonical_credential_reference(
                connection,
                authentication_method,
            )

        if (
            str(self._enum_value(authentication_method))
            in credentialed_authentication_values
            and not effective_credential_reference
        ):
            raise ConfigurationError(
                "No credential reference is available on the canonical "
                "Provider Connection. Create or authorize the provider "
                "connection first; raw secrets are not accepted by the "
                "Provider Reporting Connection API."
            )

        existing_account = (
            provider_account_id
            or self._account_id(connection)
        )

        reporting_connection = ProviderReportingConnection(
            connection_id=(
                f"rpt:{workspace_id}:"
                f"{uuid4()}"
            ),
            workspace_id=workspace_id,
            provider_id=adapter.provider_id,
            provider_account_id=existing_account,
            acquisition_method=acquisition_method,
            authentication_method=authentication_method,
            credential_reference=effective_credential_reference,
            authorized_scopes=tuple(
                sorted(
                    set(
                        authorized_scopes
                        or []
                    )
                )
            ),
            status="CONNECTED",
            health=str(
                connection.health.value
            ),
            capability_snapshot={
                "provider": self._serialize_capability(
                    adapter
                ),
                "provider_connection_id": connection.id,
            },
        )

        issues = reporting_connection.validate()
        if issues:
            raise ConfigurationError(
                "; ".join(issues)
            )

        state = self._reporting_state(
            connection
        )
        connections = state["connections"]
        connections[
            reporting_connection.connection_id
        ] = self._serialize_reporting_connection(
            reporting_connection,
            provider_connection_id=connection.id,
        )
        state["connections"] = connections
        self._persist_reporting_state(
            connection,
            state,
        )

        return reporting_connection

    def list(
        self,
        *,
        workspace_id: int,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []

        connections = (
            self.provider_connections_persistence.workspace_connections(
                workspace_id
            )
        )

        for connection in connections:
            state = self._reporting_state(
                connection
            )
            for reporting_connection_id, item in (
                state["connections"].items()
            ):
                rows.append(
                    {
                        **dict(item),
                        "provider_connection_id": connection.id,
                    }
                )

        rows.sort(
            key=lambda item: (
                item.get("created_at")
                or "",
                item.get("connection_id")
                or "",
            )
        )
        return rows

    def get(
        self,
        *,
        workspace_id: int,
        reporting_connection_id: str,
    ) -> dict[str, Any]:
        for item in self.list(
            workspace_id=workspace_id
        ):
            if (
                item.get("connection_id")
                == reporting_connection_id
            ):
                return item

        raise ConfigurationError(
            f"Provider Reporting connection "
            f"'{reporting_connection_id}' does not exist."
        )

    def reports(
        self,
        *,
        workspace_id: int,
        reporting_connection_id: str,
    ) -> list[dict[str, Any]]:
        item = self.get(
            workspace_id=workspace_id,
            reporting_connection_id=reporting_connection_id,
        )
        return self.capability(
            item["provider_id"]
        )["reports"]

    # ------------------------------------------------------------------
    # MT4 Reporting Bridge Provisioning
    # ------------------------------------------------------------------

    def build_reporting_bridge_artifact(
        self,
        *,
        workspace_id: int,
        reporting_connection_id: str,
    ) -> tuple[str, bytes, str]:
        """Build the personalized MT4 Provider Reporting bridge.

        The bridge reuses the pairing credential already owned by the
        canonical Provider Connection; Provider Reporting does not create a
        second pairing credential.
        """
        reporting_connection = self.get(
            workspace_id=workspace_id,
            reporting_connection_id=reporting_connection_id,
        )
        provider_id = str(reporting_connection.get("provider_id") or "").strip().lower()
        if provider_id not in {"mt4", "metatrader 4"}:
            raise ConfigurationError(
                "The MT4 Provider Reporting bridge is only available for MetaTrader 4."
            )
        provider_connection_id = reporting_connection.get("provider_connection_id")
        if not provider_connection_id:
            raise ConfigurationError(
                "Provider Reporting connection is not attached to a canonical Provider Connection."
            )
        provider_connection = self._load_provider_connection(
            workspace_id=workspace_id,
            provider_connection_id=provider_connection_id,
        )
        configuration = (
            provider_connection.configuration
            if isinstance(provider_connection.configuration, dict)
            else {}
        )
        bridge_configuration = configuration.get("bridge", {})
        if not isinstance(bridge_configuration, dict):
            bridge_configuration = {}
        pairing_token = bridge_configuration.get("pairing_token")
        if not pairing_token:
            raise ConfigurationError(
                "The canonical MT4 Provider Connection has no active bridge pairing credential. "
                "Recreate or re-pair the MT4 connection before downloading the Reporting Bridge."
            )
        from app.services.provider_connections.bridge_artifact_generator import (
            build_mql4_reporting_artifact,
        )
        safe_name = "".join(
            ch if ch.isalnum() or ch in {"-", "_"} else "_"
            for ch in str(provider_connection.connection_name or "connection")
        ).strip("_") or "connection"
        artifact = build_mql4_reporting_artifact(
            token=str(pairing_token),
            filename=f"TTLProviderReportingBridge_{safe_name}.mq4",
        )
        return artifact.filename, artifact.content, "application/octet-stream"

    # ------------------------------------------------------------------
    # Synchronization
    # ------------------------------------------------------------------

    def synchronize(
        self,
        *,
        workspace_id: int,
        reporting_connection_id: str,
        report_id: str,
        period_start=None,
        period_end=None,
        parameters: dict[str, Any] | None = None,
        artifact_integrity_runtime=None,
        artifact_integrity_actor_user_id: int | None = None,
        artifact_integrity_classification: str | None = None,
    ) -> dict[str, Any]:
        item = self.get(
            workspace_id=workspace_id,
            reporting_connection_id=reporting_connection_id,
        )

        provider_connection_id = item[
            "provider_connection_id"
        ]

        adapter = self.reporting_registry.get(
            item["provider_id"]
        )

        if not adapter.has_report(
            report_id
        ):
            raise UnsupportedReportError(
                f"Provider '{item['provider_id']}' does not declare "
                f"report '{report_id}'."
            )

        report = adapter.get_report(
            report_id
        )

        requested_acquisition_method = AcquisitionMethod(
            item["acquisition_method"]
        )
        supported_report_acquisition_methods = {
            str(self._enum_value(method))
            for method in (
                report.acquisition_methods
                or ()
            )
        }
        if (
            requested_acquisition_method.value
            not in supported_report_acquisition_methods
        ):
            raise UnsupportedAcquisitionMethodError(
                f"Report '{report_id}' does not support "
                f"{item['acquisition_method']}."
            )

        # Resolve account identity from the reporting projection first, then
        # fall back to the authoritative canonical Provider Connection.  This
        # repairs reporting connections created before the canonical account
        # identity was persisted during Desktop verification.
        resolved_account_id = item.get("provider_account_id")
        if resolved_account_id in (None, ""):
            provider_connection = self._load_provider_connection(
                workspace_id=workspace_id,
                provider_connection_id=provider_connection_id,
            )
            resolved_account_id = self._account_id(provider_connection)

            if resolved_account_id not in (None, ""):
                provider_connection = self._load_provider_connection(
                    workspace_id=workspace_id,
                    provider_connection_id=provider_connection_id,
                )
                state = self._reporting_state(provider_connection)
                record = state["connections"].get(reporting_connection_id)
                if isinstance(record, dict) and record.get("provider_account_id") in (None, ""):
                    record["provider_account_id"] = str(resolved_account_id)
                    state["connections"][reporting_connection_id] = record
                    self._persist_reporting_state(provider_connection, state)

        # Resolve PSC from the canonical Provider Connection. Reporting is a
        # provider-report projection of the same source context, never a second
        # source identity.
        psc_id = None
        try:
            from app.services.provider_source_context.service import (
                provider_source_context_service,
            )
            psc = provider_source_context_service.get_for_provider_connection(
                workspace_id=workspace_id,
                provider_connection_id=provider_connection_id,
            )
            psc_id = psc.psc_id if psc else None
        except Exception:
            # Preserve the existing reporting boundary; missing PSC is surfaced
            # by the integration/coverage layer rather than blocking acquisition.
            psc_id = None

        report_parameters = dict(parameters or {})
        if psc_id:
            report_parameters["provider_source_context_id"] = psc_id

        request = ReportRequest(
            connection_id=provider_connection_id,
            provider_id=item["provider_id"],
            report_id=report_id,
            workspace_id=workspace_id,
            acquisition_method=requested_acquisition_method,
            account_id=(
                str(resolved_account_id)
                if resolved_account_id not in (None, "")
                else None
            ),
            period_start=period_start,
            period_end=period_end,
            parameters=report_parameters,
        )

        session, package, sync_result = (
            self.reporting_engine.acquire(
                request,
                artifact_integrity_runtime=artifact_integrity_runtime,
                actor_user_id=artifact_integrity_actor_user_id,
                artifact_integrity_classification=artifact_integrity_classification,
                reporting_connection_id=reporting_connection_id,
            )
        )

        # Persist last successful sync without touching secret material.
        provider_connection = (
            self._load_provider_connection(
                workspace_id=workspace_id,
                provider_connection_id=provider_connection_id,
            )
        )
        state = self._reporting_state(
            provider_connection
        )
        record = state["connections"][
            reporting_connection_id
        ]

        # Provider Reporting connections may initially lack account identity
        # because some gateway/broker connections do not require account ID as a
        # connection credential. Once a successful provider-generated report
        # returns a unique account ID, bind that identity to the reporting
        # connection without overwriting a pre-existing identity.
        reported_account_ids = {
            str(value).strip()
            for value in (
                [package.metadata.get("provider_account_id")]
                + [getattr(item, "provider_account_id", None) for item in package.evidence]
            )
            if value not in (None, "")
        }
        if len(reported_account_ids) == 1:
            reported_account_id = next(iter(reported_account_ids))
            existing_reporting_account = record.get("provider_account_id")
            if existing_reporting_account in (None, ""):
                record["provider_account_id"] = reported_account_id

        record["last_successful_sync"] = (
            session.completed_at.isoformat()
            if session.completed_at
            else datetime.now(
                timezone.utc
            ).isoformat()
        )
        record["status"] = "CONNECTED"
        record["health"] = "HEALTHY"
        record["last_sync"] = {
            "status": self._enum_value(session.status),
            "report_id": report_id,
            "artifact_id": session.artifact_id,
            "package_id": session.package_id,
            "evidence_count": len(
                package.evidence
            ),
        }
        provider_reporting_lineage = package.metadata.get("provider_reporting_artifact_lineage")
        if isinstance(provider_reporting_lineage, dict):
            record["last_sync"]["provider_reporting_artifact_lineage"] = provider_reporting_lineage
        state["connections"][
            reporting_connection_id
        ] = record
        self._persist_reporting_state(
            provider_connection,
            state,
        )

        return {
            "success": True,
            "connection_id": reporting_connection_id,
            "provider_connection_id": provider_connection_id,
            "provider_source_context_id": psc_id,
            "provider": item["provider_id"],
            "provider_account_id": record.get("provider_account_id"),
            "report_id": report_id,
            "status": self._enum_value(session.status),
            "session_id": session.session_id,
            "artifact_id": session.artifact_id,
            "package_id": session.package_id,
            "evidence_count": len(
                package.evidence
            ),
            "source_artifact_hashes": sorted(
                {
                    evidence.artifact_hash
                    for evidence in package.evidence
                }
            ),
            "provider_reporting_artifact_lineage": provider_reporting_lineage,
            "synchronization_result": _safe_summary(
                sync_result
            ),
        }

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    @staticmethod
    def _serialize_reporting_connection(
        connection: ProviderReportingConnection,
        *,
        provider_connection_id: str,
    ) -> dict[str, Any]:
        return {
            "connection_id": connection.connection_id,
            "provider_connection_id": provider_connection_id,
            "workspace_id": connection.workspace_id,
            "provider_id": connection.provider_id,
            "provider_account_id": connection.provider_account_id,
            "acquisition_method": ProviderReportingConnectionService._enum_value(
                connection.acquisition_method
            ),
            "authentication_method": ProviderReportingConnectionService._enum_value(
                connection.authentication_method
            ),
            # Credential references remain server-side only and are never
            # returned to the frontend.
            "authorized_scopes": list(
                connection.authorized_scopes
            ),
            "status": connection.status,
            "health": connection.health,
            "capability_snapshot": dict(
                connection.capability_snapshot
            ),
            "created_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "updated_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "last_successful_sync": None,
            "last_sync": None,
        }


def _safe_summary(
    value: Any,
) -> Any:
    if value is None:
        return None

    if isinstance(
        value,
        (str, int, float, bool),
    ):
        return value

    if isinstance(
        value,
        dict,
    ):
        return {
            str(key): _safe_summary(
                item
            )
            for key, item in value.items()
            if str(key).lower()
            not in {
                "raw_payload",
                "credentials",
                "api_key",
                "api_secret",
                "access_token",
                "refresh_token",
            }
        }

    if isinstance(
        value,
        (list, tuple),
    ):
        return [
            _safe_summary(
                item
            )
            for item in value[:50]
        ]

    return str(value)
