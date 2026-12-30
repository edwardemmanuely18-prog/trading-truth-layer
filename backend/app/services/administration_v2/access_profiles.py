"""Roles & Permissions V2 profile governance.

Profiles are immutable versioned baselines for the nine domain access levels.
They are not direct authorization grants. Elevated permissions remain
member-assignment grants and are deliberately excluded from profile versions.
The service does not modify IEAN, audit_events, RLS or database privileges.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from secrets import token_hex
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.models.user import User
from app.models.workspace_access_profile import WorkspaceAccessProfile
from app.models.workspace_access_profile_version import WorkspaceAccessProfileVersion
from app.models.workspace_access_profile_domain_grant import WorkspaceAccessProfileDomainGrant
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.models.workspace_access_scope_assignment import WorkspaceAccessScopeAssignment
from app.models.workspace_membership import WorkspaceMembership
from app.models.workspace_invite import WorkspaceInvite
from app.services.administration_v2.access_catalog import (
    ACCESS_LEVELS,
    DOMAIN_KEYS,
    ELEVATED_PERMISSION_ACTIONS,
    TTL_DOMAINS,
    WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS,
    WORKSPACE_OWNER_BASELINE_CODE,
    WORKSPACE_OWNER_BASELINE_CODE_V1,
    WORKSPACE_OWNER_V1_DOMAIN_ACCESS,
    require_access_level,
    require_domain,
    require_elevated_action,
)
from app.services.administration_v2.membership_lifecycle import (
    active_assignment_override_domains,
    ensure_membership_active,
    normalize_scopes,
    retire_assignment,
)


# The eight active system profiles are starting templates, not role-to-capability
# mappings. A workspace administrator reviews the domain matrix and scope
# before assigning a published version to a member.
SYSTEM_ACCESS_PROFILE_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "profile_code": "workspace_owner",
        "name": "Workspace Owner",
        "description": "Full workspace-owner Operating authority across all nine TTL domains. Purchased-plan entitlements, resource scope, canonical domain controls and mandatory workflow/security governance remain independently enforced; Operating does not itself grant elevated actions.",
        "domain_access": dict(WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS),
    },
    {
        "profile_code": "workspace_administrator",
        "name": "Workspace Administrator",
        "description": "Delegated workspace administration baseline. Does not confer ownership, verification authority or unrestricted domain access.",
        "domain_access": {
            "dashboard": "read_only",
            "evidence_acquisition": "no_access",
            "evidence_registry": "no_access",
            "claim_operations": "no_access",
            "market_environment": "no_access",
            "trust_intelligence": "no_access",
            "iis": "no_access",
            "public_trust_layer": "no_access",
            "administration": "operating",
        },
    },
    {
        "profile_code": "domain_operator",
        "name": "Domain Operator",
        "description": "Illustrative fund-operations baseline. Operating access is limited to acquisition, evidence metadata and claim preparation; no elevated actions are included.",
        "domain_access": {
            "dashboard": "read_only",
            "evidence_acquisition": "operating",
            "evidence_registry": "operating",
            "claim_operations": "operating",
            "market_environment": "read_only",
            "trust_intelligence": "read_only",
            "iis": "read_only",
            "public_trust_layer": "no_access",
            "administration": "no_access",
        },
    },
    {
        "profile_code": "reviewer",
        "name": "Reviewer",
        "description": "Independent examination baseline. Reviewer examines assigned records, evidence, lineage and control exceptions, and returns findings to the source-owning operator. The profile is read-only and does not confer decision-writing, Approve, Publish or Lock authority.",
        "domain_access": {
            "dashboard": "read_only",
            "evidence_acquisition": "no_access",
            "evidence_registry": "read_only",
            "claim_operations": "read_only",
            "market_environment": "no_access",
            "trust_intelligence": "read_only",
            "iis": "read_only",
            "public_trust_layer": "read_only",
            "administration": "no_access",
        },
    },
    {
        "profile_code": "approver",
        "name": "Approver",
        "description": "Formal decision-readiness baseline. Approver examines completed review packages and applicable workflow conditions before making a separately authorized institutional decision. The profile is read-only; Approve, Publish and Lock require separate effective, domain-specific elevated grants and workflow controls.",
        "domain_access": {
            "dashboard": "read_only",
            "evidence_acquisition": "no_access",
            "evidence_registry": "read_only",
            "claim_operations": "read_only",
            "market_environment": "no_access",
            "trust_intelligence": "read_only",
            "iis": "read_only",
            "public_trust_layer": "read_only",
            "administration": "no_access",
        },
    },
    {
        "profile_code": "auditor",
        "name": "Auditor",
        "description": "Read-only inspection baseline across TTL domains. No operational modification or privilege administration is included.",
        "domain_access": {domain: "read_only" for domain in DOMAIN_KEYS},
    },
    {
        "profile_code": "billing_administrator",
        "name": "Billing Administrator",
        "description": "Conservative billing-administration baseline. Administration is Read-only because billing-specific sub-capabilities are governed separately; no trading, evidence or investigation access is included.",
        "domain_access": {
            "dashboard": "read_only",
            "evidence_acquisition": "no_access",
            "evidence_registry": "no_access",
            "claim_operations": "no_access",
            "market_environment": "no_access",
            "trust_intelligence": "no_access",
            "iis": "no_access",
            "public_trust_layer": "no_access",
            "administration": "read_only",
        },
    },
    {
        "profile_code": "read_only_viewer",
        "name": "Read-only Viewer",
        "description": "Workspace-wide read-only starting point. Resource-level and confidentiality restrictions continue to apply; no create, edit, submit, approve, publish, lock, export or administer authority is implied.",
        "domain_access": {domain: "read_only" for domain in DOMAIN_KEYS},
    },
)


# Retired combined identity retained solely for historical lookup and assignment
# reconstruction. New profile assignments must use Reviewer or Approver.
LEGACY_SYSTEM_ACCESS_PROFILE_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "profile_code": "reviewer_approver",
        "name": "Reviewer / Approver",
        "description": "Legacy combined review-visibility baseline. Archived for new assignments after the Reviewer and Approver profiles were separated. Existing published versions and member assignments are retained for historical reconstruction.",
        "domain_access": {
            "dashboard": "read_only",
            "evidence_acquisition": "no_access",
            "evidence_registry": "read_only",
            "claim_operations": "read_only",
            "market_environment": "no_access",
            "trust_intelligence": "read_only",
            "iis": "read_only",
            "public_trust_layer": "read_only",
            "administration": "no_access",
        },
    },
)


# This action catalogue describes the permission vocabulary and domain-level
# operating semantics. It does not create Authorization V2 capabilities or
# imply that every action is available in every domain.
PERMISSION_ACTIONS: tuple[dict[str, str], ...] = (
    {"key": "view", "label": "View", "class": "base", "description": "Inspect an authorized record or page within assigned scope."},
    {"key": "create", "label": "Create", "class": "operating", "description": "Create a record where the domain workflow explicitly supports it."},
    {"key": "edit", "label": "Edit", "class": "operating", "description": "Modify eligible, non-canonical or otherwise editable fields."},
    {"key": "submit", "label": "Submit", "class": "operating", "description": "Submit an item for processing or review."},
    {"key": "review", "label": "Review", "class": "operating", "description": "Perform an assigned review and record its result."},
    {"key": "verify", "label": "Verify", "class": "elevated", "description": "Perform claim verification through the canonical Claim Operations workflow; requires its own separate Verify grant and applicable evidence review."},
    {"key": "approve", "label": "Approve", "class": "elevated", "description": "Authorize a specified domain workflow transition where the domain catalogue permits Approve; requires a separate grant and applicable independent review."},
    {"key": "publish", "label": "Publish", "class": "elevated", "description": "Release an approved output; disclosure and recipient policy still apply."},
    {"key": "lock", "label": "Lock", "class": "elevated", "description": "Finalize a supported canonical record state."},
    {"key": "export", "label": "Export", "class": "elevated", "description": "Extract permitted information subject to classification and export controls."},
    {"key": "administer", "label": "Administer", "class": "elevated", "description": "Manage specifically delegated domain configuration; not general workspace ownership."},
)

OPERATING_ACTIONS_BY_DOMAIN: dict[str, tuple[str, ...]] = {
    "dashboard": (),
    "evidence_acquisition": ("create", "edit", "submit"),
    "evidence_registry": ("create", "edit", "submit"),
    "claim_operations": ("create", "edit", "submit"),
    "market_environment": ("create", "edit", "submit"),
    "trust_intelligence": ("create", "edit", "submit", "review"),
    "iis": ("create", "edit", "submit", "review"),
    "public_trust_layer": ("create", "edit", "submit"),
    "administration": ("create", "edit"),
}

DOMAIN_BOUNDARIES: dict[str, str] = {
    "dashboard": "Workspace Owners receive the highest base-access level for dashboard routes. Dashboard data remains subject to its source domains, plan entitlements and resource scopes; this baseline does not create new dashboard features.",
    "evidence_acquisition": "Acquisition success is not evidence validity; provider credentials and source controls remain separate.",
    "evidence_registry": "Registration does not establish verification; immutable source history and canonical evidence integrity remain protected.",
    "claim_operations": "TVS and governed claim lifecycle rules determine verification and final states; Operating does not imply Approve or Lock.",
    "market_environment": "Operating cannot silently rewrite source observations or canonical market classifications.",
    "trust_intelligence": "Operating cannot directly override canonical scores, bands or assessment state.",
    "iis": "Investigation work remains case-scoped; material conclusions may require an independent reviewer.",
    "public_trust_layer": "Operating permits preparation of drafts only; publication and disclosure approval remain separate.",
    "administration": "Administration Operating is bounded by explicit delegated functions; IEAN external participant eligibility remains a separate relationship.",
}

ELEVATED_PERMISSION_RULES: dict[str, str] = {
    "verify": "Claim Operations verification requires a separately approved Verify grant plus claims.manage, active membership and applicable Claim Operations Operating access for the exact claim/workspace scope.",
    "approve": "Specific domain, action and scope; separation-of-duties and workflow policy apply.",
    "publish": "Public Trust Layer disclosure, approval, recipient and publication policy still apply.",
    "lock": "Only where the canonical domain supports the transition; canonical owners retain control.",
    "export": "Data classification, resource scope and export controls apply.",
    "administer": "Limited to the named domain configuration and authority delegated to the grantor.",
}

PROFILE_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{2,63}$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_profile_domain_access(items: Iterable[Any] | None) -> dict[str, str]:
    """Return a complete nine-domain map, default-denying omissions."""
    output = {domain: "no_access" for domain in DOMAIN_KEYS}
    seen: set[str] = set()
    for item in items or ():
        if isinstance(item, dict):
            domain_value = item.get("domain", item.get("domain_key", ""))
            level_value = item.get("access_level", "no_access")
        else:
            domain_value = getattr(item, "domain", getattr(item, "domain_key", ""))
            level_value = getattr(item, "access_level", "no_access")
        try:
            domain = require_domain(domain_value).value
            level = require_access_level(level_value).value
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if domain in seen:
            raise HTTPException(status_code=422, detail=f"Duplicate domain entry: {domain}.")
        seen.add(domain)
        output[domain] = level
    return output


def require_complete_profile_domain_matrix(items: Iterable[Any] | None) -> dict[str, str]:
    """Require one explicit base-access level for each of the nine domains."""
    supplied = list(items or ())
    access_map = normalize_profile_domain_access(supplied)
    supplied_domains = {
        require_domain(
            item.get("domain", item.get("domain_key", ""))
            if isinstance(item, dict)
            else getattr(item, "domain", getattr(item, "domain_key", ""))
        ).value
        for item in supplied
    }
    if len(supplied) != len(DOMAIN_KEYS) or supplied_domains != set(DOMAIN_KEYS):
        missing = sorted(set(DOMAIN_KEYS) - supplied_domains)
        raise HTTPException(
            status_code=422,
            detail=f"An access profile must specify exactly one permission for all nine domains; missing: {', '.join(missing) or 'none'}.",
        )
    return access_map


def profile_content_hash(domain_access: dict[str, str]) -> str:
    canonical = json.dumps(
        {key: domain_access[key] for key in sorted(DOMAIN_KEYS)},
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _owner_profile_baseline_code(
    profile: WorkspaceAccessProfile,
    profile_grants: list[WorkspaceAccessProfileDomainGrant],
    override_domains: set[str],
    scope_items: list[dict[str, Any]],
    *,
    subject_role: str | None,
) -> str | None:
    """Mark only canonical, full-workspace system Workspace Owner assignments.

    A custom profile with a similar label is not an owner. Overrides or
    resource/domain-restricted scopes are rejected for the canonical system
    owner profile so that the explicit owner marker can never overstate the
    actual assignment. The published V1 matrix is recognized only for legacy
    compatibility; new system profile versions use the V2 all-Operating map.
    """
    if (
        str(getattr(profile, "profile_type", "") or "").strip().lower() != "system"
        or str(getattr(profile, "profile_code", "") or "").strip().lower() != "workspace_owner"
    ):
        return None

    if str(subject_role or "").strip().lower() != "owner":
        raise HTTPException(
            status_code=409,
            detail="The canonical Workspace Owner profile can only be assigned to a designated workspace owner, not a regular member or invite.",
        )

    if override_domains:
        raise HTTPException(
            status_code=422,
            detail="The canonical Workspace Owner profile cannot be assigned with domain overrides. Use a delegated profile instead.",
        )
    if not scope_items or any(
        item.get("scope_kind") != "workspace" or item.get("domain") is not None
        for item in scope_items
    ):
        raise HTTPException(
            status_code=422,
            detail="The canonical Workspace Owner profile requires workspace-wide scope across all domains.",
        )

    access_map = {item.domain_key: item.access_level for item in profile_grants}
    if access_map == WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS:
        return WORKSPACE_OWNER_BASELINE_CODE
    if access_map == WORKSPACE_OWNER_V1_DOMAIN_ACCESS:
        return WORKSPACE_OWNER_BASELINE_CODE_V1
    raise HTTPException(
        status_code=409,
        detail="The system Workspace Owner profile version does not match a supported canonical owner baseline.",
    )


def permission_architecture() -> dict[str, Any]:
    domains = []
    for definition in TTL_DOMAINS:
        domains.append({
            "key": definition.key.value,
            "label": definition.label,
            "description": definition.description,
            "base_levels": [
                {"key": "no_access", "label": "No Access", "meaning": "No protected functionality or records; no navigation, search, count or export leakage."},
                {"key": "read_only", "label": "Read-only", "meaning": "Inspect permitted records within explicit scope; no create, edit, submit, approve, publish or administer."},
                {"key": "operating", "label": "Operating", "meaning": "Execute the domain's defined operational actions within assigned scope; no implicit elevated authority."},
            ],
            "operating_actions": list(OPERATING_ACTIONS_BY_DOMAIN[definition.key.value]),
            "boundary": DOMAIN_BOUNDARIES[definition.key.value],
        })
    return {
        "domains": domains,
        "actions": list(PERMISSION_ACTIONS),
        "elevated_permissions": [
            {"key": key, "label": key.replace("_", " ").title(), "description": ELEVATED_PERMISSION_RULES[key]}
            for key in ELEVATED_PERMISSION_ACTIONS
        ],
        "principles": [
            "Deny by default; omitted domains/actions are not granted.",
            "A profile is a reusable base-access template, not an authorization decision.",
            "Workspace Owner Operating access is still bounded by subscribed-plan entitlements, quotas, resource scope and mandatory workflow/security governance.",
            "Commercial feature availability is enforced independently by Entitlements V2 and is never bypassed by workspace ownership.",
            "Profile versions are immutable; publishing a new version never silently updates existing assignments.",
            "New assignments use complete nine-domain profile matrices; legacy live override grants remain visible for explicit reconciliation and are never silently removed.",
            "Elevated permissions are separate from base access and are not embedded in profile versions.",
            "Workspace ownership cannot override canonical domain integrity, TVS, Registry, IIS, Trust Intelligence, PTL or mandatory review controls.",
            "IEAN external participant identity and eligibility remain separate from internal workspace membership.",
        ],
    }


def _version_rows(db: Session, profile_ids: list[int]) -> list[WorkspaceAccessProfileVersion]:
    if not profile_ids:
        return []
    return (
        db.query(WorkspaceAccessProfileVersion)
        .filter(WorkspaceAccessProfileVersion.profile_id.in_(profile_ids))
        .order_by(WorkspaceAccessProfileVersion.profile_id.asc(), WorkspaceAccessProfileVersion.version_number.desc())
        .all()
    )


def _serialize_version(
    version: WorkspaceAccessProfileVersion,
    grants: list[WorkspaceAccessProfileDomainGrant],
) -> dict[str, Any]:
    domain_access = {domain: "no_access" for domain in DOMAIN_KEYS}
    for grant in grants:
        domain_access[grant.domain_key] = grant.access_level
    return {
        "id": int(version.id),
        "version_key": version.version_key,
        "version_number": int(version.version_number),
        "status": version.status,
        "change_reason": version.change_reason,
        "content_hash": version.content_hash,
        "created_by_user_id": version.created_by_user_id,
        "approved_by_user_id": version.approved_by_user_id,
        "created_at": version.created_at.isoformat() if version.created_at else None,
        "published_at": version.published_at.isoformat() if version.published_at else None,
        "published_by_user_id": version.published_by_user_id,
        "retired_at": version.retired_at.isoformat() if version.retired_at else None,
        "retired_by_user_id": version.retired_by_user_id,
        "retired_reason": version.retired_reason,
        "domain_access": domain_access,
        "domain_grant_count": len(grants),
    }


def list_access_profiles(db: Session, workspace_id: int) -> list[dict[str, Any]]:
    profiles = (
        db.query(WorkspaceAccessProfile)
        .filter(
            or_(
                WorkspaceAccessProfile.profile_type == "system",
                and_(WorkspaceAccessProfile.profile_type == "custom", WorkspaceAccessProfile.workspace_id == workspace_id),
            )
        )
        .order_by(WorkspaceAccessProfile.profile_type.asc(), WorkspaceAccessProfile.name.asc())
        .all()
    )
    ids = [int(row.id) for row in profiles]
    versions = _version_rows(db, ids)
    version_ids = [int(row.id) for row in versions]
    grants = (
        db.query(WorkspaceAccessProfileDomainGrant)
        .filter(WorkspaceAccessProfileDomainGrant.profile_version_id.in_(version_ids))
        .all()
        if version_ids else []
    )
    grants_by_version: dict[int, list[WorkspaceAccessProfileDomainGrant]] = {}
    for grant in grants:
        grants_by_version.setdefault(int(grant.profile_version_id), []).append(grant)
    versions_by_profile: dict[int, list[dict[str, Any]]] = {}
    for version in versions:
        versions_by_profile.setdefault(int(version.profile_id), []).append(
            _serialize_version(version, grants_by_version.get(int(version.id), []))
        )

    result = []
    for profile in profiles:
        profile_versions = versions_by_profile.get(int(profile.id), [])
        latest = profile_versions[0] if profile_versions else None
        result.append({
            "id": int(profile.id),
            "profile_key": profile.profile_key,
            "workspace_id": profile.workspace_id,
            "profile_type": profile.profile_type,
            "profile_code": profile.profile_code,
            "name": profile.name,
            "description": profile.description,
            "status": profile.status,
            "created_by_user_id": profile.created_by_user_id,
            "created_at": profile.created_at.isoformat() if profile.created_at else None,
            "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
            "archived_at": profile.archived_at.isoformat() if profile.archived_at else None,
            "archived_by_user_id": profile.archived_by_user_id,
            "archive_reason": profile.archive_reason,
            "latest_version": latest,
            "versions": profile_versions,
        })
    return result


def get_access_profile(db: Session, workspace_id: int, profile_id: int) -> dict[str, Any]:
    row = db.query(WorkspaceAccessProfile).filter(
        WorkspaceAccessProfile.id == profile_id,
        or_(
            WorkspaceAccessProfile.profile_type == "system",
            and_(WorkspaceAccessProfile.profile_type == "custom", WorkspaceAccessProfile.workspace_id == workspace_id),
        ),
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Access profile not found.")
    match = next((item for item in list_access_profiles(db, workspace_id) if item["id"] == int(row.id)), None)
    if match is None:
        raise HTTPException(status_code=404, detail="Access profile not found.")
    return match


def _insert_version(
    db: Session,
    *,
    profile: WorkspaceAccessProfile,
    version_number: int,
    actor_user_id: int,
    change_reason: str,
    domain_access: dict[str, str],
) -> WorkspaceAccessProfileVersion:
    version = WorkspaceAccessProfileVersion(
        version_key=token_hex(24),
        profile_id=profile.id,
        version_number=version_number,
        status="draft",
        change_reason=change_reason.strip(),
        content_hash=profile_content_hash(domain_access),
        created_by_user_id=actor_user_id,
    )
    db.add(version)
    db.flush()
    for domain in DOMAIN_KEYS:
        db.add(WorkspaceAccessProfileDomainGrant(
            profile_version_id=version.id,
            domain_key=domain,
            access_level=domain_access[domain],
        ))
    db.flush()
    return version


def create_custom_profile(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    profile_code: str,
    name: str,
    description: str | None,
    change_reason: str,
    domain_access: Iterable[Any] | None,
) -> WorkspaceAccessProfile:
    code = str(profile_code or "").strip().lower()
    display_name = str(name or "").strip()
    reason = str(change_reason or "").strip()
    if not PROFILE_CODE_PATTERN.fullmatch(code):
        raise HTTPException(status_code=422, detail="Profile code must be 3-64 lowercase letters, numbers, hyphens or underscores and begin with a letter.")
    if len(display_name) < 3:
        raise HTTPException(status_code=422, detail="Profile name must contain at least 3 characters.")
    if len(reason) < 10:
        raise HTTPException(status_code=422, detail="A profile change reason of at least 10 characters is required.")
    access_map = require_complete_profile_domain_matrix(domain_access)
    exists = db.query(WorkspaceAccessProfile).filter(
        WorkspaceAccessProfile.profile_type == "custom",
        WorkspaceAccessProfile.workspace_id == workspace_id,
        WorkspaceAccessProfile.profile_code == code,
    ).first()
    if exists is not None:
        raise HTTPException(status_code=409, detail="A custom access profile with this code already exists in the workspace.")

    profile = WorkspaceAccessProfile(
        profile_key=token_hex(24),
        workspace_id=workspace_id,
        profile_type="custom",
        profile_code=code,
        name=display_name,
        description=(description.strip() if description and description.strip() else None),
        status="active",
        created_by_user_id=actor_user_id,
    )
    db.add(profile)
    db.flush()
    _insert_version(
        db,
        profile=profile,
        version_number=1,
        actor_user_id=actor_user_id,
        change_reason=reason,
        domain_access=access_map,
    )
    return profile


def create_profile_version(
    db: Session,
    *,
    workspace_id: int,
    profile_id: int,
    actor_user_id: int,
    change_reason: str,
    domain_access: Iterable[Any] | None,
) -> WorkspaceAccessProfileVersion:
    profile = db.query(WorkspaceAccessProfile).filter(
        WorkspaceAccessProfile.id == profile_id,
        WorkspaceAccessProfile.profile_type == "custom",
        WorkspaceAccessProfile.workspace_id == workspace_id,
        WorkspaceAccessProfile.status == "active",
    ).with_for_update().first()
    if profile is None:
        raise HTTPException(status_code=404, detail="Active custom access profile not found.")
    reason = str(change_reason or "").strip()
    if len(reason) < 10:
        raise HTTPException(status_code=422, detail="A profile version change reason of at least 10 characters is required.")
    access_map = require_complete_profile_domain_matrix(domain_access)
    versions = db.query(WorkspaceAccessProfileVersion).filter(
        WorkspaceAccessProfileVersion.profile_id == profile.id
    ).all()
    next_number = max((int(item.version_number) for item in versions), default=0) + 1
    return _insert_version(
        db,
        profile=profile,
        version_number=next_number,
        actor_user_id=actor_user_id,
        change_reason=reason,
        domain_access=access_map,
    )


def publish_profile_version(
    db: Session,
    *,
    workspace_id: int,
    profile_id: int,
    version_id: int,
    actor_user_id: int,
) -> WorkspaceAccessProfileVersion:
    profile = db.query(WorkspaceAccessProfile).filter(
        WorkspaceAccessProfile.id == profile_id,
        WorkspaceAccessProfile.profile_type == "custom",
        WorkspaceAccessProfile.workspace_id == workspace_id,
        WorkspaceAccessProfile.status == "active",
    ).first()
    if profile is None:
        raise HTTPException(status_code=404, detail="Active custom access profile not found.")
    version = db.query(WorkspaceAccessProfileVersion).filter(
        WorkspaceAccessProfileVersion.id == version_id,
        WorkspaceAccessProfileVersion.profile_id == profile.id,
    ).with_for_update().first()
    if version is None:
        raise HTTPException(status_code=404, detail="Access profile version not found.")
    if version.status != "draft":
        raise HTTPException(status_code=409, detail="Only a draft profile version can be published.")
    grant_count = db.query(WorkspaceAccessProfileDomainGrant).filter(
        WorkspaceAccessProfileDomainGrant.profile_version_id == version.id
    ).count()
    if grant_count != len(DOMAIN_KEYS):
        raise HTTPException(status_code=409, detail="Profile version is incomplete; all nine domain levels are required.")
    version.status = "published"
    version.published_at = _now()
    version.published_by_user_id = actor_user_id
    db.flush()
    return version


def retire_profile_version(
    db: Session,
    *,
    workspace_id: int,
    profile_id: int,
    version_id: int,
    actor_user_id: int,
    reason: str,
) -> WorkspaceAccessProfileVersion:
    profile = db.query(WorkspaceAccessProfile).filter(
        WorkspaceAccessProfile.id == profile_id,
        WorkspaceAccessProfile.profile_type == "custom",
        WorkspaceAccessProfile.workspace_id == workspace_id,
    ).first()
    if profile is None:
        raise HTTPException(status_code=404, detail="Custom access profile not found.")
    version = db.query(WorkspaceAccessProfileVersion).filter(
        WorkspaceAccessProfileVersion.id == version_id,
        WorkspaceAccessProfileVersion.profile_id == profile.id,
    ).with_for_update().first()
    if version is None:
        raise HTTPException(status_code=404, detail="Access profile version not found.")
    if version.status != "published":
        raise HTTPException(status_code=409, detail="Only a published profile version can be retired.")
    reason_text = str(reason or "").strip()
    if len(reason_text) < 10:
        raise HTTPException(status_code=422, detail="A retirement reason of at least 10 characters is required.")
    version.status = "retired"
    version.retired_at = _now()
    version.retired_by_user_id = actor_user_id
    version.retired_reason = reason_text
    db.flush()
    return version


def archive_custom_profile(
    db: Session,
    *,
    workspace_id: int,
    profile_id: int,
    actor_user_id: int,
    reason: str,
) -> WorkspaceAccessProfile:
    profile = db.query(WorkspaceAccessProfile).filter(
        WorkspaceAccessProfile.id == profile_id,
        WorkspaceAccessProfile.profile_type == "custom",
        WorkspaceAccessProfile.workspace_id == workspace_id,
    ).with_for_update().first()
    if profile is None:
        raise HTTPException(status_code=404, detail="Custom access profile not found.")
    if profile.status == "archived":
        return profile
    reason_text = str(reason or "").strip()
    if len(reason_text) < 10:
        raise HTTPException(status_code=422, detail="An archive reason of at least 10 characters is required.")
    profile.status = "archived"
    profile.archived_at = _now()
    profile.archived_by_user_id = actor_user_id
    profile.archive_reason = reason_text
    db.flush()
    return profile


def assign_profile_to_member(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    profile_version_id: int,
    actor_user_id: int,
    reason: str,
    overrides: Iterable[Any] | None = None,
    scopes: Iterable[Any] | None = None,
) -> WorkspaceMemberAccessAssignment:
    """Apply a published profile snapshot; no elevated permission is inherited."""
    reason_text = str(reason or "").strip()
    if len(reason_text) < 10:
        raise HTTPException(status_code=422, detail="A profile-assignment reason of at least 10 characters is required.")
    membership = db.query(WorkspaceMembership).filter(
        WorkspaceMembership.workspace_id == workspace_id,
        WorkspaceMembership.user_id == user_id,
    ).with_for_update().first()
    if membership is None:
        raise HTTPException(status_code=404, detail="Workspace member not found.")
    ensure_membership_active(membership)

    row = (
        db.query(WorkspaceAccessProfileVersion, WorkspaceAccessProfile)
        .join(WorkspaceAccessProfile, WorkspaceAccessProfile.id == WorkspaceAccessProfileVersion.profile_id)
        .filter(
            WorkspaceAccessProfileVersion.id == profile_version_id,
            WorkspaceAccessProfileVersion.status == "published",
            WorkspaceAccessProfile.status == "active",
            or_(
                WorkspaceAccessProfile.profile_type == "system",
                and_(WorkspaceAccessProfile.profile_type == "custom", WorkspaceAccessProfile.workspace_id == workspace_id),
            ),
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Published access profile version not found.")
    version, _profile = row

    profile_grants = db.query(WorkspaceAccessProfileDomainGrant).filter(
        WorkspaceAccessProfileDomainGrant.profile_version_id == version.id
    ).all()
    if len(profile_grants) != len(DOMAIN_KEYS) or {item.domain_key for item in profile_grants} != set(DOMAIN_KEYS):
        raise HTTPException(status_code=409, detail="Published profile version does not contain a complete domain matrix.")

    override_items = list(overrides or ())
    if override_items:
        raise HTTPException(
            status_code=422,
            detail="Member-specific access overrides are disabled. Reconcile existing grants, then assign a complete access profile.",
        )
    override_domains: set[str] = set()

    scope_items = normalize_scopes(scopes)
    if not scopes:
        scope_items = [{
            "scope_kind": "workspace", "resource_kind": None,
            "resource_id": None, "domain": None,
            "effective_at": None, "expires_at": None,
        }]
    owner_baseline_code = _owner_profile_baseline_code(
        _profile, profile_grants, override_domains, scope_items,
        subject_role=getattr(membership, "role", None),
    )

    active_previous = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
            WorkspaceMemberAccessAssignment.membership_id == membership.id,
            WorkspaceMemberAccessAssignment.status == "active",
        )
        .with_for_update()
        .first()
    )
    prior_versions = db.query(WorkspaceMemberAccessAssignment).filter(
        WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
        WorkspaceMemberAccessAssignment.membership_id == membership.id,
    ).all()
    next_number = max((int(item.assignment_version) for item in prior_versions), default=0) + 1
    if active_previous is not None:
        live_override_domains = active_assignment_override_domains(db, active_previous)
        if live_override_domains:
            raise HTTPException(
                status_code=409,
                detail=(
                    "This member has active legacy override grants that must be reconciled before the assignment can be replaced. "
                    f"Affected domains: {', '.join(live_override_domains)}. "
                    "The existing assignment and grants have been preserved."
                ),
            )
        live_elevated_count = db.query(WorkspaceElevatedPermissionGrant.id).filter(
            WorkspaceElevatedPermissionGrant.assignment_id == active_previous.id,
            WorkspaceElevatedPermissionGrant.status.in_(["pending_approval", "active", "suspended"]),
        ).count()
        if live_elevated_count:
            raise HTTPException(
                status_code=409,
                detail=(
                    "This member has pending or live elevated permission grants that must be reconciled before the profile can be replaced. "
                    "The existing assignment and grants have been preserved."
                ),
            )
        retire_assignment(db, active_previous, reason="Superseded by a new published access-profile assignment.")

    assignment = WorkspaceMemberAccessAssignment(
        assignment_key=token_hex(24),
        workspace_id=workspace_id,
        membership_id=membership.id,
        invitation_id=None,
        profile_version_id=version.id,
        assignment_version=next_number,
        baseline_code=owner_baseline_code,
        assignment_source="profile",
        status="active",
        starts_at=_now(),
        created_by_user_id=actor_user_id,
        reason=reason_text,
    )
    db.add(assignment)
    db.flush()

    grant_by_domain = {item.domain_key: item for item in profile_grants}
    for domain in DOMAIN_KEYS:
        selected_scopes = [item for item in scope_items if item["domain"] in (None, domain)]
        # When explicit domain-restricted scopes are supplied, an omitted
        # domain receives no resource grant rather than silently widening to
        # workspace scope.
        if not selected_scopes:
            continue
        level = grant_by_domain[domain].access_level
        for scope in selected_scopes:
            scope_row = WorkspaceAccessScopeAssignment(
                scope_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=workspace_id,
                scope_kind=scope["scope_kind"],
                resource_kind=scope["resource_kind"],
                resource_id=scope["resource_id"],
                domain_key=domain,
                effective_at=scope["effective_at"],
                expires_at=scope["expires_at"],
            )
            db.add(scope_row)
            db.flush()
            db.add(WorkspaceDomainAccessGrant(
                grant_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=workspace_id,
                domain_key=domain,
                access_level=level,
                grant_source="profile",
                profile_domain_grant_id=grant_by_domain[domain].id,
                scope_assignment_id=scope_row.id,
                status="active",
                reason=reason_text,
                issued_by_user_id=actor_user_id,
                expires_at=scope.get("expires_at"),
            ))

    membership.membership_version = max(1, int(membership.membership_version or 1)) + 1
    membership.updated_by_user_id = actor_user_id
    db.flush()
    return assignment



def create_invitation_profile_assignment(
    db: Session,
    *,
    workspace_id: int,
    invitation_id: int,
    profile_version_id: int,
    actor_user_id: int,
    overrides: Iterable[Any] | None = None,
    scopes: Iterable[Any] | None = None,
    elevated_permissions: Iterable[Any] | None = None,
    reason: str | None = None,
) -> WorkspaceMemberAccessAssignment:
    """Attach a published profile snapshot to a pending invitation.

    The assignment remains proposed until the authenticated invite-acceptance
    path confirms the token and promotes it to an active member assignment.
    Elevated requests are copied only as pending_approval requests.
    """
    invite = (
        db.query(WorkspaceInvite)
        .filter(
            WorkspaceInvite.id == invitation_id,
            WorkspaceInvite.workspace_id == workspace_id,
        )
        .with_for_update()
        .first()
    )
    if invite is None:
        raise HTTPException(status_code=404, detail="Invitation record not found.")
    if invite.status != "pending":
        raise HTTPException(status_code=409, detail="Only a pending invitation can receive a proposed access profile.")

    row = (
        db.query(WorkspaceAccessProfileVersion, WorkspaceAccessProfile)
        .join(WorkspaceAccessProfile, WorkspaceAccessProfile.id == WorkspaceAccessProfileVersion.profile_id)
        .filter(
            WorkspaceAccessProfileVersion.id == profile_version_id,
            WorkspaceAccessProfileVersion.status == "published",
            WorkspaceAccessProfile.status == "active",
            or_(
                WorkspaceAccessProfile.profile_type == "system",
                and_(WorkspaceAccessProfile.profile_type == "custom", WorkspaceAccessProfile.workspace_id == workspace_id),
            ),
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Published access profile version not found for this workspace.")
    version, _profile = row

    profile_grants = (
        db.query(WorkspaceAccessProfileDomainGrant)
        .filter(WorkspaceAccessProfileDomainGrant.profile_version_id == version.id)
        .all()
    )
    if len(profile_grants) != len(DOMAIN_KEYS) or {grant.domain_key for grant in profile_grants} != set(DOMAIN_KEYS):
        raise HTTPException(status_code=409, detail="Published profile version does not contain a complete nine-domain matrix.")

    override_items = list(overrides or ())
    if override_items:
        raise HTTPException(
            status_code=422,
            detail="Member-specific access overrides are disabled. Choose a complete access profile without overrides.",
        )
    override_domains: set[str] = set()

    scope_items = normalize_scopes(list(scopes or ()))
    owner_baseline_code = _owner_profile_baseline_code(
        _profile, profile_grants, override_domains, scope_items,
        subject_role=getattr(invite, "role", None),
    )

    prior_assignments = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(WorkspaceMemberAccessAssignment.invitation_id == invitation_id)
        .all()
    )
    next_version = max((int(item.assignment_version) for item in prior_assignments), default=0) + 1
    assignment = WorkspaceMemberAccessAssignment(
        assignment_key=token_hex(24),
        workspace_id=workspace_id,
        membership_id=None,
        invitation_id=invitation_id,
        profile_version_id=version.id,
        assignment_version=next_version,
        baseline_code=owner_baseline_code,
        assignment_source="profile",
        status="proposed",
        starts_at=None,
        created_by_user_id=actor_user_id,
        reason=(str(reason or "").strip() or "Proposed published access profile; activation requires authenticated invitation acceptance."),
    )
    db.add(assignment)
    db.flush()

    grant_by_domain = {grant.domain_key: grant for grant in profile_grants}
    scope_rows: dict[str, list[WorkspaceAccessScopeAssignment]] = {domain: [] for domain in DOMAIN_KEYS}
    for domain in DOMAIN_KEYS:
        selected_scopes = [scope for scope in scope_items if scope["domain"] in (None, domain)]
        if not selected_scopes:
            continue
        level = grant_by_domain[domain].access_level
        for scope in selected_scopes:
            scope_row = WorkspaceAccessScopeAssignment(
                scope_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=workspace_id,
                scope_kind=scope["scope_kind"],
                resource_kind=scope["resource_kind"],
                resource_id=scope["resource_id"],
                domain_key=domain,
                effective_at=scope["effective_at"],
                expires_at=scope["expires_at"],
            )
            db.add(scope_row)
            db.flush()
            scope_rows[domain].append(scope_row)
            db.add(WorkspaceDomainAccessGrant(
                grant_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=workspace_id,
                domain_key=domain,
                access_level=level,
                grant_source="profile",
                profile_domain_grant_id=grant_by_domain[domain].id,
                scope_assignment_id=scope_row.id,
                status="active",
                reason=assignment.reason,
                issued_by_user_id=actor_user_id,
                expires_at=scope.get("expires_at"),
            ))

    for item in elevated_permissions or ():
        raw_domain = item.get("domain", "") if isinstance(item, dict) else getattr(item, "domain", "")
        raw_action = item.get("action", "") if isinstance(item, dict) else getattr(item, "action", "")
        try:
            domain = require_domain(raw_domain).value
            action = require_elevated_action(raw_action).value
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        raw_reason = item.get("reason") if isinstance(item, dict) else getattr(item, "reason", None)
        elevated_reason = str(raw_reason or "").strip()
        if len(elevated_reason) < 10:
            raise HTTPException(status_code=422, detail="Elevated permission requests require a reason of at least 10 characters.")
        raw_scope = item.get("scope") if isinstance(item, dict) else getattr(item, "scope", None)
        if raw_scope is None:
            raw_scope = {"scope_kind": "workspace"}
        elevated_scope = normalize_scopes([raw_scope])[0]
        elevated_scope["domain"] = domain
        scope_row = next((candidate for candidate in scope_rows[domain]
            if candidate.scope_kind == elevated_scope["scope_kind"]
            and candidate.resource_kind == elevated_scope["resource_kind"]
            and candidate.resource_id == elevated_scope["resource_id"]), None)
        if scope_row is None:
            scope_row = WorkspaceAccessScopeAssignment(
                scope_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=workspace_id,
                scope_kind=elevated_scope["scope_kind"],
                resource_kind=elevated_scope["resource_kind"],
                resource_id=elevated_scope["resource_id"],
                domain_key=domain,
                effective_at=elevated_scope["effective_at"],
                expires_at=elevated_scope["expires_at"],
            )
            db.add(scope_row)
            db.flush()
        expires_at = item.get("expires_at") if isinstance(item, dict) else getattr(item, "expires_at", None)
        db.add(WorkspaceElevatedPermissionGrant(
            grant_key=token_hex(24),
            assignment_id=assignment.id,
            workspace_id=workspace_id,
            domain_key=domain,
            action_key=action,
            scope_assignment_id=scope_row.id,
            status="pending_approval",
            requested_by_user_id=actor_user_id,
            reason=elevated_reason,
            expires_at=expires_at,
        ))

    db.flush()
    return assignment

def list_member_access_assignments(db: Session, workspace_id: int) -> list[dict[str, Any]]:
    """Return each workspace member's current assignment and retained versions."""
    members = (
        db.query(WorkspaceMembership, User)
        .join(User, User.id == WorkspaceMembership.user_id)
        .filter(WorkspaceMembership.workspace_id == workspace_id)
        .order_by(WorkspaceMembership.id.asc())
        .all()
    )
    assignments = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
            WorkspaceMemberAccessAssignment.membership_id.is_not(None),
        )
        .order_by(
            WorkspaceMemberAccessAssignment.membership_id.asc(),
            WorkspaceMemberAccessAssignment.assignment_version.desc(),
            WorkspaceMemberAccessAssignment.id.desc(),
        )
        .all()
    )
    by_membership: dict[int, list[WorkspaceMemberAccessAssignment]] = {}
    for assignment in assignments:
        by_membership.setdefault(int(assignment.membership_id), []).append(assignment)

    assignment_ids = [int(item.id) for item in assignments]
    domain_rows = db.query(WorkspaceDomainAccessGrant).filter(
        WorkspaceDomainAccessGrant.assignment_id.in_(assignment_ids)
    ).all() if assignment_ids else []
    elevated_rows = db.query(WorkspaceElevatedPermissionGrant).filter(
        WorkspaceElevatedPermissionGrant.assignment_id.in_(assignment_ids)
    ).all() if assignment_ids else []
    scope_ids = {int(row.scope_assignment_id) for row in domain_rows}
    scope_ids.update(int(row.scope_assignment_id) for row in elevated_rows)
    scope_rows = db.query(WorkspaceAccessScopeAssignment).filter(
        WorkspaceAccessScopeAssignment.id.in_(scope_ids)
    ).all() if scope_ids else []
    scopes = {int(item.id): item for item in scope_rows}

    version_ids = {int(item.profile_version_id) for item in assignments if item.profile_version_id is not None}
    version_lookup: dict[int, tuple[WorkspaceAccessProfileVersion, WorkspaceAccessProfile]] = {}
    if version_ids:
        version_rows = (
            db.query(WorkspaceAccessProfileVersion, WorkspaceAccessProfile)
            .join(WorkspaceAccessProfile, WorkspaceAccessProfile.id == WorkspaceAccessProfileVersion.profile_id)
            .filter(WorkspaceAccessProfileVersion.id.in_(version_ids))
            .all()
        )
        version_lookup = {int(v.id): (v, profile) for v, profile in version_rows}

    domains_by_assignment: dict[int, list[WorkspaceDomainAccessGrant]] = {}
    elevated_by_assignment: dict[int, list[WorkspaceElevatedPermissionGrant]] = {}
    for grant in domain_rows:
        domains_by_assignment.setdefault(int(grant.assignment_id), []).append(grant)
    for grant in elevated_rows:
        elevated_by_assignment.setdefault(int(grant.assignment_id), []).append(grant)

    def _profile_for(assignment: WorkspaceMemberAccessAssignment) -> dict[str, Any] | None:
        if assignment.profile_version_id is None:
            return None
        pair = version_lookup.get(int(assignment.profile_version_id))
        if pair is None:
            return None
        version, profile = pair
        return {
            "profile_id": int(profile.id),
            "profile_name": profile.name,
            "profile_code": profile.profile_code,
            "profile_type": profile.profile_type,
            "profile_version_id": int(version.id),
            "version_number": int(version.version_number),
            "version_status": version.status,
        }

    def _snapshot(assignment: WorkspaceMemberAccessAssignment) -> tuple[dict[str, str], list[dict[str, Any]], list[dict[str, Any]]]:
        domain_access = {domain: "no_access" for domain in DOMAIN_KEYS}
        domain_grants_out: list[dict[str, Any]] = []
        elevated_out: list[dict[str, Any]] = []
        for grant in domains_by_assignment.get(int(assignment.id), []):
            # Historical snapshots retain the assigned level even after the
            # grant is revoked; the current effective projection filters by status.
            domain_access[grant.domain_key] = grant.access_level
            domain_grants_out.append({
                "domain": grant.domain_key,
                "access_level": grant.access_level,
                "grant_source": grant.grant_source,
                "status": grant.status,
                "scope": _serialize_scope(scopes.get(int(grant.scope_assignment_id))),
            })
        for grant in elevated_by_assignment.get(int(assignment.id), []):
            elevated_out.append({
                "id": int(grant.id),
                "domain": grant.domain_key,
                "action": grant.action_key,
                "status": grant.status,
                "reason": grant.reason,
                "requested_by_user_id": grant.requested_by_user_id,
                "approved_by_user_id": grant.approved_by_user_id,
                "granted_by_user_id": grant.granted_by_user_id,
                "decided_by_user_id": getattr(grant, "decided_by_user_id", None),
                "decided_at": grant.decided_at.isoformat() if getattr(grant, "decided_at", None) else None,
                "decision_reason": getattr(grant, "decision_reason", None),
                "revoked_at": grant.revoked_at.isoformat() if grant.revoked_at else None,
                "revocation_reason": grant.revocation_reason,
                "scope": _serialize_scope(scopes.get(int(grant.scope_assignment_id))),
                "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
            })
        return domain_access, domain_grants_out, elevated_out

    output = []
    for membership, user in members:
        member_assignments = by_membership.get(int(membership.id), [])
        current_assignment = member_assignments[0] if member_assignments else None
        history = []
        for historical_assignment in member_assignments:
            historical_access, historical_grants, historical_elevated = _snapshot(historical_assignment)
            history.append({
                "assignment_id": int(historical_assignment.id),
                "assignment_version": int(historical_assignment.assignment_version),
                "assignment_status": historical_assignment.status,
                "assignment_source": historical_assignment.assignment_source,
                "profile_version_id": int(historical_assignment.profile_version_id) if historical_assignment.profile_version_id else None,
                "profile": _profile_for(historical_assignment),
                "domain_access": historical_access,
                "domain_grants": historical_grants,
                "elevated_permissions": historical_elevated,
                "reason": historical_assignment.reason,
                "created_by_user_id": historical_assignment.created_by_user_id,
                "approved_by_user_id": historical_assignment.approved_by_user_id,
                "created_at": historical_assignment.created_at.isoformat() if historical_assignment.created_at else None,
                "starts_at": historical_assignment.starts_at.isoformat() if historical_assignment.starts_at else None,
                "expires_at": historical_assignment.expires_at.isoformat() if historical_assignment.expires_at else None,
            })

        profile_info = _profile_for(current_assignment) if current_assignment else None
        if current_assignment:
            domain_access, domain_grants_out, elevated_out = _snapshot(current_assignment)
        else:
            domain_access = {domain: "no_access" for domain in DOMAIN_KEYS}
            domain_grants_out = []
            elevated_out = []

        # The matrix is labelled effective/current, so revoked, suspended or
        # otherwise non-active member assignments must resolve to deny.
        now = _now()

        def _at_or_before(value: datetime | None) -> bool:
            if value is None:
                return True
            normalized = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
            return normalized <= now

        def _after(value: datetime | None) -> bool:
            if value is None:
                return True
            normalized = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
            return normalized > now

        assignment_time_valid = bool(
            current_assignment
            and _at_or_before(current_assignment.starts_at)
            and _after(current_assignment.expires_at)
        )
        if (membership.membership_status or "active") != "active" or not current_assignment or current_assignment.status != "active" or not assignment_time_valid:
            effective_domain_access = {domain: "no_access" for domain in DOMAIN_KEYS}
        else:
            effective_domain_access = {domain: "no_access" for domain in DOMAIN_KEYS}
            for grant in domains_by_assignment.get(int(current_assignment.id), []):
                scope = scopes.get(int(grant.scope_assignment_id))
                scope_time_valid = bool(scope and _at_or_before(scope.effective_at) and _after(scope.expires_at))
                grant_time_valid = _after(grant.expires_at)
                if grant.status == "active" and scope_time_valid and grant_time_valid:
                    effective_domain_access[grant.domain_key] = grant.access_level

        output.append({
            "workspace_id": int(workspace_id),
            "membership_id": int(membership.id),
            "user_id": int(user.id),
            "name": user.name,
            "email": user.email,
            "organizational_designation": membership.organizational_designation,
            "department": membership.department,
            "membership_status": membership.membership_status or "active",
            "assignment_id": int(current_assignment.id) if current_assignment else None,
            "assignment_version": int(current_assignment.assignment_version) if current_assignment else None,
            "assignment_status": current_assignment.status if current_assignment else None,
            "assignment_source": current_assignment.assignment_source if current_assignment else None,
            "profile_version_id": int(current_assignment.profile_version_id) if current_assignment and current_assignment.profile_version_id else None,
            "profile": profile_info,
            "domain_access": effective_domain_access,
            "domain_grants": domain_grants_out,
            "elevated_permissions": elevated_out,
            "reason": current_assignment.reason if current_assignment else None,
            "assignment_history": history,
        })
    return output

def _serialize_scope(scope: WorkspaceAccessScopeAssignment | None) -> dict[str, Any] | None:
    if scope is None:
        return None
    return {
        "scope_kind": scope.scope_kind,
        "resource_kind": scope.resource_kind,
        "resource_id": scope.resource_id,
        "domain": scope.domain_key,
        "effective_at": scope.effective_at.isoformat() if scope.effective_at else None,
        "expires_at": scope.expires_at.isoformat() if scope.expires_at else None,
    }
