from .profile_service import (
    PTLConflict,
    PTLNotFound,
    PTLValidationError,
    create_draft_snapshot,
    create_account_subject,
    list_account_subject_candidates,
    create_publication_draft,
    create_relationship,
    create_subject,
    end_relationship,
    get_profile_configuration,
    get_relationship_graph,
    get_subject,
    list_publication_drafts,
    list_relationships,
    list_subjects,
    set_profile_configuration,
    update_subject,
)

__all__ = [
    "PTLConflict",
    "PTLNotFound",
    "PTLValidationError",
    "create_draft_snapshot",
    "create_account_subject",
    "list_account_subject_candidates",
    "create_publication_draft",
    "create_relationship",
    "create_subject",
    "end_relationship",
    "get_profile_configuration",
    "get_relationship_graph",
    "get_subject",
    "list_publication_drafts",
    "list_relationships",
    "list_subjects",
    "set_profile_configuration",
    "update_subject",
]
from .public_claims_service import (
    PTLClaimSourceUnavailable,
    list_public_claim_records,
    get_public_claim_cei_detail,
)

__all__ += [
    "PTLClaimSourceUnavailable",
    "list_public_claim_records",
    "get_public_claim_cei_detail",
]

from .evidence_transparency_service import (
    PTLEvidenceNotFound,
    PTLEvidenceSourceUnavailable,
    get_public_claim_evidence_transparency,
)

__all__ += [
    "PTLEvidenceNotFound",
    "PTLEvidenceSourceUnavailable",
    "get_public_claim_evidence_transparency",
]

from .trust_intelligence_disclosure_service import (
    PTLTrustIntelligenceNotFound,
    PTLTrustIntelligenceSourceUnavailable,
    get_public_claim_trust_intelligence_disclosure,
)

__all__ += [
    "PTLTrustIntelligenceNotFound",
    "PTLTrustIntelligenceSourceUnavailable",
    "get_public_claim_trust_intelligence_disclosure",
]

from .historical_profile_intelligence_service import (
    PTLHistoricalIntelligenceNotFound,
    PTLHistoricalIntelligenceSourceUnavailable,
    get_public_claim_historical_profile_intelligence,
)

__all__ += [
    "PTLHistoricalIntelligenceNotFound",
    "PTLHistoricalIntelligenceSourceUnavailable",
    "get_public_claim_historical_profile_intelligence",
]

from .investigation_disclosure_handoff_service import (
    PTLIISHandoffNotFound,
    PTLIISHandoffIntegrityNotEstablished,
    PTLIISHandoffSourceUnavailable,
    list_ptl_iis_disclosure_handoffs,
    get_ptl_iis_disclosure_handoff,
)

__all__ += [
    "PTLIISHandoffNotFound",
    "PTLIISHandoffIntegrityNotEstablished",
    "PTLIISHandoffSourceUnavailable",
    "list_ptl_iis_disclosure_handoffs",
    "get_ptl_iis_disclosure_handoff",
]

# Artifact generation imports the full reporting/PDF stack. Keep the public
# package exports compatible, but resolve those names only when a caller
# explicitly requests an artifact operation.
_ARTIFACT_SERVICE_EXPORTS = frozenset({
    "PTLArtifactNotFound",
    "PTLArtifactConflict",
    "PTLArtifactValidationError",
    "PTLArtifactSourceUnavailable",
    "list_artifacts",
    "get_artifact",
    "load_artifact_bytes",
    "load_recipient_artifact_bytes",
    "create_artifact",
})

__all__ += sorted(_ARTIFACT_SERVICE_EXPORTS)


def __getattr__(name: str):
    if name not in _ARTIFACT_SERVICE_EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    from importlib import import_module

    artifact_module = import_module(".artifact_service", __name__)
    value = getattr(artifact_module, name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | _ARTIFACT_SERVICE_EXPORTS)


from .publication_governance_service import (
    PTLGovernanceNotFound,
    PTLGovernanceConflict,
    PTLGovernanceValidationError,
    evaluate_eligibility,
    create_disclosure_snapshot,
    submit_for_review,
    request_approval,
    record_approval,
    publish_publication,
    suspend_publication,
    withdraw_publication,
    begin_revalidation,
    complete_revalidation,
    expire_publication,
    create_publication_revision,
    issue_recipient_grant,
    revoke_recipient_grant,
    list_governance_publications,
    get_publication_governance,
    resolve_recipient_content,
)

__all__ += [
    "PTLGovernanceNotFound", "PTLGovernanceConflict", "PTLGovernanceValidationError",
    "evaluate_eligibility", "create_disclosure_snapshot", "submit_for_review",
    "request_approval", "record_approval", "publish_publication",
    "suspend_publication", "withdraw_publication", "begin_revalidation",
    "complete_revalidation", "expire_publication", "create_publication_revision",
    "issue_recipient_grant", "revoke_recipient_grant", "list_governance_publications",
    "get_publication_governance", "resolve_recipient_content",
]
