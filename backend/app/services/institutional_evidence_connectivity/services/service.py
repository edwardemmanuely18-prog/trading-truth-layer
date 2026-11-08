"""Top-level IEC facade over topology, capability, authorization and routing services."""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Iterable

from ..contracts.authorization import AuthorizationGrant
from ..contracts.capability import CapabilityProfile
from ..contracts.request import EvidenceAcquisitionRequest
from ..contracts.source_environment import source_environment_scope_from_claim_scope
from ..contracts.topology import SourceNode
from .acquisition_orchestrator import AcquisitionOrchestrator
from .authorization_facade import AuthorizationFacade
from .capability_resolver import CapabilityResolver
from .coverage_service import CoverageService
from .route_planner import RoutePlan, RoutePlanner
from .topology_service import InstitutionalTopologyService


class InstitutionalEvidenceConnectivityService:
    """IEC coordinates existing services; it is not an acquisition or verification engine."""

    def __init__(
        self,
        *,
        topology: InstitutionalTopologyService,
        authorization: AuthorizationFacade,
        capability_resolver: CapabilityResolver,
        route_planner: RoutePlanner,
        acquisition_orchestrator: AcquisitionOrchestrator | None = None,
        coverage_service: CoverageService | None = None,
    ) -> None:
        self.topology = topology
        self.authorization = authorization
        self.capability_resolver = capability_resolver
        self.route_planner = route_planner
        self.acquisition_orchestrator = acquisition_orchestrator
        self.coverage_service = coverage_service or CoverageService()

    def plan_claim_acquisition(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        canonical_claim_scope: Any,
        capabilities: Iterable[CapabilityProfile],
        grants: Iterable[AuthorizationGrant],
    ) -> tuple[EvidenceAcquisitionRequest, RoutePlan]:
        """Plan using the already-resolved persisted UCS claim scope.

        API input must never be passed as ``canonical_claim_scope``. The caller
        must load the canonical claim definition/snapshot and its resolved scope
        through Claim Operations before using this method.
        """
        if not request.claim_ref:
            raise ValueError("claim-scoped acquisition requires a canonical claim_ref")
        prepared_request = replace(
            request,
            source_environment_scope=source_environment_scope_from_claim_scope(canonical_claim_scope),
            canonical_claim_scope_resolved=True,
        )
        return prepared_request, self.plan_acquisition(
            request=prepared_request,
            capabilities=capabilities,
            grants=grants,
            operation="ACQUIRE_EVIDENCE",
        )

    def plan_acquisition(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        capabilities: Iterable[CapabilityProfile],
        grants: Iterable[AuthorizationGrant],
        operation: str = "READ_EVIDENCE",
    ) -> RoutePlan:
        if request.claim_ref and not request.canonical_claim_scope_resolved:
            raise ValueError(
                "Claim-scoped IEC routing requires the persisted canonical UCS scope; "
                "use plan_claim_acquisition() instead of planning from client-provided scope."
            )
        sources, _relationships = self.topology.get_topology(
            request.workspace_id, request.institutional_profile_id
        )
        return self.route_planner.plan(
            request=request,
            sources=sources,
            capabilities=tuple(capabilities),
            grants=tuple(grants),
            operation=operation,
        )

    def acquire(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        plan: RoutePlan,
        grants: Iterable[AuthorizationGrant],
    ):
        if self.acquisition_orchestrator is None:
            raise RuntimeError(
                "IEC acquisition bridge is not configured. Bind the existing engine/UEA/Registry ports before enabling execution."
            )
        sources, _relationships = self.topology.get_topology(
            request.workspace_id, request.institutional_profile_id
        )
        return self.acquisition_orchestrator.execute(
            request=request,
            plan=plan,
            sources=sources,
            grants=tuple(grants),
        )
