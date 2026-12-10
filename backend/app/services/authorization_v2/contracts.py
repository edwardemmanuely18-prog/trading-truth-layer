from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Mapping, Sequence


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PrincipalKind(StrEnum):
    INTERNAL_USER = "internal_user"
    EXTERNAL_PARTICIPANT = "external_participant"
    API_CLIENT = "api_client"
    SYSTEM = "system"


class ResourceKind(StrEnum):
    WORKSPACE = "workspace"
    ADMINISTRATION = "administration"
    IEAN_PARTICIPANT = "iean_participant"
    IEAN_REQUEST = "iean_request"
    IEAN_INVITATION = "iean_invitation"
    IEAN_SUBMISSION = "iean_submission"
    API_OPERATION = "api_operation"


class ScopeKind(StrEnum):
    WORKSPACE = "workspace"
    CLAIM = "claim"
    CLAIM_VERSION = "claim_version"
    EVIDENCE_CLASS = "evidence_class"
    REQUEST = "request"
    SUBMISSION = "submission"
    # Administration V2 contextual scopes. These are generic, canonical
    # subject/resource boundaries; each caller must still validate ownership.
    INSTITUTION = "institution"
    FUND = "fund"
    STRATEGY = "strategy"
    ACCOUNT = "account"
    INVESTIGATION = "investigation"
    RECORD = "record"


class GrantStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"
    SUSPENDED = "suspended"


@dataclass(frozen=True, slots=True)
class PrincipalRef:
    kind: PrincipalKind
    principal_id: str
    workspace_id: int | None = None

    def __post_init__(self) -> None:
        if not str(self.principal_id).strip():
            raise ValueError("principal_id cannot be empty.")
        if self.workspace_id is not None and self.workspace_id <= 0:
            raise ValueError("workspace_id must be positive when supplied.")


@dataclass(frozen=True, slots=True)
class ResourceRef:
    kind: ResourceKind
    resource_id: str
    workspace_id: int | None = None

    def __post_init__(self) -> None:
        if not str(self.resource_id).strip():
            raise ValueError("resource_id cannot be empty.")
        if self.workspace_id is not None and self.workspace_id <= 0:
            raise ValueError("workspace_id must be positive when supplied.")


@dataclass(frozen=True, slots=True)
class ResourceScope:
    workspace_id: int
    scope_kind: ScopeKind
    claim_id: int | None = None
    claim_version: int | None = None
    evidence_class: str | None = None
    request_id: str | None = None
    submission_id: str | None = None
    scope_resource_kind: str | None = None
    scope_resource_id: str | None = None
    expires_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.workspace_id <= 0:
            raise ValueError("workspace_id must be positive.")

        if self.scope_kind in {ScopeKind.CLAIM, ScopeKind.CLAIM_VERSION}:
            if self.claim_id is None or self.claim_id <= 0:
                raise ValueError(
                    "claim_id is required for claim-scoped authorization."
                )

        if self.scope_kind is ScopeKind.CLAIM_VERSION:
            if self.claim_version is None or self.claim_version <= 0:
                raise ValueError(
                    "claim_version is required for claim-version scope."
                )

        if self.scope_kind is ScopeKind.EVIDENCE_CLASS:
            if not str(self.evidence_class or "").strip():
                raise ValueError(
                    "evidence_class is required for evidence-class scope."
                )

        if self.scope_kind is ScopeKind.REQUEST:
            if not str(self.request_id or "").strip():
                raise ValueError("request_id is required for request scope.")

        if self.scope_kind is ScopeKind.SUBMISSION:
            if not str(self.submission_id or "").strip():
                raise ValueError(
                    "submission_id is required for submission scope."
                )

        extended_scope_kinds = {
            ScopeKind.INSTITUTION,
            ScopeKind.FUND,
            ScopeKind.STRATEGY,
            ScopeKind.ACCOUNT,
            ScopeKind.INVESTIGATION,
            ScopeKind.RECORD,
        }
        if self.scope_kind in extended_scope_kinds:
            if not str(self.scope_resource_kind or "").strip():
                raise ValueError("scope_resource_kind is required for this scope.")
            if not str(self.scope_resource_id or "").strip():
                raise ValueError("scope_resource_id is required for this scope.")


@dataclass(frozen=True, slots=True)
class AuthorizationGrant:
    grant_id: str
    principal: PrincipalRef
    capability: str
    resource: ResourceRef
    scope: ResourceScope
    issued_at: datetime = field(default_factory=utcnow)
    effective_at: datetime | None = None
    expires_at: datetime | None = None
    status: GrantStatus = GrantStatus.ACTIVE
    issued_by: PrincipalRef | None = None
    reason: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.grant_id.strip():
            raise ValueError("grant_id cannot be empty.")
        if not self.capability.strip():
            raise ValueError("capability cannot be empty.")
        if self.expires_at is not None and self.expires_at <= self.issued_at:
            raise ValueError("expires_at must be after issued_at.")

        effective_at = self.effective_at or self.issued_at
        if effective_at > (self.expires_at or effective_at):
            raise ValueError("effective_at cannot be after expires_at.")


@dataclass(frozen=True, slots=True)
class AuthorizationRequest:
    principal: PrincipalRef
    capability: str
    resource: ResourceRef
    scope: ResourceScope
    at: datetime = field(default_factory=utcnow)
    require_active_grant: bool = True
    metadata: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    allowed: bool
    capability: str
    principal: PrincipalRef
    resource: ResourceRef
    scope: ResourceScope
    reason_code: str
    reason: str
    matched_policy: str | None = None
    grant_id: str | None = None
    evaluated_at: datetime = field(default_factory=utcnow)
    obligations: Sequence[str] = field(default_factory=tuple)

    def require(self) -> None:
        if not self.allowed:
            raise PermissionError(self.reason)
