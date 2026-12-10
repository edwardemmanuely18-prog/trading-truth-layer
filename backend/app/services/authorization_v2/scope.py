from __future__ import annotations

from datetime import datetime
from typing import Any

from .contracts import AuthorizationGrant, ResourceScope


def utc_compare_value(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.astimezone()
    return value


def scope_contains(
    grant_scope: ResourceScope,
    requested_scope: ResourceScope,
) -> tuple[bool, str]:
    if grant_scope.workspace_id != requested_scope.workspace_id:
        return False, "workspace_mismatch"

    # Workspace scope covers any resource inside the same workspace.
    if grant_scope.scope_kind.value == "workspace":
        return True, "workspace_scope"

    if grant_scope.scope_kind.value == "claim":
        if requested_scope.claim_id != grant_scope.claim_id:
            return False, "claim_mismatch"
        return True, "claim_scope"

    if grant_scope.scope_kind.value == "claim_version":
        if (
            requested_scope.claim_id != grant_scope.claim_id
            or requested_scope.claim_version != grant_scope.claim_version
        ):
            return False, "claim_version_mismatch"
        return True, "claim_version_scope"

    if grant_scope.scope_kind.value == "evidence_class":
        if (
            requested_scope.claim_id != grant_scope.claim_id
            or str(requested_scope.evidence_class or "").upper()
            != str(grant_scope.evidence_class or "").upper()
        ):
            return False, "evidence_class_mismatch"
        return True, "evidence_class_scope"

    if grant_scope.scope_kind.value == "request":
        if requested_scope.request_id != grant_scope.request_id:
            return False, "request_mismatch"
        return True, "request_scope"

    if grant_scope.scope_kind.value == "submission":
        if requested_scope.submission_id != grant_scope.submission_id:
            return False, "submission_mismatch"
        return True, "submission_scope"

    extended_scope_kinds = {
        "institution", "fund", "strategy", "account", "investigation", "record"
    }
    if grant_scope.scope_kind.value in extended_scope_kinds:
        if requested_scope.scope_kind != grant_scope.scope_kind:
            return False, "scope_kind_mismatch"
        if requested_scope.scope_resource_kind != grant_scope.scope_resource_kind:
            return False, "scope_resource_kind_mismatch"
        if requested_scope.scope_resource_id != grant_scope.scope_resource_id:
            return False, "scope_resource_mismatch"
        return True, f"{grant_scope.scope_kind.value}_scope"

    return False, "unsupported_scope"


def grant_is_active(
    grant: AuthorizationGrant,
    *,
    at: datetime,
) -> tuple[bool, str]:
    if grant.status.value != "active":
        return False, f"grant_{grant.status.value}"

    effective_at = grant.effective_at or grant.issued_at
    if at < effective_at:
        return False, "grant_not_yet_active"

    if grant.expires_at is not None and at >= grant.expires_at:
        return False, "grant_expired"

    if grant.scope.expires_at is not None and at >= grant.scope.expires_at:
        return False, "scope_expired"

    return True, "active"


def validate_grant(
    grant: AuthorizationGrant,
    requested_scope: ResourceScope,
    *,
    at: datetime,
) -> tuple[bool, str]:
    active, active_reason = grant_is_active(grant, at=at)
    if not active:
        return False, active_reason

    return scope_contains(grant.scope, requested_scope)
