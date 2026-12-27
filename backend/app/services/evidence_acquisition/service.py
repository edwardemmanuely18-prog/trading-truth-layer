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

        # Provider registry metadata and persisted workspace connections are
        # separate facts. Merge them without adapter construction or hydration.
        provider_registry: dict[tuple[str, str], dict[str, Any]] = {}
        # Runtime catalogue metadata is optional. It must never prevent durable
        # workspace connections from appearing after a process restart or when
        # an optional adapter package cannot be initialized.
        try:
            provider_records = self.runtime.providers.providers()
        except Exception:
            provider_records = ()
        for provider in provider_records:
            name = str(getattr(provider, "name", "") or "").strip()
            engine = self._overview_engine_key(getattr(provider, "engine", None))
            if not name:
                continue
            provider_registry[(engine, name.casefold())] = {
                "name": name,
                "engine": engine,
                "provider_type": str(
                    getattr(provider, "metadata", {}).get("provider_type", "Trading provider")
                    if isinstance(getattr(provider, "metadata", {}), dict)
                    else "Trading provider"
                ),
                "registry_registered": True,
                "certified": bool(getattr(provider, "certified", False)),
                "registry_state": str(
                    getattr(getattr(provider, "state", None), "value", getattr(provider, "state", "unknown"))
                ),
            }

        # The Desktop engine's canonical directory describes supported provider
        # identities independently of the API process' operational runtime.
        # Project those identities into the read-only catalogue so Windows-Agent
        # providers remain discoverable on the hosted Linux API. Descriptor
        # presence is registration only; it never conveys adapter certification.
        try:
            from .desktop_trading_engine.registry import provider_registry as desktop_provider_registry

            desktop_descriptors = desktop_provider_registry.descriptors()
        except Exception:
            desktop_descriptors = ()
        for descriptor in desktop_descriptors:
            name = str(getattr(descriptor, "name", "") or "").strip()
            if not name:
                continue
            provider_registry.setdefault(
                ("desktop_trading", name.casefold()),
                {
                    "name": name,
                    "engine": "desktop_trading",
                    "provider_type": "Trading provider",
                    "registry_registered": True,
                    "certified": False,
                    "registry_state": "registered",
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
            key = (engine, provider_name.casefold())
            definition = provider_registry.setdefault(key, {
                "name": provider_name,
                "engine": engine,
                "provider_type": "Trading provider",
                "registry_registered": False,
                "certified": False,
                "registry_state": "not_registered",
            })
            normalized_connections.append({
                "engine": engine,
                "provider": provider_name,
                "provider_type": str(definition.get("provider_type") or "Trading provider"),
                "registry_registered": bool(definition.get("registry_registered", False)),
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

    def diagnostics(self):

        return {}


# ============================================================================
# Public Exports
# ============================================================================


__all__ = [

    "EngineSummary",

    "OverviewSummary",

    "EvidenceAcquisitionService",

]