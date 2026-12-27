from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    get_v2_workspace_authorization,
    require_v2_capability,
)
from app.core.config import settings
from app.core.db import get_db
from app.services.entitlements_v2.contracts import EntitlementError, iso_utc
from app.services.entitlements_v2.evaluator import get_effective_entitlement_projection
from app.services.entitlements_v2.resource_mappings import (
    ADMINISTRATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS,
    ACQUISITION_ENGINE_ENTITLEMENT_RESOURCE_MAPPINGS,
    TRUST_INTELLIGENCE_ENTITLEMENT_RESOURCE_MAPPINGS,
    PTL_ENTITLEMENT_RESOURCE_MAPPINGS,
    KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS,
    QUOTA_ENTITLEMENT_RESOURCE_MAPPINGS,
    require_validated_resource_mapping,
)
from app.services.entitlements_v2.usage import get_quota_projection
from app.services.billing_v2.workspace_entitlements import materialize_workspace_entitlements
from app.services.authorization_v2.member_access_resolver import (
    MemberDomainAccessError,
    require_domain_level,
)


router = APIRouter(prefix="/entitlements/v2", tags=["entitlements-v2"])

# The page-decision endpoint is an allowlisted UI projection, not a general
# entitlement read API. Every key is paired with its owning V2 domain and its
# expected class. Engine keys are included only because the existing Acquisition
# UI uses EntitlementPageGate for engine-specific navigation; backend operations
# independently enforce the same operation entitlement and adapter validation.
SUPPORTED_PAGE_ACCESS_DOMAINS = {
    # Dashboard root: page-level commercial grant, with actor/domain checks still enforced below.
    "feature.dashboard.access": "dashboard",
    # Dashboard analytics are operation-class decisions. The page-access API
    # projects these exact existing operation grants; the underlying dashboard
    # APIs independently enforce the same mapped operations.
    "feature.dashboard.analytics.core": "dashboard",
    "feature.dashboard.analytics.advanced": "dashboard",
    # Claim Operations
    "feature.claim_operations.access": "claim_operations",
    "feature.claim_operations.page.overview.access": "claim_operations",
    "feature.claim_operations.page.evidence_review.access": "claim_operations",
    "feature.claim_operations.page.claim_builder.access": "claim_operations",
    "feature.claim_operations.page.schema_registry.access": "claim_operations",
    "feature.claim_operations.page.claim_library.access": "claim_operations",
    "feature.claim_operations.page.templates.access": "claim_operations",
    # Evidence Acquisition page and engine UI gates
    "feature.evidence.acquisition.access": "evidence_acquisition",
    "feature.evidence.acquisition.sources.read": "evidence_acquisition",
    "feature.evidence.acquisition.provider_connections.access": "evidence_acquisition",
    "feature.evidence.acquisition.diagnostics.read": "evidence_acquisition",
    "feature.evidence.acquisition.adapter_registry.read": "evidence_acquisition",
    "feature.evidence.acquisition.institutional_connectivity.access": "evidence_acquisition",
    "feature.evidence.acquisition.engine.desktop_trading": "evidence_acquisition",
    "feature.evidence.acquisition.engine.gateway": "evidence_acquisition",
    "feature.evidence.acquisition.engine.financial": "evidence_acquisition",
    "feature.evidence.acquisition.engine.reporting": "evidence_acquisition",
    "feature.evidence.acquisition.engine.iec": "evidence_acquisition",
    # Evidence Registry
    "feature.evidence.registry.core": "evidence_registry",
    "feature.evidence.registry.page.evidence_explorer.access": "evidence_registry",
    "feature.evidence.registry.page.trading_records.access": "evidence_registry",
    "feature.evidence.registry.page.audit_integrity.access": "evidence_registry",
    "feature.evidence.registry.page.account_records.access": "evidence_registry",
    "feature.evidence.registry.page.document_records.access": "evidence_registry",
    "feature.evidence.registry.page.system_records.access": "evidence_registry",
    "feature.evidence.registry.page.evidence_package.access": "evidence_registry",
    # Market Environment
    "feature.market_environment.access": "market_environment",
    "feature.market_environment.page.overview.access": "market_environment",
    "feature.market_environment.page.sources.access": "market_environment",
    "feature.market_environment.page.connectors.access": "market_environment",
    "feature.market_environment.page.datasets.access": "market_environment",
    "feature.market_environment.page.series.access": "market_environment",
    "feature.market_environment.page.observation.access": "market_environment",
    "feature.market_environment.page.releases.access": "market_environment",
    "feature.market_environment.page.analytics.access": "market_environment",
    "feature.market_environment.page.dimension_states.access": "market_environment",
    "feature.market_environment.page.acquisition.access": "market_environment",
    "feature.market_environment.page.claim_context.access": "market_environment",
    "feature.market_environment.page.audit_events.access": "market_environment",
    # Trust Intelligence page and operation decisions. Actor access remains
    # independently authorized through intelligence.read below.
    "feature.trust_intelligence.core": "trust_intelligence",
    "feature.trust_intelligence.advanced": "trust_intelligence",
    "feature.trust_intelligence.market_context": "trust_intelligence",
    "feature.trust_intelligence.custom_analysis": "trust_intelligence",
    # TI subdomain page gates: these exact keys remain separate from actor capability checks.
    "feature.trust_intelligence.page.overview.access": "trust_intelligence",
    "feature.trust_intelligence.page.composition_readiness.access": "trust_intelligence",
    "feature.trust_intelligence.page.cross_pillar_state.access": "trust_intelligence",
    "feature.trust_intelligence.page.decision_context.access": "trust_intelligence",
    "feature.trust_intelligence.page.institutional_trust_state.access": "trust_intelligence",
    "feature.trust_intelligence.page.material_change.access": "trust_intelligence",
    "feature.trust_intelligence.page.revalidation.access": "trust_intelligence",
    "feature.trust_intelligence.page.stability_trend.access": "trust_intelligence",
    # Institutional Investigation Centre page gates. These are commercial
    # projections only; the IIS API and case-level policy independently enforce
    # Authorization V2 capabilities, assignments, purpose and case boundaries.
    "feature.iis.access": "iis",
    "feature.iis.page.case_portfolio.access": "iis",
    "feature.iis.page.overview.access": "iis",
    "feature.iis.page.activity_scope.access": "iis",
    "feature.iis.page.evidence_coordination.access": "iis",
    "feature.iis.page.investigative_analysis.access": "iis",
    "feature.iis.page.governance_access.access": "iis",
    "feature.iis.page.temporal_reconstruction.access": "iis",
    "feature.iis.page.findings_conclusion.access": "iis",
    "feature.iis.page.recommendation.access": "iis",
    # Administration commercial page access. These decisions do not replace
    # the actor capability checks on the protected API operations.
    "feature.administration.page.members.access": "administration",
    "feature.administration.page.roles_permissions.access": "administration",
    "feature.administration.page.billings.access": "administration",
    "feature.administration.page.settings.access": "administration",
    # These operation features are exposed as narrow UI decisions only; their
    # protected backend operations independently enforce the same key.
    "feature.administration.members.invite": "administration",
    "feature.administration.iean.access": "administration",
    # PTL D05: six independent boolean subdomain page gates and the six
    # existing operation-level definitions. These are UI projections only;
    # actor authority and service-level checks remain independent.
    "feature.public_trust.page.fund_institution_strategy_profile.access": "public_trust_layer",
    "feature.public_trust.page.public_claims_verification_records.access": "public_trust_layer",
    "feature.public_trust.page.evidence_transparency_provenance.access": "public_trust_layer",
    "feature.public_trust.page.trust_intelligence_disclosure.access": "public_trust_layer",
    "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access": "public_trust_layer",
    "feature.public_trust.page.publication_sharing_disclosure_governance.access": "public_trust_layer",
    "feature.public_trust.profile.publish": "public_trust_layer",
    "feature.public_trust.claims.publish": "public_trust_layer",
    "feature.public_trust.provenance.read": "public_trust_layer",
    "feature.public_trust.trust_disclosure.read": "public_trust_layer",
    "feature.public_trust.institutional_reports.publish": "public_trust_layer",
    "feature.public_trust.disclosure.manage": "public_trust_layer",
    "feature.public_trust.account_subject.manage": "public_trust_layer",
}

# Most entries are page_access. The Acquisition engine gates are intentionally
# operation-class UI decisions; this endpoint still does not authorize execution.
SUPPORTED_PAGE_ACCESS_ENFORCEMENT_CLASSES = {
    **{key: "page_access" for key in SUPPORTED_PAGE_ACCESS_DOMAINS},
    "feature.dashboard.analytics.core": "operation",
    "feature.dashboard.analytics.advanced": "operation",
    "feature.evidence.acquisition.engine.desktop_trading": "operation",
    "feature.evidence.acquisition.engine.gateway": "operation",
    "feature.evidence.acquisition.engine.financial": "operation",
    "feature.evidence.acquisition.engine.reporting": "operation",
    "feature.evidence.acquisition.engine.iec": "operation",
    "feature.trust_intelligence.advanced": "operation",
    "feature.trust_intelligence.market_context": "operation",
    "feature.trust_intelligence.custom_analysis": "operation",
    "feature.administration.members.invite": "operation",
    "feature.administration.iean.access": "operation",
    "feature.public_trust.profile.publish": "operation",
    "feature.public_trust.claims.publish": "operation",
    "feature.public_trust.provenance.read": "operation",
    "feature.public_trust.trust_disclosure.read": "operation",
    "feature.public_trust.institutional_reports.publish": "operation",
    "feature.public_trust.disclosure.manage": "operation",
    "feature.public_trust.account_subject.manage": "operation",
}

SUPPORTED_PAGE_ACCESS_ENTITLEMENTS = frozenset(SUPPORTED_PAGE_ACCESS_DOMAINS)



def _ensure_enabled(*, usage: bool = False) -> None:
    if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
        raise HTTPException(
            status_code=503,
            detail={"code": "entitlements_v2_disabled", "message": "Entitlements V2 is installed but not enabled."},
        )
    if usage and not bool(getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False)):
        raise HTTPException(
            status_code=503,
            detail={"code": "usage_metering_v2_disabled", "message": "Usage metering V2 is installed but not enabled."},
        )


def _authorized_workspace(workspace_id: int, access: V2WorkspaceAuthorization) -> None:
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail={"code": "workspace_not_found"})


def _raise_entitlement_error(exc: EntitlementError) -> None:
    raise HTTPException(
        status_code=exc.http_status,
        detail={"code": exc.code, "message": exc.message},
    ) from exc


@router.get("/workspaces/{workspace_id}/rollout-status")
def get_entitlements_v2_rollout_status(
    workspace_id: int,
    response: Response,
    access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
):
    """Return the authenticated workspace's Entitlements V2 rollout state.

    This is a control-plane handshake for frontend page gates. It exposes no
    plan, grant, quota or subscription data. The page-decision endpoint remains
    the only source of a commercial access decision and is called only when
    this flag is enabled.
    """
    _authorized_workspace(workspace_id, access)
    response.headers["Cache-Control"] = "no-store, private"
    return {
        "workspace_id": workspace_id,
        "enabled": bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)),
    }


_NAVIGATION_EXACT_MAPPINGS_SQL = text(
    """
    SELECT requested.entitlement_key
    FROM jsonb_to_recordset(CAST(:mapping_rows AS jsonb)) AS requested(
      entitlement_key text,
      resource_type text,
      resource_key text
    )
    JOIN public.ttl_entitlement_definitions_v2 d
      ON d.entitlement_key = requested.entitlement_key
    JOIN public.ttl_entitlement_resource_mappings_v2 rm
      ON rm.entitlement_id = d.entitlement_id
     AND rm.resource_type = requested.resource_type
     AND rm.resource_key = requested.resource_key
     AND rm.mapping_status = 'validated'
    GROUP BY requested.entitlement_key
    HAVING count(*) = 1
    """
)


@router.get("/workspaces/{workspace_id}/navigation")
def get_workspace_navigation_entitlements_v2(
    workspace_id: int,
    response: Response,
    access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
    db: Session = Depends(get_db),
):
    """Return the exact, actor-scoped V2 navigation decision bundle.

    This endpoint is a batched UI projection of the same time-effective grants,
    exact resource mappings and Authorization V2 domain/capability checks used
    by the page-decision and protected route dependencies. It does not replace
    route-level enforcement. Quota limits are returned separately from page
    access: a depleted quota can disable an operation without locking its page.
    """
    _authorized_workspace(workspace_id, access)
    response.headers["Cache-Control"] = "no-store, private"
    if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
        return {
            "workspace_id": workspace_id,
            "enabled": False,
            "effective_at": None,
            "domain_access": dict(access.effective_access.domain_access),
            "domains": {},
            "pages": {},
            "page_reasons": {},
            "operations": {},
            "quota_limits": {},
            "quota_usage": {},
        }

    try:
        projection = get_effective_entitlement_projection(
            db, workspace_id=workspace_id
        )
    except EntitlementError as exc:
        _raise_entitlement_error(exc)

    expected_mappings = {
        key: KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS.get(key)
        for key in SUPPORTED_PAGE_ACCESS_ENTITLEMENTS
    }
    mapping_rows = [
        {
            "entitlement_key": key,
            "resource_type": mapping[0],
            "resource_key": mapping[1],
        }
        for key, mapping in expected_mappings.items()
        if mapping is not None
    ]
    validated_mapping_keys: set[str] = set()
    if mapping_rows:
        rows = db.execute(
            _NAVIGATION_EXACT_MAPPINGS_SQL,
            {"mapping_rows": json.dumps(mapping_rows, separators=(",", ":"))},
        ).mappings().all()
        validated_mapping_keys = {
            str(row["entitlement_key"]) for row in rows
        }

    pages: dict[str, bool] = {}
    page_reasons: dict[str, str | None] = {}
    for entitlement_key, required_domain in SUPPORTED_PAGE_ACCESS_DOMAINS.items():
        actor_allowed = True
        if required_domain == "trust_intelligence":
            try:
                require_v2_capability("intelligence.read")(access)
            except HTTPException:
                actor_allowed = False
        elif entitlement_key == "feature.administration.page.billings.access":
            try:
                require_v2_capability("billing.read")(access)
            except HTTPException:
                actor_allowed = False
        else:
            try:
                require_domain_level(
                    access.effective_access,
                    required_domain,
                    "read_only",
                )
            except MemberDomainAccessError:
                actor_allowed = False

        if not actor_allowed:
            pages[entitlement_key] = False
            page_reasons[entitlement_key] = "actor_domain_or_capability_denied"
            continue

        # Billing remains reachable to authorized billing readers before a
        # paid subscription exists; this matches the single-page decision API.
        if entitlement_key == "feature.administration.page.billings.access":
            pages[entitlement_key] = True
            page_reasons[entitlement_key] = "billing_read_capability_authorized"
            continue

        if entitlement_key not in expected_mappings or expected_mappings[entitlement_key] is None:
            pages[entitlement_key] = False
            page_reasons[entitlement_key] = "resource_mapping_contract_missing"
            continue
        if entitlement_key not in validated_mapping_keys:
            pages[entitlement_key] = False
            page_reasons[entitlement_key] = "resource_mapping_not_exactly_validated"
            continue

        row = projection["entitlements"].get(entitlement_key)
        if row is None:
            pages[entitlement_key] = False
            page_reasons[entitlement_key] = projection.get(
                "blocked_entitlements", {}
            ).get(entitlement_key, "no_effective_grant")
            continue

        expected_class = SUPPORTED_PAGE_ACCESS_ENFORCEMENT_CLASSES[entitlement_key]
        valid_contract = (
            row.get("entitlement_type") == "feature"
            and row.get("value_type") == "boolean"
            and row.get("enforcement_class") == expected_class
            and isinstance(row.get("value"), bool)
        )
        granted = valid_contract and row.get("value") is True
        pages[entitlement_key] = granted
        page_reasons[entitlement_key] = (
            None if granted
            else "feature_not_in_plan" if valid_contract
            else "entitlement_contract_mismatch"
        )

    domain_access = dict(access.effective_access.domain_access)
    domains = {domain: False for domain in domain_access}
    for entitlement_key, required_domain in SUPPORTED_PAGE_ACCESS_DOMAINS.items():
        if pages.get(entitlement_key) is True:
            domains[required_domain] = True

    known_mapping_rows = [
        {
            "entitlement_key": key,
            "resource_type": mapping[0],
            "resource_key": mapping[1],
        }
        for key, mapping in KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS.items()
    ]
    validated_known_keys: set[str] = set()
    if known_mapping_rows:
        known_rows = db.execute(
            _NAVIGATION_EXACT_MAPPINGS_SQL,
            {"mapping_rows": json.dumps(known_mapping_rows, separators=(",", ":"))},
        ).mappings().all()
        validated_known_keys = {
            str(row["entitlement_key"]) for row in known_rows
        }

    operations: dict[str, bool] = {}
    for key, row in projection["entitlements"].items():
        if key not in validated_known_keys:
            continue
        if (
            row.get("entitlement_type") == "feature"
            and row.get("value_type") == "boolean"
            and row.get("enforcement_class") == "operation"
            and isinstance(row.get("value"), bool)
        ):
            operations[key] = row["value"] is True

    quota_mapping_rows = [
        {
            "entitlement_key": key,
            "resource_type": mapping[0],
            "resource_key": mapping[1],
        }
        for key, mapping in QUOTA_ENTITLEMENT_RESOURCE_MAPPINGS.items()
    ]
    validated_quota_keys: set[str] = set()
    if quota_mapping_rows:
        quota_rows = db.execute(
            _NAVIGATION_EXACT_MAPPINGS_SQL,
            {"mapping_rows": json.dumps(quota_mapping_rows, separators=(",", ":"))},
        ).mappings().all()
        validated_quota_keys = {
            str(row["entitlement_key"]) for row in quota_rows
        }

    quota_limits: dict[str, dict[str, object]] = {}
    quota_usage: dict[str, dict[str, object]] = {}
    usage_enabled = bool(getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False))
    for key, row in projection["entitlements"].items():
        if (
            row.get("entitlement_type") != "quota"
            or row.get("enforcement_class") != "quota"
            or row.get("value_type") not in {"integer", "numeric"}
        ):
            continue
        if key not in validated_quota_keys:
            quota_usage[key] = {
                "status": "unavailable",
                "reason": "resource_mapping_not_exactly_validated",
            }
            continue

        quota_limits[key] = {
            "limit": str(row.get("value")),
            "unit_label": row.get("unit_label"),
            "window_type": row.get("quota_window"),
        }
        if not usage_enabled:
            quota_usage[key] = {"status": "disabled", "reason": "usage_metering_v2_disabled"}
            continue
        try:
            measured = get_quota_projection(
                db,
                workspace_id=workspace_id,
                quota_key=key,
                effective_at=projection["effective_at"],
            )
        except EntitlementError as exc:
            quota_usage[key] = {
                "status": "unavailable",
                "reason": getattr(exc, "code", "quota_projection_unavailable"),
            }
            continue
        quota_usage[key] = {
            "status": "available",
            "used": str(measured.used),
            "reserved": str(measured.reserved),
            "remaining": str(measured.remaining),
            "over_limit": str(measured.over_limit),
            "window_start": iso_utc(measured.window_start),
            "window_end": iso_utc(measured.window_end),
        }

    return {
        "workspace_id": workspace_id,
        "enabled": True,
        "effective_at": projection["effective_at"],
        "domain_access": domain_access,
        "domains": domains,
        "pages": pages,
        "page_reasons": page_reasons,
        "operations": operations,
        "quota_limits": quota_limits,
        "quota_usage": quota_usage,
        "projection_source": projection["projection_source"],
    }


@router.get("/workspaces/{workspace_id}/page-access/{entitlement_key}")
def get_page_access_entitlement_decision(
    workspace_id: int,
    entitlement_key: str,
    access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
    db: Session = Depends(get_db),
):
    """Return one minimal, allowlisted page/engine decision to its owning domain reader.

    The full entitlement projection remains protected by billing.read. This
    narrow projection authorizes only the page/engine keys explicitly mapped
    above and never exposes unrelated commercial grants.
    """
    _ensure_enabled()
    _authorized_workspace(workspace_id, access)
    if entitlement_key not in SUPPORTED_PAGE_ACCESS_ENTITLEMENTS:
        raise HTTPException(status_code=404, detail={"code": "page_entitlement_not_supported"})

    required_domain = SUPPORTED_PAGE_ACCESS_DOMAINS[entitlement_key]
    if required_domain == "trust_intelligence":
        # TI is capability-authorized, not a generic base-domain page grant.
        # The commercial decision below never substitutes for intelligence.read.
        require_v2_capability("intelligence.read")(access)
    else:
        try:
            require_domain_level(
                access.effective_access,
                required_domain,
                "read_only",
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

    exact_mapping = KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS.get(entitlement_key)
    if exact_mapping is not None:
        try:
            require_validated_resource_mapping(
                db,
                entitlement_key=entitlement_key,
                resource_type=exact_mapping[0],
                resource_key=exact_mapping[1],
            )
        except EntitlementError as exc:
            _raise_entitlement_error(exc)

    # The Billing portal must remain reachable before a paid subscription exists.
    # Its read surface is governed by the actor's billing.read capability and the
    # Administration domain grant above, not by a paid-plan entitlement sold by
    # the Billing portal itself. All Billing data/actions remain independently
    # protected by billing.read / billing.checkout.create / cancellation capabilities.
    if entitlement_key == "feature.administration.page.billings.access":
        require_v2_capability("billing.read")(access)
        return {
            "workspace_id": workspace_id,
            "entitlement_key": entitlement_key,
            "granted": True,
            "reason": "billing_read_capability_authorized",
            "effective_at": None,
        }

    try:
        projection = get_effective_entitlement_projection(db, workspace_id=workspace_id)
    except EntitlementError as exc:
        _raise_entitlement_error(exc)

    row = projection["entitlements"].get(entitlement_key)
    if row is None:
        return {
            "workspace_id": workspace_id,
            "entitlement_key": entitlement_key,
            "granted": False,
            "reason": projection.get("blocked_entitlements", {}).get(entitlement_key, "no_effective_grant"),
            "effective_at": projection["effective_at"],
        }

    valid_contract = (
        row.get("entitlement_type") == "feature"
        and row.get("value_type") == "boolean"
        and row.get("enforcement_class") == SUPPORTED_PAGE_ACCESS_ENFORCEMENT_CLASSES[entitlement_key]
        and isinstance(row.get("value"), bool)
    )
    granted = valid_contract and row.get("value") is True
    return {
        "workspace_id": workspace_id,
        "entitlement_key": entitlement_key,
        "granted": granted,
        "reason": None if granted else ("feature_not_in_plan" if valid_contract else "entitlement_contract_mismatch"),
        "effective_at": projection["effective_at"],
    }


@router.post("/workspaces/{workspace_id}/reconcile")
def reconcile_workspace_plan_entitlements(
    workspace_id: int,
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.read")),
    db: Session = Depends(get_db),
):
    """Owner-baseline-only, idempotent reconciliation of the workspace's current plan grants.

    This is the recovery path for existing workspaces created before plan grants
    were materialized during provisioning. The database function revalidates
    owner identity, baseline assignment, workspace mapping and the active plan.
    """
    _ensure_enabled()
    _authorized_workspace(workspace_id, access)
    if not bool(getattr(settings, "TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED", False)):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "workspace_entitlement_materialization_disabled",
                "message": "Workspace plan reconciliation is not enabled yet.",
            },
        )
    try:
        result = materialize_workspace_entitlements(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
        )
        # Resolve the grants inside the same verified workspace transaction.
        # Commit only after both materialization and projection succeed.
        projection = get_effective_entitlement_projection(
            db,
            workspace_id=workspace_id,
        )
        db.commit()
        return {
            "workspace_id": workspace_id,
            "reconciliation": result,
            "effective_entitlements": projection,
        }
    except EntitlementError as exc:
        db.rollback()
        _raise_entitlement_error(exc)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={
                "code": "workspace_entitlement_reconciliation_failed",
                "message": "TTL could not reconcile this workspace's current plan entitlements.",
            },
        ) from exc


@router.get("/workspaces/{workspace_id}/effective")
def get_effective_entitlements(
    workspace_id: int,
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.read")),
    db: Session = Depends(get_db),
):
    _ensure_enabled()
    _authorized_workspace(workspace_id, access)
    try:
        projection = get_effective_entitlement_projection(db, workspace_id=workspace_id)
    except EntitlementError as exc:
        _raise_entitlement_error(exc)
    return projection


@router.get("/workspaces/{workspace_id}/quotas/{quota_key}")
def get_workspace_quota(
    workspace_id: int,
    quota_key: str,
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.read")),
    db: Session = Depends(get_db),
):
    _ensure_enabled(usage=True)
    _authorized_workspace(workspace_id, access)
    try:
        projection = get_quota_projection(db, workspace_id=workspace_id, quota_key=quota_key)
    except EntitlementError as exc:
        _raise_entitlement_error(exc)
    return {
        "workspace_id": projection.workspace_id,
        "quota_key": projection.quota_key,
        "unit_label": projection.unit_label,
        "window_type": projection.window_type,
        "window_start": projection.window_start,
        "window_end": projection.window_end,
        "limit": str(projection.limit),
        "used": str(projection.used),
        "reserved": str(projection.reserved),
        "remaining": str(projection.remaining),
        "over_limit": str(projection.over_limit),
    }
