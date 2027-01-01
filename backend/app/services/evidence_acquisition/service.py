"""
Trading Truth Layer (TTL)

Evidence Acquisition

Application Service

Institutional application service responsible for exposing
Evidence Acquisition capabilities to the API layer.

Responsibilities
----------------
• Aggregate runtime information
• Aggregate bridge information
• Aggregate provider information
• Produce frontend view models

This service intentionally DOES NOT:

• acquire evidence
• synchronize providers
• normalize evidence
• validate evidence
• publish evidence
• verify evidence

Those responsibilities remain inside the Runtime,
Acquisition Bridge and Universal Evidence Adapter.
"""

from __future__ import annotations

from dataclasses import asdict
from dataclasses import dataclass
from typing import Any
from typing import Dict

from sqlalchemy import case, distinct, func

from app.models.evidence_registry import EvidenceRegistryModel

from .acquisition_bridge import (
    AcquisitionBridge,
    BridgeHealth,
    BridgeStatistics,
)

from .provider_registry import (
    ProviderStatistics,
)

from .runtime import (
    EvidenceAcquisitionRuntime,
    RuntimeStatistics,
)

from app.services.provider_connections.service import (
    provider_connections_service,
)
from .desktop_provider_catalogue import PROVIDER_NAMES_BY_ENGINE
from .provider_identity import (
    TransportIdentity,
    normalize_engine_id,
    resolve_provider_identity,
)
from .provider_runtime_capability import evaluate_provider_runtime_readiness


# ============================================================================
# View Models
# ============================================================================


@dataclass(slots=True)
class EngineSummary:

    registered: bool

    healthy: bool


@dataclass(slots=True)
class OverviewSummary:

    summary: Dict[str, Any]

    runtime: Dict[str, Any]

    providers: Dict[str, Any]

    bridge: Dict[str, Any]

    engines: Dict[str, EngineSummary]


# ============================================================================
# Service
# ============================================================================


class EvidenceAcquisitionService:
    """
    Canonical application service for Evidence Acquisition.

    The frontend should communicate only with this service.
    """

    def __init__(
        self,
        runtime: EvidenceAcquisitionRuntime,
        bridge: AcquisitionBridge,
    ) -> None:

        self.runtime = runtime

        self.bridge = bridge

    # ------------------------------------------------------------------
    # Overview
    # ------------------------------------------------------------------

    @staticmethod
    def _overview_engine_key(value: Any) -> str:
        canonical = normalize_engine_id(value)
        if canonical:
            return canonical
        raw = str(value or "unclassified").strip().lower()
        return {
            "desktop": "desktop_trading",
            "desktop_trading_engine": "desktop_trading",
            "gateway": "gateway",
            "gateway_engine": "gateway",
            "gateway_trading_engine": "gateway",
            "financial": "financial",
            "financial_engine": "financial",
        }.get(raw, raw or "unclassified")

    def overview_sources_readonly(
        self,
        workspace_id: int,
        *,
        db,
    ) -> dict[str, Any]:
        """Return source identities and grouped connection state without mutations.

        Unlike ``sources()``, this method does not call the Provider Connections
        runtime hydration path. It uses a bounded persistence aggregate on the
        already-authorized request Session and never invokes stale-sync recovery,
        Provider Source Context repair, external provider connection, or runtime
        registry hydration.
        """
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
            raise ValueError("A positive integer workspace_id is required.")

        # Catalogue identity, process-local runtime registration, adapter
        # certification and persisted connections are distinct facts.
        catalogue_entries = [
            (engine, name)
            for engine, names in PROVIDER_NAMES_BY_ENGINE.items()
            for name in names
        ]
        def canonical_provider_key(value: Any, engine: str) -> str:
            """Use canonical provider/transport IDs, retaining unknown legacy keys."""
            engine_id = normalize_engine_id(engine)
            if engine_id:
                identity = resolve_provider_identity(value, engine_hint=engine_id)
                if identity is not None:
                    if isinstance(identity, TransportIdentity):
                        return f"transport:{identity.transport_id}"
                    return f"provider:{identity.provider_id}"
            normalized = "".join(
                character
                for character in str(value or "").casefold()
                if character.isalnum()
            )
            return normalized

        def identity_projection(value: Any, engine: str) -> dict[str, Any]:
            engine_id = normalize_engine_id(engine)
            if not engine_id:
                return {}
            identity = resolve_provider_identity(value, engine_hint=engine_id)
            if identity is None:
                return {}
            if isinstance(identity, TransportIdentity):
                return {
                    "provider_id": None,
                    "identity_kind": "transport",
                    "transport_id": identity.transport_id,
                    "engine_id": identity.engine_id,
                    "target": False,
                    "maturity": "transport_only",
                    "pack": "transport",
                    "legacy_provider_code": None,
                }
            return {
                "provider_id": identity.provider_id,
                "identity_kind": "provider",
                "transport_id": None,
                "engine_id": identity.engine_id,
                "target": identity.target,
                "maturity": identity.maturity,
                "pack": identity.pack,
                "legacy_provider_code": identity.legacy_provider_code,
            }

        catalogue_display_names = {
            (engine, canonical_provider_key(name, engine)): str(name).strip()
            for engine, name in catalogue_entries
            if str(name).strip()
        }
        catalogue_keys = set(catalogue_display_names)
        provider_registry: dict[tuple[str, str], dict[str, Any]] = {}

        # Inspect the engine-owned provider registries independently from the
        # shared runtime ProviderRegistry. Desktop's registry contains provider
        # descriptors; Gateway and Financial expose their registered providers.
        engine_registry_keys: set[tuple[str, str]] = set()

        def add_engine_registry_names(engine_key: str, names: Any) -> None:
            if callable(names):
                try:
                    names = names()
                except Exception:
                    return
            if not isinstance(names, (list, tuple, set)):
                return
            for value in names:
                name = str(value or "").strip()
                if name:
                    engine_registry_keys.add((engine_key, canonical_provider_key(name, engine_key)))

        desktop_engine = getattr(self.bridge, "desktop_engine", None)
        desktop_registry = getattr(desktop_engine, "registry", None)
        if desktop_registry is not None:
            descriptors = getattr(desktop_registry, "descriptors", None)
            if callable(descriptors):
                try:
                    add_engine_registry_names(
                        "desktop_trading",
                        [
                            getattr(item, "name", None)
                            for item in descriptors()
                        ],
                    )
                except Exception:
                    pass

        gateway_engine = getattr(self.bridge, "gateway_engine", None)
        if gateway_engine is not None:
            gateway_registry = getattr(gateway_engine, "registry", None)
            provider_names = getattr(gateway_registry, "provider_names", None)
            add_engine_registry_names("gateway", provider_names)

        financial_engine = getattr(self.bridge, "financial_engine", None)
        if financial_engine is not None:
            financial_names = getattr(financial_engine, "providers", None)
            add_engine_registry_names("financial", financial_names)

        # Process-local provider registry is the authority for central
        # runtime records and certification. It remains separate from the
        # native engine-owned registry entries above.
        # registration and certification. Do not infer either from a catalogue
        # entry or from the presence of a provider-specific adapter module.
        try:
            provider_records = self.runtime.providers.providers()
        except Exception:
            provider_records = ()

        for provider in provider_records:
            name = str(getattr(provider, "name", "") or "").strip()
            engine = self._overview_engine_key(getattr(provider, "engine", None))
            if not name:
                continue
            key = (engine, canonical_provider_key(name, engine))
            existing = provider_registry.get(key)
            provider_registry[key] = {
                **(existing or {}),
                **identity_projection(name, engine),
                "name": catalogue_display_names.get(key, name),
                "engine": engine,
                "provider_type": str(
                    getattr(provider, "metadata", {}).get("provider_type", "Trading provider")
                    if isinstance(getattr(provider, "metadata", {}), dict)
                    else "Trading provider"
                ),
                "catalogue_registered": key in catalogue_keys,
                "registry_registered": True,
                "engine_registry_registered": key in engine_registry_keys,
                "certified": bool(getattr(provider, "certified", False)),
                "registry_state": str(
                    getattr(getattr(provider, "state", None), "value", getattr(provider, "state", "unknown"))
                ),
            }

        # Complete supported-identity directory across all three engines.
        # Catalogue presence is not runtime registration or certification.
        for engine, names in PROVIDER_NAMES_BY_ENGINE.items():
            for provider_name in names:
                name = str(provider_name or "").strip()
                if not name:
                    continue
                key = (engine, canonical_provider_key(name, engine))
                provider_registry.setdefault(
                    key,
                    {
                        **identity_projection(name, engine),
                        "name": name,
                        "engine": engine,
                        "provider_type": (
                            "Trading provider" if engine == "desktop_trading"
                            else "Gateway provider" if engine == "gateway"
                            else "Financial provider"
                        ),
                        "catalogue_registered": True,
                        "registry_registered": False,
                        "engine_registry_registered": key in engine_registry_keys,
                        "certified": False,
                        "registry_state": "catalogue_only",
                    },
                )

        connection_rows = provider_connections_service.workspace_connection_summary_readonly(
            workspace_id,
            db=db,
        )
        normalized_connections: list[dict[str, Any]] = []
        for item in connection_rows:
            if not isinstance(item, dict):
                raise TypeError("Provider Connection aggregate row is invalid.")
            engine = self._overview_engine_key(item.get("engine"))
            provider_name = str(item.get("provider") or "").strip()
            key = (engine, canonical_provider_key(provider_name, engine))
            definition = provider_registry.setdefault(key, {
                **identity_projection(provider_name, engine),
                "name": provider_name,
                "engine": engine,
                "provider_type": "Trading provider",
                "catalogue_registered": False,
                "registry_registered": False,
                "engine_registry_registered": key in engine_registry_keys,
                "certified": False,
                "registry_state": "persisted_only",
            })
            normalized_connections.append({
                "engine": engine,
                "provider": provider_name,
                "provider_id": definition.get("provider_id"),
                "identity_kind": definition.get("identity_kind", "provider"),
                "transport_id": definition.get("transport_id"),
                "engine_id": definition.get("engine_id"),
                "target": definition.get("target"),
                "maturity": definition.get("maturity", "legacy_unclassified"),
                "pack": definition.get("pack"),
                "legacy_provider_code": definition.get("legacy_provider_code"),
                "provider_type": str(definition.get("provider_type") or "Trading provider"),
                "catalogue_registered": bool(definition.get("catalogue_registered", False)),
                "registry_registered": bool(definition.get("registry_registered", False)),
                "engine_registry_registered": bool(definition.get("engine_registry_registered", False)),
                "certified": bool(definition.get("certified", False)),
                "registry_state": str(definition.get("registry_state") or "not_registered"),
                "configured_connections": int(item.get("configured_connections") or 0),
                "connected_connections": int(item.get("connected_connections") or 0),
                "healthy_connections": int(item.get("healthy_connections") or 0),
                "synchronizing_connections": int(item.get("synchronizing_connections") or 0),
                "failed_connections": int(item.get("failed_connections") or 0),
                "verified_connections": int(item.get("verified_connections") or 0),
                "synchronization_count": int(item.get("synchronization_count") or 0),
                "successful_synchronizations": int(item.get("successful_synchronizations") or 0),
                "failed_synchronizations": int(item.get("failed_synchronizations") or 0),
                "evidence_packages": int(item.get("evidence_packages") or 0),
                "latest_synchronization": item.get("latest_synchronization"),
                "latest_connection_record_updated_at": item.get("latest_connection_record_updated_at"),
            })

        # Derive adapter readiness independently from runtime registration,
        # adapter certification and workspace connection state. This is a
        # bounded local contract evaluation: no provider is initialized,
        # contacted, or probed by this read-only projection.
        def readiness_join_key(
            *,
            engine: str,
            provider_id: Any = None,
            identity_kind: Any = None,
            transport_id: Any = None,
            name: Any = None,
        ) -> tuple[str, str]:
            if str(provider_id or "").strip():
                identity_key = f"provider:{str(provider_id).strip()}"
            elif identity_kind == "transport" and str(transport_id or "").strip():
                identity_key = f"transport:{str(transport_id).strip()}"
            else:
                canonical = canonical_provider_key(name, engine)
                identity_key = (
                    canonical if canonical.startswith(("provider:", "transport:"))
                    else f"legacy:{canonical}"
                )
            return engine, identity_key

        normalized_connection_by_key = {
            readiness_join_key(
                engine=row["engine"],
                provider_id=row.get("provider_id"),
                identity_kind=row.get("identity_kind"),
                transport_id=row.get("transport_id"),
                name=row.get("provider"),
            ): row
            for row in normalized_connections
        }
        for definition in provider_registry.values():
            engine = str(definition.get("engine") or "")
            name = str(definition.get("name") or "")
            key = readiness_join_key(
                engine=engine,
                provider_id=definition.get("provider_id"),
                identity_kind=definition.get("identity_kind"),
                transport_id=definition.get("transport_id"),
                name=name,
            )
            connection = normalized_connection_by_key.get(key, {})
            connection_state = (
                "failed" if int(connection.get("failed_connections") or 0) > 0
                else "connected" if int(connection.get("connected_connections") or 0) > 0
                else "configured" if int(connection.get("configured_connections") or 0) > 0
                else "not_configured"
            )
            definition["adapter_readiness"] = evaluate_provider_runtime_readiness(
                name,
                engine_hint=engine,
                runtime_registered=bool(definition.get("registry_registered", False)),
                connection_state=connection_state,
                engine_registry_registered=bool(definition.get("engine_registry_registered", False)),
                certified=bool(definition.get("certified", False)),
            )
            definition["readiness_state"] = definition["adapter_readiness"]["readiness_state"]
            definition["new_connection_eligible"] = bool(
                definition["adapter_readiness"]["new_connection_eligible"]
            )
            definition["connection_test_eligible"] = bool(
                definition["adapter_readiness"]["connection_test_eligible"]
            )
            definition["can_acquire_evidence"] = bool(
                definition["adapter_readiness"]["can_acquire_evidence"]
            )

        readiness_by_key = {
            readiness_join_key(
                engine=str(item.get("engine") or ""),
                provider_id=item.get("provider_id"),
                identity_kind=item.get("identity_kind"),
                transport_id=item.get("transport_id"),
                name=item.get("name"),
            ): item.get("adapter_readiness")
            for item in provider_registry.values()
        }
        for connection in normalized_connections:
            key = readiness_join_key(
                engine=connection["engine"],
                provider_id=connection.get("provider_id"),
                identity_kind=connection.get("identity_kind"),
                transport_id=connection.get("transport_id"),
                name=connection.get("provider"),
            )
            connection["adapter_readiness"] = readiness_by_key.get(key)

        # The canonical Evidence Registry is a workspace-wide domain summary,
        # separate from the per-engine connection projection. It stays complete
        # for an authorized Evidence Acquisition reader and is RLS/workspace scoped.
        with db.no_autoflush:
            evidence_row = (
                db.query(
                    func.count(EvidenceRegistryModel.canonical_evidence_id).label("registered_records"),
                    func.count(distinct(EvidenceRegistryModel.synchronization_batch)).label("synchronization_batches"),
                    func.count(distinct(EvidenceRegistryModel.synchronization_session)).label("synchronization_sessions"),
                    func.max(EvidenceRegistryModel.registered_at).label("latest_registered_at"),
                    func.sum(case((func.upper(EvidenceRegistryModel.lifecycle) == "REGISTERED", 1), else_=0)).label("registered_lifecycle"),
                    func.sum(case((func.upper(EvidenceRegistryModel.lifecycle) == "VERIFIED", 1), else_=0)).label("verified_lifecycle"),
                    func.sum(case((func.upper(EvidenceRegistryModel.lifecycle) == "PUBLISHED", 1), else_=0)).label("published_lifecycle"),
                )
                .filter(EvidenceRegistryModel.workspace_id == workspace_id)
                .one()
            )

        return {
            "workspace_id": workspace_id,
            "catalogue_total": len(catalogue_keys),
            "provider_definitions": sorted(
                provider_registry.values(),
                key=lambda item: (item["engine"], item["name"].casefold()),
            ),
            "workspace_connections": normalized_connections,
            "evidence_registry": {
                "registered_records": int(evidence_row.registered_records or 0),
                "synchronization_batches": int(evidence_row.synchronization_batches or 0),
                "synchronization_sessions": int(evidence_row.synchronization_sessions or 0),
                "latest_registered_at": evidence_row.latest_registered_at,
                "lifecycle_counts": {
                    "registered": int(evidence_row.registered_lifecycle or 0),
                    "verified": int(evidence_row.verified_lifecycle or 0),
                    "published": int(evidence_row.published_lifecycle or 0),
                },
            },
        }


    def overview(self) -> OverviewSummary:
        """
        Overview consumed by the institutional dashboard.
        """

        runtime: RuntimeStatistics = self.runtime.statistics

        providers: ProviderStatistics = (
            self.runtime.providers.statistics()
        )

        bridge_statistics: BridgeStatistics = (
            self.bridge.statistics()
        )

        bridge_health: BridgeHealth = (
            self.bridge.health()
        )

        return OverviewSummary(

            summary={

                "connected_sources":
                    runtime.active_connections,

                "registered_adapters":
                    providers.total,

                "active_synchronizations":
                    runtime.synchronization_jobs,

                "evidence_packages":
                    0,

            },

            runtime={

                "state":
                    self.runtime.information.state.value,

                "registered_engines":
                    runtime.registered_engines,

                "running_engines":
                    runtime.running_engines,

                "active_connections":
                    runtime.active_connections,

                "synchronization_jobs":
                    runtime.synchronization_jobs,

            },

            providers=asdict(providers),

            bridge={

                **asdict(bridge_statistics),

                **asdict(bridge_health),

            },

            engines={

                "gateway": EngineSummary(

                    registered=
                        bridge_statistics.gateway_registered,

                    healthy=
                        bridge_health.gateway,

                ),

                "desktop": EngineSummary(

                    registered=
                        bridge_statistics.desktop_registered,

                    healthy=
                        bridge_health.desktop,

                ),

                "financial": EngineSummary(

                    registered=
                        bridge_statistics.financial_registered,

                    healthy=
                        bridge_health.financial,

                ),

            },

        )

    # ------------------------------------------------------------------
    # Placeholders
    # ------------------------------------------------------------------

    def sources(
        self,
        workspace_id: int,
    ) -> list[dict[str, Any]]:
        """
        Canonical provider registry consumed by the Sources page.

        Provider definitions come from the Evidence Acquisition
        provider registry.

        Operational connection state comes from the canonical
        Provider Connections service.

        A provider is not itself a connection. Therefore:
            - provider.certified describes provider capability
            - provider.active describes provider registry state
            - configured_connections describes actual configured instances
            - connected describes whether at least one configured
            connection is connected
            - healthy describes whether at least one configured
            connection is healthy
        """

        providers = self.runtime.providers.providers()

        connections = (
            provider_connections_service.connections(
                workspace_id,
            )
        )

        connection_by_provider: dict[str, list[dict[str, Any]]] = {}

        for connection in connections:
            provider_name = (
                str(
                    connection.get(
                        "provider",
                        "",
                    )
                )
                .strip()
                .lower()
            )

            connection_by_provider.setdefault(
                provider_name,
                [],
            ).append(connection)

        result: list[dict[str, Any]] = []

        for provider in providers:

            provider_name = (
                str(provider.name)
                .strip()
                .lower()
            )

            provider_connections = (
                connection_by_provider.get(
                    provider_name,
                    [],
                )
            )

            configured_connections = (
                len(provider_connections)
            )

            connected_connections = sum(
                bool(
                    connection.get(
                        "connected",
                        False,
                    )
                )
                for connection in provider_connections
            )

            healthy_connections = sum(
                connection.get(
                    "health",
                    "",
                ) == "healthy"
                for connection in provider_connections
            )

            verified_connections = sum(
                bool(
                    connection.get(
                        "verified",
                        False,
                    )
                )
                for connection in provider_connections
            )

            active = (
                configured_connections > 0
                and connected_connections > 0
            )

            connected = (
                connected_connections > 0
            )

            healthy = (
                healthy_connections > 0
            )

            if healthy:
                state = "healthy"
            elif connected:
                state = "connected"
            elif configured_connections > 0:
                state = "configured"
            else:
                state = provider.state.value

            result.append(
                {
                    "name": provider.name,

                    "engine": provider.engine,

                    "provider_type": (
                        provider.metadata.get(
                            "provider_type",
                            "Unknown",
                        )
                    ),

                    "certified": provider.certified,

                    "active": active,

                    "connected": connected,

                    "state": state,

                    "configured_connections": (
                        configured_connections
                    ),

                    "connected_connections": (
                        connected_connections
                    ),

                    "healthy_connections": (
                        healthy_connections
                    ),

                    "verified_connections": (
                        verified_connections
                    ),
                }
            )

        return result

    def synchronizations(self):

        return {}

    def diagnostics(self) -> dict[str, Any]:
        """
        Return a read-only, process-local diagnostics snapshot.

        Diagnostics deliberately report runtime/bridge state separately from
        workspace-persisted provider connections and Evidence Registry
        records. No provider connection is opened, tested, hydrated or
        synchronized by this method.

        Only operational metadata is exposed. Provider credentials, account
        identifiers, connector metadata and exception messages are excluded.
        """

        runtime_statistics = self.runtime.statistics
        runtime_information = self.runtime.information
        bridge_statistics = self.bridge.statistics()
        bridge_health = self.bridge.health()

        def timestamp_value(value: Any) -> str | None:
            if value is None:
                return None
            isoformat = getattr(value, "isoformat", None)
            return isoformat() if callable(isoformat) else None

        def enum_value(value: Any) -> str:
            return str(getattr(value, "value", value) or "unknown")

        engine_checks: list[dict[str, Any]] = []
        for key, registered, healthy, engine in (
            (
                "desktop",
                bridge_statistics.desktop_registered,
                bridge_health.desktop,
                self.bridge.desktop_engine,
            ),
            (
                "gateway",
                bridge_statistics.gateway_registered,
                bridge_health.gateway,
                self.bridge.gateway_engine,
            ),
            (
                "financial",
                bridge_statistics.financial_registered,
                bridge_health.financial,
                self.bridge.financial_engine,
            ),
        ):
            provider_count = 0
            if engine is not None:
                try:
                    snapshot = engine.health()
                    if isinstance(snapshot, dict):
                        providers_snapshot = snapshot.get("providers")
                        if isinstance(providers_snapshot, dict):
                            provider_count = len(providers_snapshot)
                        elif isinstance(providers_snapshot, (list, tuple, set)):
                            provider_count = len(providers_snapshot)
                        elif isinstance(providers_snapshot, (int, float)):
                            provider_count = int(providers_snapshot)

                        # Gateway health exposes its registered provider count
                        # under engine.provider_count and provider detail rows
                        # under providers.
                        engine_snapshot = snapshot.get("engine")
                        if isinstance(engine_snapshot, dict):
                            provider_count = int(
                                engine_snapshot.get("provider_count") or provider_count
                            )
                            if "healthy" in snapshot:
                                healthy = bool(snapshot.get("healthy"))
                            else:
                                engine_state = enum_value(engine_snapshot.get("state"))
                                healthy = engine_state in {"running", "healthy"}
                        elif "healthy" in snapshot:
                            healthy = bool(snapshot.get("healthy"))
                except Exception:
                    # A failed component health read is represented as an
                    # attention state; diagnostic collection must remain safe.
                    healthy = False

            engine_checks.append({
                "engine": key,
                "registered": bool(registered),
                "healthy": bool(healthy) if registered else False,
                "status": (
                    "not_registered"
                    if not registered
                    else "healthy"
                    if healthy
                    else "attention"
                ),
                "provider_count": provider_count,
            })

        health_checks: list[dict[str, Any]] = []
        health_monitor = getattr(self.runtime, "health", None)
        if health_monitor is not None:
            try:
                for check in health_monitor.checks():
                    health_checks.append({
                        "component": str(check.component),
                        "status": enum_value(check.status),
                        "checked_at": timestamp_value(check.checked_at),
                    })
            except Exception:
                # The diagnostics endpoint remains available if an optional
                # health-monitor projection cannot be read.
                health_checks = []

        bridge_snapshot = {
            **asdict(bridge_statistics),
            **asdict(bridge_health),
        }
        registered_health = [
            item["healthy"] for item in engine_checks if item["registered"]
        ]
        bridge_snapshot["healthy"] = bool(registered_health) and all(registered_health)

        return {
            "runtime_state": enum_value(runtime_information.state),
            "runtime_health": enum_value(self.runtime.health.overall()),
            "registered_engines": int(runtime_statistics.registered_engines or 0),
            "registered_providers": int(runtime_statistics.registered_providers or 0),
            "active_connections": int(runtime_statistics.active_connections or 0),
            "synchronization_jobs": int(runtime_statistics.synchronization_jobs or 0),
            "running_engines": int(runtime_statistics.running_engines or 0),
            "failed_engines": int(runtime_statistics.failed_engines or 0),
            "certified_providers": int(runtime_statistics.certified_providers or 0),
            "runtime_version": str(runtime_information.version or "unknown"),
            "started_at": timestamp_value(runtime_information.started_at),
            "stopped_at": timestamp_value(runtime_information.stopped_at),
            "last_health_check": timestamp_value(runtime_information.last_health_check),
            "bridge": bridge_snapshot,
            "engine_checks": engine_checks,
            "health_checks": health_checks,
            "health_check_counts": {
                "total": len(health_checks),
                "healthy": sum(item["status"] == "healthy" for item in health_checks),
                "degraded": sum(item["status"] == "degraded" for item in health_checks),
                "unhealthy": sum(item["status"] == "unhealthy" for item in health_checks),
                "unknown": sum(item["status"] == "unknown" for item in health_checks),
            },
        }


# ============================================================================
# Public Exports
# ============================================================================


__all__ = [

    "EngineSummary",

    "OverviewSummary",

    "EvidenceAcquisitionService",

]