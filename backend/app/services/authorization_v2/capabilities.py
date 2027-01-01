from __future__ import annotations

from typing import Final


# Canonical V2 capability vocabulary.
# Values are stable machine identifiers; display labels belong to the UI.
WORKSPACE_ADMIN_READ: Final[str] = "workspace.admin.read"

IDENTITY_READ: Final[str] = "identity.read"
IDENTITY_MANAGE: Final[str] = "identity.manage"
WORKSPACE_SETTINGS_MANAGE: Final[str] = "workspace.settings.manage"

# Data Governance V2 — record classification and retention-policy drafting.
DATA_GOVERNANCE_READ: Final[str] = "data_governance.read"
DATA_GOVERNANCE_CLASSIFICATION_MANAGE: Final[str] = "data_governance.classification.manage"
DATA_GOVERNANCE_RETENTION_MANAGE: Final[str] = "data_governance.retention.manage"
DATA_GOVERNANCE_DISPOSITION_REQUEST: Final[str] = "data_governance.disposition.request"
DATA_GOVERNANCE_DISPOSITION_DECIDE: Final[str] = "data_governance.disposition.decide"
DATA_GOVERNANCE_DISPOSITION_EXECUTE: Final[str] = "data_governance.disposition.execute"

MEMBERSHIP_READ: Final[str] = "membership.read"
MEMBERSHIP_MANAGE: Final[str] = "membership.manage"
MEMBERSHIP_ADMINISTER: Final[str] = "membership.administer"

ROLE_READ: Final[str] = "role.read"
ROLE_MANAGE: Final[str] = "role.manage"

DELEGATION_READ: Final[str] = "delegation.read"
DELEGATION_MANAGE: Final[str] = "delegation.manage"

# IEAN: governed external evidence participation.
IEAN_PARTICIPANT_READ: Final[str] = "iean.participant.read"
IEAN_PARTICIPANT_MANAGE: Final[str] = "iean.participant.manage"

IEAN_REQUEST_CREATE: Final[str] = "iean.request.create"
IEAN_REQUEST_READ: Final[str] = "iean.request.read"
IEAN_REQUEST_MANAGE: Final[str] = "iean.request.manage"
IEAN_REQUEST_REVOKE: Final[str] = "iean.request.revoke"

IEAN_INVITATION_CREATE: Final[str] = "iean.invitation.create"
IEAN_INVITATION_REVOKE: Final[str] = "iean.invitation.revoke"

IEAN_SUBMISSION_CREATE: Final[str] = "iean.submission.create"
IEAN_SUBMISSION_READ: Final[str] = "iean.submission.read"
IEAN_SUBMISSION_REVIEW: Final[str] = "iean.submission.review"

# Administrative audit visibility.
ADMIN_AUDIT_READ: Final[str] = "admin.audit.read"

# Administration V2 access-governance capabilities. Registering a capability
# does not grant it to a principal; policies/grants must assign it explicitly.
ACCESS_PROFILE_READ: Final[str] = "access_profile.read"
ACCESS_PROFILE_MANAGE: Final[str] = "access_profile.manage"
ACCESS_ASSIGNMENT_READ: Final[str] = "access_assignment.read"
ACCESS_ASSIGNMENT_MANAGE: Final[str] = "access_assignment.manage"
DOMAIN_ACCESS_READ: Final[str] = "domain_access.read"
DOMAIN_ACCESS_MANAGE: Final[str] = "domain_access.manage"
ELEVATED_PERMISSION_READ: Final[str] = "elevated_permission.read"
ELEVATED_PERMISSION_MANAGE: Final[str] = "elevated_permission.manage"
ACCESS_REVIEW_READ: Final[str] = "access_review.read"
ACCESS_REVIEW_MANAGE: Final[str] = "access_review.manage"

# Future V2 surfaces reserve capability identifiers without assigning them
# to legacy roles during the IEAN foundation phase.
CLAIMS_READ: Final[str] = "claims.read"
CLAIMS_MANAGE: Final[str] = "claims.manage"
VERIFICATION_READ: Final[str] = "verification.read"
VERIFICATION_EXECUTE: Final[str] = "verification.execute"
INTELLIGENCE_READ: Final[str] = "intelligence.read"

# Feedback Centre shared visibility is a workspace capability; no profile receives it by default.
FEEDBACK_SHARED_READ: Final[str] = "feedback.shared.read"

# Billing V2 workspace capabilities. Actor grants remain Administration V2-owned.
BILLING_READ: Final[str] = "billing.read"
BILLING_CHECKOUT_CREATE: Final[str] = "billing.checkout.create"
BILLING_SUBSCRIPTION_CANCEL: Final[str] = "billing.subscription.cancel"

# Platform-level workspace capabilities for Evidence Acquisition and
# Provider Reporting. These grants are prerequisites only; endpoint-specific
# resource checks and provider credential boundaries remain mandatory.
EVIDENCE_ACQUISITION_READ: Final[str] = "evidence.acquisition.read"
EVIDENCE_ACQUISITION_MANAGE: Final[str] = "evidence.acquisition.manage"
PROVIDER_REPORTING_READ: Final[str] = "provider.reporting.read"
PROVIDER_REPORTING_MANAGE: Final[str] = "provider.reporting.manage"

# IIS V2 workspace-level capability prerequisites. Case-specific access is
# always enforced separately by the IIS Case Access Policy.
INVESTIGATION_READ: Final[str] = "investigation.read"
INVESTIGATION_INTAKE_CREATE: Final[str] = "investigation.intake.create"
INVESTIGATION_INTAKE_READ: Final[str] = "investigation.intake.read"
INVESTIGATION_TRIAGE: Final[str] = "investigation.triage"
INVESTIGATION_AUTHORITY_READ: Final[str] = "investigation.authority.read"
INVESTIGATION_AUTHORITY_MANAGE: Final[str] = "investigation.authority.manage"
INVESTIGATION_AUTHORITY_DECIDE: Final[str] = "investigation.authority.decide"
INVESTIGATION_SCOPE_READ: Final[str] = "investigation.scope.read"
INVESTIGATION_SCOPE_MANAGE: Final[str] = "investigation.scope.manage"
INVESTIGATION_ASSIGNMENT_READ: Final[str] = "investigation.assignment.read"
INVESTIGATION_ASSIGNMENT_MANAGE: Final[str] = "investigation.assignment.manage"
INVESTIGATION_CONFLICT_DECLARE: Final[str] = "investigation.conflict.declare"
INVESTIGATION_CONFLICT_REVIEW: Final[str] = "investigation.conflict.review"
INVESTIGATION_PLAN_READ: Final[str] = "investigation.plan.read"
INVESTIGATION_PLAN_MANAGE: Final[str] = "investigation.plan.manage"
INVESTIGATION_PLAN_REVIEW: Final[str] = "investigation.plan.review"
INVESTIGATION_PLAN_DECIDE: Final[str] = "investigation.plan.decide"
INVESTIGATION_EVIDENCE_READ: Final[str] = "investigation.evidence.read"
INVESTIGATION_EVIDENCE_MANAGE: Final[str] = "investigation.evidence.manage"
INVESTIGATION_EVIDENCE_COORDINATE: Final[str] = "investigation.evidence.coordinate"
INVESTIGATION_PRESERVATION_MANAGE: Final[str] = "investigation.preservation.manage"
INVESTIGATION_PRESERVATION_VERIFY: Final[str] = "investigation.preservation.verify"
INVESTIGATION_DERIVED_EVIDENCE_APPROVE: Final[str] = "investigation.derived_evidence.approve"
INVESTIGATION_TEMPORAL_READ: Final[str] = "investigation.temporal.read"
INVESTIGATION_TEMPORAL_MANAGE: Final[str] = "investigation.temporal.manage"
INVESTIGATION_TEMPORAL_RECONSTRUCT: Final[str] = "investigation.temporal.reconstruct"
INVESTIGATION_ANALYSIS_READ: Final[str] = "investigation.analysis.read"
INVESTIGATION_ANALYSIS_MANAGE: Final[str] = "investigation.analysis.manage"
INVESTIGATION_ANALYSIS_REVIEW: Final[str] = "investigation.analysis.review"

# IIS-07 corrective-action API capabilities. IIS case assignment remains an
# additional mandatory authorization boundary for every action operation.
INVESTIGATION_ACTION_READ: Final[str] = "investigation.action.read"
INVESTIGATION_ACTION_MANAGE: Final[str] = "investigation.action.manage"
INVESTIGATION_ACTION_RESPOND: Final[str] = "investigation.action.respond"
INVESTIGATION_ACTION_EVIDENCE_SUBMIT: Final[str] = "investigation.action.evidence.submit"
INVESTIGATION_ACTION_COMPLETION_VALIDATE: Final[str] = "investigation.action.completion.validate"
INVESTIGATION_ACTION_RESOLUTION_ASSESS: Final[str] = "investigation.action.resolution.assess"

# IIS-08-02 investigation report contract and decision capabilities.
INVESTIGATION_REPORT_READ: Final[str] = "investigation.report.read"
INVESTIGATION_REPORT_MANAGE: Final[str] = "investigation.report.manage"
INVESTIGATION_REPORT_REVIEW: Final[str] = "investigation.report.review"
INVESTIGATION_REPORT_APPROVE: Final[str] = "investigation.report.approve"

ALL_CAPABILITIES: Final[frozenset[str]] = frozenset(
    {
        WORKSPACE_ADMIN_READ,
        IDENTITY_READ,
        IDENTITY_MANAGE,
        WORKSPACE_SETTINGS_MANAGE,
        DATA_GOVERNANCE_READ,
        DATA_GOVERNANCE_CLASSIFICATION_MANAGE,
        DATA_GOVERNANCE_RETENTION_MANAGE,
        DATA_GOVERNANCE_DISPOSITION_REQUEST,
        DATA_GOVERNANCE_DISPOSITION_DECIDE,
        DATA_GOVERNANCE_DISPOSITION_EXECUTE,
        MEMBERSHIP_READ,
        MEMBERSHIP_MANAGE,
        MEMBERSHIP_ADMINISTER,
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
        IEAN_SUBMISSION_CREATE,
        IEAN_SUBMISSION_READ,
        IEAN_SUBMISSION_REVIEW,
        ADMIN_AUDIT_READ,
        ACCESS_PROFILE_READ,
        ACCESS_PROFILE_MANAGE,
        ACCESS_ASSIGNMENT_READ,
        ACCESS_ASSIGNMENT_MANAGE,
        DOMAIN_ACCESS_READ,
        DOMAIN_ACCESS_MANAGE,
        ELEVATED_PERMISSION_READ,
        ELEVATED_PERMISSION_MANAGE,
        ACCESS_REVIEW_READ,
        ACCESS_REVIEW_MANAGE,
        CLAIMS_READ,
        CLAIMS_MANAGE,
        VERIFICATION_READ,
        VERIFICATION_EXECUTE,
        INTELLIGENCE_READ,
        FEEDBACK_SHARED_READ,
        BILLING_READ,
        BILLING_CHECKOUT_CREATE,
        BILLING_SUBSCRIPTION_CANCEL,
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
    }
)


def normalize_capability(value: str) -> str:
    capability = str(value).strip().lower()
    if capability not in ALL_CAPABILITIES:
        raise ValueError(f"Unknown V2 capability: {value!r}")
    return capability
