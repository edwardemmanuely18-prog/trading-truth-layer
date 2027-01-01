"""Authenticated, read-only Dashboard V2 projection routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_ucs_service, require_workspace_member
from app.api.workspace_rls_scope import with_workspace_rls_context
from app.core.db import get_db
from app.models.user import User

from app.api.route_policy_dependencies import require_route_policy
# Reuse the canonical IIS V2 case, analysis and action read dependencies.
# These enforce the same capabilities and commercial entitlements as IIS routes.
from app.api.routes.investigation_center_v2 import (
    _IIS_READ,
    _raise_http,
)
from app.api.authorization_v2_deps import (
    _workspace_authorization_request,
    require_v2_optional_mapped_entitlement,
)
from app.services.authorization_v2.errors import AuthorizationV2Error
from app.services.authorization_v2.capabilities import (
    INVESTIGATION_INTAKE_READ,
    INVESTIGATION_AUTHORITY_READ,
    INVESTIGATION_SCOPE_READ,
    INVESTIGATION_ASSIGNMENT_READ,
    INVESTIGATION_PLAN_READ,
    INVESTIGATION_EVIDENCE_READ,
    INVESTIGATION_TEMPORAL_READ,
    INVESTIGATION_ANALYSIS_READ,
    INVESTIGATION_ACTION_READ,
    INVESTIGATION_REPORT_READ,
)
from app.services.investigation_center_v2.commercial_access import (
    FEATURE_IIS_ADVANCED_ANALYSIS,
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    require_iis_entitlements,
)
from app.services.entitlements_v2.contracts import EntitlementNotGranted
from app.schemas.dashboard_v2 import (
    DashboardOverviewProjection,
    DashboardClaimsVerificationOversightResponse,
    DashboardTrustIntelligenceAssessmentResponse,
    DashboardMarketEnvironmentContextResponse,
    DashboardOperationalHealthControlPostureResponse,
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
    read_market_environment_context,
    read_trust_intelligence_summary,
    read_trust_intelligence_assessment,
)
from app.services.dashboard_v2.diagnostics import emit_event, timed_stage
from app.services.dashboard_v2.investigation_oversight import (
    read_investigation_action_oversight_summary,
)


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


def _investigation_oversight_module_access(db: Session, access: Any) -> dict[str, bool]:
    """Resolve optional IIS submodule visibility without making the whole page fail.

    The base IIS read dependency and Dashboard read policy are mandatory on the
    route. Specialist modules are queried only after their own canonical V2
    capability and required IIS commercial feature have both been verified.
    Case-level READ authorization remains a separate mandatory check in the
    Investigation Centre access policy for every candidate case.
    """
    module_requirements = {
        "intake": ((INVESTIGATION_INTAKE_READ,), None),
        "authority_scope": ((INVESTIGATION_AUTHORITY_READ, INVESTIGATION_SCOPE_READ), FEATURE_IIS_INSTITUTIONAL_GOVERNANCE),
        "governance": ((INVESTIGATION_ASSIGNMENT_READ, INVESTIGATION_PLAN_READ), FEATURE_IIS_INSTITUTIONAL_GOVERNANCE),
        "evidence": ((INVESTIGATION_EVIDENCE_READ,), None),
        "temporal": ((INVESTIGATION_TEMPORAL_READ,), FEATURE_IIS_ADVANCED_ANALYSIS),
        "analysis": ((INVESTIGATION_ANALYSIS_READ,), FEATURE_IIS_ADVANCED_ANALYSIS),
        "actions": ((INVESTIGATION_ACTION_READ,), None),
        "reporting_closure": ((INVESTIGATION_REPORT_READ,), FEATURE_IIS_INSTITUTIONAL_GOVERNANCE),
    }
    entitlement_cache: dict[str, bool] = {}
    result: dict[str, bool] = {}
    for module, (capabilities, feature) in module_requirements.items():
        permitted = True
        for capability in capabilities:
            try:
                # Capability resolution is deliberately timed per grant. This
                # reveals whether the authorization service repeats member-grant
                # resolution for each require() call without bypassing its
                # canonical decision logic.
                with timed_stage(
                    f"investigation_oversight.module_capability.{capability.lower()}"
                ):
                    access.service.require(
                        access.context,
                        _workspace_authorization_request(access, capability),
                    )
            except (AuthorizationV2Error, PermissionError, ValueError):
                permitted = False
                break
        if permitted and feature:
            if feature not in entitlement_cache:
                try:
                    with timed_stage(
                        f"investigation_oversight.module_entitlement.{feature.lower().replace('.', '_')}"
                    ):
                        require_iis_entitlements(
                            db,
                            workspace_id=int(access.workspace_id),
                            entitlement_keys=(feature,),
                        )
                    entitlement_cache[feature] = True
                except EntitlementNotGranted:
                    entitlement_cache[feature] = False
            permitted = entitlement_cache[feature]
        result[module] = permitted
    return result



def _enable_dashboard_overview_entitlement_projection_cache(
    db: Session = Depends(get_db),
) -> None:
    """Enable projection reuse only for this read-only Dashboard Overview request.

    The cache is held in this request's SQLAlchemy Session.info and is discarded
    when the dependency closes the Session. Other routes retain fresh evaluation.
    """
    db.info["ttl_dashboard_overview_entitlement_cache_enabled"] = True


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
)
@with_workspace_rls_context
def get_institutional_overview_v2(
    workspace_id: int,
    db: Session = Depends(get_db),
    _entitlement_projection_cache: None = Depends(_enable_dashboard_overview_entitlement_projection_cache),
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

@router.get(
    "/trust-intelligence-assessment",
    response_model=DashboardTrustIntelligenceAssessmentResponse,
    summary="Read the canonical Trust Intelligence assessment for Dashboard V2",
)
@with_workspace_rls_context
def get_trust_intelligence_assessment_v2(
    workspace_id: int,
    db: Session = Depends(get_db),
    _commercial_access: Any = Depends(_DASHBOARD_ANALYTICS_CORE_ACCESS),
    ucs=Depends(get_ucs_service),
    _access=Depends(_DASHBOARD_READ),
) -> DashboardTrustIntelligenceAssessmentResponse:
    """Read the canonical, tier-projected TI assessment inside workspace RLS.

    This endpoint reuses the TI-owned Dashboard read helper and existing policy,
    membership, capability and core-entitlement checks. It performs no writes,
    does not load workspace claim history, and does not recompute TI outputs.
    """
    with timed_stage("trust_intelligence_assessment.route_handler"):
        result = read_trust_intelligence_assessment(
            workspace_id,
            db=db,
            workspace_access=_access,
            ucs=ucs,
        )
        emit_event(
            "source.trust_intelligence_assessment",
            "source_result",
            source_status=result.source.status,
            limitation_code=result.source.limitation_code,
        )
        return DashboardTrustIntelligenceAssessmentResponse(
            source=result.source,
            data=result.data,
        )



@router.get(
    "/investigation-action-oversight",
    summary="Read the principal-scoped Investigation and Action Oversight summary",
)
@with_workspace_rls_context
def get_investigation_action_oversight_v2(
    workspace_id: int,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000),
    db: Session = Depends(get_db),
    _iis_read: Any = Depends(_IIS_READ),
    _dashboard_access: Any = Depends(_DASHBOARD_READ),
) -> dict[str, Any]:
    """Return read-only aggregates over cases the current IIS principal may read.

    Base IIS and Dashboard access are mandatory. Specialist IIS module summaries
    are independently gated by their canonical workspace capabilities and
    commercial entitlements; a missing specialist grant restricts that module
    instead of blocking unrelated oversight sections. Every case included in
    the portfolio still passes the authoritative purpose-bound IIS READ policy.
    """
    principal_id = str(getattr(_iis_read, "user_id", "") or "").strip()
    if not principal_id:
        from fastapi import HTTPException
        raise HTTPException(status_code=401, detail="Authenticated IIS principal is required")

    with timed_stage("investigation_oversight.route_handler"):
        try:
            with timed_stage("investigation_oversight.module_access_resolution"):
                module_access = _investigation_oversight_module_access(db, _iis_read)
            case_action_entitlements_prevalidated = {"READ"}
            if module_access.get("temporal"):
                case_action_entitlements_prevalidated.add("READ_TEMPORAL")
            if module_access.get("analysis"):
                case_action_entitlements_prevalidated.add("READ_ANALYSIS")
            if module_access.get("reporting_closure"):
                case_action_entitlements_prevalidated.add("READ_REPORTS")
            result = read_investigation_action_oversight_summary(
                workspace_id=workspace_id,
                principal_id=principal_id,
                access_purpose=access_purpose,
                db=db,
                module_access=module_access,
                case_action_entitlements_prevalidated=case_action_entitlements_prevalidated,
            )
        except Exception as exc:
            # Preserve the owning IIS route's canonical HTTP mapping for
            # purpose-bound entitlement or case authorization failures.
            from app.services.entitlements_v2.contracts import EntitlementError
            if isinstance(exc, EntitlementError):
                _raise_http(exc)
            raise
        emit_event(
            "source.investigation_action_oversight",
            "source_result",
            source_status=result["source"]["status"],
            limitation_code=result["source"].get("limitation_code"),
            returned_count=result["data"]["investigations"]["total_authorized"],
        )
        return result


@router.get(
    "/market-environment-context",
    response_model=DashboardMarketEnvironmentContextResponse,
    summary="Read the source-attributed Market Environment Context Dashboard projection",
)
@with_workspace_rls_context
def get_market_environment_context_v2(
    workspace_id: int,
    db: Session = Depends(get_db),
    _commercial_access: Any = Depends(_DASHBOARD_ANALYTICS_CORE_ACCESS),
    _access=Depends(_DASHBOARD_READ),
) -> DashboardMarketEnvironmentContextResponse:
    """Return one read-only Market Environment context projection.

    Dashboard read policy, workspace RLS and the canonical Market Environment
    overview page/operation entitlement gate are all retained. The source adapter
    returns an explicit unavailable/not-authorized envelope rather than treating
    inaccessible source data as zero. No source-owned operational workflow runs.
    """
    with timed_stage("market_environment_context.route_handler"):
        result = read_market_environment_context(
            workspace_id,
            db=db,
            workspace_access=_access,
        )
        emit_event(
            "source.market_environment_context",
            "source_result",
            source_status=result.source.status,
            limitation_code=result.source.limitation_code,
        )
        return DashboardMarketEnvironmentContextResponse(
            source=result.source,
            data=result.data,
        )

@router.get(
    "/operational-health-control-posture",
    response_model=DashboardOperationalHealthControlPostureResponse,
    summary="Read the source-attributed Operational Health and Control Posture projection",
    dependencies=[Depends(_require_workspace_member_scope)],
)
@with_workspace_rls_context
def get_operational_health_control_posture_v2(
    workspace_id: int,
    db: Session = Depends(get_db),
    ucs=Depends(get_ucs_service),
    _access=Depends(_DASHBOARD_READ),
) -> DashboardOperationalHealthControlPostureResponse:
    """Read bounded, source-owned operational signals within workspace RLS.

    The Dashboard read policy and workspace membership remain mandatory.
    Each upstream adapter applies its own capability and entitlement boundary;
    source-level restrictions are returned as not_authorized instead of
    suppressing unrelated source summaries. IIS remains on its separate
    purpose-bound endpoint and is never accessed or inferred here.
    """
    with timed_stage("operational_health_control_posture.route_handler"):
        from app.services.dashboard_v2.operational_health import (
            read_operational_health_control_posture,
        )

        return read_operational_health_control_posture(
            workspace_id,
            db=db,
            workspace_access=_access,
            ucs=ucs,
        )
