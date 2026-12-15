from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import text
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    require_v2_capability_and_optional_entitlement,
    require_v2_optional_mapped_entitlement,
)
from app.api.acquisition_entitlement import available_acquisition_providers, entitlements_v2_enabled, normalize_provider_code
from app.services.authorization_v2.capabilities import EVIDENCE_ACQUISITION_READ
from app.models.import_job import ImportJob
from app.models.sync_job import SyncJob

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.claim_schema import ClaimSchema
from app.models.trade import Trade
from app.models.user import User
from app.models.workspace import Workspace
from app.models.workspace_preferences import (
    WorkspacePreferences,
)
from app.models.broker_connection import BrokerConnection
from app.models.broker_adapter import BrokerAdapter
from app.models.workspace_membership import WorkspaceMembership
from app.services.administration_v2.workspace_provisioning import provision_workspace_with_owner
from app.services.administration_v2.shared_workspace_provisioning import (
    provision_additional_workspace_with_owner,
)
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.entitlements import (
    normalize_plan_code,
    normalize_billing_status,
    resolve_workspace_plan_code,
    build_entitlement_snapshot,
    get_workspace_plan_limits,
)
from app.services.metrics_service import (
    get_workspace_trade_metrics,
)

from app.services.workspace_lifecycle_v2.read_service import (
    read_workspace_lifecycle_events,
    read_workspace_lifecycle_status,
)
from app.services.workspace_lifecycle_v2.operations_service import (
    assess_lifecycle_request,
    create_lifecycle_request,
    decide_lifecycle_request,
    execute_lifecycle_request,
    list_lifecycle_requests,
    read_lifecycle_request,
)
from app.schemas.workspace_lifecycle_v2 import (
    WorkspaceLifecycleAssessmentRequest,
    WorkspaceLifecycleDecisionRequest,
    WorkspaceLifecycleExecuteRequest,
    WorkspaceLifecycleRequestCreate,
)
from app.api.authorization_v2_deps import assert_v2_elevated_permission

from app.models.broker_credential import (
    BrokerCredential,
)

from app.services.broker_verification_service import (
    verify_connection,
)

from app.models.broker_account import (
    BrokerAccount,
    BrokerAccountConnectionLinkV2,
)
from app.services.broker_account_identity_v2 import (
    BrokerAccountIdentityError,
    broker_account_quota_metering_state,
    canonical_broker_account_identity,
)
from app.services.entitlements_v2.usage import (
    commit_quota_reservation,
    reserve_quota,
)
from app.services.entitlements_v2.contracts import (
    EntitlementIntegrityError,
    QuotaAdapterUnavailable,
    QuotaExceeded,
    UsageReservationError,
)

from app.services.plan_simulation import (
    PlanSimulationService,
)

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
)
from app.api.route_policy_dependencies import require_route_policy
from app.services.authorization_v2.member_access_resolver import (
    MemberDomainAccessError,
    require_domain_level,
)



from fastapi import UploadFile, File, Form


router = APIRouter()

_WORKSPACE_MANAGE_ENTITLEMENT = require_v2_optional_mapped_entitlement(
    "feature.administration.workspace.manage",
    "operation",
    "workspace.billing_account.additional_workspace.create",
)


def enforce_internal_workspace_admin_access(
    workspace: Workspace,
    access: V2WorkspaceAuthorization,
) -> None:
    """Require explicit Administration Operating access for internal workspaces.

    Internal-workspace authorization is based on the effective V2 assignment,
    never the legacy WorkspaceMembership.role field.
    """
    if not getattr(workspace, "is_internal_workspace", False):
        return
    try:
        require_domain_level(
            access.effective_access,
            "administration",
            "operating",
        )
    except MemberDomainAccessError as exc:
        raise HTTPException(
            status_code=403,
            detail={
                "code": exc.code,
                "domain": exc.domain,
                "required_level": exc.required_level,
                "actual_level": exc.actual_level,
            },
        ) from exc



class CreateBrokerConnectionRequest(BaseModel):
    provider: str
    connection_name: str


class VerifyBrokerConnectionRequest(
    BaseModel
):
    connection_id: int

    login: str | None = None
    password: str | None = None
    server: str | None = None

    host: str | None = None
    port: int | None = None
    client_id: int | None = None

    flex_query_id: str | None = None
    flex_token: str | None = None


class CreateWorkspacePayload(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class CreateAdditionalWorkspacePayload(BaseModel):
    name: str = Field(min_length=3, max_length=200)


class UpdateWorkspaceSettingsPayload(BaseModel):
    name: str = Field(
        min_length=1,
        max_length=200,
    )

    description: str | None = Field(
        default=None,
        max_length=1000,
    )

    billing_email: str | None = Field(
        default=None,
        max_length=255,
    )

    timezone: str = "UTC"

    language: str = "English"

    currency: str = "USD"

    date_format: str = "YYYY-MM-DD"

    auto_refresh: bool = True

    auto_save: bool = True




def serialize_workspace_settings(workspace: Workspace):
    limits = get_workspace_plan_limits(workspace)

    return {

        "workspace_id": workspace.id,

        "name": workspace.name,

        "description": workspace.description,

        "billing_email": workspace.billing_email,

        "plan_code": resolve_workspace_plan_code(workspace),

        "billing_status": normalize_billing_status(
            workspace.billing_status
        ),

        "limits": limits,

        "stripe_customer_id": workspace.stripe_customer_id,

        "stripe_subscription_id": workspace.stripe_subscription_id,

        "subscription_current_period_end": (
            workspace.subscription_current_period_end.isoformat()
            if workspace.subscription_current_period_end
            else None
        ),

        "created_at": (
            workspace.created_at.isoformat()
            if workspace.created_at
            else None
        ),

        "updated_at": (
            workspace.updated_at.isoformat()
            if workspace.updated_at
            else None
        ),

        # --------------------------------------------------
        # Settings Page Extensions
        # --------------------------------------------------

        "preferences": None,

        "profile": {

            "workspace_name": workspace.name,

            "description": workspace.description,

            "billing_email": workspace.billing_email,

        },

        "branding": None,

        "verification_preferences": None,

        "governance": None,

        "billing_summary": None,

        "platform_readiness": None,

        # --------------------------------------------------
        # Billing Page Compatibility
        # --------------------------------------------------

        "configured_plan": normalize_plan_code(
            workspace.plan_code
        ),

        "effective_plan": resolve_workspace_plan_code(
            workspace
        ),

        # --------------------------------------------------
        # Plan Simulation Compatibility
        # --------------------------------------------------

        "is_internal": bool(
            getattr(
                workspace,
                "is_internal_workspace",
                False,
            )
        ),

        "effective_plan_code":
            resolve_workspace_plan_code(
                workspace
            ),

        "effective_plan_detail": None,

        "effective_limits": {

            "claim_limit":
                limits.get(
                    "claims",
                    0,
                ),

            "trade_limit":
                limits.get(
                    "trades",
                    0,
                ),

            "member_limit":
                limits.get(
                    "members",
                    0,
                ),

            "storage_limit_mb":
                limits.get(
                    "storage_mb",
                    0,
                ),

        },

        "plan_governance": {

            "configured_plan_code":
                normalize_plan_code(
                    workspace.plan_code
                ),

            "effective_plan_code":
                resolve_workspace_plan_code(
                    workspace
                ),

            "billing_status":
                normalize_billing_status(
                    workspace.billing_status
                ),

            "paid_access_active":
                True,

            "plan_mismatch":
                False,

            "reason":
                "internal",

            "message":
                "Internal workspace plan.",

        },

        "billing_provider": (
            workspace.billing_provider
            or "manual"
        ),

        "billing_status": normalize_billing_status(
            workspace.billing_status
        ),

    }


def build_upgrade_recommendation(
    configured_plan_code: str,
    effective_plan_code: str,
    usage_summary: dict,
    plan_mismatch: bool = False,
):
    current_order = get_plan_order()
    configured_normalized = normalize_plan_code(configured_plan_code)
    effective_normalized = normalize_plan_code(effective_plan_code)

    configured_index = current_order.index(configured_normalized)
    effective_index = current_order.index(effective_normalized)

    configured_breached_dimensions = []
    configured_near_limit_dimensions = []

    for key, row in usage_summary.items():
        if key == "active_trades":
            continue
        configured_row = usage_row_for_plan(configured_normalized, row["used"], key)

        if configured_row["status"] == "over_limit":
            configured_breached_dimensions.append(key)
        elif configured_row["status"] in {"at_limit", "near_limit"}:
            configured_near_limit_dimensions.append(key)

    configured_has_breaches = len(configured_breached_dimensions) > 0
    configured_has_near_limits = len(configured_near_limit_dimensions) > 0

    if plan_mismatch and configured_index > effective_index:
        if not configured_has_breaches and not configured_has_near_limits:
            configured_plan = get_plan_definition(configured_normalized)
            return {
                "current_plan_code": configured_normalized,
                "effective_plan_code": effective_normalized,
                "recommendation_basis_plan_code": configured_normalized,
                "recommended_plan_code": configured_normalized,
                "recommended_plan_name": configured_plan["name"],
                "recommended_plan_is_distinct": False,
                "upgrade_required_now": False,
                "upgrade_recommended_soon": False,
                "billing_activation_recommended": configured_normalized not in {"sandbox", "starter"},
                "already_at_highest_tier": configured_index >= len(current_order) - 1,
                "breached_dimensions": [],
                "near_limit_dimensions": [],
            }

        if configured_has_near_limits and not configured_has_breaches:
            if configured_index < len(current_order) - 1:
                recommended_index = configured_index + 1
                recommended_plan = get_plan_definition(current_order[recommended_index])
                return {
                    "current_plan_code": configured_normalized,
                    "effective_plan_code": effective_normalized,
                    "recommendation_basis_plan_code": configured_normalized,
                    "recommended_plan_code": recommended_plan["code"],
                    "recommended_plan_name": recommended_plan["name"],
                    "recommended_plan_is_distinct": True,
                    "upgrade_required_now": False,
                    "upgrade_recommended_soon": True,
                    "billing_activation_recommended": configured_normalized not in {"sandbox", "starter"},
                    "already_at_highest_tier": False,
                    "breached_dimensions": [],
                    "near_limit_dimensions": configured_near_limit_dimensions,
                }

            configured_plan = get_plan_definition(configured_normalized)
            return {
                "current_plan_code": configured_normalized,
                "effective_plan_code": effective_normalized,
                "recommendation_basis_plan_code": configured_normalized,
                "recommended_plan_code": configured_plan["code"],
                "recommended_plan_name": configured_plan["name"],
                "recommended_plan_is_distinct": False,
                "upgrade_required_now": False,
                "upgrade_recommended_soon": False,
                "billing_activation_recommended": configured_normalized not in {"sandbox", "starter"},
                "already_at_highest_tier": True,
                "breached_dimensions": [],
                "near_limit_dimensions": configured_near_limit_dimensions,
            }

    current_index = max(configured_index, effective_index)
    current_normalized = current_order[current_index]

    breached_dimensions = []
    near_limit_dimensions = []

    for key, row in usage_summary.items():
        if key == "active_trades":
            continue
        used = row["used"]
        limit = row["limit"]
        ratio = row["ratio"]

        if limit and limit > 0 and used > limit:
            breached_dimensions.append(key)
        elif limit and limit > 0 and ratio is not None and ratio >= 0.8:
            near_limit_dimensions.append(key)

    has_breaches = len(breached_dimensions) > 0
    has_near_limits = len(near_limit_dimensions) > 0
    already_at_highest_tier = current_index >= len(current_order) - 1

    if (has_breaches or has_near_limits) and not already_at_highest_tier:
        recommended_index = current_index + 1
    else:
        recommended_index = current_index

    recommended_plan_code = current_order[recommended_index]
    recommended_plan = get_plan_definition(recommended_plan_code)
    has_distinct_recommendation = recommended_plan_code != current_normalized

    return {
        "current_plan_code": configured_normalized,
        "effective_plan_code": effective_normalized,
        "recommendation_basis_plan_code": current_normalized,
        "recommended_plan_code": recommended_plan_code,
        "recommended_plan_name": recommended_plan["name"],
        "recommended_plan_is_distinct": has_distinct_recommendation,
        "upgrade_required_now": has_breaches and has_distinct_recommendation,
        "upgrade_recommended_soon": (not has_breaches) and has_near_limits and has_distinct_recommendation,
        "billing_activation_recommended": (
            plan_mismatch
            and configured_index > effective_index
            and not has_distinct_recommendation
            and configured_normalized not in {"sandbox", "starter"}
        ),
        "already_at_highest_tier": already_at_highest_tier,
        "breached_dimensions": breached_dimensions,
        "near_limit_dimensions": near_limit_dimensions,

        "billing_activation_recommended": (
            configured_normalized not in {"sandbox", "starter"}
        ),
    }


@router.get("/workspaces")
def list_my_workspaces(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(WorkspaceMembership, Workspace)
        .join(Workspace, Workspace.id == WorkspaceMembership.workspace_id)
        .filter(
            WorkspaceMembership.user_id == current_user.id,
            WorkspaceMembership.membership_status == "active",
        )
        .order_by(Workspace.id.asc())
        .all()
    )

    # This is a membership-scoped workspace selector, not an authorization
    # decision. All workspace data and operations are guarded independently by
    # the canonical V2 authorization dependency.
    return [
        {
            "workspace_id": workspace.id,
            "workspace_name": workspace.name,
            "workspace_role": membership.role,  # display compatibility only
        }
        for membership, workspace in rows
    ]

@router.post("/workspaces")
def create_workspace(
    payload: CreateWorkspacePayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Workspace and owner-membership root rows are created by the existing
    # SECURITY DEFINER function; runtime credentials do not INSERT either row.
    # Keep this route's established sandbox/quota defaults while the shared
    # provisioner creates the customer pre-subscription V2 baseline.
    workspace, membership = provision_workspace_with_owner(
        db,
        user_id=current_user.id,
        workspace_name=payload.name,
        workspace_overrides={
            "plan_code": "sandbox",
            "billing_status": "inactive",
            "claim_limit": 5,
            "trade_limit": 1000,
            "member_limit": 3,
            "storage_limit_mb": 100,
        },
        baseline_reason="Initial customer pre-subscription access baseline.",
        materialize_entitlements=bool(getattr(current_user, "email_verified", False)),
    )

    db.commit()
    db.refresh(workspace)

    return {
        "workspace_id": workspace.id,
        "workspace_name": workspace.name,
        "workspace_role": membership.role,
    }


@router.post("/workspaces/{workspace_id}/additional-workspaces")
def create_additional_workspace_under_billing_account(
    workspace_id: int,
    payload: CreateAdditionalWorkspacePayload,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=200),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("workspace.billing_account.additional_workspace.create")
    ),
    _commercial_workspace_manage: V2WorkspaceAuthorization = Depends(
        _WORKSPACE_MANAGE_ENTITLEMENT
    ),
):
    """Create a sibling workspace under the source workspace's billing account.

    The source account is never accepted from the request body. Authorization
    binds this operation to ``workspace_id`` and the protected database helper
    derives the active billing account from the verified source workspace.
    """
    try:
        result = provision_additional_workspace_with_owner(
            db,
            source_workspace_id=workspace_id,
            user_id=access.user_id,
            workspace_name=payload.name,
            idempotency_key=idempotency_key,
        )
        db.commit()
        return result
    except EntitlementError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except Exception:
        db.rollback()
        raise


@router.get("/workspaces/{workspace_id}/dashboard")
def get_workspace_dashboard(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.dashboard.read')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    member_count = db.query(WorkspaceMembership).filter(
        WorkspaceMembership.workspace_id == workspace_id
    ).count()
    trade_count = db.query(Trade).filter(Trade.workspace_id == workspace_id).count()
    claim_count = db.query(ClaimSchema).filter(ClaimSchema.workspace_id == workspace_id).count()

    return {
        "workspace_id": workspace.id,
        "workspace_name": workspace.name,
        "member_count": member_count,
        "trade_count": trade_count,
        "claim_count": claim_count,
    }

@router.get(
    "/workspaces/{workspace_id}/snapshot"
)
def get_workspace_snapshot(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.snapshot.read')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    trade_count = db.query(Trade).filter(Trade.workspace_id == workspace_id).count()
    claim_count = db.query(ClaimSchema).filter(ClaimSchema.workspace_id == workspace_id).count()
    member_count = db.query(WorkspaceMembership).filter(
        WorkspaceMembership.workspace_id == workspace_id
    ).count()

    return {
        "workspace_id": workspace.id,
        "workspace_name": workspace.name,
        "trade_count": trade_count,
        "claim_count": claim_count,
        "member_count": member_count,
        "generated_at": datetime.utcnow().isoformat(),
    }

@router.get("/workspaces/{workspace_id}/settings")
def get_workspace_settings(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.settings.read')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    settings = serialize_workspace_settings(workspace)
    preferences = (
        db.query(WorkspacePreferences)
        .filter(WorkspacePreferences.workspace_id == workspace.id)
        .first()
    )

    settings["preferences"] = {
        "timezone": preferences.timezone if preferences else "UTC",
        "language": preferences.language if preferences else "English",
        "currency": preferences.currency if preferences else "USD",
        "date_format": preferences.date_format if preferences else "YYYY-MM-DD",
        "auto_refresh": preferences.auto_refresh if preferences else True,
        "auto_save": preferences.auto_save if preferences else True,
    }
    settings["billing"] = {
        "provider": workspace.billing_provider or "manual",
        "status": normalize_billing_status(workspace.billing_status),
        "configured_plan": normalize_plan_code(workspace.plan_code),
        "effective_plan": resolve_workspace_plan_code(workspace),
    }
    return settings

@router.patch("/workspaces/{workspace_id}/settings")
def update_workspace_settings(
    workspace_id: int,
    payload: UpdateWorkspaceSettingsPayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.settings.update')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    workspace.name = payload.name.strip()
    workspace.description = (payload.description or "").strip() or None
    workspace.billing_email = (payload.billing_email or "").strip() or None

    preferences = (
        db.query(WorkspacePreferences)
        .filter(WorkspacePreferences.workspace_id == workspace.id)
        .first()
    )
    if preferences is None:
        preferences = WorkspacePreferences(workspace_id=workspace.id)
        db.add(preferences)

    preferences.timezone = payload.timezone
    preferences.language = payload.language
    preferences.currency = payload.currency
    preferences.date_format = payload.date_format
    preferences.auto_refresh = payload.auto_refresh
    preferences.auto_save = payload.auto_save
    workspace.updated_at = datetime.utcnow()

    db.commit()
    db.refresh(workspace)
    settings = serialize_workspace_settings(workspace)
    settings["preferences"] = {
        "timezone": preferences.timezone,
        "language": preferences.language,
        "currency": preferences.currency,
        "date_format": preferences.date_format,
        "auto_refresh": preferences.auto_refresh,
        "auto_save": preferences.auto_save,
    }
    settings["billing"] = {
        "provider": workspace.billing_provider or "manual",
        "status": normalize_billing_status(workspace.billing_status),
        "configured_plan": normalize_plan_code(workspace.plan_code),
        "effective_plan": resolve_workspace_plan_code(workspace),
    }
    return settings

@router.get("/workspaces/{workspace_id}/usage")
def get_workspace_usage(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.usage.read')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    entitlement = build_entitlement_snapshot(workspace_id, db)
    entitlement["commercial_services"] = entitlement.get("commercial_services", {})
    entitlement["features"] = entitlement.get("features", {})
    entitlement["permissions"] = entitlement.get("permissions", {})
    entitlement.setdefault("usage", {})
    entitlement.setdefault("limits", {})
    entitlement.setdefault("metrics", {})

    trade_metrics = get_workspace_trade_metrics(db, workspace_id)
    entitlement["usage"]["trades"] = trade_metrics["used"]
    entitlement["usage"]["active_trades"] = trade_metrics["ledger_count"]
    entitlement["limits"]["trades"] = trade_metrics["limit"]
    entitlement["trade_metrics"] = trade_metrics
    entitlement["configured_plan"] = normalize_plan_code(workspace.plan_code)
    entitlement["effective_plan"] = resolve_workspace_plan_code(workspace)
    entitlement["billing_status"] = normalize_billing_status(workspace.billing_status)
    return entitlement

@router.get("/workspaces/{workspace_id}/entitlements")
def get_workspace_entitlements(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.entitlements.read')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    entitlement = build_entitlement_snapshot(workspace_id, db)
    entitlement["configured_plan"] = normalize_plan_code(workspace.plan_code)
    entitlement["effective_plan"] = resolve_workspace_plan_code(workspace)
    entitlement["billing_status"] = normalize_billing_status(workspace.billing_status)
    return entitlement

class PlanSimulationRequest(BaseModel):

    plan: str


import os


def ensure_plan_simulation_enabled(
    workspace: Workspace,
):
    """
    Production safety.

    Plan Simulation is only available when explicitly enabled
    and only inside internal workspaces.
    """

    if (
        os.getenv(
            "ENABLE_PLAN_SIMULATION",
            "false",
        ).lower()
        != "true"
    ):
        raise HTTPException(
            status_code=404,
            detail="Not Found",
        )

    if not getattr(
        workspace,
        "is_internal_workspace",
        False,
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "Plan simulation is restricted "
                "to internal workspaces."
            ),
        )


@router.get(
    "/workspaces/{workspace_id}/plan-simulation"
)
def get_plan_simulation(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.plan_simulation.read')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    ensure_plan_simulation_enabled(workspace)
    enforce_internal_workspace_admin_access(workspace, access)
    return PlanSimulationService.build_snapshot(workspace)

@router.put(
    "/workspaces/{workspace_id}/plan-simulation"
)
def update_plan_simulation(
    workspace_id: int,
    request: PlanSimulationRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.plan_simulation.update')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    ensure_plan_simulation_enabled(workspace)
    enforce_internal_workspace_admin_access(workspace, access)
    PlanSimulationService.set_override(workspace_id, request.plan)
    return PlanSimulationService.build_snapshot(workspace)

@router.delete(
    "/workspaces/{workspace_id}/plan-simulation"
)
def clear_plan_simulation(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.plan_simulation.clear')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    ensure_plan_simulation_enabled(workspace)
    enforce_internal_workspace_admin_access(workspace, access)
    PlanSimulationService.clear_override(workspace_id)
    return PlanSimulationService.build_snapshot(workspace)

@router.get("/workspaces/{workspace_id}/governance")
def get_workspace_governance(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.governance.read')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    return {
        "workspace_id": workspace.id,
        "configured_plan": normalize_plan_code(workspace.plan_code),
        "effective_plan": resolve_workspace_plan_code(workspace),
        "billing_status": normalize_billing_status(workspace.billing_status),
        "billing_provider": workspace.billing_provider or "manual",
        "created_at": workspace.created_at.isoformat() if workspace.created_at else None,
        "updated_at": workspace.updated_at.isoformat() if workspace.updated_at else None,
        "workspace_locked": False,
        "verification_locked": False,
        "claim_lock_enabled": True,
        "publish_enabled": True,
        "owner_required": True,
    }

@router.get("/workspaces/{workspace_id}/broker-connections")
def list_broker_connections(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.broker_connections.read')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    enforce_internal_workspace_admin_access(workspace, access)

    connections = (
        db.query(BrokerConnection)
        .filter(BrokerConnection.workspace_id == workspace_id)
        .order_by(BrokerConnection.id.desc())
        .all()
    )
    return [
        {
            "id": row.id,
            "workspace_id": row.workspace_id,
            "provider": row.provider,
            "connection_name": row.connection_name,
            "account_id": row.account_id,
            "account_name": row.account_name,
            "adapter_type": row.adapter_type,
            "sync_mode": row.sync_mode,
            "connection_status": row.connection_status,
            "sync_status": row.sync_status,
            "verification_status": row.verification_status,
            "trust_tier": row.trust_tier,
            "last_sync_error": row.last_sync_error,
            "last_sync_at": row.last_sync_at.isoformat() if row.last_sync_at else None,
            "verified_at": row.verified_at.isoformat() if row.verified_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "account_environment": row.account_environment,
        }
        for row in connections
    ]

@router.post(
    "/workspaces/{workspace_id}/broker-connections"
)
def create_broker_connection(
    workspace_id: int,
    payload: CreateBrokerConnectionRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.broker_connections.create')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    enforce_internal_workspace_admin_access(workspace, access)

    adapter = (
        db.query(BrokerAdapter)
        .filter(BrokerAdapter.provider == payload.provider)
        .first()
    )
    if adapter is None:
        raise HTTPException(status_code=404, detail="Adapter not found")

    connection = BrokerConnection(
        workspace_id=workspace_id,
        provider=payload.provider,
        connection_name=payload.connection_name,
        adapter_type=adapter.adapter_type,
        trust_tier=adapter.trust_tier,
        connection_status="pending",
        sync_status="idle",
        verification_status="pending",
        account_environment="unknown",
    )
    db.add(connection)
    db.commit()
    db.refresh(connection)
    return {
        "id": connection.id,
        "provider": connection.provider,
        "connection_name": connection.connection_name,
        "connection_status": connection.connection_status,
        "verification_status": connection.verification_status,
        "trust_tier": connection.trust_tier,
    }

@router.post(
    "/workspaces/{workspace_id}/broker-connections/verify"
)
def verify_broker_connection(
    workspace_id: int,
    payload: VerifyBrokerConnectionRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.broker_connections.verify')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    enforce_internal_workspace_admin_access(workspace, access)

    connection = (
        db.query(BrokerConnection)
        .filter(
            BrokerConnection.id == payload.connection_id,
            BrokerConnection.workspace_id == workspace_id,
        )
        .first()
    )
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")

    result = verify_connection(connection.provider, payload.model_dump())
    if not result["success"]:
        connection.connection_status = "verification_failed"
        db.commit()
        raise HTTPException(status_code=400, detail=result["error"])

    existing_credential = (
        db.query(BrokerCredential)
        .filter(BrokerCredential.connection_id == connection.id)
        .first()
    )
    if connection.provider in ["interactive_brokers", "ibkr"]:
        if existing_credential:
            existing_credential.host = payload.host
            existing_credential.port = payload.port
            existing_credential.client_id = payload.client_id
            existing_credential.flex_enabled = bool(payload.flex_query_id and payload.flex_token)
            existing_credential.flex_query_id = payload.flex_query_id
            existing_credential.flex_token_encrypted = payload.flex_token
        else:
            db.add(BrokerCredential(
                connection_id=connection.id,
                credential_type="ibkr_gateway",
                host=payload.host,
                port=payload.port,
                client_id=payload.client_id,
                flex_enabled=bool(payload.flex_query_id and payload.flex_token),
                flex_query_id=payload.flex_query_id,
                flex_token_encrypted=payload.flex_token,
            ))
    else:
        if existing_credential:
            existing_credential.username = payload.login
            existing_credential.password_encrypted = payload.password
            existing_credential.server_name = payload.server
        else:
            db.add(BrokerCredential(
                connection_id=connection.id,
                credential_type="broker_login",
                username=payload.login,
                password_encrypted=payload.password,
                server_name=payload.server,
            ))

    connection.account_id = result["account_id"]
    connection.account_name = result["account_name"]
    connection.account_environment = result["account_environment"]
    connection.broker_account_id = result.get("broker_account_id")
    connection.broker_server = result.get("broker_server")
    connection.broker_currency = result.get("currency")
    connection.broker_leverage = result.get("leverage")
    connection.account_balance = result.get("balance")
    connection.account_equity = result.get("equity")
    connection.connection_status = "connected"
    connection.verification_status = "verified"
    connection.verified_at = datetime.utcnow()
    db.commit()
    return {
        "success": True,
        "connection_id": connection.id,
        "account_id": connection.account_id,
        "account_name": connection.account_name,
        "environment": connection.account_environment,
        "broker_account_id": connection.broker_account_id,
        "broker_server": connection.broker_server,
        "currency": connection.broker_currency,
        "balance": connection.account_balance,
        "equity": connection.account_equity,
    }

def _broker_account_value(account, *names):
    for name in names:
        if isinstance(account, dict):
            value = account.get(name)
        else:
            value = getattr(account, name, None)
        if value is not None and str(value).strip():
            return value
    return None


@router.post(
    "/workspaces/{workspace_id}/broker-connections/{connection_id}/discover-accounts"
)
def discover_broker_accounts(
    workspace_id: int,
    connection_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.broker_connections.discover_accounts')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    enforce_internal_workspace_admin_access(workspace, access)

    connection = (
        db.query(BrokerConnection)
        .filter(
            BrokerConnection.id == connection_id,
            BrokerConnection.workspace_id == workspace_id,
        )
        .first()
    )
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")

    credential = (
        db.query(BrokerCredential)
        .filter(BrokerCredential.connection_id == connection.id)
        .first()
    )
    if credential is None:
        raise HTTPException(status_code=400, detail="Credential missing")

    from app.services.broker_connector_factory import get_connector

    connector = get_connector(connection.provider, credential)
    accounts = connector.discover_accounts() or []

    # The advisory transaction lock and unique index serialize duplicate
    # discoveries across distinct connections in the same workspace.
    metering_state = broker_account_quota_metering_state()
    if metering_state == "misconfigured":
        raise HTTPException(
            status_code=503,
            detail={
                "code": "broker_account_quota_gate_configuration_incomplete",
                "message": "Billing V2, Entitlements V2 and Usage Metering V2 must be enabled together.",
            },
        )
    metering_enabled = metering_state == "enabled"
    discovered_identities = {}
    created_count = 0
    linked_count = 0

    try:
        for account in accounts:
            raw_account_id = _broker_account_value(account, "account_id", "broker_account_id")
            raw_server = (
                _broker_account_value(account, "broker_server", "server")
                or connection.broker_server
            )
            raw_environment = (
                _broker_account_value(account, "environment", "account_environment")
                or connection.account_environment
                or "unknown"
            )
            try:
                identity = canonical_broker_account_identity(
                    workspace_id=workspace_id,
                    provider=connection.provider,
                    server=raw_server,
                    account_id=raw_account_id,
                    environment=raw_environment,
                )
            except BrokerAccountIdentityError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "broker_account_identity_invalid",
                        "message": str(exc),
                    },
                ) from exc

            identity_tuple = (
                identity.workspace_id,
                identity.provider,
                identity.server,
                identity.account_id,
                identity.environment,
            )
            if identity_tuple in discovered_identities:
                continue
            discovered_identities[identity_tuple] = True

            lock_key = identity.lock_key
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": lock_key},
            )

            canonical_account = (
                db.query(BrokerAccount)
                .filter(
                    BrokerAccount.workspace_id == workspace_id,
                    BrokerAccount.identity_provider == identity.provider,
                    BrokerAccount.identity_server == identity.server,
                    BrokerAccount.identity_account_id == identity.account_id,
                    BrokerAccount.identity_environment == identity.environment,
                )
                .with_for_update()
                .first()
            )

            account_name = _broker_account_value(account, "account_name", "name")
            currency = _broker_account_value(account, "currency", "account_currency")
            lifecycle_revision = 1
            needs_activation = canonical_account is None

            if canonical_account is None:
                # Allocate the stable resource ID before reserving quota so the
                # reservation's operation_reference identifies the canonical row.
                canonical_account_id = db.execute(
                    text("SELECT nextval('public.broker_accounts_id_seq')")
                ).scalar_one()
            else:
                canonical_account_id = canonical_account.id
                current_status = str(canonical_account.status or "").strip().lower()
                if current_status == "active":
                    needs_activation = False
                elif current_status in {"inactive", "disconnected"}:
                    needs_activation = True
                    lifecycle_revision = int(canonical_account.lifecycle_revision or 1) + 1
                else:
                    # A discovery response cannot silently re-link or reactivate
                    # a suspended, quarantined, or unknown lifecycle state.
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "code": "broker_account_lifecycle_state_not_discoverable",
                            "message": "The canonical broker account requires governed lifecycle review.",
                        },
                    )

            reservation = None
            if needs_activation and metering_enabled and not identity.meterable_environment:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "broker_account_environment_not_meterable",
                        "message": "Only explicitly classified LIVE or NON_LIVE account environments may be activated under quota metering.",
                    },
                )
            if needs_activation and metering_enabled:
                reservation = reserve_quota(
                    db,
                    workspace_id=workspace_id,
                    quota_key="quota.accounts",
                    requested_quantity=1,
                    idempotency_key=identity.idempotency_key(lifecycle_revision),
                    operation_key="broker-account.link",
                    operation_reference=str(canonical_account_id),
                    ttl_seconds=900,
                )
                if reservation.get("reservation_status") not in {"reserved", "committed"}:
                    raise UsageReservationError("broker_account_reservation_not_open")
                if reservation.get("reservation_status") == "committed":
                    raise EntitlementIntegrityError(
                        "broker_account_committed_reservation_without_active_resource"
                    )

            if canonical_account is None:
                canonical_account = BrokerAccount(
                    id=canonical_account_id,
                    workspace_id=workspace_id,
                    connection_id=connection.id,
                    identity_provider=identity.provider,
                    identity_server=identity.server,
                    identity_account_id=identity.account_id,
                    identity_environment=identity.environment,
                    lifecycle_revision=1,
                    broker_account_id=identity.account_id,
                    account_name=account_name,
                    environment=str(raw_environment).strip() or "unknown",
                    currency=currency,
                    status="active",
                )
                db.add(canonical_account)
                db.flush()
                created_count += 1
            else:
                if needs_activation:
                    canonical_account.status = "active"
                    canonical_account.lifecycle_revision = lifecycle_revision
                if account_name:
                    canonical_account.account_name = str(account_name).strip()
                if currency:
                    canonical_account.currency = str(currency).strip()
                if raw_environment and not str(canonical_account.environment or "").strip():
                    # Preserve the first observed provider display value. The
                    # canonical identity environment is stored separately.
                    canonical_account.environment = str(raw_environment).strip()

            active_link = (
                db.query(BrokerAccountConnectionLinkV2)
                .filter(
                    BrokerAccountConnectionLinkV2.broker_account_id == canonical_account.id,
                    BrokerAccountConnectionLinkV2.connection_id == connection.id,
                    BrokerAccountConnectionLinkV2.ended_at.is_(None),
                )
                .with_for_update()
                .first()
            )
            if active_link is None:
                db.add(
                    BrokerAccountConnectionLinkV2(
                        broker_account_id=canonical_account.id,
                        connection_id=connection.id,
                        link_source="account_discovery",
                    )
                )
                linked_count += 1

            db.flush()
            if reservation and reservation.get("reservation_status") == "reserved":
                # Finalize immediately after this canonical row exists. This
                # prevents a multi-account discovery batch from double-counting
                # later rows plus their still-open reservations.
                commit_quota_reservation(
                    db,
                    workspace_id=workspace_id,
                    reservation_id=str(reservation["usage_reservation_id"]),
                    committed_quantity=1,
                )

        db.commit()
    except QuotaExceeded as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "broker_account_quota_exceeded", "message": str(exc)},
        ) from exc
    except (QuotaAdapterUnavailable, EntitlementIntegrityError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={"code": "broker_account_quota_unavailable", "message": str(exc)},
        ) from exc
    except UsageReservationError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "broker_account_reservation_conflict", "message": str(exc)},
        ) from exc
    except Exception:
        db.rollback()
        raise

    return {
        "success": True,
        "accounts_discovered": len(discovered_identities),
        "accounts_created": created_count,
        "connections_linked": linked_count,
    }

@router.get(
    "/workspaces/{workspace_id}/broker-connections/{connection_id}/accounts"
)
def list_discovered_accounts(
    workspace_id: int,
    connection_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.broker_accounts.read')
    ),
):
    connection = (
        db.query(BrokerConnection)
        .filter(
            BrokerConnection.id == connection_id,
            BrokerConnection.workspace_id == workspace_id,
        )
        .first()
    )
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")

    rows = (
        db.query(BrokerAccount)
        .join(
            BrokerAccountConnectionLinkV2,
            BrokerAccountConnectionLinkV2.broker_account_id == BrokerAccount.id,
        )
        .filter(
            BrokerAccountConnectionLinkV2.connection_id == connection.id,
            BrokerAccountConnectionLinkV2.ended_at.is_(None),
            BrokerAccount.workspace_id == workspace_id,
        )
        .order_by(BrokerAccount.id.asc())
        .all()
    )
    return [
        {
            "id": row.id,
            "broker_account_id": row.broker_account_id,
            "account_name": row.account_name,
            "environment": row.environment,
            "currency": row.currency,
        }
        for row in rows
    ]

@router.get(
    "/workspaces/{workspace_id}/broker-adapters",
    dependencies=[Depends(require_v2_capability_and_optional_entitlement(EVIDENCE_ACQUISITION_READ, "feature.evidence.acquisition.adapter_registry.read"))],
)
def list_broker_adapters(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.broker_adapters.read')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    adapters = db.query(BrokerAdapter).order_by(BrokerAdapter.display_name).all()
    if entitlements_v2_enabled():
        eligible_providers = available_acquisition_providers(db, workspace_id=workspace_id)
        adapters = [adapter for adapter in adapters if normalize_provider_code(adapter.provider) in eligible_providers]
    return [
        {
            "id": adapter.id,
            "provider": adapter.provider,
            "display_name": adapter.display_name,
            "adapter_type": adapter.adapter_type,
            "trust_tier": adapter.trust_tier,
            "supports_live_sync": adapter.supports_live_sync,
            "supports_historical_import": adapter.supports_historical_import,
            "status": adapter.status,
        }
        for adapter in adapters
    ]

@router.get(
    "/workspaces/{workspace_id}/import-jobs"
)
def list_import_jobs(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.import_jobs.read')
    ),
):
    jobs = (
        db.query(ImportJob)
        .filter(ImportJob.workspace_id == workspace_id)
        .order_by(ImportJob.id.desc())
        .all()
    )
    return [
        {
            "id": job.id,
            "adapter_provider": job.adapter_provider,
            "filename": job.filename,
            "file_type": job.file_type,
            "status": job.status,
            "records_detected": job.records_detected,
            "imported_records": job.imported_records,
            "created_at": job.created_at.isoformat() if job.created_at else None,
        }
        for job in jobs
    ]

@router.get(
    "/workspaces/{workspace_id}/sync-jobs"
)
def list_sync_jobs(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.sync_jobs.read')
    ),
):
    jobs = (
        db.query(SyncJob)
        .filter(SyncJob.workspace_id == workspace_id)
        .order_by(SyncJob.id.desc())
        .all()
    )
    return [
        {
            "id": job.id,
            "provider": job.provider,
            "sync_type": job.sync_type,
            "status": job.status,
            "records_processed": job.records_processed,
            "records_imported": job.records_imported,
            "records_skipped": getattr(job, "records_skipped", 0),
            "error_message": job.error_message,
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
            "created_at": job.created_at.isoformat() if job.created_at else None,
        }
        for job in jobs
    ]

class CreateSyncJobRequest(
    BaseModel
):
    connection_id: int

    sync_type: str = (
        "incremental"
    )


@router.post(
    "/workspaces/{workspace_id}/sync-jobs"
)
def create_sync_job(
    workspace_id: int,
    payload: CreateSyncJobRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.sync_jobs.create')
    ),
):
    connection = (
        db.query(BrokerConnection)
        .filter(
            BrokerConnection.id == payload.connection_id,
            BrokerConnection.workspace_id == workspace_id,
        )
        .first()
    )
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    if connection.connection_status != "connected":
        raise HTTPException(status_code=400, detail="Broker connection not verified")

    allowed_sync_types = {"historical", "incremental", "positions", "account_state", "reconciliation"}
    if payload.sync_type not in allowed_sync_types:
        raise HTTPException(status_code=400, detail="Invalid sync type")

    job = SyncJob(
        workspace_id=workspace_id,
        connection_id=payload.connection_id,
        provider=connection.provider,
        sync_type=payload.sync_type,
        status="queued",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return {"success": True, "job_id": job.id}

@router.post(
    "/workspaces/{workspace_id}/sync-jobs/{job_id}/execute"
)
def execute_sync_job_route(
    workspace_id: int,
    job_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.sync_jobs.execute')
    ),
):
    job = (
        db.query(SyncJob)
        .filter(
            SyncJob.id == job_id,
            SyncJob.workspace_id == workspace_id,
        )
        .first()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Sync job not found")

    from app.services.trade_import.sync_executor import execute_sync_job

    result = execute_sync_job(db, job_id)
    return {"success": True, "result": result}

@router.post(
    "/workspaces/{workspace_id}/import-jobs"
)
async def create_import_job(
    workspace_id: int,
    adapter_provider: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy('workspace.import_jobs.create')
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    enforce_internal_workspace_admin_access(workspace, access)

    job = ImportJob(
        workspace_id=workspace_id,
        adapter_provider=adapter_provider,
        filename=file.filename,
        file_type=file.content_type or "unknown",
        status="uploaded",
        records_detected=0,
        imported_records=0,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return {"success": True, "job_id": job.id}

@router.get("/api/debug/whoami")
def debug_whoami(
    current_user: User = Depends(get_current_user),
):
    return {
        "user_id": current_user.id,
        "email": current_user.email,
    }

# Workspace Lifecycle & Controlled Deletion — Batch 1 read-only foundation.
# These endpoints expose the canonical state and immutable transition history.
# State-changing operations are intentionally deferred to WLC Batch 2.
@router.get("/workspaces/{workspace_id}/lifecycle")
def get_workspace_lifecycle_status(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("workspace.lifecycle.read", allow_inactive_workspace=True)
    ),
):
    return read_workspace_lifecycle_status(db, workspace_id)


@router.get("/workspaces/{workspace_id}/lifecycle/events")
def get_workspace_lifecycle_events(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_route_policy("workspace.lifecycle.read", allow_inactive_workspace=True)
    ),
):
    return read_workspace_lifecycle_events(db, workspace_id, limit=50)



# Workspace Lifecycle — Batch 2 controlled operations and independent approval.
# Every endpoint uses the recovery authorization dependency so authorized
# lifecycle operators can inspect/restore a non-active workspace. No direct
# workspace DELETE or membership/session mutation is exposed here.
@router.get("/workspaces/{workspace_id}/lifecycle/requests")
def list_workspace_lifecycle_requests(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("workspace.lifecycle.read", allow_inactive_workspace=True)),
):
    return list_lifecycle_requests(db, workspace_id)


@router.get("/workspaces/{workspace_id}/lifecycle/requests/{request_id}")
def get_workspace_lifecycle_request(
    workspace_id: int,
    request_id: str,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("workspace.lifecycle.read", allow_inactive_workspace=True)),
):
    from uuid import UUID
    try:
        parsed_request_id = UUID(request_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid lifecycle request identifier.") from exc
    return read_lifecycle_request(db, workspace_id, parsed_request_id)


@router.post("/workspaces/{workspace_id}/lifecycle/requests")
def create_workspace_lifecycle_request(
    workspace_id: int,
    payload: WorkspaceLifecycleRequestCreate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("workspace.lifecycle.manage", allow_inactive_workspace=True)),
):
    if payload.request_type == "QUARANTINE":
        assert_v2_elevated_permission(access, "administration", "administer")
    return create_lifecycle_request(db, workspace_id=workspace_id, actor_id=access.user_id, payload=payload)


@router.post("/workspaces/{workspace_id}/lifecycle/requests/{request_id}/assess")
def assess_workspace_lifecycle_request(
    workspace_id: int,
    request_id: str,
    payload: WorkspaceLifecycleAssessmentRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("workspace.lifecycle.manage", allow_inactive_workspace=True)),
):
    from uuid import UUID
    try:
        parsed_request_id = UUID(request_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid lifecycle request identifier.") from exc
    return assess_lifecycle_request(db, workspace_id=workspace_id, actor_id=access.user_id, request_id=parsed_request_id, reason_text=payload.reason_text)


@router.post("/workspaces/{workspace_id}/lifecycle/requests/{request_id}/approve")
def approve_workspace_lifecycle_request(
    workspace_id: int,
    request_id: str,
    payload: WorkspaceLifecycleDecisionRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("workspace.lifecycle.approve", allow_inactive_workspace=True)),
):
    from uuid import UUID
    try:
        parsed_request_id = UUID(request_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid lifecycle request identifier.") from exc
    if payload.decision != "APPROVED":
        raise HTTPException(status_code=422, detail="Use the rejection operation for a REJECTED decision.")
    return decide_lifecycle_request(db, workspace_id=workspace_id, actor_id=access.user_id, request_id=parsed_request_id, decision="APPROVED", reason_text=payload.reason_text)


@router.post("/workspaces/{workspace_id}/lifecycle/requests/{request_id}/reject")
def reject_workspace_lifecycle_request(
    workspace_id: int,
    request_id: str,
    payload: WorkspaceLifecycleDecisionRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("workspace.lifecycle.approve", allow_inactive_workspace=True)),
):
    from uuid import UUID
    try:
        parsed_request_id = UUID(request_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid lifecycle request identifier.") from exc
    if payload.decision != "REJECTED":
        raise HTTPException(status_code=422, detail="Use the approval operation for an APPROVED decision.")
    return decide_lifecycle_request(db, workspace_id=workspace_id, actor_id=access.user_id, request_id=parsed_request_id, decision="REJECTED", reason_text=payload.reason_text)


@router.post("/workspaces/{workspace_id}/lifecycle/requests/{request_id}/execute")
def execute_workspace_lifecycle_request(
    workspace_id: int,
    request_id: str,
    payload: WorkspaceLifecycleExecuteRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_route_policy("workspace.lifecycle.execute", allow_inactive_workspace=True)),
):
    from uuid import UUID
    try:
        parsed_request_id = UUID(request_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid lifecycle request identifier.") from exc
    return execute_lifecycle_request(db, workspace_id=workspace_id, actor_id=access.user_id, request_id=parsed_request_id, reason_text=payload.reason_text)
