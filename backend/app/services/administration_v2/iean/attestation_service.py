from __future__ import annotations

from typing import Any, Mapping

from .contracts import EvidenceClass
from .errors import UnsupportedAttestationType


class AttestationService:
    """Converts a preserved submission into a semantic, reviewable attestation."""

    _PREFIXES = {
        EvidenceClass.REVIEW: (
            "reviewer_name",
            "reviewer_organization",
            "reviewer_role",
            "relationship_to_institution",
            "relationship_period",
            "assessment",
            "assessment_basis",
            "attestation_statement",
            "contact_email",
        ),
        EvidenceClass.REFERENCE: (
            "reference_provider_name",
            "reference_provider_organization",
            "relationship_to_institution",
            "relationship_period",
            "reference_statement",
            "contact_email",
            "attestation_statement",
        ),
        EvidenceClass.COUNTERPARTY_RECORD: (
            "counterparty_name",
            "representative_name",
            "relationship_type",
            "relationship_period",
            "interaction_scope",
            "counterparty_statement",
            "contact_email",
            "attestation_statement",
        ),
        EvidenceClass.EXTERNAL_VALIDATION: (
            "validator_name",
            "validator_organization",
            "validation_type",
            "validation_status",
            "reference_number",
            "effective_date",
            "expiry_date",
            "validation_statement",
            "contact_email",
            "attestation_statement",
        ),
    }

    @classmethod
    def build(
        cls,
        *,
        evidence_class: EvidenceClass,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        allowed = cls._PREFIXES.get(evidence_class)
        if allowed is None:
            raise UnsupportedAttestationType(evidence_class.value)

        result: dict[str, Any] = {
            "semantic_evidence_class": evidence_class.value,
            "source_submission": "IEAN",
        }
        for key in allowed:
            if key in payload and payload[key] is not None:
                value = payload[key]
                result[key] = value.strip() if isinstance(value, str) else value
        return result
