"""Read-time bindings to existing TTL PSC and Provider Connections services.

These adapters are intentionally read-only. They do not persist another PSC,
create a parallel connection, or route evidence through an unscoped legacy sync.
Profile membership and profile existence must be supplied by the application's
canonical institutional-profile/topology authority; this adapter will not infer
that every workspace PSC belongs to every institution in that workspace.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable

from ..contracts.capability import CapabilityProfile
from ..contracts.common import ContractValidationError
from ..contracts.topology import SourceNode
from ..services.psc_adapter import capability_profiles_from_psc, source_node_from_psc


ProfileExists = Callable[[int, str], bool]
PSCProfileMembership = Callable[[Any, int, str], bool]
AdapterRefResolver = Callable[[str], str | None]


@dataclass(frozen=True, slots=True)
class PSCProjection:
    """A request-time view composed from existing canonical PSC records."""
    workspace_id: int
    institutional_profile_id: str
    source_nodes: tuple[SourceNode, ...]
    capabilities: tuple[CapabilityProfile, ...]


class ExistingPSCBinding:
    """Project an existing ProviderSourceContextService into IEC read models."""

    def __init__(
        self,
        *,
        psc_service: Any,
        profile_exists: ProfileExists,
        psc_belongs_to_profile: PSCProfileMembership,
        adapter_ref_resolver: AdapterRefResolver,
    ) -> None:
        for name, callback in (
            ("profile_exists", profile_exists),
            ("psc_belongs_to_profile", psc_belongs_to_profile),
            ("adapter_ref_resolver", adapter_ref_resolver),
        ):
            if not callable(callback):
                raise TypeError(f"{name} must be callable")
        if psc_service is None or not callable(getattr(psc_service, "list", None)):
            raise TypeError("psc_service must expose list(workspace_id=...)")
        if not callable(getattr(psc_service, "capabilities", None)):
            raise TypeError("psc_service must expose capabilities(workspace_id=..., psc_id=...)")
        self.psc_service = psc_service
        self.profile_exists = profile_exists
        self.psc_belongs_to_profile = psc_belongs_to_profile
        self.adapter_ref_resolver = adapter_ref_resolver

    def project(self, *, workspace_id: int, institutional_profile_id: str) -> PSCProjection:
        if workspace_id <= 0:
            raise ContractValidationError("workspace_id must be a positive integer")
        if not institutional_profile_id or not institutional_profile_id.strip():
            raise ContractValidationError("institutional_profile_id is required")
        if not self.profile_exists(workspace_id, institutional_profile_id):
            raise KeyError("institutional profile not found in requested workspace")

        # The canonical PSC service already scopes this query. We additionally
        # validate returned objects so a faulty/custom repository cannot leak
        # another tenant's source into a topology projection.
        contexts = tuple(self.psc_service.list(workspace_id=workspace_id) or ())
        source_nodes: list[SourceNode] = []
        capabilities: list[CapabilityProfile] = []
        seen_psc_ids: set[str] = set()

        for context in contexts:
            context_workspace = getattr(context, "workspace_id", None)
            psc_id = str(getattr(context, "psc_id", "") or "").strip()
            if context_workspace != workspace_id:
                raise ContractValidationError(
                    "PSC service returned a source outside the requested workspace"
                )
            if not psc_id:
                raise ContractValidationError("PSC service returned a source without canonical psc_id")
            if psc_id in seen_psc_ids:
                raise ContractValidationError(f"duplicate PSC returned by source service: {psc_id}")
            seen_psc_ids.add(psc_id)

            # Critical: no implicit workspace-wide-to-institution mapping.
            if not self.psc_belongs_to_profile(context, workspace_id, institutional_profile_id):
                continue

            identity = getattr(context, "source_identity", None)
            connection_id = getattr(identity, "external_source_reference", None)
            node = source_node_from_psc(
                context,
                institutional_profile_id=institutional_profile_id,
                provider_connection_id=str(connection_id) if connection_id else None,
            )
            source_nodes.append(node)

            psc_capabilities = self.psc_service.capabilities(
                workspace_id=workspace_id,
                psc_id=psc_id,
            ) or ()
            for psc_capability in psc_capabilities:
                capabilities.extend(
                    capability_profiles_from_psc(
                        psc_capability,
                        source_node=node,
                        adapter_ref_resolver=self.adapter_ref_resolver,
                    )
                )

        return PSCProjection(
            workspace_id=workspace_id,
            institutional_profile_id=institutional_profile_id,
            source_nodes=tuple(sorted(source_nodes, key=lambda node: node.source_node_id)),
            capabilities=tuple(sorted(
                capabilities,
                key=lambda capability: (capability.source_node_id, capability.capability_id),
            )),
        )


class ExistingProviderConnectionsReader:
    """Workspace-scoped read adapter for the existing Provider Connections service.

    This intentionally exposes no synchronize method. The legacy sync contract
    takes only (workspace_id, connection_id) and does not accept the complete
    UEC requirement/time/scope contract; calling it from IEC would risk
    over-acquisition. A claim-scoped engine adapter must be proven before it is
    bound to EngineDispatch.
    """

    def __init__(self, provider_connections_service: Any) -> None:
        self.service = provider_connections_service

    def list_connections(self, *, workspace_id: int) -> tuple[dict[str, Any], ...]:
        if workspace_id <= 0:
            raise ContractValidationError("workspace_id must be a positive integer")
        rows = self.service.connections(workspace_id)
        safe_rows: list[dict[str, Any]] = []
        for row in rows or ():
            if not isinstance(row, dict):
                raise ContractValidationError("Provider Connections returned a non-object row")
            row_workspace_id = row.get("workspace_id")
            if row_workspace_id is None:
                raise ContractValidationError("connection projection omitted workspace_id")
            if int(row_workspace_id) == workspace_id:
                safe_rows.append(dict(row))
        return tuple(safe_rows)

    def engines(self, *, workspace_id: int) -> list[dict[str, Any]]:
        # Deliberately require the workspace-aware contract; never retry a
        # legacy workspace-agnostic method after a TypeError.
        return self.service.engines(workspace_id)

    def activity(self, *, workspace_id: int) -> dict[str, Any]:
        return self.service.activity(workspace_id)
