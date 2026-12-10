"""Resolve a workspace member's V2 capabilities under a safe RLS scope.

This module is used by IIS assignment eligibility checks. It deliberately
ignores the legacy membership-role field. The target's active Administration V2
assignment is resolved under the target member's own RLS context, and the
calling request's exact RLS context is restored in a finally block.
"""
from __future__ import annotations

from typing import Any

from app.core.rls_context import (
    context_values,
    set_rls_context,
    set_rls_workspace_context,
)
from app.models.workspace_membership import WorkspaceMembership
from app.services.authorization_v2.authorization_context import AuthorizationContext
from app.services.authorization_v2.authorization_service import AuthorizationService
from app.services.authorization_v2.contracts import (
    AuthorizationRequest,
    PrincipalKind,
    PrincipalRef,
    ResourceKind,
    ResourceRef,
    ResourceScope,
    ScopeKind,
)
from app.services.authorization_v2.errors import AuthorizationV2Error
from app.services.authorization_v2.member_access_resolver import (
    MemberAccessResolutionError,
    resolve_member_access,
)
from app.services.authorization_v2.sqlalchemy_grant_store import SQLAlchemyAuthorizationGrantStore


class MemberCapabilityAuthorizationError(PermissionError):
    """Target member lacks a current, effective Authorization V2 capability."""


def _optional(value: str | None) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _restore_rls_context(db: Any, original: dict[str, str]) -> None:
    """Restore every context key, not merely the user/workspace pair."""
    set_rls_context(
        db,
        user_id=int(original["user_id"]) if original.get("user_id") else None,
        workspace_id=int(original["workspace_id"]) if original.get("workspace_id") else None,
        session_token_hash=_optional(original.get("session_token_hash")),
        auth_email=_optional(original.get("auth_email")),
        email_verification_token_hash=_optional(original.get("email_verification_token_hash")),
        password_reset_token_hash=_optional(original.get("password_reset_token_hash")),
        auth_challenge_token_hash=_optional(original.get("auth_challenge_token_hash")),
        auth_throttle_email_key_hash=_optional(original.get("auth_throttle_email_key_hash")),
        auth_throttle_ip_key_hash=_optional(original.get("auth_throttle_ip_key_hash")),
        platform_user_directory=original.get("platform_user_directory") == "true",
        platform_audit_access=original.get("platform_audit_access") == "true",
        market_environment_state_write=original.get("market_environment_state_write") == "true",
        iean_invitation_token_hash=_optional(original.get("iean_invitation_token_hash")),
        iean_session_token_hash=_optional(original.get("iean_session_token_hash")),
        iean_invitation_id=_optional(original.get("iean_invitation_id")),
        iean_session_id=_optional(original.get("iean_session_id")),
        iean_request_id=_optional(original.get("iean_request_id")),
        iean_participant_id=_optional(original.get("iean_participant_id")),
    )


def require_member_capability(
    db: Any,
    *,
    workspace_id: int,
    user_id: int,
    capability: str,
):
    """Require a target internal member's effective V2 workspace capability.

    The caller must already have authenticated and authorized the requested
    IIS operation. This function verifies the existing caller RLS context is
    scoped to the same workspace, switches to the already-identified target
    membership only for the target's read-only authorization evaluation, and
    restores the original caller context before any caller-owned writes occur.
    No commit or rollback is performed here.
    """
    try:
        workspace_id = int(workspace_id)
        user_id = int(user_id)
    except (TypeError, ValueError, OverflowError) as exc:
        raise MemberCapabilityAuthorizationError(
            "Invalid workspace or target member identifier."
        ) from exc
    if workspace_id <= 0 or user_id <= 0 or not str(capability or "").strip():
        raise MemberCapabilityAuthorizationError(
            "A positive workspace, target member and capability are required."
        )

    original = context_values(db)
    try:
        caller_user_id = int(original.get("user_id") or 0)
        caller_workspace_id = int(original.get("workspace_id") or 0)
    except (TypeError, ValueError, OverflowError) as exc:
        raise MemberCapabilityAuthorizationError(
            "The authenticated caller has no valid RLS user/workspace context."
        ) from exc
    if caller_user_id <= 0 or caller_workspace_id != workspace_id:
        raise MemberCapabilityAuthorizationError(
            "Target capability lookup requires the caller's verified context for this workspace."
        )

    try:
        # Avoid flushing caller-owned pending mutations while the RLS identity
        # is temporarily switched to the target member.
        with db.no_autoflush:
            set_rls_workspace_context(db, user_id=user_id, workspace_id=workspace_id)
            membership = (
                db.query(WorkspaceMembership)
                .filter(
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.user_id == user_id,
                )
                .first()
            )
            if membership is None:
                raise MemberCapabilityAuthorizationError(
                    "Target is not an internal member of this workspace."
                )

            effective_access = resolve_member_access(db, membership, workspace_id)
            context = AuthorizationContext.build(
                principal=PrincipalRef(
                    kind=PrincipalKind.INTERNAL_USER,
                    principal_id=str(user_id),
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
            request = AuthorizationRequest(
                principal=context.principal,
                capability=str(capability).strip(),
                resource=ResourceRef(
                    kind=ResourceKind.WORKSPACE,
                    resource_id=str(workspace_id),
                    workspace_id=workspace_id,
                ),
                scope=ResourceScope(
                    workspace_id=workspace_id,
                    scope_kind=ScopeKind.WORKSPACE,
                ),
                metadata={
                    "authorization_surface": "iis_assignment_eligibility",
                    "target_user_id": user_id,
                },
            )
            authorization = AuthorizationService(
                grant_store=SQLAlchemyAuthorizationGrantStore(db),
            )
            return authorization.require(context, request)
    except MemberCapabilityAuthorizationError:
        raise
    except (MemberAccessResolutionError, AuthorizationV2Error, PermissionError, ValueError) as exc:
        raise MemberCapabilityAuthorizationError(
            f"Target member lacks the required effective Authorization V2 capability: {capability}."
        ) from exc
    finally:
        # set_rls_context updates Session.info before issuing PostgreSQL SQL.
        # Even if the transaction has become failed, the in-memory context is
        # restored so a later transaction cannot accidentally reapply target scope.
        with db.no_autoflush:
            _restore_rls_context(db, original)
