"""Persistent IEC runtime binding; intentionally not an HTTP acquisition route.

The facade reads topology and grants from canonical IEC SQLAlchemy repositories.
Capabilities are supplied by the caller from an approved existing PSC/source
capability discovery path. It never silently creates a memory repository.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Iterable

from ..contracts.authorization import AuthorizationGrant
from ..contracts.capability import CapabilityProfile
from ..contracts.common import AcquisitionPurpose
from ..contracts.request import EvidenceAcquisitionRequest, RoutePolicy
from ..persistence import IECAuthorizationGrantRepository, SQLAlchemyTopologyRepository
from ..services.topology_service import InstitutionalTopologyService
from ..services.ucs_claim_request_bridge import SourceIdResolver, build_iec_request_from_ucs_claim
from .factory import build_scoped_mt5_iec_service


class PersistedClaimAcquisitionError(RuntimeError):
    """A persisted UCS claim cannot safely be planned through IEC."""


@dataclass(frozen=True, slots=True)
class PersistedClaimAcquisitionPlan:
    """Server-derived claim plan; this is not a dispatch or verification result."""

    request: EvidenceAcquisitionRequest
    route_plan: Any
    workspace_id: int
    claim_id: int
    claim_version_number: int
    institutional_profile_id: str
    mapping_registry_version: str
    selected_mapping_ids: tuple[str, ...]
    selected_requirement_count: int



class PersistentScopedMT5IECFacade:
    def __init__(
        self,
        *,
        service,
        grant_repository: IECAuthorizationGrantRepository,
        claim_operations_service: Any | None = None,
        requirement_mapping_registry: Any | None = None,
        selected_requirement_mapping_ids: Iterable[str] = (),
        source_id_resolver: SourceIdResolver | None = None,
    ) -> None:
        self.service = service
        self.grant_repository = grant_repository
        self.claim_operations_service = claim_operations_service
        self.requirement_mapping_registry = requirement_mapping_registry
        self.selected_requirement_mapping_ids = tuple(
            str(value or "").strip() for value in selected_requirement_mapping_ids
        )
        if any(not value for value in self.selected_requirement_mapping_ids):
            raise ValueError("selected requirement mapping IDs must be non-empty strings")
        if len(self.selected_requirement_mapping_ids) != len(set(self.selected_requirement_mapping_ids)):
            raise ValueError("selected requirement mapping IDs must be unique")
        self.source_id_resolver = source_id_resolver

    def _grants_for(self, request: EvidenceAcquisitionRequest) -> tuple[AuthorizationGrant, ...]:
        grants = self.grant_repository.list(
            request.workspace_id, request.institutional_profile_id
        )
        # Repository filters workspace/profile. Keep a defensive check here so
        # an accidentally mis-bound repository cannot authorize another tenant.
        for grant in grants:
            if (
                grant.workspace_id != request.workspace_id
                or grant.institutional_profile_id != request.institutional_profile_id
            ):
                raise RuntimeError("Persisted grant repository returned a cross-scope grant")
        return tuple(grants)

    def plan_claim_acquisition(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        claim_version_number: int,
        institutional_profile_id: str,
        capabilities: Iterable[CapabilityProfile],
        route_policy: RoutePolicy | None = None,
        purpose: AcquisitionPurpose = AcquisitionPurpose.CLAIM_EVIDENCE,
        allow_partial_results: bool = False,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
        request_id: str | None = None,
    ) -> PersistedClaimAcquisitionPlan:
        """Build and route a request from one persisted UCS claim version.

        Claim scope and requirement IDs are intentionally not request parameters.
        The claim service supplies the canonical claim, and mapping IDs are
        injected when the server-side facade is composed. The default production
        configuration has no selected mappings and therefore fails closed.
        This method plans only; it does not dispatch, persist evidence, or verify a claim.
        """
        if workspace_id <= 0 or claim_id <= 0 or claim_version_number < 1:
            raise ValueError("workspace, claim and claim version IDs must be positive")
        if not str(institutional_profile_id or "").strip():
            raise ValueError("institutional_profile_id is required")
        if self.claim_operations_service is None or not callable(
            getattr(self.claim_operations_service, "load_claim_state", None)
        ):
            raise PersistedClaimAcquisitionError(
                "claim-scoped IEC planning is unavailable: persisted UCS Claim Operations is not bound"
            )
        if self.requirement_mapping_registry is None or not callable(
            getattr(self.requirement_mapping_registry, "resolve_selected", None)
        ):
            raise PersistedClaimAcquisitionError(
                "claim-scoped IEC planning is unavailable: approved server-side UCS mapping registry is not bound"
            )
        if not self.selected_requirement_mapping_ids:
            raise PersistedClaimAcquisitionError(
                "claim-scoped IEC planning is unavailable: no server-side requirement mapping selection is configured"
            )

        # The profile check is scoped before claim planning; this is still read-only.
        profile = self.service.topology.repository.get_profile(
            workspace_id, str(institutional_profile_id).strip()
        )
        if profile is None:
            raise KeyError("institutional profile not found in requested workspace")
        if (
            getattr(profile, "workspace_id", None) != workspace_id
            or getattr(profile, "institutional_profile_id", None)
            != str(institutional_profile_id).strip()
        ):
            raise PersistedClaimAcquisitionError(
                "institutional profile repository returned a cross-scope profile"
            )

        loaded = self.claim_operations_service.load_claim_state(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=claim_version_number,
            load_snapshot=False,
        )
        canonical_claim = getattr(loaded, "claim", None) if getattr(loaded, "found", False) else None
        if canonical_claim is None:
            raise KeyError("canonical UCS claim not found in requested workspace")

        specification = getattr(canonical_claim, "specification", None)
        identity = getattr(specification, "identity", None)
        if specification is None or identity is None:
            raise PersistedClaimAcquisitionError(
                "persisted UCS claim lacks canonical specification identity"
            )
        actual_identity = (
            getattr(identity, "workspace_id", None),
            getattr(identity, "claim_id", None),
            getattr(identity, "version_number", None),
        )
        requested_identity = (workspace_id, claim_id, claim_version_number)
        if actual_identity != requested_identity:
            raise PersistedClaimAcquisitionError(
                "persisted UCS claim identity/version does not match the requested workspace, claim and version"
            )
        canonical_scope = getattr(specification, "scope", None)
        requirement_profile = getattr(specification, "evidence_requirements", None)
        if canonical_scope is None or requirement_profile is None:
            raise PersistedClaimAcquisitionError(
                "persisted UCS claim must supply canonical ClaimScope and evidence requirement profile"
            )

        def resolve_selected_requirements(*, canonical_claim: Any, requirement_profile: Any):
            return self.requirement_mapping_registry.resolve_selected(
                canonical_claim=canonical_claim,
                requirement_profile=requirement_profile,
                mapping_ids=self.selected_requirement_mapping_ids,
            )

        request = build_iec_request_from_ucs_claim(
            canonical_claim=canonical_claim,
            institutional_profile_id=str(institutional_profile_id).strip(),
            requirement_resolver=resolve_selected_requirements,
            source_id_resolver=self.source_id_resolver,
            route_policy=route_policy,
            purpose=purpose,
            allow_partial_results=allow_partial_results,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
            request_id=request_id,
        )

        registry_version = str(
            getattr(self.requirement_mapping_registry, "registry_version", "") or ""
        ).strip()
        if not registry_version:
            raise PersistedClaimAcquisitionError(
                "active UCS mapping registry has no immutable registry version"
            )
        request = replace(
            request,
            metadata={
                **request.metadata,
                "ucs_mapping_registry_version": registry_version,
                "ucs_selected_mapping_ids": list(self.selected_requirement_mapping_ids),
                "ucs_selected_requirement_count": len(request.requirements),
                "ucs_mapping_subset_complete_for_claim_profile": False,
                "ucs_mapping_subset_does_not_establish_claim_sufficiency": True,
            },
        )

        planned_request, route_plan = self.service.plan_claim_acquisition(
            request=request,
            canonical_claim_scope=canonical_scope,
            capabilities=tuple(capabilities),
            grants=self._grants_for(request),
        )
        if (
            not planned_request.canonical_claim_scope_resolved
            or planned_request.claim_ref != request.claim_ref
            or planned_request.requirements != request.requirements
        ):
            raise PersistedClaimAcquisitionError(
                "IEC planner returned a request that does not preserve canonical claim scope and selected requirements"
            )
        return PersistedClaimAcquisitionPlan(
            request=planned_request,
            route_plan=route_plan,
            workspace_id=workspace_id,
            claim_id=claim_id,
            claim_version_number=claim_version_number,
            institutional_profile_id=str(institutional_profile_id).strip(),
            mapping_registry_version=registry_version,
            selected_mapping_ids=self.selected_requirement_mapping_ids,
            selected_requirement_count=len(planned_request.requirements),
        )

    def plan_acquisition(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        capabilities: Iterable[CapabilityProfile],
        operation: str = "READ_EVIDENCE",
    ):
        """Plan one persisted source acquisition without loading Claim Operations.

        The caller supplies only a server-built UEC request. Authorization scope,
        source identity and the operation are checked by the existing route planner;
        ``operation`` is explicit so an ingestion request is never downgraded to a
        generic read merely because it has no claim_ref.
        """
        profile = self.service.topology.repository.get_profile(
            request.workspace_id, request.institutional_profile_id
        )
        if profile is None:
            raise KeyError("institutional profile not found in requested workspace")
        if operation not in {"READ_EVIDENCE", "ACQUIRE_EVIDENCE"}:
            raise ValueError("unsupported IEC authorization operation")
        return self.service.plan_acquisition(
            request=request,
            capabilities=tuple(capabilities),
            grants=self._grants_for(request),
            operation=operation,
        )

    def acquire(self, *, request: EvidenceAcquisitionRequest, plan):
        # Reload persisted grants immediately before execution. Revocation or
        # expiry after planning is therefore re-evaluated by the orchestrator.
        return self.service.acquire(
            request=request,
            plan=plan,
            grants=self._grants_for(request),
        )


def build_persisted_scoped_mt5_iec_runtime(
    *,
    provider_connections_service: Any,
    topology_repository: SQLAlchemyTopologyRepository | None = None,
    grant_repository: IECAuthorizationGrantRepository | None = None,
    claim_operations_service: Any | None = None,
    requirement_mapping_registry: Any | None = None,
    selected_requirement_mapping_ids: Iterable[str] = (),
    source_id_resolver: SourceIdResolver | None = None,
    **factory_kwargs,
) -> PersistentScopedMT5IECFacade:
    """Compose MT5 and optionally institutional-source adapters with persisted topology/grants.

    Institutional acquisition is registered only when an exact connection
    resolver is injected. The canonical institutional RawEvidence translator and
    UEA-backed source-metric Registry binding are composed by default unless a
    custom implementation is injected. This function does not expose an HTTP
    endpoint and does not enable broad acquisition.
    """
    topology_repository = topology_repository or SQLAlchemyTopologyRepository()
    grant_repository = grant_repository or IECAuthorizationGrantRepository()
    topology = InstitutionalTopologyService(topology_repository)
    service = build_scoped_mt5_iec_service(
        topology=topology,
        provider_connections_service=provider_connections_service,
        **factory_kwargs,
    )
    return PersistentScopedMT5IECFacade(
        service=service,
        grant_repository=grant_repository,
        claim_operations_service=claim_operations_service,
        requirement_mapping_registry=requirement_mapping_registry,
        selected_requirement_mapping_ids=selected_requirement_mapping_ids,
        source_id_resolver=source_id_resolver,
    )


def _connection_value(connection: Any, name: str) -> Any:
    if isinstance(connection, dict):
        return connection.get(name)
    return getattr(connection, name, None)


def build_persisted_institutional_source_iec_runtime(
    *,
    provider_connections_service: Any,
    institutional_connection_repository: Any | None = None,
    topology_repository: SQLAlchemyTopologyRepository | None = None,
    grant_repository: IECAuthorizationGrantRepository | None = None,
    claim_operations_service: Any | None = None,
    requirement_mapping_registry: Any | None = None,
    selected_requirement_mapping_ids: Iterable[str] = (),
    source_id_resolver: SourceIdResolver | None = None,
    **factory_kwargs,
) -> PersistentScopedMT5IECFacade:
    """Build the existing persisted IEC runtime with an exact SQL connection resolver.

    This is an explicit opt-in composition helper. It reuses the existing IEC
    topology/grant repositories, the existing institutional connection repository,
    the existing UEA RawEvidence registration port, the canonical Evidence Registry,
    and the existing source-metric registry. It does not create another registry,
    expose an HTTP endpoint, approve mappings, or enable an acquisition API route.

    A caller-supplied ``institutional_system_resolver`` is prohibited so the
    workspace/profile/connection lookup cannot be accidentally replaced or merged
    with a broader resolver. A custom registration port remains the caller's
    responsibility for both raw and source-metric registration, as enforced by the
    existing factory contract.
    """
    if "institutional_system_resolver" in factory_kwargs:
        raise TypeError(
            "institutional_system_resolver is owned by this persisted composition helper"
        )

    if institutional_connection_repository is None:
        from ..institutional_system_repository import institutional_system_repository

        institutional_connection_repository = institutional_system_repository

    get_model = getattr(institutional_connection_repository, "get_model", None)
    if not callable(get_model):
        raise TypeError(
            "institutional_connection_repository must expose get_model(workspace_id, profile_id, connection_id)"
        )

    def resolve_connection(workspace_id: int, profile_id: str, connection_id: str):
        """Resolve the durable model for exactly one workspace/profile/connection."""
        connection = get_model(workspace_id, profile_id, connection_id)
        if connection is None:
            return None
        expected_values = {
            "workspace_id": workspace_id,
            "institutional_profile_id": profile_id,
            "system_connection_id": connection_id,
        }
        for field_name, expected in expected_values.items():
            actual = _connection_value(connection, field_name)
            if str(actual) != str(expected):
                raise RuntimeError(
                    "Persisted institutional connection repository returned a cross-scope "
                    f"record for {field_name}"
                )
        return connection

    return build_persisted_scoped_mt5_iec_runtime(
        provider_connections_service=provider_connections_service,
        topology_repository=topology_repository,
        grant_repository=grant_repository,
        claim_operations_service=claim_operations_service,
        requirement_mapping_registry=requirement_mapping_registry,
        selected_requirement_mapping_ids=selected_requirement_mapping_ids,
        source_id_resolver=source_id_resolver,
        institutional_system_resolver=resolve_connection,
        **factory_kwargs,
    )


__all__ = [
    "PersistedClaimAcquisitionError",
    "PersistedClaimAcquisitionPlan",
    "PersistentScopedMT5IECFacade",
    "build_persisted_institutional_source_iec_runtime",
    "build_persisted_scoped_mt5_iec_runtime",
]
