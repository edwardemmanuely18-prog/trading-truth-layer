"""Authenticated, read-only Dashboard V2 projection routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_ucs_service, require_workspace_member
from app.api.workspace_rls_scope import with_workspace_rls_context
from app.core.db import get_db
from app.models.user import User

from app.api.route_policy_dependencies import require_route_policy
from app.api.authorization_v2_deps import require_v2_optional_mapped_entitlement
from app.schemas.dashboard_v2 import (
    DashboardOverviewProjection,
    DashboardClaimsVerificationOversightResponse,
)
from app.services.dashboard_v2.overview import build_institutional_overview
from app.services.dashboard_v2.evidence_registry import read_evidence_registry_summary
from app.services.dashboard_v2.claims_verification import (
    read_claims_verification_summary,
    read_claims_verification_oversight_summary,
)
from app.services.dashboard_v2.domain_adapters import (
    read_administration_summary,
    read_evidence_acquisition_summary,
    read_market_environment_summary,
    read_trust_intelligence_summary,
)
from app.services.dashboard_v2.diagnostics import emit_event, timed_stage


_DASHBOARD_READ = require_route_policy("workspace.dashboard.read")
_DASHBOARD_ANALYTICS_CORE_ACCESS = require_v2_optional_mapped_entitlement(
    "feature.dashboard.analytics.core",
    "operation",
    "dashboard.v2.institutional_overview.read",
)
_DASHBOARD_ANALYTICS_ADVANCED_ACCESS = require_v2_optional_mapped_entitlement(
    "feature.dashboard.analytics.advanced",
    "operation",
    "dashboard.v2.claims_verification_oversight.read",
)


def _require_workspace_member_scope(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    """Establish the request Session's verified user/workspace RLS context."""
    with timed_stage("authorization.workspace_membership"):
        require_workspace_member(workspace_id, current_user, db)


router = APIRouter(
    prefix="/workspaces/{workspace_id}/dashboard/v2",
    tags=["Dashboard V2"],
)


@router.get(
    "/overview",
    response_model=DashboardOverviewProjection,
    summary="Read the Dashboard V2 Institutional Overview projection",
    dependencies=[Depends(_require_workspace_member_scope)],
)
@with_workspace_rls_context
def get_institutional_overview_v2(
    workspace_id: int,
    db: Session = Depends(get_db),
    _commercial_access: Any = Depends(_DASHBOARD_ANALYTICS_CORE_ACCESS),
    ucs=Depends(get_ucs_service),
    _access=Depends(_DASHBOARD_READ),
) -> DashboardOverviewProjection:
    """Build the read-only projection inside the verified workspace RLS scope."""
    with timed_stage("route.handler"):
        with timed_stage("source.evidence_acquisition"):
            evidence_acquisition_source = read_evidence_acquisition_summary(
                workspace_id,
                db=db,
                workspace_access=_access,
            )
        emit_event(
            "source.evidence_acquisition",
            "source_result",
            source_status=evidence_acquisition_source.source.status,
            limitation_code=evidence_acquisition_source.source.limitation_code,
        )
        with timed_stage("source.evidence_registry"):
            registry_source = read_evidence_registry_summary(
                workspace_id,
                db=db,
                workspace_access=_access,
            )
        emit_event(
            "source.evidence_registry",
            "source_result",
            source_status=registry_source.source.status,
            limitation_code=registry_source.source.limitation_code,
        )
        with timed_stage("source.claims_verification"):
            claims_verification_source = read_claims_verification_summary(
                workspace_id,
                db=db,
                workspace_access=_access,
                ucs=ucs,
            )
        emit_event(
            "source.claims_verification",
            "source_result",
            source_status=claims_verification_source.source.status,
            limitation_code=claims_verification_source.source.limitation_code,
        )
        with timed_stage("source.trust_intelligence"):
            trust_intelligence_source = read_trust_intelligence_summary(
                workspace_id,
                db=db,
                workspace_access=_access,
                ucs=ucs,
            )
        emit_event(
            "source.trust_intelligence",
            "source_result",
            source_status=trust_intelligence_source.source.status,
            limitation_code=trust_intelligence_source.source.limitation_code,
        )
        with timed_stage("source.market_environment"):
            market_environment_source = read_market_environment_summary(
                workspace_id,
                db=db,
                workspace_access=_access,
            )
        emit_event(
            "source.market_environment",
            "source_result",
            source_status=market_environment_source.source.status,
            limitation_code=market_environment_source.source.limitation_code,
        )
        with timed_stage("source.administration"):
            administration_source = read_administration_summary(
                workspace_id,
                db=db,
                workspace_access=_access,
            )
        emit_event(
            "source.administration",
            "source_result",
            source_status=administration_source.source.status,
            limitation_code=administration_source.source.limitation_code,
        )
        with timed_stage("projection.assembly"):
            return build_institutional_overview(
                workspace_id,
                evidence_acquisition_source=evidence_acquisition_source,
                evidence_registry_source=registry_source,
                claims_verification_source=claims_verification_source,
                trust_intelligence_source=trust_intelligence_source,
                market_environment_source=market_environment_source,
                administration_source=administration_source,
            )


@router.get(
    "/claims-verification-oversight",
    response_model=DashboardClaimsVerificationOversightResponse,
    summary="Read the Dashboard V2 Claims and Verification Oversight summary",
    dependencies=[Depends(_require_workspace_member_scope)],
)
@with_workspace_rls_context
def get_claims_verification_oversight_v2(
    workspace_id: int,
    db: Session = Depends(get_db),
    _commercial_access: Any = Depends(_DASHBOARD_ANALYTICS_ADVANCED_ACCESS),
    _access=Depends(_DASHBOARD_READ),
) -> DashboardClaimsVerificationOversightResponse:
    """Read workspace-wide claim and persisted TVS aggregates only.

    Record-level search, pagination and individual claim/version provenance remain
    in the owning Claim Operations routes. This endpoint remains read-only and
    retains the same membership, Dashboard policy, Claims capability/entitlement
    and verified RLS boundaries.
    """
    with timed_stage("claims_oversight.route_handler"):
        result = read_claims_verification_oversight_summary(
            workspace_id,
            db=db,
            workspace_access=_access,
        )
        emit_event(
            "source.claims_verification_oversight",
            "source_result",
            source_status=result.source.status,
            limitation_code=result.source.limitation_code,
        )
        return DashboardClaimsVerificationOversightResponse(
            source=result.source,
            data=result.data,
        )
