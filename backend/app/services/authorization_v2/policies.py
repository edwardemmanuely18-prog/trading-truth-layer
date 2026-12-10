from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from .capabilities import (
    ADMIN_AUDIT_READ,
    BILLING_READ,
    BILLING_CHECKOUT_CREATE,
    BILLING_SUBSCRIPTION_CANCEL,    DELEGATION_MANAGE,
    DELEGATION_READ,
    IDENTITY_MANAGE,
    WORKSPACE_SETTINGS_MANAGE,
    IDENTITY_READ,
    IEAN_INVITATION_CREATE,
    IEAN_INVITATION_REVOKE,
    IEAN_PARTICIPANT_MANAGE,
    IEAN_PARTICIPANT_READ,
    IEAN_REQUEST_CREATE,
    IEAN_REQUEST_MANAGE,
    IEAN_REQUEST_READ,
    IEAN_REQUEST_REVOKE,
    IEAN_SUBMISSION_READ,
    IEAN_SUBMISSION_REVIEW,
    MEMBERSHIP_MANAGE,
    MEMBERSHIP_READ,
    ROLE_MANAGE,
    ROLE_READ,
    WORKSPACE_ADMIN_READ,
    INTELLIGENCE_READ,
    EVIDENCE_ACQUISITION_READ,
    EVIDENCE_ACQUISITION_MANAGE,
    PROVIDER_REPORTING_READ,
    PROVIDER_REPORTING_MANAGE,
    INVESTIGATION_READ,
    INVESTIGATION_INTAKE_CREATE,
    INVESTIGATION_INTAKE_READ,
    INVESTIGATION_TRIAGE,
    INVESTIGATION_AUTHORITY_READ,
    INVESTIGATION_AUTHORITY_MANAGE,
    INVESTIGATION_AUTHORITY_DECIDE,
    INVESTIGATION_SCOPE_READ,
    INVESTIGATION_SCOPE_MANAGE,
    INVESTIGATION_ASSIGNMENT_READ,
    INVESTIGATION_ASSIGNMENT_MANAGE,
    INVESTIGATION_CONFLICT_DECLARE,
    INVESTIGATION_CONFLICT_REVIEW,
    INVESTIGATION_PLAN_READ,
    INVESTIGATION_PLAN_MANAGE,
    INVESTIGATION_PLAN_REVIEW,
    INVESTIGATION_PLAN_DECIDE,
    INVESTIGATION_EVIDENCE_READ,
    INVESTIGATION_EVIDENCE_MANAGE,
    INVESTIGATION_EVIDENCE_COORDINATE,
    INVESTIGATION_PRESERVATION_MANAGE,
    INVESTIGATION_PRESERVATION_VERIFY,
    INVESTIGATION_DERIVED_EVIDENCE_APPROVE,
    INVESTIGATION_TEMPORAL_READ,
    INVESTIGATION_TEMPORAL_MANAGE,
    INVESTIGATION_TEMPORAL_RECONSTRUCT,
    INVESTIGATION_ANALYSIS_READ,
    INVESTIGATION_ANALYSIS_MANAGE,
    INVESTIGATION_ANALYSIS_REVIEW,
    INVESTIGATION_ACTION_READ,
    INVESTIGATION_ACTION_MANAGE,
    INVESTIGATION_ACTION_RESPOND,
    INVESTIGATION_ACTION_EVIDENCE_SUBMIT,
    INVESTIGATION_ACTION_COMPLETION_VALIDATE,
    INVESTIGATION_ACTION_RESOLUTION_ASSESS,
    INVESTIGATION_REPORT_READ,
    INVESTIGATION_REPORT_MANAGE,
    INVESTIGATION_REPORT_REVIEW,
    INVESTIGATION_REPORT_APPROVE,
)


V2_ROLE_INSTITUTIONAL_GOVERNOR: Final[str] = "institutional_governor"
V2_ROLE_EVIDENCE_OFFICER: Final[str] = "evidence_officer"
V2_ROLE_CLAIM_OPERATIONS_OFFICER: Final[str] = "claim_operations_officer"
V2_ROLE_VERIFICATION_OFFICER: Final[str] = "verification_officer"
V2_ROLE_INTELLIGENCE_ANALYST: Final[str] = "intelligence_analyst"
V2_ROLE_INDEPENDENT_REVIEWER: Final[str] = "independent_reviewer"
V2_ROLE_OBSERVER: Final[str] = "observer"

EXTERNAL_ROLE_REVIEWER: Final[str] = "external_reviewer"
EXTERNAL_ROLE_REFERENCE_PROVIDER: Final[str] = "reference_provider"
EXTERNAL_ROLE_COUNTERPARTY_REPRESENTATIVE: Final[str] = (
    "counterparty_representative"
)
EXTERNAL_ROLE_VALIDATOR: Final[str] = "external_validator"


# V1 compatibility mapping is intentionally narrow. It lets the current
# workspace owner/auditor participate in IEAN without importing V1
# capability constants into authorization_v2.
LEGACY_ROLE_TO_V2_RESPONSIBILITIES: Final[dict[str, frozenset[str]]] = {
    "owner": frozenset(
        {
            V2_ROLE_INSTITUTIONAL_GOVERNOR,
        }
    ),
    "operator": frozenset(
        {
            V2_ROLE_CLAIM_OPERATIONS_OFFICER,
        }
    ),
    "auditor": frozenset(
        {
            V2_ROLE_INDEPENDENT_REVIEWER,
        }
    ),
    "member": frozenset(
        {
            V2_ROLE_OBSERVER,
        }
    ),
}


ROLE_CAPABILITIES: Final[dict[str, frozenset[str]]] = {
    V2_ROLE_INSTITUTIONAL_GOVERNOR: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IDENTITY_READ,
            IDENTITY_MANAGE,
            MEMBERSHIP_READ,
            MEMBERSHIP_MANAGE,
            ROLE_READ,
            ROLE_MANAGE,
            DELEGATION_READ,
            DELEGATION_MANAGE,
            IEAN_PARTICIPANT_READ,
            IEAN_PARTICIPANT_MANAGE,
            IEAN_REQUEST_CREATE,
            IEAN_REQUEST_READ,
            IEAN_REQUEST_MANAGE,
            IEAN_REQUEST_REVOKE,
            IEAN_INVITATION_CREATE,
            IEAN_INVITATION_REVOKE,
            IEAN_SUBMISSION_READ,
            ADMIN_AUDIT_READ,
            INVESTIGATION_READ,
            INVESTIGATION_ASSIGNMENT_READ,
            INVESTIGATION_PLAN_READ,
            INVESTIGATION_INTAKE_CREATE,
            INVESTIGATION_INTAKE_READ,
            INVESTIGATION_TRIAGE,
            INVESTIGATION_AUTHORITY_READ,
            INVESTIGATION_AUTHORITY_MANAGE,
            INVESTIGATION_AUTHORITY_DECIDE,
            INVESTIGATION_SCOPE_READ,
            INVESTIGATION_SCOPE_MANAGE,
            INVESTIGATION_ASSIGNMENT_MANAGE,
            INVESTIGATION_CONFLICT_DECLARE,
            INVESTIGATION_CONFLICT_REVIEW,
            INVESTIGATION_PLAN_MANAGE,
            INVESTIGATION_PLAN_REVIEW,
            INVESTIGATION_PLAN_DECIDE,
            INVESTIGATION_EVIDENCE_READ,
            INVESTIGATION_EVIDENCE_MANAGE,
            INVESTIGATION_EVIDENCE_COORDINATE,
            INVESTIGATION_PRESERVATION_MANAGE,
            INVESTIGATION_PRESERVATION_VERIFY,
            INVESTIGATION_DERIVED_EVIDENCE_APPROVE,
    INVESTIGATION_TEMPORAL_READ,
    INVESTIGATION_TEMPORAL_MANAGE,
    INVESTIGATION_TEMPORAL_RECONSTRUCT,
            INVESTIGATION_ANALYSIS_READ,
            INVESTIGATION_ANALYSIS_MANAGE,
            INVESTIGATION_ANALYSIS_REVIEW,
            INVESTIGATION_ACTION_READ,
            INVESTIGATION_ACTION_MANAGE,
            INVESTIGATION_ACTION_RESPOND,
            INVESTIGATION_ACTION_EVIDENCE_SUBMIT,
            INVESTIGATION_ACTION_COMPLETION_VALIDATE,
            INVESTIGATION_ACTION_RESOLUTION_ASSESS,
    INVESTIGATION_REPORT_READ,
    INVESTIGATION_REPORT_MANAGE,
    INVESTIGATION_REPORT_REVIEW,
    INVESTIGATION_REPORT_APPROVE,
        }
    ),
    V2_ROLE_EVIDENCE_OFFICER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
            IEAN_PARTICIPANT_MANAGE,
            IEAN_REQUEST_CREATE,
            IEAN_REQUEST_READ,
            IEAN_REQUEST_MANAGE,
            IEAN_REQUEST_REVOKE,
            IEAN_INVITATION_CREATE,
            IEAN_INVITATION_REVOKE,
            IEAN_SUBMISSION_READ,
            IEAN_SUBMISSION_REVIEW,
            ADMIN_AUDIT_READ,
            INVESTIGATION_READ,
            INVESTIGATION_ASSIGNMENT_READ,
            INVESTIGATION_PLAN_READ,
            INVESTIGATION_INTAKE_CREATE,
            INVESTIGATION_INTAKE_READ,
            INVESTIGATION_AUTHORITY_READ,
            INVESTIGATION_SCOPE_READ,
            INVESTIGATION_ASSIGNMENT_READ,
            INVESTIGATION_PLAN_READ,
            INVESTIGATION_EVIDENCE_READ,
            INVESTIGATION_EVIDENCE_MANAGE,
            INVESTIGATION_EVIDENCE_COORDINATE,
            INVESTIGATION_PRESERVATION_MANAGE,
            INVESTIGATION_ANALYSIS_READ,
            INVESTIGATION_ACTION_READ,
            INVESTIGATION_ACTION_EVIDENCE_SUBMIT,
        }
    ),
    V2_ROLE_CLAIM_OPERATIONS_OFFICER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
            IEAN_REQUEST_CREATE,
            IEAN_REQUEST_READ,
            IEAN_SUBMISSION_READ,
            INVESTIGATION_READ,
            INVESTIGATION_ASSIGNMENT_READ,
            INVESTIGATION_PLAN_READ,
            INVESTIGATION_INTAKE_CREATE,
            INVESTIGATION_INTAKE_READ,
            INVESTIGATION_TRIAGE,
            INVESTIGATION_AUTHORITY_READ,
            INVESTIGATION_AUTHORITY_MANAGE,
            INVESTIGATION_SCOPE_READ,
            INVESTIGATION_SCOPE_MANAGE,
            INVESTIGATION_ASSIGNMENT_MANAGE,
            INVESTIGATION_PLAN_MANAGE,
            INVESTIGATION_CONFLICT_DECLARE,
            INVESTIGATION_EVIDENCE_READ,
            INVESTIGATION_ANALYSIS_READ,
            INVESTIGATION_ACTION_READ,
            INVESTIGATION_ACTION_MANAGE,
            INVESTIGATION_ACTION_RESPOND,
            INVESTIGATION_ACTION_EVIDENCE_SUBMIT,
        }
    ),
    V2_ROLE_VERIFICATION_OFFICER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
            IEAN_REQUEST_READ,
            IEAN_SUBMISSION_READ,
            IEAN_SUBMISSION_REVIEW,
            INVESTIGATION_READ,
            INVESTIGATION_AUTHORITY_READ,
            INVESTIGATION_SCOPE_READ,
            INVESTIGATION_ASSIGNMENT_READ,
            INVESTIGATION_PLAN_READ,
            INVESTIGATION_EVIDENCE_READ,
            INVESTIGATION_PRESERVATION_VERIFY,
            INVESTIGATION_DERIVED_EVIDENCE_APPROVE,
            INVESTIGATION_ACTION_COMPLETION_VALIDATE,
    INVESTIGATION_TEMPORAL_READ,
    INVESTIGATION_TEMPORAL_MANAGE,
    INVESTIGATION_TEMPORAL_RECONSTRUCT,
        }
    ),
    V2_ROLE_INTELLIGENCE_ANALYST: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
            IEAN_REQUEST_READ,
            IEAN_SUBMISSION_READ,
            INVESTIGATION_READ,
            INVESTIGATION_AUTHORITY_READ,
            INVESTIGATION_SCOPE_READ,
            INVESTIGATION_ASSIGNMENT_READ,
            INVESTIGATION_PLAN_READ,
            INVESTIGATION_PLAN_MANAGE,
            INVESTIGATION_CONFLICT_DECLARE,
            INVESTIGATION_EVIDENCE_READ,
            INVESTIGATION_EVIDENCE_MANAGE,
            INVESTIGATION_EVIDENCE_COORDINATE,
            INVESTIGATION_TEMPORAL_READ,
            INVESTIGATION_TEMPORAL_MANAGE,
            INVESTIGATION_TEMPORAL_RECONSTRUCT,
            INVESTIGATION_ANALYSIS_READ,
            INVESTIGATION_ANALYSIS_MANAGE,
            INVESTIGATION_ACTION_READ,
            INVESTIGATION_ACTION_MANAGE,
            INVESTIGATION_ACTION_EVIDENCE_SUBMIT,
        }
    ),
    V2_ROLE_INDEPENDENT_REVIEWER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_REQUEST_READ,
            IEAN_SUBMISSION_READ,
            IEAN_SUBMISSION_REVIEW,
            INVESTIGATION_READ,
            INVESTIGATION_AUTHORITY_READ,
            INVESTIGATION_AUTHORITY_DECIDE,
            INVESTIGATION_SCOPE_READ,
            INVESTIGATION_ASSIGNMENT_READ,
            INVESTIGATION_CONFLICT_DECLARE,
            INVESTIGATION_CONFLICT_REVIEW,
            INVESTIGATION_PLAN_READ,
            INVESTIGATION_PLAN_REVIEW,
            INVESTIGATION_PLAN_DECIDE,
            INVESTIGATION_EVIDENCE_READ,
            INVESTIGATION_PRESERVATION_VERIFY,
            INVESTIGATION_DERIVED_EVIDENCE_APPROVE,
    INVESTIGATION_TEMPORAL_READ,
    INVESTIGATION_TEMPORAL_MANAGE,
    INVESTIGATION_TEMPORAL_RECONSTRUCT,
            INVESTIGATION_ANALYSIS_READ,
            INVESTIGATION_ANALYSIS_REVIEW,
            INVESTIGATION_ACTION_READ,
            INVESTIGATION_ACTION_COMPLETION_VALIDATE,
            INVESTIGATION_ACTION_RESOLUTION_ASSESS,
    INVESTIGATION_REPORT_READ,
    INVESTIGATION_REPORT_MANAGE,
    INVESTIGATION_REPORT_REVIEW,
    INVESTIGATION_REPORT_APPROVE,
        }
    ),
    V2_ROLE_OBSERVER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
            INVESTIGATION_READ,
            INVESTIGATION_AUTHORITY_READ,
            INVESTIGATION_SCOPE_READ,
            INVESTIGATION_ASSIGNMENT_READ,
            INVESTIGATION_PLAN_READ,
            INVESTIGATION_EVIDENCE_READ,
            INVESTIGATION_TEMPORAL_READ,
            INVESTIGATION_ACTION_READ,
        }
    ),
    EXTERNAL_ROLE_REVIEWER: frozenset({}),
    EXTERNAL_ROLE_REFERENCE_PROVIDER: frozenset({}),
    EXTERNAL_ROLE_COUNTERPARTY_REPRESENTATIVE: frozenset({}),
    EXTERNAL_ROLE_VALIDATOR: frozenset({}),
}


# Workspace-wide presentation/configuration settings (including display timezone)
# are controlled by the Institutional Governor role. This does not grant access
# to membership, roles, billing, entitlements or other administration domains.
ROLE_CAPABILITIES[V2_ROLE_INSTITUTIONAL_GOVERNOR] = (
    ROLE_CAPABILITIES[V2_ROLE_INSTITUTIONAL_GOVERNOR]
    | frozenset({WORKSPACE_SETTINGS_MANAGE})
)


# Report capabilities are workspace-level prerequisites only. IIS Case Access
# Policy still enforces case assignment, purpose, clearance and separation.
ROLE_CAPABILITIES.update({
    V2_ROLE_INSTITUTIONAL_GOVERNOR: ROLE_CAPABILITIES[V2_ROLE_INSTITUTIONAL_GOVERNOR] | frozenset({
        INVESTIGATION_REPORT_READ, INVESTIGATION_REPORT_MANAGE, INVESTIGATION_REPORT_APPROVE,
    }),
    V2_ROLE_EVIDENCE_OFFICER: ROLE_CAPABILITIES[V2_ROLE_EVIDENCE_OFFICER] | frozenset({
        INVESTIGATION_REPORT_READ,
    }),
    V2_ROLE_CLAIM_OPERATIONS_OFFICER: ROLE_CAPABILITIES[V2_ROLE_CLAIM_OPERATIONS_OFFICER] | frozenset({
        INVESTIGATION_REPORT_READ, INVESTIGATION_REPORT_MANAGE,
    }),
    V2_ROLE_VERIFICATION_OFFICER: ROLE_CAPABILITIES[V2_ROLE_VERIFICATION_OFFICER] | frozenset({
        INVESTIGATION_REPORT_READ,
    }),
    V2_ROLE_INTELLIGENCE_ANALYST: ROLE_CAPABILITIES[V2_ROLE_INTELLIGENCE_ANALYST] | frozenset({
        INVESTIGATION_REPORT_READ, INVESTIGATION_REPORT_MANAGE,
    }),
    V2_ROLE_INDEPENDENT_REVIEWER: ROLE_CAPABILITIES[V2_ROLE_INDEPENDENT_REVIEWER] | frozenset({
        INVESTIGATION_REPORT_READ, INVESTIGATION_REPORT_REVIEW,
    }),
    V2_ROLE_OBSERVER: ROLE_CAPABILITIES[V2_ROLE_OBSERVER] | frozenset({
        INVESTIGATION_REPORT_READ,
    }),
})


# Evidence Acquisition and Provider Reporting expose operational connection
# and source metadata. Management is limited to Institutional Governor and
# Evidence Officer. Claim Operations receives read-only access because the
# existing operator-to-Claim-Operations bridge needs visibility without
# connection-management authority. Other roles receive no implicit access.
# These workspace grants do not replace object-level or bridge-token checks.
ROLE_CAPABILITIES.update({
    V2_ROLE_INSTITUTIONAL_GOVERNOR: ROLE_CAPABILITIES[V2_ROLE_INSTITUTIONAL_GOVERNOR] | frozenset({
        EVIDENCE_ACQUISITION_READ,
        EVIDENCE_ACQUISITION_MANAGE,
        PROVIDER_REPORTING_READ,
        PROVIDER_REPORTING_MANAGE,
    }),
    V2_ROLE_EVIDENCE_OFFICER: ROLE_CAPABILITIES[V2_ROLE_EVIDENCE_OFFICER] | frozenset({
        EVIDENCE_ACQUISITION_READ,
        EVIDENCE_ACQUISITION_MANAGE,
        PROVIDER_REPORTING_READ,
        PROVIDER_REPORTING_MANAGE,
    }),
    V2_ROLE_CLAIM_OPERATIONS_OFFICER: ROLE_CAPABILITIES[V2_ROLE_CLAIM_OPERATIONS_OFFICER] | frozenset({
        EVIDENCE_ACQUISITION_READ,
        PROVIDER_REPORTING_READ,
    }),
})


@dataclass(frozen=True, slots=True)
class PolicyDefinition:
    name: str
    required_capabilities: frozenset[str]


POLICY_REGISTRY: Final[dict[str, PolicyDefinition]] = {
    "intelligence.read": PolicyDefinition(
        name="intelligence.read",
        required_capabilities=frozenset({INTELLIGENCE_READ}),
    ),
    "investigation.read": PolicyDefinition(
        name="investigation.read",
        required_capabilities=frozenset({INVESTIGATION_READ}),
    ),
    "investigation.report.read": PolicyDefinition(
        name="investigation.report.read",
        required_capabilities=frozenset({INVESTIGATION_REPORT_READ}),
    ),
    "investigation.report.manage": PolicyDefinition(
        name="investigation.report.manage",
        required_capabilities=frozenset({INVESTIGATION_REPORT_MANAGE}),
    ),
    "investigation.report.review": PolicyDefinition(
        name="investigation.report.review",
        required_capabilities=frozenset({INVESTIGATION_REPORT_REVIEW}),
    ),
    "investigation.report.approve": PolicyDefinition(
        name="investigation.report.approve",
        required_capabilities=frozenset({INVESTIGATION_REPORT_APPROVE}),
    ),
    "investigation.intake.create": PolicyDefinition(
        name="investigation.intake.create",
        required_capabilities=frozenset({INVESTIGATION_INTAKE_CREATE}),
    ),
    "investigation.intake.read": PolicyDefinition(
        name="investigation.intake.read",
        required_capabilities=frozenset({INVESTIGATION_INTAKE_READ}),
    ),
    "investigation.triage": PolicyDefinition(
        name="investigation.triage",
        required_capabilities=frozenset({INVESTIGATION_TRIAGE}),
    ),
    "investigation.authority.read": PolicyDefinition(
        name="investigation.authority.read",
        required_capabilities=frozenset({INVESTIGATION_AUTHORITY_READ}),
    ),
    "investigation.authority.manage": PolicyDefinition(
        name="investigation.authority.manage",
        required_capabilities=frozenset({INVESTIGATION_AUTHORITY_MANAGE}),
    ),
    "investigation.authority.decide": PolicyDefinition(
        name="investigation.authority.decide",
        required_capabilities=frozenset({INVESTIGATION_AUTHORITY_DECIDE}),
    ),
    "investigation.scope.read": PolicyDefinition(
        name="investigation.scope.read",
        required_capabilities=frozenset({INVESTIGATION_SCOPE_READ}),
    ),
    "investigation.scope.manage": PolicyDefinition(
        name="investigation.scope.manage",
        required_capabilities=frozenset({INVESTIGATION_SCOPE_MANAGE}),
    ),
    "investigation.assignment.read": PolicyDefinition(
        name="investigation.assignment.read",
        required_capabilities=frozenset({INVESTIGATION_ASSIGNMENT_READ}),
    ),
    "investigation.assignment.manage": PolicyDefinition(
        name="investigation.assignment.manage",
        required_capabilities=frozenset({INVESTIGATION_ASSIGNMENT_MANAGE}),
    ),
    "investigation.conflict.declare": PolicyDefinition(
        name="investigation.conflict.declare",
        required_capabilities=frozenset({INVESTIGATION_CONFLICT_DECLARE}),
    ),
    "investigation.conflict.review": PolicyDefinition(
        name="investigation.conflict.review",
        required_capabilities=frozenset({INVESTIGATION_CONFLICT_REVIEW}),
    ),
    "investigation.plan.read": PolicyDefinition(
        name="investigation.plan.read",
        required_capabilities=frozenset({INVESTIGATION_PLAN_READ}),
    ),
    "investigation.plan.manage": PolicyDefinition(
        name="investigation.plan.manage",
        required_capabilities=frozenset({INVESTIGATION_PLAN_MANAGE}),
    ),
    "investigation.plan.review": PolicyDefinition(
        name="investigation.plan.review",
        required_capabilities=frozenset({INVESTIGATION_PLAN_REVIEW}),
    ),
    "investigation.plan.decide": PolicyDefinition(
        name="investigation.plan.decide",
        required_capabilities=frozenset({INVESTIGATION_PLAN_DECIDE}),
    ),
    "investigation.evidence.read": PolicyDefinition(
        name="investigation.evidence.read",
        required_capabilities=frozenset({INVESTIGATION_EVIDENCE_READ}),
    ),
    "investigation.evidence.manage": PolicyDefinition(
        name="investigation.evidence.manage",
        required_capabilities=frozenset({INVESTIGATION_EVIDENCE_MANAGE}),
    ),
    "investigation.evidence.coordinate": PolicyDefinition(
        name="investigation.evidence.coordinate",
        required_capabilities=frozenset({INVESTIGATION_EVIDENCE_COORDINATE}),
    ),
    "investigation.preservation.manage": PolicyDefinition(
        name="investigation.preservation.manage",
        required_capabilities=frozenset({INVESTIGATION_PRESERVATION_MANAGE}),
    ),
    "investigation.preservation.verify": PolicyDefinition(
        name="investigation.preservation.verify",
        required_capabilities=frozenset({INVESTIGATION_PRESERVATION_VERIFY}),
    ),
    "investigation.derived_evidence.approve": PolicyDefinition(
        name="investigation.derived_evidence.approve",
        required_capabilities=frozenset({INVESTIGATION_DERIVED_EVIDENCE_APPROVE}),
    ),
    "investigation.temporal.read": PolicyDefinition(
        name="investigation.temporal.read",
        required_capabilities=frozenset({INVESTIGATION_TEMPORAL_READ}),
    ),
    "investigation.temporal.manage": PolicyDefinition(
        name="investigation.temporal.manage",
        required_capabilities=frozenset({INVESTIGATION_TEMPORAL_MANAGE}),
    ),
    "investigation.temporal.reconstruct": PolicyDefinition(
        name="investigation.temporal.reconstruct",
        required_capabilities=frozenset({INVESTIGATION_TEMPORAL_RECONSTRUCT}),
    ),
    "investigation.analysis.read": PolicyDefinition(
        name="investigation.analysis.read",
        required_capabilities=frozenset({INVESTIGATION_ANALYSIS_READ}),
    ),
    "investigation.analysis.manage": PolicyDefinition(
        name="investigation.analysis.manage",
        required_capabilities=frozenset({INVESTIGATION_ANALYSIS_MANAGE}),
    ),
    "investigation.analysis.review": PolicyDefinition(
        name="investigation.analysis.review",
        required_capabilities=frozenset({INVESTIGATION_ANALYSIS_REVIEW}),
    ),
    "investigation.action.read": PolicyDefinition(
        name="investigation.action.read",
        required_capabilities=frozenset({INVESTIGATION_ACTION_READ}),
    ),
    "investigation.action.manage": PolicyDefinition(
        name="investigation.action.manage",
        required_capabilities=frozenset({INVESTIGATION_ACTION_MANAGE}),
    ),
    "investigation.action.respond": PolicyDefinition(
        name="investigation.action.respond",
        required_capabilities=frozenset({INVESTIGATION_ACTION_RESPOND}),
    ),
    "investigation.action.evidence.submit": PolicyDefinition(
        name="investigation.action.evidence.submit",
        required_capabilities=frozenset({INVESTIGATION_ACTION_EVIDENCE_SUBMIT}),
    ),
    "investigation.action.completion.validate": PolicyDefinition(
        name="investigation.action.completion.validate",
        required_capabilities=frozenset({INVESTIGATION_ACTION_COMPLETION_VALIDATE}),
    ),
    "investigation.action.resolution.assess": PolicyDefinition(
        name="investigation.action.resolution.assess",
        required_capabilities=frozenset({INVESTIGATION_ACTION_RESOLUTION_ASSESS}),
    ),
    "iean.participant.read": PolicyDefinition(
        name="iean.participant.read",
        required_capabilities=frozenset({IEAN_PARTICIPANT_READ}),
    ),
    "iean.participant.manage": PolicyDefinition(
        name="iean.participant.manage",
        required_capabilities=frozenset({IEAN_PARTICIPANT_MANAGE}),
    ),
    "iean.request.create": PolicyDefinition(
        name="iean.request.create",
        required_capabilities=frozenset({IEAN_REQUEST_CREATE}),
    ),
    "iean.request.read": PolicyDefinition(
        name="iean.request.read",
        required_capabilities=frozenset({IEAN_REQUEST_READ}),
    ),
    "iean.request.manage": PolicyDefinition(
        name="iean.request.manage",
        required_capabilities=frozenset({IEAN_REQUEST_MANAGE}),
    ),
    "iean.request.revoke": PolicyDefinition(
        name="iean.request.revoke",
        required_capabilities=frozenset({IEAN_REQUEST_REVOKE}),
    ),
    "iean.invitation.create": PolicyDefinition(
        name="iean.invitation.create",
        required_capabilities=frozenset({IEAN_INVITATION_CREATE}),
    ),
    "iean.invitation.revoke": PolicyDefinition(
        name="iean.invitation.revoke",
        required_capabilities=frozenset({IEAN_INVITATION_REVOKE}),
    ),
    "iean.submission.read": PolicyDefinition(
        name="iean.submission.read",
        required_capabilities=frozenset({IEAN_SUBMISSION_READ}),
    ),
    "iean.submission.review": PolicyDefinition(
        name="iean.submission.review",
        required_capabilities=frozenset({IEAN_SUBMISSION_REVIEW}),
    ),
    "identity.read": PolicyDefinition(
        name="identity.read",
        required_capabilities=frozenset({IDENTITY_READ}),
    ),
    "identity.manage": PolicyDefinition(
        name="identity.manage",
        required_capabilities=frozenset({IDENTITY_MANAGE}),
    ),
    "membership.read": PolicyDefinition(
        name="membership.read",
        required_capabilities=frozenset({MEMBERSHIP_READ}),
    ),
    "membership.manage": PolicyDefinition(
        name="membership.manage",
        required_capabilities=frozenset({MEMBERSHIP_MANAGE}),
    ),
    "role.read": PolicyDefinition(
        name="role.read",
        required_capabilities=frozenset({ROLE_READ}),
    ),
    "role.manage": PolicyDefinition(
        name="role.manage",
        required_capabilities=frozenset({ROLE_MANAGE}),
    ),
    "delegation.read": PolicyDefinition(
        name="delegation.read",
        required_capabilities=frozenset({DELEGATION_READ}),
    ),
    "delegation.manage": PolicyDefinition(
        name="delegation.manage",
        required_capabilities=frozenset({DELEGATION_MANAGE}),
    ),
    "admin.audit.read": PolicyDefinition(
        name="admin.audit.read",
        required_capabilities=frozenset({ADMIN_AUDIT_READ}),
    ),
    "billing.read": PolicyDefinition(
        name="billing.read",
        required_capabilities=frozenset({BILLING_READ}),
    ),
    "billing.checkout.create": PolicyDefinition(
        name="billing.checkout.create",
        required_capabilities=frozenset({BILLING_CHECKOUT_CREATE}),
    ),
    "billing.subscription.cancel": PolicyDefinition(
        name="billing.subscription.cancel",
        required_capabilities=frozenset({BILLING_SUBSCRIPTION_CANCEL}),
    ),
    "evidence.acquisition.read": PolicyDefinition(
        name="evidence.acquisition.read",
        required_capabilities=frozenset({EVIDENCE_ACQUISITION_READ}),
    ),
    "evidence.acquisition.manage": PolicyDefinition(
        name="evidence.acquisition.manage",
        required_capabilities=frozenset({EVIDENCE_ACQUISITION_MANAGE}),
    ),
    "provider.reporting.read": PolicyDefinition(
        name="provider.reporting.read",
        required_capabilities=frozenset({PROVIDER_REPORTING_READ}),
    ),
    "provider.reporting.manage": PolicyDefinition(
        name="provider.reporting.manage",
        required_capabilities=frozenset({PROVIDER_REPORTING_MANAGE}),
    ),
}


def responsibilities_for_legacy_role(role: str) -> frozenset[str]:
    return LEGACY_ROLE_TO_V2_RESPONSIBILITIES.get(
        str(role).strip().lower(),
        frozenset(),
    )


def capabilities_for_responsibilities(
    responsibilities: frozenset[str],
) -> frozenset[str]:
    combined: set[str] = set()
    for responsibility in responsibilities:
        combined.update(ROLE_CAPABILITIES.get(responsibility, frozenset()))
    return frozenset(combined)
