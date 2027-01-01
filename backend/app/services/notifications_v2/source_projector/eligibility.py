from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from app.core.rls_context import clear_rls_context, set_rls_context
from app.core.db import SessionLocal
from app.services.notifications_v2.event_catalog import get_notification_event_definition
from app.services.notifications_v2.source_projector.contracts import (
    ClaimedEvent,
    ProjectorFailure,
    RecipientSnapshot,
)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_POSITIVE_INT_RE = re.compile(r"^[1-9][0-9]{0,9}$")

# These are the exact source-outbox contracts currently registered by 02B-04B,
# 02B-04C and 02B-04D. Unregistered event names are not inferred or translated.
_EVENT_CONTRACTS: dict[tuple[str, str], tuple[str, frozenset[str]]] = {
    ("market_environment", "MARKET_ENVIRONMENT_ACQUISITION_COMPLETED"): (
        "acquisition_run", frozenset({"original_requester"}),
    ),
    ("market_environment", "MARKET_ENVIRONMENT_ACQUISITION_FAILED"): (
        "acquisition_run", frozenset({"original_requester"}),
    ),
    ("administration", "EVIDENCE_REQUEST_SUBMISSION_RECEIVED"): (
        "iean_submission", frozenset({"request_owner_or_assigned_reviewer"}),
    ),
    ("administration", "EVIDENCE_SUBMISSION_REVIEWED"): (
        "iean_submission", frozenset({"request_owner_or_designated_internal_owner"}),
    ),
    ("administration", "WORKSPACE_INVITATION_ACCEPTED"): (
        "workspace_invite", frozenset({"original_inviter_or_active_admin"}),
    ),
    ("administration", "WORKSPACE_MEMBER_LIFECYCLE_CHANGED"): (
        "workspace_membership", frozenset({"active_workspace_admin_or_affected_member"}),
    ),
    ("administration", "WORKSPACE_ACCESS_PROFILE_ASSIGNED"): (
        "workspace_member_access_assignment", frozenset({"affected_member"}),
    ),
    ("administration", "ELEVATED_PERMISSION_DECISION_RECORDED"): (
        "workspace_elevated_permission_grant", frozenset({"original_requester"}),
    ),
}

_ADMIN_RESOLVER_KEYS = frozenset({"designated_active_member_admin"})
_NON_ADMIN_RESOLVER_KEYS = frozenset({"original_requester", "original_inviter", "affected_member", "request_owner"})
_UNRESOLVED_SOURCE_ASSIGNMENT_KEYS = frozenset({"assigned_reviewer", "designated_internal_owner"})


def validate_event_envelope(event: ClaimedEvent) -> None:
    catalogue_entry = get_notification_event_definition(event.source_domain, event.source_event_type)
    if (
        catalogue_entry is None
        or not catalogue_entry.uses_source_projector
        or catalogue_entry.source_entity_type != event.source_entity_type
        or catalogue_entry.audience_scope != event.scope_kind
        or catalogue_entry.recipient_policy_key != event.recipient_policy_key
    ):
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    if event.scope_kind == "PLATFORM":
        if (
            event.source_domain != "feedback_centre"
            or event.source_event_type != "FEEDBACK_SUBMITTED"
            or event.source_entity_type != "feedback_item"
            or event.recipient_policy_key != "active_feedback_triage_grants"
            or event.resolver_version != "feedback_platform_grants_v1"
            or event.actor_kind != "SERVICE"
            or event.actor_id != "feedback_centre_notification_publisher"
            or event.severity != "INFO"
            or event.workspace_id is not None
            or not re.fullmatch(r"feedback-submitted:[0-9a-fA-F-]{36}", event.source_event_id)
            or event.idempotency_key != event.source_event_id
            or event.causation_id != event.source_event_id.split(":", 1)[1]
            or event.correlation_id != event.source_entity_id
            or not re.fullmatch(r"[0-9a-fA-F-]{36}", event.source_entity_id)
            or event.recipient_snapshot_count < 0
            or event.schema_version != 1
            or not _SHA256_RE.fullmatch(event.payload_sha256)
            or not _SHA256_RE.fullmatch(event.recipient_snapshot_sha256)
            or event.safe_context_json != {}
            or not event.lease_token
            or event.fencing_token <= 0
        ):
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
        return
    if event.workspace_id is None:
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    contract = _EVENT_CONTRACTS.get((event.source_domain, event.source_event_type))
    if contract is None:
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    expected_entity, policies = contract
    if event.source_entity_type != expected_entity or event.recipient_policy_key not in policies:
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    expected_resolver_version = (
        "feedback_platform_grants_v1" if event.scope_kind == "PLATFORM"
        else "me_original_requester_v1" if event.source_domain == "market_environment"
        else "iean_request_owner_v1" if event.source_event_type.startswith("EVIDENCE_")
        else "administration_membership_roles_v2"
    )
    if event.resolver_version != expected_resolver_version:
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    # Zero-recipient source snapshots are valid for source events whose event-time
    # requester no longer had an eligible membership. They must still be claimed,
    # sealed, and terminally projected as SUPPRESSED by the database function.
    if (
        (event.workspace_id is not None and event.workspace_id <= 0)
        or event.schema_version != 1
        or event.recipient_snapshot_count < 0
    ):
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    if not _SHA256_RE.fullmatch(event.payload_sha256) or not _SHA256_RE.fullmatch(event.recipient_snapshot_sha256):
        raise ProjectorFailure("PAYLOAD_CONFLICT")
    if event.safe_context_json != {}:
        # Current source-event contract accepts only an empty safe context.
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    if not event.source_event_id or not event.idempotency_key or not event.resolver_version:
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    if event.scope_kind != "WORKSPACE" or event.workspace_id is None:
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    if event.source_domain == "market_environment":
        if event.actor_kind != "SERVICE" or event.actor_id != "market_environment_worker":
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
        if event.recipient_policy_key != "original_requester" or event.severity not in {"INFO", "HIGH"}:
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
        if not re.fullmatch(r"me-audit:[1-9][0-9]{0,18}", event.source_event_id):
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
        if event.causation_id != event.source_event_id or event.correlation_id != event.source_entity_id:
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
    elif event.source_event_type == "EVIDENCE_REQUEST_SUBMISSION_RECEIVED":
        if event.actor_kind != "SERVICE" or event.actor_id != "administration_iean_submission_service":
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
        expected_id = f"iean-submission:{event.source_entity_id}"
        if event.source_event_id != expected_id or event.idempotency_key != expected_id or event.severity != "INFO":
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
    elif event.actor_kind != "INTERNAL_USER" or not _POSITIVE_INT_RE.fullmatch(event.actor_id):
        raise ProjectorFailure("SOURCE_EVENT_INVALID")
    elif event.source_domain == "administration" and event.source_event_type == "EVIDENCE_SUBMISSION_REVIEWED":
        expected_id = event.source_event_id
        if not re.fullmatch(r"iean-review-audit:[1-9][0-9]{0,18}", expected_id) or event.idempotency_key != expected_id:
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
        if event.severity not in {"INFO", "LOW", "MEDIUM"}:
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
    elif event.source_domain == "administration":
        if event.severity != "INFO":
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
    if not event.lease_token or event.fencing_token <= 0:
        raise ProjectorFailure("SOURCE_EVENT_INVALID")


def validate_recipient_page(
    event: ClaimedEvent,
    snapshots_json: Any,
    batch_count: int,
    last_user_id: int | None,
    expected_snapshot_count: int,
    page_processed_count: int,
) -> list[RecipientSnapshot]:
    if not isinstance(snapshots_json, list):
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
    if batch_count != len(snapshots_json) or not 0 <= batch_count <= 100:
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
    if expected_snapshot_count != event.recipient_snapshot_count:
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
    if page_processed_count != event.processed_recipient_count:
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
    if page_processed_count < 0 or page_processed_count > event.recipient_snapshot_count:
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")

    snapshots: list[RecipientSnapshot] = []
    try:
        snapshots = [RecipientSnapshot.from_mapping(item) for item in snapshots_json]
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID") from None

    user_ids = [item.recipient_user_id for item in snapshots]
    if any(value <= 0 for value in user_ids) or user_ids != sorted(set(user_ids)):
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
    if batch_count == 0:
        # The DB contract only returns an empty page for a sealed zero-recipient
        # event or a stale/missing lease. A non-empty snapshot with no next page
        # is not a successful terminal condition; the page projector owns that.
        if last_user_id is not None or event.recipient_snapshot_count != 0 or event.processed_recipient_count != 0:
            raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
        return []
    if last_user_id != user_ids[-1]:
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
    if event.last_projected_recipient_user_id is not None and user_ids[0] <= event.last_projected_recipient_user_id:
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
    if event.scope_kind == "PLATFORM":
        for item in snapshots:
            if (
                item.membership_id is not None
                or item.membership_version is not None
                or item.platform_access_grant_id is None
                or not re.fullmatch(r"[0-9a-fA-F-]{36}", item.platform_access_grant_id)
                or item.platform_grant_version is None
                or item.platform_grant_version <= 0
                or item.resolver_policy_key != "active_feedback_triage_grant"
                or item.resolver_version != "feedback_platform_grants_v1"
                or item.resolution_method != "active_feedback_triage_grant"
                or any(value is not None for value in item.authorization_ids)
            ):
                raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
        return snapshots

    if any(
        item.membership_id is None or item.membership_id <= 0
        or item.membership_version is None or item.membership_version <= 0
        or item.platform_access_grant_id is not None
        or item.platform_grant_version is not None
        for item in snapshots
    ):
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")

    expected_resolution_method = {
        "designated_active_member_admin": "active_workspace_admin_assignment",
        "original_inviter": "active_original_inviter_membership",
        "affected_member": "affected_member_membership",
        "request_owner": "active_request_owner_membership",
    }
    allowed_snapshot_keys = {
        "MARKET_ENVIRONMENT_ACQUISITION_COMPLETED": {"original_requester"},
        "MARKET_ENVIRONMENT_ACQUISITION_FAILED": {"original_requester"},
        "EVIDENCE_REQUEST_SUBMISSION_RECEIVED": {"request_owner", "assigned_reviewer"},
        "EVIDENCE_SUBMISSION_REVIEWED": {"request_owner", "designated_internal_owner"},
        "WORKSPACE_INVITATION_ACCEPTED": {"original_inviter", "designated_active_member_admin"},
        "WORKSPACE_MEMBER_LIFECYCLE_CHANGED": {"affected_member", "designated_active_member_admin"},
        "WORKSPACE_ACCESS_PROFILE_ASSIGNED": {"affected_member"},
        "ELEVATED_PERMISSION_DECISION_RECORDED": {"original_requester"},
    }.get(event.source_event_type, set())
    for item in snapshots:
        if item.resolver_policy_key not in allowed_snapshot_keys:
            raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
        if item.resolver_version != event.resolver_version or not _SHA256_RE.fullmatch(item.snapshot_sha256):
            raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
        if item.resolver_policy_key == "original_requester":
            expected_method = (
                "active_requester_membership"
                if event.source_domain == "market_environment"
                else "original_requester_membership"
            )
        else:
            expected_method = expected_resolution_method.get(item.resolver_policy_key)
        if expected_method is not None and item.resolution_method != expected_method:
            raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
        if item.resolver_policy_key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS and not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", item.resolution_method):
            raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
        if item.resolver_policy_key in _ADMIN_RESOLVER_KEYS:
            if any(value is None or value <= 0 for value in item.authorization_ids):
                raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
        elif item.resolver_policy_key in _NON_ADMIN_RESOLVER_KEYS or item.resolver_policy_key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS:
            if any(value is not None for value in item.authorization_ids):
                raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
        else:
            raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
    return snapshots


def _load_membership(db: Any, event: ClaimedEvent, snapshot: RecipientSnapshot) -> Any | None:
    if event.workspace_id is None or snapshot.membership_id is None:
        raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
    from app.models.workspace_membership import WorkspaceMembership

    membership = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.id == snapshot.membership_id,
            WorkspaceMembership.workspace_id == event.workspace_id,
            WorkspaceMembership.user_id == snapshot.recipient_user_id,
            WorkspaceMembership.membership_version == snapshot.membership_version,
            WorkspaceMembership.membership_status == "active",
        )
        .first()
    )
    return membership


def _time_is_effective(starts_at: Any, expires_at: Any) -> bool:
    now = datetime.now(timezone.utc)
    if starts_at is not None:
        start = starts_at.replace(tzinfo=timezone.utc) if starts_at.tzinfo is None else starts_at.astimezone(timezone.utc)
        if start > now:
            return False
    if expires_at is not None:
        expiry = expires_at.replace(tzinfo=timezone.utc) if expires_at.tzinfo is None else expires_at.astimezone(timezone.utc)
        if expiry <= now:
            return False
    return True


def _canonical_admin_access(db: Any, event: ClaimedEvent, snapshot: RecipientSnapshot, membership: Any) -> bool:
    """Re-run canonical Authorization V2 and compare the immutable four-ID chain.

    Canonical Authorization V2 is the sole eligibility authority. No legacy
    membership-role fallback is used. The database projector performs a second
    exact-ID and live-grant check in the atomic projection transaction.
    """
    from app.models.workspace_access_scope_assignment import WorkspaceAccessScopeAssignment
    from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
    from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
    from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
    from app.services.authorization_v2.member_access_resolver import (
        MemberAccessResolutionError,
        resolve_member_access,
    )

    try:
        effective = resolve_member_access(db, membership, event.workspace_id)
    except MemberAccessResolutionError:
        return False

    effective_assignment_id = getattr(effective, "assignment_id", None)
    if effective_assignment_id is None or int(effective_assignment_id) != int(snapshot.access_assignment_id or 0):
        return False
    if effective.domain_access.get("administration") not in {"read_only", "operating"}:
        return False
    if ("administration", "administer") not in effective.elevated_actions:
        # The canonical resolver must itself prove this capability; no legacy role
        # or display-name fallback is accepted.
        return False
    if "administration" in effective.conflicting_domains or "administration" in effective.resource_scoped_domains:
        return False

    assignment = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.id == snapshot.access_assignment_id,
            WorkspaceMemberAccessAssignment.workspace_id == event.workspace_id,
            WorkspaceMemberAccessAssignment.membership_id == snapshot.membership_id,
            WorkspaceMemberAccessAssignment.status == "active",
        )
        .first()
    )
    if assignment is None or not _time_is_effective(assignment.starts_at, assignment.expires_at):
        return False

    scope = (
        db.query(WorkspaceAccessScopeAssignment)
        .filter(
            WorkspaceAccessScopeAssignment.id == snapshot.access_scope_assignment_id,
            WorkspaceAccessScopeAssignment.assignment_id == assignment.id,
            WorkspaceAccessScopeAssignment.workspace_id == event.workspace_id,
            WorkspaceAccessScopeAssignment.scope_kind == "workspace",
            WorkspaceAccessScopeAssignment.resource_kind.is_(None),
            WorkspaceAccessScopeAssignment.resource_id.is_(None),
        )
        .first()
    )
    if scope is None or getattr(scope, "domain_key", None) not in (None, "", "administration"):
        return False
    if not _time_is_effective(scope.effective_at, scope.expires_at):
        return False

    domain_grant = (
        db.query(WorkspaceDomainAccessGrant)
        .filter(
            WorkspaceDomainAccessGrant.id == snapshot.domain_access_grant_id,
            WorkspaceDomainAccessGrant.assignment_id == assignment.id,
            WorkspaceDomainAccessGrant.scope_assignment_id == scope.id,
            WorkspaceDomainAccessGrant.workspace_id == event.workspace_id,
            WorkspaceDomainAccessGrant.domain_key == "administration",
            WorkspaceDomainAccessGrant.status == "active",
            WorkspaceDomainAccessGrant.access_level.in_(("read_only", "operating")),
        )
        .first()
    )
    if domain_grant is None or not _time_is_effective(None, domain_grant.expires_at):
        return False

    elevated = (
        db.query(WorkspaceElevatedPermissionGrant)
        .filter(
            WorkspaceElevatedPermissionGrant.id == snapshot.elevated_permission_grant_id,
            WorkspaceElevatedPermissionGrant.assignment_id == assignment.id,
            WorkspaceElevatedPermissionGrant.scope_assignment_id == scope.id,
            WorkspaceElevatedPermissionGrant.workspace_id == event.workspace_id,
            WorkspaceElevatedPermissionGrant.domain_key == "administration",
            WorkspaceElevatedPermissionGrant.action_key == "administer",
            WorkspaceElevatedPermissionGrant.status == "active",
        )
        .first()
    )
    if elevated is None or not _time_is_effective(elevated.effective_at, elevated.expires_at):
        return False
    return True


def _source_recipient_matches(db: Any, event: ClaimedEvent, snapshot: RecipientSnapshot) -> bool:
    """Validate the source-owned identity for the event-specific recipient branch."""
    key = snapshot.resolver_policy_key
    if event.scope_kind == "PLATFORM":
        # The append function seals one canonical SUBMITTED event. This worker
        # validates only that event contract; grant authority is checked separately.
        return bool(
            event.source_domain == "feedback_centre"
            and event.source_event_type == "FEEDBACK_SUBMITTED"
            and key == "active_feedback_triage_grant"
            and snapshot.platform_access_grant_id
            and snapshot.platform_grant_version
        )
    if key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS:
        # No stable IEAN reviewer/designated-owner assignment reference is currently
        # established in the source contract. Never infer it from workspace roles.
        return False

    if event.source_domain == "market_environment":
        if key != "original_requester":
            return False
        audit_match = re.fullmatch(r"me-audit:([1-9][0-9]{0,18})", event.source_event_id)
        if audit_match is None:
            return False
        from app.services.market_environment.models import MarketEnvironmentAcquisitionRun

        run = (
            db.query(MarketEnvironmentAcquisitionRun)
            .filter(
                MarketEnvironmentAcquisitionRun.id == event.source_entity_id,
                MarketEnvironmentAcquisitionRun.requested_workspace_id == event.workspace_id,
            )
            .first()
        )
        if run is None or int(run.requested_by_user_id or 0) != snapshot.recipient_user_id:
            return False
        terminal = str(getattr(run, "status", "") or "").strip().upper()
        expected_audit_type = (
            "ACQUISITION_SUCCEEDED"
            if event.source_event_type == "MARKET_ENVIRONMENT_ACQUISITION_COMPLETED"
            else "ACQUISITION_FAILED"
            if event.source_event_type == "MARKET_ENVIRONMENT_ACQUISITION_FAILED"
            else None
        )
        expected_status = "SUCCEEDED" if expected_audit_type == "ACQUISITION_SUCCEEDED" else "FAILED"
        expected_severity = "INFO" if expected_status == "SUCCEEDED" else "HIGH"
        attempt_count = int(getattr(run, "attempt_count", 0) or 0)
        if (
            expected_audit_type is None
            or terminal != expected_status
            or attempt_count <= 0
            or not re.fullmatch(r"[0-9a-fA-F-]{36}", event.source_entity_id)
            or event.idempotency_key != f"{event.source_entity_id}:{attempt_count}"
            or event.severity != expected_severity
            or event.correlation_id != event.source_entity_id
            or event.causation_id != event.source_event_id
        ):
            return False
        audit = db.execute(
            text(
                """
                SELECT id, workspace_id, provenance_scope, actor_user_id,
                       event_type, entity_type, entity_id, event_payload, created_at
                  FROM public.market_environment_audit_events
                 WHERE id=:audit_id
                """
            ),
            {"audit_id": int(audit_match.group(1))},
        ).mappings().first()
        if audit is None:
            return False
        payload = audit["event_payload"]
        if not isinstance(payload, dict):
            return False
        return bool(
            int(audit["workspace_id"] or 0) == event.workspace_id
            and str(audit["provenance_scope"]) == "WORKSPACE"
            and str(audit["event_type"]) == expected_audit_type
            and str(audit["entity_type"]) == "ACQUISITION_RUN"
            and str(audit["entity_id"]) == event.source_entity_id
            and int(audit["actor_user_id"] or 0) == int(run.requested_by_user_id or 0)
            and int(payload.get("attempt_count") or 0) == attempt_count
            and audit["created_at"] == event.occurred_at
        )

    if event.source_event_type in {"EVIDENCE_REQUEST_SUBMISSION_RECEIVED", "EVIDENCE_SUBMISSION_REVIEWED"}:
        row = db.execute(
            text(
                """
                SELECT r.workspace_id, r.requested_by_user_id,
                       s.submission_id, s.participant_id,
                       s.status AS submission_status,
                       s.canonicalization_state,
                       s.canonical_evidence_id,
                       r.status AS request_status,
                       ss.status AS session_status,
                       ss.completed_at,
                       i.invitation_id
                  FROM public.iean_submissions s
                  JOIN public.iean_evidence_requests r
                    ON r.request_id=s.request_id
                   AND r.workspace_id>0
                   AND r.participant_id=s.participant_id
                  JOIN public.iean_submission_sessions ss
                    ON ss.session_id=(s.artifact_metadata_json #>> '{iean,session_id}')
                   AND ss.participant_id=s.participant_id
                  JOIN public.iean_invitations i
                    ON i.invitation_id=ss.invitation_id
                   AND i.request_id=r.request_id
                   AND i.participant_id=s.participant_id
                 WHERE s.submission_id=:submission_id
                """
            ),
            {"submission_id": event.source_entity_id},
        ).mappings().first()
        if row is None or int(row["workspace_id"]) != event.workspace_id:
            return False
        if int(row["requested_by_user_id"] or 0) != snapshot.recipient_user_id:
            return False
        if event.source_event_type == "EVIDENCE_REQUEST_SUBMISSION_RECEIVED":
            expected_id = f"iean-submission:{event.source_entity_id}"
            if event.source_event_id != expected_id or event.idempotency_key != expected_id:
                return False
        if snapshot.resolver_policy_key != "request_owner" or snapshot.resolution_method != "active_request_owner_membership":
            # Current SQL appender snapshots request_owner only. Reviewer and
            # designated-owner identities have no canonical assignment binding.
            return False
        if not (
            str(row["submission_status"]) == "CANONICALIZED"
            and str(row["canonicalization_state"]) == "REGISTERED"
            and bool(str(row["canonical_evidence_id"] or "").strip())
            and str(row["request_status"]) == "REGISTERED"
            and str(row["session_status"]) == "COMPLETED"
            and row["completed_at"] is not None
        ):
            return False
        if event.source_event_type == "EVIDENCE_SUBMISSION_REVIEWED":
            prefix = "iean-review-audit:"
            if not event.source_event_id.startswith(prefix) or event.idempotency_key != event.source_event_id:
                return False
            audit_id = event.source_event_id[len(prefix):]
            if not _POSITIVE_INT_RE.fullmatch(audit_id):
                return False
            audit = db.execute(
                text(
                    """
                    SELECT a.id, a.workspace_id, a.provenance_scope, a.created_at,
                           a.event_type, a.entity_type, a.entity_id, a.actor_id,
                           CASE WHEN pg_catalog.pg_input_is_valid(a.new_state,'jsonb')
                                THEN a.new_state::jsonb->>'decision' ELSE NULL END AS decision
                      FROM public.audit_events a
                     WHERE a.id=:audit_id
                    """
                ),
                {"audit_id": int(audit_id)},
            ).mappings().first()
            return bool(
                audit
                and int(audit["workspace_id"]) == event.workspace_id
                and str(audit["provenance_scope"]) == "WORKSPACE"
                and str(audit["event_type"]) == "iean_submission_reviewed"
                and str(audit["entity_type"]) == "iean_submission"
                and str(audit["entity_id"]) == event.source_entity_id
                and str(audit["actor_id"]) == event.actor_id
                and audit["created_at"] == event.occurred_at
                and _POSITIVE_INT_RE.fullmatch(str(audit["actor_id"] or ""))
                and str(audit["decision"]) in {"ACCEPTED", "REJECTED", "MORE_INFORMATION_REQUIRED"}
            )
        return True

    if event.source_event_type == "WORKSPACE_INVITATION_ACCEPTED":
        expected_id = f"workspace-invite-accepted:{event.source_entity_id}"
        if event.source_event_id != expected_id or event.idempotency_key != expected_id:
            return False
        row = db.execute(
            text(
                "SELECT workspace_id, invited_by_user_id, status, accepted_by_user_id "
                "FROM public.workspace_invites WHERE id=:invite_id"
            ),
            {"invite_id": int(event.source_entity_id)},
        ).mappings().first()
        if not (
            row
            and int(row["workspace_id"]) == event.workspace_id
            and str(row["status"]) == "accepted"
            and int(row["accepted_by_user_id"] or 0) > 0
            and str(row["accepted_by_user_id"]) == event.actor_id
        ):
            return False
        audits = db.execute(
            text(
                """
                SELECT count(*) FROM public.audit_events a
                 WHERE a.provenance_scope='WORKSPACE'
                   AND a.workspace_id=:workspace_id
                   AND a.event_type='workspace_invite_accepted'
                   AND a.entity_type='workspace_invite'
                   AND a.entity_id=:invite_id
                   AND a.actor_id=:event_actor
                   AND a.created_at=:occurred_at
                """
            ),
            {
                "workspace_id": str(event.workspace_id),
                "invite_id": event.source_entity_id,
                "event_actor": event.actor_id,
                "occurred_at": event.occurred_at,
            },
        ).scalar_one()
        if int(audits) != 1:
            return False
        if key == "original_inviter":
            return int(row["invited_by_user_id"] or 0) == snapshot.recipient_user_id
        if key == "designated_active_member_admin":
            return True  # canonical Authorization V2 was revalidated immediately above
        return False

    if event.source_event_type == "WORKSPACE_MEMBER_LIFECYCLE_CHANGED":
        prefix = "workspace-membership-lifecycle-audit:"
        if not event.source_event_id.startswith(prefix) or event.idempotency_key != event.source_event_id:
            return False
        audit_id = event.source_event_id[len(prefix):]
        if not _POSITIVE_INT_RE.fullmatch(audit_id):
            return False
        audit = db.execute(
            text(
                """
                SELECT count(*) FROM public.audit_events a
                 WHERE a.id=:audit_id
                   AND a.provenance_scope='WORKSPACE'
                   AND a.workspace_id=:workspace_id
                   AND a.event_type='workspace_membership_lifecycle_changed'
                   AND a.entity_type='workspace_membership'
                   AND a.entity_id=:membership_id
                   AND a.actor_id=:event_actor
                   AND a.created_at=:occurred_at
                """
            ),
            {
                "audit_id": int(audit_id),
                "workspace_id": str(event.workspace_id),
                "membership_id": event.source_entity_id,
                "event_actor": event.actor_id,
                "occurred_at": event.occurred_at,
            },
        ).scalar_one()
        if int(audit) != 1:
            return False
        if key == "affected_member":
            return (
                event.source_entity_type == "workspace_membership"
                and str(snapshot.membership_id) == event.source_entity_id
            )
        if key == "designated_active_member_admin":
            return True  # canonical Authorization V2 was revalidated immediately above
        return False

    if event.source_event_type == "WORKSPACE_ACCESS_PROFILE_ASSIGNED":
        if key != "affected_member":
            return False
        row = db.execute(
            text(
                "SELECT workspace_id, membership_id, assignment_source, status, "
                "assignment_version, profile_version_id "
                "FROM public.workspace_member_access_assignments WHERE id=:assignment_id"
            ),
            {"assignment_id": int(event.source_entity_id)},
        ).mappings().first()
        if not (
            row
            and int(row["workspace_id"]) == event.workspace_id
            and int(row["membership_id"]) == snapshot.membership_id
            and str(row["assignment_source"]) == "profile"
            and str(row["status"]) == "active"
        ):
            return False
        prefix = "workspace-access-profile-audit:"
        if not event.source_event_id.startswith(prefix) or event.idempotency_key != event.source_event_id:
            return False
        audit_id = event.source_event_id[len(prefix):]
        if not _POSITIVE_INT_RE.fullmatch(audit_id):
            return False
        audit = db.execute(
            text(
                """
                SELECT count(*) FROM public.audit_events a
                 WHERE a.id=:audit_id
                   AND a.provenance_scope='WORKSPACE'
                   AND a.workspace_id=:workspace_id
                   AND a.event_type='workspace_access_profile_assigned'
                   AND a.entity_type='workspace_member_access_assignment'
                   AND a.entity_id=:assignment_id
                   AND a.actor_id=:event_actor
                   AND a.created_at=:occurred_at
                   AND CASE WHEN pg_catalog.pg_input_is_valid(a.new_state,'jsonb')
                            THEN a.new_state::jsonb->>'assignment_version' ELSE NULL END=:assignment_version
                   AND CASE WHEN pg_catalog.pg_input_is_valid(a.new_state,'jsonb')
                            THEN a.new_state::jsonb->>'profile_version_id' ELSE NULL END=:profile_version_id
                   AND CASE WHEN pg_catalog.pg_input_is_valid(a.new_state,'jsonb')
                            THEN a.new_state::jsonb->>'membership_id' ELSE NULL END=:membership_id
                """
            ),
            {
                "audit_id": int(audit_id),
                "workspace_id": str(event.workspace_id),
                "assignment_id": event.source_entity_id,
                "event_actor": event.actor_id,
                "occurred_at": event.occurred_at,
                "assignment_version": str(row["assignment_version"]),
                "profile_version_id": str(row["profile_version_id"]),
                "membership_id": str(row["membership_id"]),
            },
        ).scalar_one()
        return int(audit) == 1

    if event.source_event_type == "ELEVATED_PERMISSION_DECISION_RECORDED":
        if key != "original_requester":
            return False
        prefix = "elevated-permission-decision-audit:"
        if not event.source_event_id.startswith(prefix) or event.idempotency_key != event.source_event_id:
            return False
        audit_id = event.source_event_id[len(prefix):]
        if not _POSITIVE_INT_RE.fullmatch(audit_id):
            return False
        if not re.fullmatch(r"[1-9][0-9]{0,18}", event.source_entity_id):
            return False
        row = db.execute(
            text(
                "SELECT workspace_id, requested_by_user_id, decided_by_user_id, "
                "decided_at, status "
                "FROM public.workspace_elevated_permission_grants WHERE id=:grant_id"
            ),
            {"grant_id": int(event.source_entity_id)},
        ).mappings().first()
        if not (
            row
            and int(row["workspace_id"]) == event.workspace_id
            and int(row["requested_by_user_id"] or 0) == snapshot.recipient_user_id
            and int(row["decided_by_user_id"] or 0) == int(event.actor_id)
            and row["decided_at"] is not None
            and str(row["status"]) in {"active", "rejected", "revoked"}
        ):
            return False
        audit = db.execute(
            text(
                """
                SELECT a.workspace_id, a.provenance_scope, a.event_type,
                       a.entity_type, a.entity_id, a.actor_id, a.created_at,
                       CASE WHEN pg_catalog.pg_input_is_valid(a.new_state,'jsonb')
                            THEN a.new_state::jsonb->>'decision' ELSE NULL END AS decision,
                       CASE WHEN pg_catalog.pg_input_is_valid(a.new_state,'jsonb')
                            THEN a.new_state::jsonb->>'status' ELSE NULL END AS audited_status,
                       CASE WHEN pg_catalog.pg_input_is_valid(a.new_state,'jsonb')
                            THEN a.new_state::jsonb->>'decided_by_user_id' ELSE NULL END AS decided_by_user_id
                  FROM public.audit_events a WHERE a.id=:audit_id
                """
            ),
            {"audit_id": int(audit_id)},
        ).mappings().first()
        expected_status = {
            "APPROVED": "active",
            "REJECTED": "rejected",
            "REVOKED": "revoked",
        }.get(str(audit["decision"]).upper()) if audit else None
        return bool(
            audit
            and int(audit["workspace_id"]) == event.workspace_id
            and str(audit["provenance_scope"]) == "WORKSPACE"
            and str(audit["event_type"]) == "workspace_elevated_permission_decision_recorded"
            and str(audit["entity_type"]) == "workspace_elevated_permission_grant"
            and str(audit["entity_id"]) == event.source_entity_id
            and str(audit["actor_id"]) == event.actor_id
            and str(audit["decided_by_user_id"]) == event.actor_id
            and str(audit["audited_status"]) == expected_status == str(row["status"])
            and audit["created_at"] == event.occurred_at
        )
    return False


def recipient_is_authorized(event: ClaimedEvent, snapshot: RecipientSnapshot) -> bool:
    """Return current authorization for one immutable snapshot; never choose new users."""
    if snapshot.resolver_policy_key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS:
        return False

    db = SessionLocal()
    try:
        if event.scope_kind == "PLATFORM":
            if snapshot.platform_access_grant_id is None or snapshot.platform_grant_version is None:
                raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")
            set_rls_context(db, user_id=snapshot.recipient_user_id)
            grant_is_current = bool(db.execute(
                text(
                    "SELECT public.ttl_notifications_platform_grant_is_current_v2("
                    "CAST(:grant_id AS uuid),:recipient_user_id,:row_version)"
                ),
                {
                    "grant_id": snapshot.platform_access_grant_id,
                    "recipient_user_id": snapshot.recipient_user_id,
                    "row_version": snapshot.platform_grant_version,
                },
            ).scalar_one())
            return grant_is_current and _source_recipient_matches(db, event, snapshot)

        if event.workspace_id is None:
            raise ProjectorFailure("SOURCE_EVENT_INVALID")
        set_rls_context(db, workspace_id=event.workspace_id, user_id=snapshot.recipient_user_id)
        membership = _load_membership(db, event, snapshot)
        if membership is None:
            return False

        if snapshot.resolver_policy_key == "designated_active_member_admin":
            if not _canonical_admin_access(db, event, snapshot, membership):
                return False
        elif any(value is not None for value in snapshot.authorization_ids):
            raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")

        return _source_recipient_matches(db, event, snapshot)
    except ProjectorFailure:
        raise
    except Exception:
        # SQL/Authorization dependency faults are handled by the caller as a
        # sanitized retry/dead-letter outcome; never log the exception text.
        raise
    finally:
        try:
            clear_rls_context(db)
        finally:
            db.close()
