"""Request contracts for Administration V2 member and invitation workflows."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


DomainKey = Literal[
    "dashboard",
    "evidence_acquisition",
    "evidence_registry",
    "claim_operations",
    "market_environment",
    "trust_intelligence",
    "iis",
    "public_trust_layer",
    "administration",
]
AccessLevel = Literal["no_access", "read_only", "operating"]
ScopeKind = Literal[
    "workspace",
    "institution",
    "fund",
    "strategy",
    "account",
    "claim",
    "investigation",
    "record",
]
ElevatedAction = Literal["approve", "publish", "lock", "export", "administer"]


class DomainAccessInput(BaseModel):
    domain: DomainKey
    access_level: AccessLevel = "no_access"


class AccessScopeInput(BaseModel):
    scope_kind: ScopeKind = "workspace"
    resource_kind: str | None = Field(default=None, max_length=48)
    resource_id: str | None = Field(default=None, max_length=128)
    domain: DomainKey | None = None
    effective_at: datetime | None = None
    expires_at: datetime | None = None


class ElevatedPermissionInput(BaseModel):
    domain: DomainKey
    action: ElevatedAction
    scope: AccessScopeInput = Field(default_factory=AccessScopeInput)
    reason: str = Field(min_length=10, max_length=2000)
    expires_at: datetime | None = None


class WorkspaceMemberElevatedPermissionRequest(BaseModel):
    """Administration request for one catalogued domain/action on an existing scope."""
    domain: DomainKey
    action: ElevatedAction
    scope_assignment_id: int = Field(gt=0)
    reason: str = Field(min_length=10, max_length=2000)
    expires_at: datetime | None = None


class WorkspaceMemberInviteV2(BaseModel):
    email: EmailStr
    # Retained as a non-authoritative compatibility field. New V2 invitations
    # always create the legacy membership classification "member".
    role: str = "member"
    full_name: str | None = Field(default=None, max_length=160)
    organizational_designation: str | None = Field(default=None, max_length=160)
    department: str | None = Field(default=None, max_length=120)
    membership_description: str | None = Field(default=None, max_length=2000)
    expires_in_days: int = Field(default=7, ge=1, le=30)
    # New V2 invitations require one published access profile.
    # Compatibility fields remain in the transport contract, but the route
    # rejects manual matrices and non-empty member-specific overrides.
    profile_version_id: int | None = Field(default=None, gt=0)
    profile_overrides: list[DomainAccessInput] = Field(default_factory=list)
    domain_access: list[DomainAccessInput] = Field(default_factory=list)
    scopes: list[AccessScopeInput] = Field(default_factory=list)
    elevated_permissions: list[ElevatedPermissionInput] = Field(default_factory=list)


class WorkspaceMemberIdentityUpdate(BaseModel):
    organizational_designation: str | None = Field(default=None, max_length=160)
    department: str | None = Field(default=None, max_length=120)
    membership_description: str | None = Field(default=None, max_length=2000)


class WorkspaceMemberLifecycleUpdate(BaseModel):
    membership_status: Literal["active", "suspended", "revoked"]
    reason: str | None = Field(default=None, max_length=2000)


class FounderAuthorityBootstrapInput(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)


class WorkspaceMemberAccessReplace(BaseModel):
    """Versioned member-specific base-access matrix replacement."""

    expected_assignment_id: int = Field(gt=0)
    expected_assignment_version: int = Field(gt=0)
    domain_access: list[DomainAccessInput] = Field(min_length=9, max_length=9)
    # Scope and elevated-grant changes are deliberately separate workflows.
    # The server preserves current scopes; callers cannot widen them here.
    scopes: list[AccessScopeInput] = Field(default_factory=list)
    elevated_permissions: list[ElevatedPermissionInput] = Field(default_factory=list)
    reason: str = Field(min_length=10, max_length=2000)
