from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import _request_mfa_required, get_current_user
from app.core.db import get_db
from app.core.config import settings
from app.core.rls_context import set_rls_workspace_context
from app.models.user import User
from app.models.workspace_membership import WorkspaceMembership
from app.services.authorization_v2 import (
    AuthorizationContext,
    AuthorizationRequest,
    AuthorizationService,
    PrincipalRef,
    ResourceKind,
    ResourceRef,
    ResourceScope,
    ScopeKind,
    SQLAlchemyAuthorizationGrantStore,
)
from app.services.authorization_v2.errors import AuthorizationV2Error
from app.services.authorization_v2.member_access_resolver import (
    EffectiveMemberAccess,
    MemberAccessResolutionError,
    MemberDomainAccessError,
    require_domain_level,
    resolve_member_access,
)
from app.services.authorization_v2.contracts import PrincipalKind
from app.services.administration_v2.membership_lifecycle import ensure_membership_active
from app.services.workspace_lifecycle_v2.access_gate import assert_workspace_operational
from app.services.administration_v2.access_catalog import (
    DOMAIN_KEYS,
    is_valid_elevated_permission,
)


@dataclass(frozen=True, slots=True)
class V2WorkspaceAuthorization:
    """Request-scoped V2 authorization context for an internal workspace user."""

    workspace_id: int
    user_id: int
    user: User
    membership: WorkspaceMembership
    context: AuthorizationContext
    service: AuthorizationService
    effective_access: EffectiveMemberAccess


def _resolve_v2_workspace_authorization(
    workspace_id: int,
    request: Request,
    db: Session,
    current_user: User,
    *,
    enforce_workspace_state: bool,
) -> V2WorkspaceAuthorization:
    """Resolve a verified internal user into a workspace-scoped V2 principal.

    This is the single canonical internal-user authorization boundary for V2.
    It intentionally does not authorize IEAN external participants; those use
    their separate invitation/submission token and grant contracts.
    """
    from app.services.dashboard_v2.diagnostics import timed_stage

    if getattr(current_user, "email_verified", False) is not True:
        raise HTTPException(
            status_code=403,
            detail="Email verification is required before V2 workspace access.",
        )

    if getattr(request.state, "ttl_auth_type", None) == "browser_session":
        with timed_stage("authorization.v2.mfa_requirement"):
            mfa_required = _request_mfa_required(request, db, current_user)
        if mfa_required and not bool(getattr(request.state, "ttl_session_mfa_verified", False)):
            raise HTTPException(
                status_code=403,
                detail={"code": "mfa_required", "message": "Multi-factor authentication is required for this account."},
            )

    with timed_stage("authorization.v2.membership_query"):
        membership = (
            db.query(WorkspaceMembership)
            .filter(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == current_user.id,
            )
            .first()
        )

    if membership is None:
        raise HTTPException(
            status_code=403,
            detail="V2 workspace access denied.",
        )

    # Suspension and revocation are enforced at the shared V2 boundary, not
    # only by the Members administration screen. Legacy rows without the V2
    # status field continue to be treated as active during compatibility.
    ensure_membership_active(membership)

    # Assignment and grant tables are RLS-protected. Establish the internal
    # user/workspace database scope only after confirming the active membership,
    # and before querying any V2 assignment rows. This context scopes reads; it
    # does not itself authorize a capability or mutation.
    with timed_stage("authorization.v2.rls_context_establishment"):
        set_rls_workspace_context(db, current_user.id, workspace_id)
    if enforce_workspace_state:
        with timed_stage("authorization.v2.workspace_operational_gate"):
            assert_workspace_operational(db, workspace_id)

    # The V2 assignment is the sole source of internal workspace capabilities.
    # WorkspaceMembership.role remains a migration/compatibility field and is
    # never consulted by this decision path.
    try:
        with timed_stage("authorization.v2.member_access_resolution"):
            effective_access = resolve_member_access(
                db, membership, workspace_id,
            )
    except MemberAccessResolutionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    context = AuthorizationContext.build(
        principal=PrincipalRef(
            kind=PrincipalKind.INTERNAL_USER,
            principal_id=str(current_user.id),
            workspace_id=workspace_id,
        ),
        responsibilities=frozenset(),
        capabilities=effective_access.capabilities,
        attributes={
            "authorization_source": "member_access_assignment_v2",
            "workspace_membership_id": int(membership.id),
            "workspace_access_assignment_id": effective_access.assignment_id,
            "workspace_access_assignment_version": effective_access.assignment_version,
            "effective_domain_access": dict(effective_access.domain_access),
        },
    )

    authorization = AuthorizationService(
        grant_store=SQLAlchemyAuthorizationGrantStore(db),
    )

    return V2WorkspaceAuthorization(
        workspace_id=workspace_id,
        user_id=current_user.id,
        user=current_user,
        membership=membership,
        context=context,
        service=authorization,
        effective_access=effective_access,
    )


def get_v2_workspace_authorization(
    workspace_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> V2WorkspaceAuthorization:
    """Resolve a V2 principal and require the workspace to be ACTIVE."""
    return _resolve_v2_workspace_authorization(
        workspace_id, request, db, current_user, enforce_workspace_state=True
    )


def get_v2_workspace_lifecycle_authorization(
    workspace_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> V2WorkspaceAuthorization:
    """Resolve a V2 principal for lifecycle recovery/review operations.

    This bypasses only the operational-state gate. Authentication, MFA,
    active membership, workspace RLS context and V2 access resolution remain.
    """
    return _resolve_v2_workspace_authorization(
        workspace_id, request, db, current_user, enforce_workspace_state=False
    )


def require_v2_workspace_access(
    access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
) -> V2WorkspaceAuthorization:
    """Require an active member with one effective V2 assignment.

    This dependency establishes workspace membership only; it does not by
    itself authorize a domain read or mutation. Protected routes must also
    require a capability or a domain-level access dependency.
    """
    return access


def require_v2_domain_access(domain: str, minimum_level: str = "read_only"):
    """Require workspace-wide access to a registered Administration V2 domain.

    This is the canonical guard for domains whose current API contract is
    expressed as a base domain access level rather than a fine-grained
    Authorization V2 capability. Resource-scoped grants are intentionally not
    promoted to workspace-wide access by this dependency.
    """
    normalized_domain = str(domain or "").strip().lower()
    normalized_level = str(minimum_level or "").strip().lower()
    if normalized_domain not in DOMAIN_KEYS:
        raise ValueError(f"Unknown TTL authorization domain: {domain!r}")
    if normalized_level not in {"read_only", "operating"}:
        raise ValueError("minimum_level must be 'read_only' or 'operating'.")
    def dependency(
        access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
    ) -> V2WorkspaceAuthorization:
        try:
            require_domain_level(
                access.effective_access,
                normalized_domain,
                normalized_level,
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
        return access

    dependency.__name__ = (
        f"require_v2_domain_{normalized_domain}_{normalized_level}"
    )
    return dependency


def require_v2_operating_domain_access(domain: str):
    """Require Operating access to a registered Administration V2 domain."""
    return require_v2_domain_access(domain, "operating")


def require_v2_resource_domain_access(
    domain: str,
    minimum_level: str = "read_only",
    *,
    scope_kind: str,
    resource_kind: str,
    resource_id_parameter: str,
):
    """Require domain access on the exact route resource or its workspace.

    An exact resource-scope grant takes precedence over the broader workspace
    grant, including an explicit ``no_access`` resource grant. A grant for a
    sibling resource, another scope kind or another workspace never matches.
    """
    normalized_domain = str(domain or "").strip().lower()
    normalized_level = str(minimum_level or "").strip().lower()
    normalized_scope_kind = str(scope_kind or "").strip().lower()
    normalized_resource_kind = str(resource_kind or "").strip().lower()
    normalized_parameter = str(resource_id_parameter or "").strip()
    if normalized_domain not in DOMAIN_KEYS:
        raise ValueError(f"Unknown TTL authorization domain: {domain!r}")
    if normalized_level not in {"read_only", "operating"}:
        raise ValueError("minimum_level must be 'read_only' or 'operating'.")
    if not all((normalized_scope_kind, normalized_resource_kind, normalized_parameter)):
        raise ValueError("scope_kind, resource_kind and resource_id_parameter are required.")
    rank = {"no_access": 0, "read_only": 1, "operating": 2}

    def dependency(
        request: Request,
        access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
    ) -> V2WorkspaceAuthorization:
        resource_id = str(request.path_params.get(normalized_parameter) or "").strip()
        if not resource_id:
            raise HTTPException(
                status_code=400,
                detail=f"A {normalized_parameter} is required for resource-scoped V2 authorization.",
            )
        exact_key = (
            normalized_domain,
            normalized_scope_kind,
            normalized_resource_kind,
            resource_id,
        )
        exact_level = access.effective_access.resource_domain_access.get(exact_key)
        actual_level = exact_level if exact_level is not None else access.effective_access.domain_access.get(normalized_domain, "no_access")
        if rank.get(str(actual_level), 0) < rank[normalized_level]:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "workspace_resource_domain_access_denied",
                    "domain": normalized_domain,
                    "resource_kind": normalized_resource_kind,
                    "resource_id": resource_id,
                    "required_level": normalized_level,
                    "actual_level": str(actual_level or "no_access"),
                },
            )
        return access

    dependency.__name__ = f"require_v2_resource_{normalized_domain}_{normalized_level}"
    return dependency


def assert_v2_elevated_permission(
    access: V2WorkspaceAuthorization,
    domain: str,
    action: str,
    *,
    scope_kind: str | None = None,
    resource_kind: str | None = None,
    resource_id: str | int | None = None,
) -> None:
    """Raise 403 unless the independent elevated grant matches this domain/action/scope."""
    normalized_domain = str(domain or "").strip().lower()
    normalized_action = str(action or "").strip().lower()
    if not is_valid_elevated_permission(normalized_domain, normalized_action):
        raise HTTPException(status_code=403, detail={
            "code": "elevated_permission_pair_not_supported",
            "domain": normalized_domain, "action": normalized_action,
        })
    allowed = (normalized_domain, normalized_action) in access.effective_access.elevated_actions
    if scope_kind or resource_kind or resource_id is not None:
        if not (scope_kind and resource_kind and resource_id is not None):
            raise ValueError("A resource-scoped elevated check requires scope kind, resource kind and resource id.")
        allowed = allowed or (
            normalized_domain, normalized_action, str(scope_kind).strip().lower(),
            str(resource_kind).strip().lower(), str(resource_id).strip(),
        ) in access.effective_access.resource_scoped_actions
    if not allowed:
        detail = {"code": "elevated_permission_denied", "domain": normalized_domain, "action": normalized_action}
        if resource_id is not None:
            detail.update({"resource_kind": str(resource_kind), "resource_id": str(resource_id)})
        raise HTTPException(status_code=403, detail=detail)


def require_v2_elevated_permission(
    domain: str,
    action: str,
    *,
    scope_kind: str | None = None,
    resource_kind: str | None = None,
    resource_id_parameter: str | None = None,
):
    """Require a separately effective elevated action for the workspace or exact resource.

    Base-domain access is a separate dependency and must also be retained on
    every protected route. This guard never infers an elevated action from
    ``Operating`` or from a legacy workspace role.
    """
    normalized_domain = str(domain or "").strip().lower()
    normalized_action = str(action or "").strip().lower()
    if not is_valid_elevated_permission(normalized_domain, normalized_action):
        raise ValueError(
            f"Elevated action '{normalized_action}' is not valid for domain '{normalized_domain}'."
        )
    scoped = any((scope_kind, resource_kind, resource_id_parameter))
    if scoped and not all((scope_kind, resource_kind, resource_id_parameter)):
        raise ValueError("Resource-scoped elevated permission requires all scope parameters.")
    normalized_scope_kind = str(scope_kind or "").strip().lower()
    normalized_resource_kind = str(resource_kind or "").strip().lower()
    normalized_parameter = str(resource_id_parameter or "").strip()

    def dependency(
        request: Request,
        access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
    ) -> V2WorkspaceAuthorization:
        resource_id = None
        if scoped:
            resource_id = str(request.path_params.get(normalized_parameter) or "").strip()
            if not resource_id:
                raise HTTPException(
                    status_code=400,
                    detail=f"A {normalized_parameter} is required for resource-scoped elevated authorization.",
                )
        assert_v2_elevated_permission(
            access, normalized_domain, normalized_action,
            scope_kind=normalized_scope_kind if scoped else None,
            resource_kind=normalized_resource_kind if scoped else None,
            resource_id=resource_id,
        )
        return access

    dependency.__name__ = f"require_v2_elevated_{normalized_domain}_{normalized_action}"
    return dependency


def _workspace_authorization_request(
    access: V2WorkspaceAuthorization,
    capability: str,
) -> AuthorizationRequest:
    principal = access.context.principal
    resource = ResourceRef(
        kind=ResourceKind.WORKSPACE,
        resource_id=str(access.workspace_id),
        workspace_id=access.workspace_id,
    )
    scope = ResourceScope(
        workspace_id=access.workspace_id,
        scope_kind=ScopeKind.WORKSPACE,
    )
    return AuthorizationRequest(
        principal=principal,
        capability=capability,
        resource=resource,
        scope=scope,
        metadata={"authorization_surface": "workspace"},
    )


def require_v2_capability(capability: str):
    """FastAPI dependency factory for canonical V2 capability authorization."""

    def dependency(
        access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
    ) -> V2WorkspaceAuthorization:
        try:
            access.service.require(
                access.context,
                _workspace_authorization_request(access, capability),
            )
        except (AuthorizationV2Error, PermissionError, ValueError) as exc:
            is_preservation_verification = "preservation" in capability.lower() and "verif" in capability.lower()
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "missing_workspace_capability",
                    "capability": capability,
                    "message": "Your current workspace Authorization grants do not include the capability required for this operation.",
                    "required_actor": (
                        "A workspace Authorization administrator for the capability grant, followed by an independent Reviewer (REVIEWER) with an active case assignment"
                        if is_preservation_verification else "A workspace Authorization administrator"
                    ),
                    "next_step": (
                        "First ask the workspace Authorization administrator to review the preservation-verification capability grant. The account completing verification must also hold an active REVIEWER assignment for this exact case, have sufficient clearance, and be independent of the case initiator and incompatible operational roles. Ask the Case Manager to arrange that assignment where required."
                        if is_preservation_verification else
                        "Ask the workspace Authorization administrator to review your role and grant the required capability if the assignment is appropriate. A case assignment or workspace ownership alone does not confer this capability."
                    ),
                    "changes_applied": False,
                },
            ) from exc
        return access

    dependency.__name__ = f"require_v2_capability_{capability.replace('.', '_')}"
    return dependency


def require_v2_intelligence_access(
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability("intelligence.read")
    ),
) -> V2WorkspaceAuthorization:
    return access


def require_v2_investigation_capability(capability: str):
    """Require a V2 capability against the exact investigation in the route.

    Workspace-scoped role capabilities remain compatible. Explicit grants may
    additionally be restricted to one investigation through ScopeKind.INVESTIGATION.
    IIS Case Access Policy still independently enforces active assignment,
    action, clearance, conflict and canonical case-boundary controls.
    """

    def dependency(
        request: Request,
        access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
    ) -> V2WorkspaceAuthorization:
        investigation_id = str(request.path_params.get("investigation_id") or "").strip()
        if not investigation_id:
            raise HTTPException(
                status_code=400,
                detail="An investigation identifier is required for case-scoped V2 authorization.",
            )
        resource = ResourceRef(
            kind=ResourceKind.WORKSPACE,
            resource_id=str(access.workspace_id),
            workspace_id=access.workspace_id,
        )
        scope = ResourceScope(
            workspace_id=access.workspace_id,
            scope_kind=ScopeKind.INVESTIGATION,
            scope_resource_kind="investigation",
            scope_resource_id=investigation_id,
        )
        authorization_request = AuthorizationRequest(
            principal=access.context.principal,
            capability=capability,
            resource=resource,
            scope=scope,
            metadata={
                "authorization_surface": "iis_case",
                "investigation_id": investigation_id,
            },
        )
        try:
            access.service.require(access.context, authorization_request)
        except (AuthorizationV2Error, PermissionError, ValueError) as exc:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "missing_investigation_capability",
                    "capability": capability,
                    "investigation_id": investigation_id,
                    "message": "Your current Authorization grants do not include the capability required for this investigation operation.",
                    "required_actor": "A workspace Authorization administrator",
                    "next_step": "Ask the workspace Authorization administrator to review the investigation-scoped capability grant. The IIS case assignment policy is enforced separately and must also be satisfied.",
                    "changes_applied": False,
                },
            ) from exc
        return access

    dependency.__name__ = f"require_v2_investigation_capability_{capability.replace('.', '_')}"
    return dependency

__all__ = [
    "V2WorkspaceAuthorization",
    "get_v2_workspace_authorization",
    "require_v2_workspace_access",
    "require_v2_domain_access",
    "require_v2_operating_domain_access",
    "require_v2_resource_domain_access",
    "require_v2_elevated_permission",
    "require_v2_capability",
    "require_v2_investigation_capability",
    "require_v2_intelligence_access",
    "require_v2_capability_and_entitlement",
    "require_v2_capability_and_optional_entitlement",
    "require_v2_optional_entitlement",
    "require_v2_capability_and_optional_mapped_entitlement",
    "require_v2_optional_mapped_entitlement",
    "require_optional_mapped_entitlement",
]


def require_v2_capability_and_entitlement(capability: str, entitlement_key: str):
    """Require actor authority AND an active workspace feature grant.

    Authorization V2 controls what the actor may do. Entitlements V2 controls
    whether the workspace's active commercial grant includes the feature.
    Both checks are mandatory and neither substitutes for the other.
    """
    normalized_capability = str(capability or "").strip().lower()
    normalized_entitlement = str(entitlement_key or "").strip().lower()
    if not normalized_capability or not normalized_entitlement:
        raise ValueError("capability and entitlement_key are required")

    def dependency(
        access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
        db: Session = Depends(get_db),
    ) -> V2WorkspaceAuthorization:
        # Check actor authority first so a user without the capability does not
        # learn workspace commercial-entitlement state.
        try:
            access.service.require(
                access.context,
                _workspace_authorization_request(access, normalized_capability),
            )
        except (AuthorizationV2Error, PermissionError, ValueError) as exc:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "actor_capability_denied",
                    "message": "The authenticated principal is not authorized for this operation.",
                },
            ) from exc

        if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "entitlements_v2_disabled",
                    "message": "Entitlements V2 is installed but not enabled.",
                },
            )

        from app.services.entitlements_v2.contracts import EntitlementError
        from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement

        try:
            _require_known_entitlement_resource_mapping(db, normalized_entitlement)
            decision = evaluate_feature_entitlement(
                db,
                workspace_id=access.workspace_id,
                entitlement_key=normalized_entitlement,
            )
        except EntitlementError as exc:
            raise HTTPException(
                status_code=exc.http_status,
                detail={"code": exc.code, "message": exc.message},
            ) from exc
        if not decision.allowed:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "workspace_entitlement_denied",
                    "entitlement_key": normalized_entitlement,
                },
            )
        return access

    dependency.__name__ = (
        f"require_v2_capability_{normalized_capability.replace('.', '_')}_and_entitlement_"
        f"{normalized_entitlement.replace('.', '_')}"
    )
    return dependency



def _require_known_entitlement_resource_mapping(db: Session, entitlement_key: str) -> None:
    """Require the exact source-backed mapping for known feature contracts.

    Unknown/legacy entitlement keys retain their pre-existing evaluator path;
    known contracts fail closed when their exact mapping is absent or unvalidated.
    """
    from app.services.entitlements_v2.resource_mappings import (
        KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS,
        require_validated_resource_mapping,
    )

    expected = KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS.get(entitlement_key)
    if expected is None:
        return
    require_validated_resource_mapping(
        db,
        entitlement_key=entitlement_key,
        resource_type=expected[0],
        resource_key=expected[1],
    )

def require_v2_capability_and_optional_entitlement(capability: str, entitlement_key: str):
    """Require actor authority and, when rollout is enabled, the workspace feature.

    This dependency supports staged commercial rollout: Authorization V2 remains
    mandatory at all times; the plan-entitlement check is added only when the
    Entitlements V2 flag is enabled. It never falls back to a client-supplied plan.
    """
    normalized_capability = str(capability or "").strip().lower()
    normalized_entitlement = str(entitlement_key or "").strip().lower()
    if not normalized_capability or not normalized_entitlement:
        raise ValueError("capability and entitlement_key are required")

    actor_dependency = require_v2_capability(normalized_capability)

    def dependency(
        access: V2WorkspaceAuthorization = Depends(actor_dependency),
        db: Session = Depends(get_db),
    ) -> V2WorkspaceAuthorization:
        # The nested dependency keeps the actor capability visible in FastAPI's
        # dependency graph as well as enforcing it at runtime. This is required
        # by route-inventory reconciliation; the entitlement check remains
        # independent and is evaluated only after actor authorization.
        if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
            return access

        from app.services.entitlements_v2.contracts import EntitlementError
        from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement

        try:
            _require_known_entitlement_resource_mapping(db, normalized_entitlement)
            decision = evaluate_feature_entitlement(
                db,
                workspace_id=access.workspace_id,
                entitlement_key=normalized_entitlement,
            )
        except EntitlementError as exc:
            raise HTTPException(
                status_code=exc.http_status,
                detail={"code": exc.code, "message": exc.message},
            ) from exc
        if not decision.allowed:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "workspace_entitlement_denied",
                    "entitlement_key": normalized_entitlement,
                },
            )
        return access

    dependency.__name__ = (
        f"require_v2_capability_{normalized_capability.replace('.', '_')}_and_optional_entitlement_"
        f"{normalized_entitlement.replace('.', '_')}"
    )
    return dependency


def require_v2_optional_entitlement(entitlement_key: str):
    """Require a workspace feature when Entitlements V2 rollout is enabled.

    This dependency deliberately does not authorize an actor. Protected routes
    must retain their independent Authorization V2 capability/domain guard.
    During staged rollout with the flag disabled, this commercial check is a
    no-op; it never reads a client-selected plan or mutates billing state.
    """
    normalized_entitlement = str(entitlement_key or "").strip().lower()
    if not normalized_entitlement:
        raise ValueError("entitlement_key is required")

    def dependency(
        access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
        db: Session = Depends(get_db),
    ) -> V2WorkspaceAuthorization:
        if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
            return access

        from app.services.entitlements_v2.contracts import EntitlementError
        from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement

        try:
            _require_known_entitlement_resource_mapping(db, normalized_entitlement)
            decision = evaluate_feature_entitlement(
                db,
                workspace_id=access.workspace_id,
                entitlement_key=normalized_entitlement,
            )
        except EntitlementError as exc:
            raise HTTPException(
                status_code=exc.http_status,
                detail={"code": exc.code, "message": exc.message},
            ) from exc
        if not decision.allowed:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "workspace_entitlement_denied",
                    "entitlement_key": normalized_entitlement,
                },
            )
        return access

    dependency.__name__ = (
        "require_v2_optional_entitlement_"
        f"{normalized_entitlement.replace('.', '_')}"
    )
    return dependency



def _require_mapped_feature_entitlement(
    db: Session,
    *,
    workspace_id: int,
    entitlement_key: str,
    resource_type: str,
    resource_key: str,
) -> None:
    """Check the exact validated resource mapping before evaluating a feature."""
    from app.services.entitlements_v2.contracts import EntitlementError
    from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement
    from app.services.entitlements_v2.resource_mappings import require_validated_resource_mapping

    try:
        require_validated_resource_mapping(
            db,
            entitlement_key=entitlement_key,
            resource_type=resource_type,
            resource_key=resource_key,
        )
        decision = evaluate_feature_entitlement(
            db,
            workspace_id=workspace_id,
            entitlement_key=entitlement_key,
        )
    except EntitlementError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    if not decision.allowed:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "workspace_entitlement_denied",
                "entitlement_key": entitlement_key,
            },
        )


def require_v2_capability_and_optional_mapped_entitlement(
    capability: str,
    entitlement_key: str,
    resource_type: str,
    resource_key: str,
):
    """Require actor authority and, during rollout, the exact plan mapping.

    Authorization V2 remains mandatory. The Entitlements V2 check is staged by
    TTL_ENTITLEMENTS_V2_ENABLED and fails closed once enabled.
    """
    normalized_capability = str(capability or "").strip().lower()
    normalized_entitlement = str(entitlement_key or "").strip().lower()
    normalized_resource_type = str(resource_type or "").strip().lower()
    normalized_resource_key = str(resource_key or "").strip().lower()
    if not all((normalized_capability, normalized_entitlement, normalized_resource_type, normalized_resource_key)):
        raise ValueError("capability, entitlement_key, resource_type and resource_key are required")

    actor_dependency = require_v2_capability(normalized_capability)

    def dependency(
        access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
        db: Session = Depends(get_db),
    ) -> V2WorkspaceAuthorization:
        access = actor_dependency(access)
        if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
            return access
        _require_mapped_feature_entitlement(
            db,
            workspace_id=access.workspace_id,
            entitlement_key=normalized_entitlement,
            resource_type=normalized_resource_type,
            resource_key=normalized_resource_key,
        )
        return access

    dependency.__name__ = (
        f"require_v2_capability_{normalized_capability.replace('.', '_')}"
        f"_and_optional_mapped_entitlement_{normalized_entitlement.replace('.', '_')}"
    )
    return dependency


def require_v2_optional_mapped_entitlement(
    entitlement_key: str, resource_type: str, resource_key: str
):
    """Require a mapped workspace feature while retaining the V2 member boundary."""
    normalized_entitlement = str(entitlement_key or "").strip().lower()
    normalized_resource_type = str(resource_type or "").strip().lower()
    normalized_resource_key = str(resource_key or "").strip().lower()
    if not all((normalized_entitlement, normalized_resource_type, normalized_resource_key)):
        raise ValueError("entitlement_key, resource_type and resource_key are required")

    def dependency(
        access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
        db: Session = Depends(get_db),
    ) -> V2WorkspaceAuthorization:
        if bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
            _require_mapped_feature_entitlement(
                db,
                workspace_id=access.workspace_id,
                entitlement_key=normalized_entitlement,
                resource_type=normalized_resource_type,
                resource_key=normalized_resource_key,
            )
        return access

    dependency.__name__ = (
        f"require_v2_optional_mapped_entitlement_{normalized_entitlement.replace('.', '_')}"
    )
    return dependency


def require_optional_mapped_entitlement(
    entitlement_key: str, resource_type: str, resource_key: str
):
    """Staged commercial check for legacy-authenticated internal routes.

    With Entitlements V2 disabled, this is a no-op and leaves the current route
    authorization contract unchanged. Once enabled, it resolves the canonical
    V2 workspace context to establish tenant RLS scope before the commercial
    grant query. The route's existing actor authorization remains independent
    and mandatory.
    """
    normalized_entitlement = str(entitlement_key or "").strip().lower()
    normalized_resource_type = str(resource_type or "").strip().lower()
    normalized_resource_key = str(resource_key or "").strip().lower()
    if not all((normalized_entitlement, normalized_resource_type, normalized_resource_key)):
        raise ValueError("entitlement_key, resource_type and resource_key are required")

    def dependency(
        workspace_id: int,
        request: Request,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> None:
        if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
            return None
        access = get_v2_workspace_authorization(
            workspace_id=workspace_id,
            request=request,
            db=db,
            current_user=current_user,
        )
        _require_mapped_feature_entitlement(
            db,
            workspace_id=access.workspace_id,
            entitlement_key=normalized_entitlement,
            resource_type=normalized_resource_type,
            resource_key=normalized_resource_key,
        )
        return None

    dependency.__name__ = (
        f"require_optional_mapped_entitlement_{normalized_entitlement.replace('.', '_')}"
    )
    return dependency
