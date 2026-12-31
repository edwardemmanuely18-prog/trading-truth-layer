"""Resolve canonical Administration V2 member assignments for authorization.

This resolver is the internal-user bridge between Members/Roles V2 records and
Authorization V2 capabilities. Legacy WorkspaceMembership.role is deliberately
not consulted. Only active, time-valid, workspace-scoped assignments can
produce workspace-wide capabilities; resource-scoped grants must be checked by
resource-aware enforcement and never widen a workspace-level dependency.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from threading import RLock
from time import monotonic
from typing import Mapping
from weakref import WeakKeyDictionary

from sqlalchemy import inspect as sa_inspect, text as sa_text
from sqlalchemy.orm import Session, load_only

from app.models.workspace_access_scope_assignment import WorkspaceAccessScopeAssignment
from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_membership import WorkspaceMembership
from app.models.workspace_founder_bootstrap import WorkspaceFounderBootstrap
from app.services.administration_v2.access_catalog import (
    DOMAIN_KEYS,
    ELEVATED_PERMISSION_ACTIONS,
    WORKSPACE_OWNER_BASELINE_CODES,
    is_valid_elevated_permission,
    is_supported_stored_elevated_permission,
    effective_elevated_action,
)
from .capabilities import (
    ACCESS_ASSIGNMENT_MANAGE,
    ACCESS_ASSIGNMENT_READ,
    ACCESS_PROFILE_MANAGE,
    ACCESS_PROFILE_READ,
    ACCESS_REVIEW_MANAGE,
    ACCESS_REVIEW_READ,
    ADMIN_AUDIT_READ,
    BILLING_READ,
    BILLING_CHECKOUT_CREATE,
    CLAIMS_MANAGE,
    CLAIMS_READ,
    DELEGATION_MANAGE,
    DELEGATION_READ,
    DATA_GOVERNANCE_READ,
    DATA_GOVERNANCE_CLASSIFICATION_MANAGE,
    DATA_GOVERNANCE_RETENTION_MANAGE,
    DOMAIN_ACCESS_MANAGE,
    DOMAIN_ACCESS_READ,
    ELEVATED_PERMISSION_MANAGE,
    ELEVATED_PERMISSION_READ,
    EVIDENCE_ACQUISITION_MANAGE,
    EVIDENCE_ACQUISITION_READ,
    IDENTITY_MANAGE,
    IDENTITY_READ,
    INTELLIGENCE_READ,
    INVESTIGATION_ACTION_COMPLETION_VALIDATE,
    INVESTIGATION_ACTION_EVIDENCE_SUBMIT,
    INVESTIGATION_ACTION_MANAGE,
    INVESTIGATION_ACTION_READ,
    INVESTIGATION_ACTION_RESPOND,
    INVESTIGATION_ACTION_RESOLUTION_ASSESS,
    INVESTIGATION_ANALYSIS_MANAGE,
    INVESTIGATION_ANALYSIS_READ,
    INVESTIGATION_ANALYSIS_REVIEW,
    INVESTIGATION_ASSIGNMENT_MANAGE,
    INVESTIGATION_ASSIGNMENT_READ,
    INVESTIGATION_AUTHORITY_DECIDE,
    INVESTIGATION_AUTHORITY_MANAGE,
    INVESTIGATION_AUTHORITY_READ,
    INVESTIGATION_CONFLICT_DECLARE,
    INVESTIGATION_CONFLICT_REVIEW,
    INVESTIGATION_DERIVED_EVIDENCE_APPROVE,
    INVESTIGATION_EVIDENCE_COORDINATE,
    INVESTIGATION_EVIDENCE_MANAGE,
    INVESTIGATION_EVIDENCE_READ,
    INVESTIGATION_INTAKE_CREATE,
    INVESTIGATION_INTAKE_READ,
    INVESTIGATION_PLAN_DECIDE,
    INVESTIGATION_PLAN_MANAGE,
    INVESTIGATION_PLAN_READ,
    INVESTIGATION_PLAN_REVIEW,
    INVESTIGATION_PRESERVATION_MANAGE,
    INVESTIGATION_PRESERVATION_VERIFY,
    INVESTIGATION_READ,
    INVESTIGATION_REPORT_APPROVE,
    INVESTIGATION_REPORT_MANAGE,
    INVESTIGATION_REPORT_READ,
    INVESTIGATION_REPORT_REVIEW,
    INVESTIGATION_SCOPE_MANAGE,
    INVESTIGATION_SCOPE_READ,
    INVESTIGATION_TEMPORAL_MANAGE,
    INVESTIGATION_TEMPORAL_READ,
    INVESTIGATION_TEMPORAL_RECONSTRUCT,
    INVESTIGATION_TRIAGE,
    MEMBERSHIP_MANAGE,
    MEMBERSHIP_READ,
    MEMBERSHIP_ADMINISTER,
    PROVIDER_REPORTING_MANAGE,
    PROVIDER_REPORTING_READ,
    ROLE_MANAGE,
    ROLE_READ,
    VERIFICATION_EXECUTE,
    VERIFICATION_READ,
    WORKSPACE_ADMIN_READ,
    WORKSPACE_SETTINGS_MANAGE,
)


_ACCESS_RANK = {"no_access": 0, "read_only": 1, "operating": 2}

# These maps deliberately define only capabilities that currently exist in
# Authorization V2. Domains with no registered V2 capability remain available
# to the domain-aware enforcement layer; they are not silently mapped to an
# unrelated capability.
_DOMAIN_READ_CAPABILITIES: Mapping[str, frozenset[str]] = {
    "dashboard": frozenset(),
    "evidence_acquisition": frozenset({EVIDENCE_ACQUISITION_READ, PROVIDER_REPORTING_READ}),
    "evidence_registry": frozenset(),
    "claim_operations": frozenset({CLAIMS_READ}),
    "market_environment": frozenset(),
    "trust_intelligence": frozenset({INTELLIGENCE_READ}),
    "iis": frozenset({
        INVESTIGATION_READ,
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
    }),
    "public_trust_layer": frozenset({VERIFICATION_READ}),
    "administration": frozenset({
        WORKSPACE_ADMIN_READ,
        DATA_GOVERNANCE_READ,
        BILLING_READ,
        IDENTITY_READ,
        MEMBERSHIP_READ,
        ROLE_READ,
        DELEGATION_READ,
        ADMIN_AUDIT_READ,
        ACCESS_PROFILE_READ,
        ACCESS_ASSIGNMENT_READ,
        DOMAIN_ACCESS_READ,
        ELEVATED_PERMISSION_READ,
        ACCESS_REVIEW_READ,
    }),
}

_DOMAIN_OPERATING_CAPABILITIES: Mapping[str, frozenset[str]] = {
    "dashboard": frozenset(),
    "evidence_acquisition": frozenset({EVIDENCE_ACQUISITION_MANAGE, PROVIDER_REPORTING_MANAGE}),
    "evidence_registry": frozenset(),
    "claim_operations": frozenset({CLAIMS_MANAGE}),
    "market_environment": frozenset(),
    "trust_intelligence": frozenset(),
    "iis": frozenset({
        INVESTIGATION_INTAKE_CREATE,
        INVESTIGATION_TRIAGE,
        INVESTIGATION_AUTHORITY_MANAGE,
        INVESTIGATION_SCOPE_MANAGE,
        INVESTIGATION_ASSIGNMENT_MANAGE,
        INVESTIGATION_CONFLICT_DECLARE,
        INVESTIGATION_CONFLICT_REVIEW,
        INVESTIGATION_PLAN_MANAGE,
        INVESTIGATION_PLAN_REVIEW,
        INVESTIGATION_EVIDENCE_MANAGE,
        INVESTIGATION_EVIDENCE_COORDINATE,
        INVESTIGATION_PRESERVATION_MANAGE,
        INVESTIGATION_PRESERVATION_VERIFY,
        INVESTIGATION_TEMPORAL_MANAGE,
        INVESTIGATION_TEMPORAL_RECONSTRUCT,
        INVESTIGATION_ANALYSIS_MANAGE,
        INVESTIGATION_ANALYSIS_REVIEW,
        INVESTIGATION_ACTION_MANAGE,
        INVESTIGATION_ACTION_RESPOND,
        INVESTIGATION_ACTION_EVIDENCE_SUBMIT,
        INVESTIGATION_ACTION_COMPLETION_VALIDATE,
        INVESTIGATION_ACTION_RESOLUTION_ASSESS,
        INVESTIGATION_REPORT_MANAGE,
        INVESTIGATION_REPORT_REVIEW,
    }),
    "public_trust_layer": frozenset({VERIFICATION_EXECUTE}),
    "administration": frozenset({
        IDENTITY_MANAGE,
        DATA_GOVERNANCE_CLASSIFICATION_MANAGE,
        DATA_GOVERNANCE_RETENTION_MANAGE,
        BILLING_CHECKOUT_CREATE,
        MEMBERSHIP_MANAGE,
        ROLE_MANAGE,
        DELEGATION_MANAGE,
        ACCESS_PROFILE_MANAGE,
        ACCESS_ASSIGNMENT_MANAGE,
        DOMAIN_ACCESS_MANAGE,
        ELEVATED_PERMISSION_MANAGE,
        ACCESS_REVIEW_MANAGE,
    }),
}

# Approval is an elevated action in the Administration V2 catalogue. These
# capabilities are never issued by an Operating base grant. They are enabled
# only by a separately approved, active, workspace-scoped elevated grant.
_ELEVATED_CAPABILITIES: Mapping[tuple[str, str], frozenset[str]] = {
    ("iis", "approve"): frozenset({
        INVESTIGATION_AUTHORITY_DECIDE,
        INVESTIGATION_PLAN_DECIDE,
        INVESTIGATION_DERIVED_EVIDENCE_APPROVE,
        INVESTIGATION_REPORT_APPROVE,
    }),
}


_FOUNDER_BOOTSTRAP_SCHEMA_CACHE_TTL_SECONDS = 30.0
_FOUNDER_BOOTSTRAP_SCHEMA_CACHE: WeakKeyDictionary[object, tuple[float, tuple[bool, bool]]] = WeakKeyDictionary()
_FOUNDER_BOOTSTRAP_SCHEMA_CACHE_LOCK = RLock()


def invalidate_founder_bootstrap_schema_state_cache(bind: object | None = None) -> None:
    """Invalidate cached schema metadata after an in-process schema migration.

    The cache contains only the presence of a database column/table, never
    authorization decisions or user/workspace data. Keys are weak references
    to SQLAlchemy Engine objects so disposed engines are not retained.
    """
    with _FOUNDER_BOOTSTRAP_SCHEMA_CACHE_LOCK:
        if bind is None:
            _FOUNDER_BOOTSTRAP_SCHEMA_CACHE.clear()
            return
        engine = getattr(bind, "engine", bind)
        _FOUNDER_BOOTSTRAP_SCHEMA_CACHE.pop(engine, None)


def founder_bootstrap_schema_state(db: Session) -> tuple[bool, bool]:
    """Return (grant-column-present, bootstrap-table-present), failing closed.

    Schema capability is cached per SQLAlchemy Engine for 30 seconds. This
    avoids repeating the information_schema probe for concurrent PTL reads
    while keeping external schema changes visible promptly. A caller that
    performs a migration in-process can invalidate the engine entry explicitly.
    Probe failures are not cached and always fail closed.
    """
    try:
        bind = db.get_bind()
        engine = getattr(bind, "engine", bind)
        now = monotonic()
        with _FOUNDER_BOOTSTRAP_SCHEMA_CACHE_LOCK:
            cached = _FOUNDER_BOOTSTRAP_SCHEMA_CACHE.get(engine)
            if cached is not None and cached[0] > now:
                return cached[1]

            dialect_name = getattr(getattr(engine, "dialect", None), "name", None)
            if dialect_name == "postgresql":
                row = db.execute(sa_text("""
                    SELECT
                        EXISTS (
                            SELECT 1
                            FROM information_schema.columns
                            WHERE table_schema = 'public'
                              AND table_name = 'workspace_elevated_permission_grants'
                              AND column_name = 'founder_bootstrap_id'
                              AND data_type = 'bigint'
                        ) AS founder_bootstrap_column_present,
                        to_regclass('public.workspace_founder_bootstraps_v2') IS NOT NULL
                            AS founder_bootstrap_table_present
                """)).one()
                result = (bool(row[0]), bool(row[1]))
            else:
                inspector = sa_inspect(engine)
                if not inspector.has_table("workspace_elevated_permission_grants"):
                    result = (False, False)
                else:
                    columns = {
                        str(column.get("name") or "")
                        for column in inspector.get_columns("workspace_elevated_permission_grants")
                    }
                    bootstrap_table_present = inspector.has_table("workspace_founder_bootstraps_v2")
                    result = ("founder_bootstrap_id" in columns, bool(bootstrap_table_present))

            _FOUNDER_BOOTSTRAP_SCHEMA_CACHE[engine] = (
                monotonic() + _FOUNDER_BOOTSTRAP_SCHEMA_CACHE_TTL_SECONDS,
                result,
            )
            return result
    except Exception:
        # Schema introspection uncertainty must never enable founder authority.
        # Do not cache failures: a transient DB error should be retried.
        return False, False


def founder_bootstrap_schema_ready(db: Session) -> bool:
    """True only when both Phase 1A founder-provenance schema objects exist."""
    column_present, table_present = founder_bootstrap_schema_state(db)
    return bool(column_present and table_present)


class MemberAccessResolutionError(Exception):
    """A workspace membership has no safe, effective V2 access assignment."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class MemberDomainAccessError(Exception):
    """The effective member assignment does not meet a domain access level."""

    def __init__(self, domain: str, required_level: str, actual_level: str) -> None:
        super().__init__(f"Domain '{domain}' requires '{required_level}' access; current level is '{actual_level}'.")
        self.code = "workspace_domain_access_denied"
        self.domain = domain
        self.required_level = required_level
        self.actual_level = actual_level


@dataclass(frozen=True, slots=True)
class EffectiveMemberAccess:
    assignment_id: int
    assignment_version: int
    domain_access: Mapping[str, str]
    capabilities: frozenset[str]
    elevated_actions: frozenset[tuple[str, str]]
    resource_scoped_domains: frozenset[str]
    conflicting_domains: frozenset[str]
    # Exact resource decisions are deliberately separate from workspace-wide
    # domain_access and capabilities. They cannot widen a workspace boundary.
    resource_domain_access: Mapping[tuple[str, str, str, str], str] = field(default_factory=dict)
    resource_scoped_actions: frozenset[tuple[str, str, str, str, str]] = frozenset()


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _time_is_effective(starts_at: datetime | None, expires_at: datetime | None, now: datetime) -> bool:
    start = _utc(starts_at)
    expiry = _utc(expires_at)
    return (start is None or start <= now) and (expiry is None or expiry > now)


def require_domain_level(
    effective_access: EffectiveMemberAccess,
    domain: str,
    minimum_level: str = "read_only",
) -> None:
    """Require a workspace-wide base access level for one registered domain."""
    normalized_domain = str(domain or "").strip().lower()
    normalized_level = str(minimum_level or "").strip().lower()
    if normalized_domain not in DOMAIN_KEYS:
        raise ValueError(f"Unknown TTL authorization domain: {domain!r}")
    if normalized_level not in {"read_only", "operating"}:
        raise ValueError("minimum_level must be 'read_only' or 'operating'.")
    actual_level = str(
        effective_access.domain_access.get(normalized_domain, "no_access") or "no_access"
    ).strip().lower()
    actual_rank = _ACCESS_RANK.get(actual_level, 0)
    if actual_rank < _ACCESS_RANK[normalized_level]:
        raise MemberDomainAccessError(
            normalized_domain,
            normalized_level,
            actual_level if actual_level in _ACCESS_RANK else "no_access",
        )


def capabilities_for_domain_access(
    domain_access: Mapping[str, str],
    elevated_actions: frozenset[tuple[str, str]] = frozenset(),
) -> frozenset[str]:
    """Translate effective domain levels into registered V2 capabilities."""
    result: set[str] = set()
    for domain in DOMAIN_KEYS:
        level = str(domain_access.get(domain, "no_access") or "no_access").strip().lower()
        if level not in _ACCESS_RANK:
            continue
        if _ACCESS_RANK[level] >= 1:
            result.update(_DOMAIN_READ_CAPABILITIES.get(domain, frozenset()))
        if level == "operating":
            result.update(_DOMAIN_OPERATING_CAPABILITIES.get(domain, frozenset()))
    for domain, action in elevated_actions:
        # Only currently registered fine-grained capability mappings are
        # projected here. Other approved action keys remain available in the
        # EffectiveMemberAccess action set for route-specific enforcement.
        result.update(_ELEVATED_CAPABILITIES.get((domain, action), frozenset()))
    return frozenset(result)


def _bootstrap_manifest_contains(
    bootstrap: WorkspaceFounderBootstrap,
    *,
    domain: str,
    action: str,
) -> bool:
    """Verify the immutable manifest digest and membership of one grant pair."""
    raw = str(getattr(bootstrap, "permission_manifest_json", "") or "")
    expected = str(getattr(bootstrap, "permission_manifest_sha256", "") or "").lower()
    if not raw or len(expected) != 64:
        return False
    actual = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    if actual != expected:
        return False
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return False
    if not isinstance(payload, list):
        return False
    return any(
        isinstance(item, dict)
        and str(item.get("domain") or "").strip().lower() == domain
        and str(item.get("action") or "").strip().lower() == action
        for item in payload
    )


def build_effective_member_access(
    *,
    membership: WorkspaceMembership,
    assignment: WorkspaceMemberAccessAssignment,
    domain_grants: list[WorkspaceDomainAccessGrant],
    scopes: list[WorkspaceAccessScopeAssignment],
    elevated_grants: list[WorkspaceElevatedPermissionGrant],
    workspace_id: int,
    founder_bootstraps: list[WorkspaceFounderBootstrap] | None = None,
    founder_bootstrap_column_available: bool = True,
    founder_bootstrap_schema_ready: bool = True,
    at: datetime | None = None,
) -> EffectiveMemberAccess:
    """Pure effective-access evaluator; absent or ambiguous data denies.

    Workspace grants resolve to ``domain_access``. Narrower base/elevated grants
    are retained under exact (domain, scope kind, resource kind, resource id)
    keys and are never projected into workspace-wide capabilities.
    """
    now = _utc(at) or datetime.now(timezone.utc)
    status = str(getattr(membership, "membership_status", "") or "").strip().lower()
    if status != "active":
        raise MemberAccessResolutionError(
            "workspace_membership_inactive",
            "Workspace membership is not active.",
        )
    if int(getattr(membership, "workspace_id", 0) or 0) != int(workspace_id):
        raise MemberAccessResolutionError("workspace_scope_mismatch", "Membership workspace does not match the requested workspace.")
    if int(getattr(assignment, "workspace_id", 0) or 0) != int(workspace_id):
        raise MemberAccessResolutionError("assignment_workspace_mismatch", "Access assignment belongs to another workspace.")
    if int(getattr(assignment, "membership_id", 0) or 0) != int(membership.id):
        raise MemberAccessResolutionError("assignment_membership_mismatch", "Access assignment belongs to another membership.")
    if str(getattr(assignment, "status", "") or "").lower() != "active":
        raise MemberAccessResolutionError("workspace_access_assignment_inactive", "The member access assignment is not active.")
    if not _time_is_effective(assignment.starts_at, assignment.expires_at, now):
        raise MemberAccessResolutionError("workspace_access_assignment_out_of_time", "The member access assignment is not currently effective.")

    scope_by_id = {int(row.id): row for row in scopes}
    workspace_candidates: dict[str, list[str]] = {domain: [] for domain in DOMAIN_KEYS}
    resource_candidates: dict[tuple[str, str, str, str], list[str]] = {}
    resource_scoped_domains: set[str] = set()

    for grant in domain_grants:
        domain = str(getattr(grant, "domain_key", "") or "").strip().lower()
        if domain not in workspace_candidates:
            continue
        if int(getattr(grant, "assignment_id", 0) or 0) != int(assignment.id):
            continue
        if int(getattr(grant, "workspace_id", 0) or 0) != int(workspace_id):
            continue
        if str(getattr(grant, "status", "") or "").lower() != "active":
            continue
        if not _time_is_effective(None, getattr(grant, "expires_at", None), now):
            continue
        scope = scope_by_id.get(int(getattr(grant, "scope_assignment_id", 0) or 0))
        if scope is None:
            continue
        if int(getattr(scope, "assignment_id", 0) or 0) != int(assignment.id):
            continue
        if int(getattr(scope, "workspace_id", 0) or 0) != int(workspace_id):
            continue
        scope_domain = getattr(scope, "domain_key", None)
        if scope_domain not in (None, "", domain):
            continue
        if not _time_is_effective(scope.effective_at, scope.expires_at, now):
            continue
        level = str(getattr(grant, "access_level", "") or "").strip().lower()
        if level not in _ACCESS_RANK:
            continue
        scope_kind = str(getattr(scope, "scope_kind", "") or "").strip().lower()
        if scope_kind == "workspace":
            workspace_candidates[domain].append(level)
            continue
        resource_scoped_domains.add(domain)
        resource_key = (
            domain,
            scope_kind,
            str(getattr(scope, "resource_kind", "") or "").strip().lower(),
            str(getattr(scope, "resource_id", "") or "").strip(),
        )
        if resource_key[2] and resource_key[3]:
            resource_candidates.setdefault(resource_key, []).append(level)

    domain_access: dict[str, str] = {domain: "no_access" for domain in DOMAIN_KEYS}
    conflicting_domains: set[str] = set()
    for domain, levels in workspace_candidates.items():
        distinct = set(levels)
        if len(distinct) == 1:
            domain_access[domain] = next(iter(distinct))
        elif len(distinct) > 1:
            conflicting_domains.add(domain)

    resource_domain_access: dict[tuple[str, str, str, str], str] = {}
    for resource_key, levels in resource_candidates.items():
        distinct = set(levels)
        # Duplicate/conflicting exact grants fail closed, not strongest-wins.
        resource_domain_access[resource_key] = next(iter(distinct)) if len(distinct) == 1 else "no_access"

    bootstrap_by_id = {
        int(row.id): row
        for row in (founder_bootstraps or ())
        if getattr(row, "id", None) is not None
    }
    elevated_actions: set[tuple[str, str]] = set()
    resource_scoped_actions: set[tuple[str, str, str, str, str]] = set()

    for grant in elevated_grants:
        domain = str(getattr(grant, "domain_key", "") or "").strip().lower()
        action = str(getattr(grant, "action_key", "") or "").strip().lower()
        if domain not in DOMAIN_KEYS or action not in ELEVATED_PERMISSION_ACTIONS:
            continue
        if not is_supported_stored_elevated_permission(domain, action):
            continue
        resolved_action = effective_elevated_action(domain, action)
        if int(getattr(grant, "assignment_id", 0) or 0) != int(assignment.id):
            continue
        if int(getattr(grant, "workspace_id", 0) or 0) != int(workspace_id):
            continue
        if str(getattr(grant, "status", "") or "").lower() != "active":
            continue
        if not _time_is_effective(getattr(grant, "effective_at", None), getattr(grant, "expires_at", None), now):
            continue
        scope = scope_by_id.get(int(getattr(grant, "scope_assignment_id", 0) or 0))
        if scope is None:
            continue
        if (
            int(getattr(scope, "assignment_id", 0) or 0) != int(assignment.id)
            or int(getattr(scope, "workspace_id", 0) or 0) != int(workspace_id)
            or getattr(scope, "domain_key", None) not in (None, "", domain)
            or not _time_is_effective(scope.effective_at, scope.expires_at, now)
        ):
            continue

        decision_reason = str(getattr(grant, "decision_reason", "") or "").strip()
        requested_by = getattr(grant, "requested_by_user_id", None)
        approved_by = getattr(grant, "approved_by_user_id", None)
        granted_by = getattr(grant, "granted_by_user_id", None)
        decided_by = getattr(grant, "decided_by_user_id", None)
        # The provenance column is deferred at the ORM model boundary. Do not
        # touch its descriptor before the database schema confirms the column;
        # doing so would trigger a lazy SELECT against a column not yet migrated.
        founder_bootstrap_id = (
            getattr(grant, "founder_bootstrap_id", None)
            if founder_bootstrap_column_available
            else None
        )
        normal_approval_valid = bool(
            founder_bootstrap_id is None
            and requested_by is not None
            and approved_by is not None
            and int(approved_by) != int(requested_by)
            and granted_by is not None
            and int(granted_by) == int(approved_by)
            and decided_by is not None
            and int(decided_by) == int(approved_by)
            and getattr(grant, "decided_at", None) is not None
            and len(decision_reason) >= 10
        )

        bootstrap = (
            bootstrap_by_id.get(int(founder_bootstrap_id))
            if founder_bootstrap_schema_ready and founder_bootstrap_id
            else None
        )
        founder_id = int(getattr(bootstrap, "founder_user_id", 0) or 0) if bootstrap else 0
        bootstrap_approval_valid = bool(
            founder_bootstrap_schema_ready
            and bootstrap is not None
            and int(getattr(bootstrap, "workspace_id", 0) or 0) == int(workspace_id)
            and int(getattr(bootstrap, "membership_id", 0) or 0) == int(membership.id)
            and founder_id > 0
            and founder_id == int(getattr(membership, "user_id", 0) or 0)
                and str(getattr(assignment, "baseline_code", "") or "").strip().lower() == "workspace_owner_v2"
            and int(getattr(bootstrap, "assignment_id", 0) or 0) == int(assignment.id)
            and int(getattr(bootstrap, "assignment_version", 0) or 0) == int(getattr(assignment, "assignment_version", 0) or 0)
            and int(getattr(grant, "requested_by_user_id", 0) or 0) == founder_id
            and int(getattr(grant, "granted_by_user_id", 0) or 0) == founder_id
            and int(getattr(grant, "decided_by_user_id", 0) or 0) == founder_id
            and getattr(grant, "approved_by_user_id", None) is None
            and getattr(grant, "decided_at", None) is not None
            and decision_reason.startswith(f"founder_bootstrap_v1:{getattr(bootstrap, 'bootstrap_key', '')}:")
            and _bootstrap_manifest_contains(bootstrap, domain=domain, action=action)
        )
        if not (normal_approval_valid or bootstrap_approval_valid):
            continue

        scope_kind = str(getattr(scope, "scope_kind", "") or "").strip().lower()
        if scope_kind == "workspace":
            if domain_access.get(domain, "no_access") in {"read_only", "operating"}:
                elevated_actions.add((domain, resolved_action))
            continue

        resource_key = (
            domain,
            scope_kind,
            str(getattr(scope, "resource_kind", "") or "").strip().lower(),
            str(getattr(scope, "resource_id", "") or "").strip(),
        )
        if (
            resource_key[2]
            and resource_key[3]
            and resource_domain_access.get(resource_key) in {"read_only", "operating"}
        ):
            resource_scoped_actions.add((domain, resolved_action, *resource_key[1:]))

    capabilities = set(capabilities_for_domain_access(domain_access, frozenset(elevated_actions)))
    # The canonical Workspace Owner baseline carries owner-level workspace
    # governance authority. Administration Operating alone is insufficient:
    # delegated Workspace Administrator profiles also receive that base level.
    # The immutable assignment marker is the authorization source of truth;
    # WorkspaceMembership.role remains display/compatibility metadata only.
    owner_baseline_has_workspace_admin = bool(
        getattr(assignment, "baseline_code", None) in WORKSPACE_OWNER_BASELINE_CODES
        and domain_access.get("administration") == "operating"
        and "administration" not in conflicting_domains
        and "administration" not in resource_scoped_domains
        and str(getattr(assignment, "assignment_source", "") or "").strip().lower() in {"manual", "profile"}
    )
    if owner_baseline_has_workspace_admin:
        # Preserve the pre-existing workspace-settings capability only for the
        # canonical Workspace Owner V1/V2 baselines. The narrower customer
        # pre-subscription baseline receives governance authority, not settings
        # administration before subscription activation.
        if getattr(assignment, "baseline_code", None) in WORKSPACE_OWNER_BASELINE_CODES:
            capabilities.add(WORKSPACE_SETTINGS_MANAGE)

        # Canonical Workspace Owner assignments need membership-governance
        # authority to maintain the workspace and submit pending elevated-permission requests.
        # This does NOT confer delegated Workspace Administrator decision
        # authority: Roles V2 independently validates that canonical profile
        # and enforces requester/beneficiary separation of duties.
        # Keep Workspace Owner authority scoped to Members governance. The
        # generic Administration:Administer action also manages Roles & Permissions
        # and therefore remains separately granted/approved.
        capabilities.add(MEMBERSHIP_ADMINISTER)
    capabilities = frozenset(capabilities)
    return EffectiveMemberAccess(
        assignment_id=int(assignment.id),
        assignment_version=int(getattr(assignment, "assignment_version", 1) or 1),
        domain_access=domain_access,
        capabilities=capabilities,
        elevated_actions=frozenset(elevated_actions),
        resource_scoped_domains=frozenset(resource_scoped_domains),
        conflicting_domains=frozenset(conflicting_domains),
        resource_domain_access=resource_domain_access,
        resource_scoped_actions=frozenset(resource_scoped_actions),
    )


def resolve_member_access(
    db: Session,
    membership: WorkspaceMembership,
    workspace_id: int,
    *,
    at: datetime | None = None,
) -> EffectiveMemberAccess:
    """Load and resolve exactly one active assignment for an internal member."""
    from app.services.dashboard_v2.diagnostics import timed_stage

    now = _utc(at) or datetime.now(timezone.utc)
    membership_status = str(getattr(membership, "membership_status", "") or "").strip().lower()
    if membership_status != "active":
        raise MemberAccessResolutionError("workspace_membership_inactive", "Workspace membership is not active.")

    with timed_stage("member_access.assignments_query"):
        assignments = (
            db.query(WorkspaceMemberAccessAssignment)
            .filter(
                WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
                WorkspaceMemberAccessAssignment.membership_id == membership.id,
                WorkspaceMemberAccessAssignment.status == "active",
            )
            .order_by(WorkspaceMemberAccessAssignment.assignment_version.desc(), WorkspaceMemberAccessAssignment.id.desc())
            .all()
        )
    effective_assignments = [
        row for row in assignments
        if _time_is_effective(row.starts_at, row.expires_at, now)
    ]
    if not effective_assignments:
        raise MemberAccessResolutionError(
            "workspace_access_assignment_missing",
            "No active, effective V2 access assignment exists for this workspace membership.",
        )
    if len(effective_assignments) != 1:
        raise MemberAccessResolutionError(
            "workspace_access_assignment_ambiguous",
            "Multiple active V2 access assignments exist for this workspace membership.",
        )
    assignment = effective_assignments[0]

    with timed_stage("member_access.domain_grants_query"):
        domain_grants = (
            db.query(WorkspaceDomainAccessGrant)
            .options(
                load_only(
                    WorkspaceDomainAccessGrant.workspace_id,
                    WorkspaceDomainAccessGrant.assignment_id,
                    WorkspaceDomainAccessGrant.domain_key,
                    WorkspaceDomainAccessGrant.access_level,
                    WorkspaceDomainAccessGrant.scope_assignment_id,
                    WorkspaceDomainAccessGrant.status,
                    WorkspaceDomainAccessGrant.expires_at,
                )
            )
            .filter(
                WorkspaceDomainAccessGrant.assignment_id == assignment.id,
                WorkspaceDomainAccessGrant.workspace_id == workspace_id,
                WorkspaceDomainAccessGrant.status == "active",
            )
            .all()
        )
    with timed_stage("member_access.founder_bootstrap_schema_probe"):
        founder_bootstrap_column_available, founder_bootstrap_table_available = founder_bootstrap_schema_state(db)
    founder_bootstrap_schema_is_ready = bool(
        founder_bootstrap_column_available and founder_bootstrap_table_available
    )
    # Only active grants can contribute to the effective-access decision; the
    # canonical resolver below independently validates effective/expiry dates,
    # approval provenance and scope. Loading inactive historical rows here adds
    # database I/O without changing the decision. Select only fields consumed by
    # that resolver, and include the optional founder-bootstrap provenance column
    # only when the schema probe has confirmed it exists.
    elevated_projection_columns = [
        WorkspaceElevatedPermissionGrant.workspace_id,
        WorkspaceElevatedPermissionGrant.assignment_id,
        WorkspaceElevatedPermissionGrant.domain_key,
        WorkspaceElevatedPermissionGrant.action_key,
        WorkspaceElevatedPermissionGrant.scope_assignment_id,
        WorkspaceElevatedPermissionGrant.status,
        WorkspaceElevatedPermissionGrant.effective_at,
        WorkspaceElevatedPermissionGrant.expires_at,
        WorkspaceElevatedPermissionGrant.requested_by_user_id,
        WorkspaceElevatedPermissionGrant.granted_by_user_id,
        WorkspaceElevatedPermissionGrant.approved_by_user_id,
        WorkspaceElevatedPermissionGrant.decided_by_user_id,
        WorkspaceElevatedPermissionGrant.decided_at,
        WorkspaceElevatedPermissionGrant.decision_reason,
    ]
    if founder_bootstrap_column_available:
        elevated_projection_columns.append(
            WorkspaceElevatedPermissionGrant.founder_bootstrap_id
        )

    elevated_query = (
        db.query(WorkspaceElevatedPermissionGrant)
        .options(load_only(*elevated_projection_columns))
        .filter(
            WorkspaceElevatedPermissionGrant.assignment_id == assignment.id,
            WorkspaceElevatedPermissionGrant.workspace_id == workspace_id,
            WorkspaceElevatedPermissionGrant.status == "active",
        )
    )
    with timed_stage("member_access.elevated_grants_query"):
        elevated_grants = elevated_query.all()
    print(
        "[AUTH V2 DEBUG][MEMBER_ACCESS_GRANTS]",
        {
            "domain_grant_rows": len(domain_grants),
            "elevated_grant_rows": len(elevated_grants),
            "elevated_status_filter": "active",
            "elevated_selected_column_count": len(elevated_projection_columns),
        },
        flush=True,
    )
    founder_bootstrap_references = (
        any(getattr(grant, "founder_bootstrap_id", None) is not None for grant in elevated_grants)
        if founder_bootstrap_column_available
        else False
    )
    if founder_bootstrap_schema_is_ready and founder_bootstrap_references:
        with timed_stage("member_access.founder_bootstrap_rows_query"):
            founder_bootstraps = (
                db.query(WorkspaceFounderBootstrap)
                .filter(
                    WorkspaceFounderBootstrap.workspace_id == workspace_id,
                    WorkspaceFounderBootstrap.membership_id == membership.id,
                    WorkspaceFounderBootstrap.assignment_id == assignment.id,
                )
                .all()
            )
    else:
        founder_bootstraps = []
    scope_ids = {
        int(row.scope_assignment_id)
        for row in [*domain_grants, *elevated_grants]
        if getattr(row, "scope_assignment_id", None) is not None
    }
    if scope_ids:
        with timed_stage("member_access.scope_assignments_query"):
            scopes = (
                db.query(WorkspaceAccessScopeAssignment)
                .filter(
                    WorkspaceAccessScopeAssignment.id.in_(scope_ids),
                    WorkspaceAccessScopeAssignment.assignment_id == assignment.id,
                    WorkspaceAccessScopeAssignment.workspace_id == workspace_id,
                )
                .all()
            )
    else:
        scopes = []
    return build_effective_member_access(
        membership=membership,
        assignment=assignment,
        domain_grants=domain_grants,
        scopes=scopes,
        elevated_grants=elevated_grants,
        workspace_id=workspace_id,
        founder_bootstraps=founder_bootstraps,
        founder_bootstrap_column_available=founder_bootstrap_column_available,
        founder_bootstrap_schema_ready=founder_bootstrap_schema_is_ready,
        at=now,
    )
