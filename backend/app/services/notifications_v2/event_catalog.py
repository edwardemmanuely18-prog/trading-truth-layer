"""Canonical catalogue for notification events currently implemented in TTL.

This registry describes existing events only. New source event codes must be
approved, assigned a recipient policy and covered by tests before publishers
emit them. Email remains consent- and workspace-policy-gated; dispatcher
activation is a separate Batch 3 release gate.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

AudienceScope = Literal["WORKSPACE", "PLATFORM"]
PublisherPath = Literal[
    "DIRECT_RECIPIENT_ENQUEUE",
    "DIRECT_INBOX_TRIGGER",
    "SOURCE_PROJECTOR",
]

EMAIL_POLICY = "WORKSPACE_AND_RECIPIENT_CONSENT_GATED; DISPATCHER_ACTIVATION_DEFERRED_TO_BATCH_3"


@dataclass(frozen=True, slots=True)
class NotificationEventDefinition:
    source_domain: str
    source_event_type: str
    source_entity_type: str
    audience_scope: AudienceScope
    recipient_policy_key: str
    severity_policy: str
    icon_category: str
    publisher_path: PublisherPath
    email_policy: str = EMAIL_POLICY

    @property
    def key(self) -> tuple[str, str]:
        return (self.source_domain, self.source_event_type)

    @property
    def uses_source_projector(self) -> bool:
        return self.publisher_path == "SOURCE_PROJECTOR"


EVENT_CATALOG: tuple[NotificationEventDefinition, ...] = (
    NotificationEventDefinition(
        "provider_connections", "PROVIDER_CONNECTION_SYNC_COMPLETED",
        "provider_connection", "WORKSPACE", "authenticated_actor",
        "INFO", "provider", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "provider_connections", "PROVIDER_CONNECTION_SYNC_COMPLETED_WITH_WARNINGS",
        "provider_connection", "WORKSPACE", "authenticated_actor",
        "MEDIUM", "provider", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "provider_connections", "PROVIDER_CONNECTION_SYNC_FAILED",
        "provider_connection", "WORKSPACE", "authenticated_actor",
        "HIGH", "provider", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "feedback_centre", "FEEDBACK_CUSTOMER_RESPONSE_SENT",
        "feedback_item", "WORKSPACE", "feedback_submitter",
        "INFO", "feedback", "DIRECT_INBOX_TRIGGER",
    ),
    NotificationEventDefinition(
        "feedback_centre", "FEEDBACK_SUBMITTED",
        "feedback_item", "PLATFORM", "active_feedback_triage_grants",
        "INFO", "feedback", "SOURCE_PROJECTOR",
    ),
    NotificationEventDefinition(
        "market_environment", "MARKET_ENVIRONMENT_ACQUISITION_COMPLETED",
        "acquisition_run", "WORKSPACE", "original_requester",
        "INFO", "market_activity", "SOURCE_PROJECTOR",
    ),
    NotificationEventDefinition(
        "market_environment", "MARKET_ENVIRONMENT_ACQUISITION_FAILED",
        "acquisition_run", "WORKSPACE", "original_requester",
        "HIGH", "market_activity", "SOURCE_PROJECTOR",
    ),
    NotificationEventDefinition(
        "administration", "EVIDENCE_REQUEST_SUBMISSION_RECEIVED",
        "iean_submission", "WORKSPACE", "request_owner_or_assigned_reviewer",
        "INFO", "evidence", "SOURCE_PROJECTOR",
    ),
    NotificationEventDefinition(
        "administration", "EVIDENCE_SUBMISSION_REVIEWED",
        "iean_submission", "WORKSPACE", "request_owner_or_designated_internal_owner",
        "SOURCE_DEFINED_INFO_LOW_MEDIUM", "evidence", "SOURCE_PROJECTOR",
    ),
    NotificationEventDefinition(
        "administration", "WORKSPACE_INVITATION_ACCEPTED",
        "workspace_invite", "WORKSPACE", "original_inviter_or_active_admin",
        "INFO", "administration", "SOURCE_PROJECTOR",
    ),
    NotificationEventDefinition(
        "administration", "WORKSPACE_MEMBER_LIFECYCLE_CHANGED",
        "workspace_membership", "WORKSPACE", "active_workspace_admin_or_affected_member",
        "INFO", "administration", "SOURCE_PROJECTOR",
    ),
    NotificationEventDefinition(
        "administration", "WORKSPACE_ACCESS_PROFILE_ASSIGNED",
        "workspace_member_access_assignment", "WORKSPACE", "affected_member",
        "INFO", "administration", "SOURCE_PROJECTOR",
    ),
    NotificationEventDefinition(
        "administration", "ELEVATED_PERMISSION_DECISION_RECORDED",
        "workspace_elevated_permission_grant", "WORKSPACE", "original_requester",
        "INFO", "security", "SOURCE_PROJECTOR",
    ),
    NotificationEventDefinition(
        "provider_reporting", "PROVIDER_REPORT_SYNC_COMPLETED",
        "provider_reporting_connection", "WORKSPACE", "authenticated_actor",
        "INFO", "provider_reports", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "provider_reporting", "PROVIDER_REPORT_SYNC_COMPLETED_WITH_WARNINGS",
        "provider_reporting_connection", "WORKSPACE", "authenticated_actor",
        "MEDIUM", "provider_reports", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "provider_reporting", "PROVIDER_REPORT_SYNC_FAILED",
        "provider_reporting_connection", "WORKSPACE", "authenticated_actor",
        "HIGH", "provider_reports", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "claim_operations", "CLAIM_VERIFIED",
        "ucs_claim", "WORKSPACE", "authenticated_actor",
        "INFO", "claims", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "claim_operations", "CLAIM_PUBLISHED",
        "ucs_claim", "WORKSPACE", "authenticated_actor",
        "INFO", "claims", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "claim_operations", "CLAIM_LOCKED",
        "ucs_claim", "WORKSPACE", "authenticated_actor",
        "INFO", "claims", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "claim_operations", "CLAIM_REVIEW_RECORDED",
        "ucs_claim_governance", "WORKSPACE", "authenticated_actor",
        "SOURCE_DEFINED_INFO_MEDIUM_HIGH", "claims", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "claim_operations", "CLAIM_DISPUTE_RECORDED",
        "ucs_claim_governance", "WORKSPACE", "authenticated_actor",
        "SOURCE_DEFINED_INFO_HIGH", "claims", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "claim_operations", "CLAIM_CHALLENGE_RECORDED",
        "ucs_claim_governance", "WORKSPACE", "authenticated_actor",
        "SOURCE_DEFINED_INFO_HIGH", "claims", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "claim_operations", "CLAIM_GOVERNANCE_STATUS_CHANGED",
        "ucs_claim_governance", "WORKSPACE", "authenticated_actor",
        "SOURCE_DEFINED_INFO_MEDIUM_HIGH", "claims", "DIRECT_RECIPIENT_ENQUEUE",
    ),
    NotificationEventDefinition(
        "temporal_trust", "TEMPORAL_REVALIDATION_REQUIRED",
        "temporal_change_event", "WORKSPACE", "authenticated_actor",
        "SOURCE_DEFINED_MEDIUM_HIGH", "temporal_trust", "DIRECT_RECIPIENT_ENQUEUE",
    ),
)

_by_key = {definition.key: definition for definition in EVENT_CATALOG}
if len(_by_key) != len(EVENT_CATALOG):
    raise RuntimeError("NOTIFICATION_EVENT_CATALOG_DUPLICATE_KEY")
EVENT_CATALOG_BY_KEY = MappingProxyType(_by_key)


def get_notification_event_definition(
    source_domain: str,
    source_event_type: str,
) -> NotificationEventDefinition | None:
    """Return the exact approved event contract; never infer aliases."""
    return EVENT_CATALOG_BY_KEY.get(
        (str(source_domain or "").strip().lower(), str(source_event_type or "").strip().upper())
    )


__all__ = [
    "EMAIL_POLICY",
    "EVENT_CATALOG",
    "EVENT_CATALOG_BY_KEY",
    "NotificationEventDefinition",
    "get_notification_event_definition",
]
