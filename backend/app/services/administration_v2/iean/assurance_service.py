from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from .contracts import AssuranceState, EvidenceClass, SubmissionAssuranceContract
from .errors import SubmissionAssuranceFailed


MAX_PAYLOAD_BYTES = 64 * 1024

_REQUIRED_FIELDS: dict[EvidenceClass, tuple[str, ...]] = {
    EvidenceClass.REVIEW: (
        "reviewer_name",
        "relationship_to_institution",
        "assessment",
        "assessment_basis",
        "attestation_statement",
    ),
    EvidenceClass.REFERENCE: (
        "reference_provider_name",
        "relationship_to_institution",
        "relationship_period",
        "reference_statement",
        "attestation_statement",
    ),
    EvidenceClass.COUNTERPARTY_RECORD: (
        "counterparty_name",
        "representative_name",
        "relationship_type",
        "relationship_period",
        "counterparty_statement",
        "attestation_statement",
    ),
    EvidenceClass.EXTERNAL_VALIDATION: (
        "validator_name",
        "validation_type",
        "validation_status",
        "effective_date",
        "validation_statement",
        "attestation_statement",
    ),
}


class SubmissionAssuranceService:
    """Deterministic pre-canonicalization assurance checks for IEAN submissions."""

    @staticmethod
    def assess(
        *,
        evidence_class: EvidenceClass,
        payload: Mapping[str, Any],
    ) -> SubmissionAssuranceContract:
        failures: list[str] = []
        warnings: list[str] = []
        checks: dict[str, bool] = {}

        if not isinstance(payload, Mapping):
            raise SubmissionAssuranceFailed("Submission payload must be an object")

        required_fields = _REQUIRED_FIELDS[evidence_class]
        for field_name in required_fields:
            value = payload.get(field_name)
            valid = isinstance(value, str) and bool(value.strip())
            checks[f"required:{field_name}"] = valid
            if not valid:
                failures.append(f"Required field missing: {field_name}")

        serialized_size = len(str(payload).encode("utf-8"))
        checks["payload_size_within_limit"] = serialized_size <= MAX_PAYLOAD_BYTES
        if serialized_size > MAX_PAYLOAD_BYTES:
            failures.append("Submission payload exceeds the 64 KiB limit")

        attestation = payload.get("attestation_statement")
        checks["attestation_present"] = isinstance(attestation, str) and bool(attestation.strip())

        if payload.get("contact_email"):
            email = str(payload["contact_email"]).strip()
            if "@" not in email or len(email) > 320:
                failures.append("contact_email is malformed")
                checks["contact_email_format"] = False
            else:
                checks["contact_email_format"] = True

        for key, value in payload.items():
            if isinstance(value, str) and len(value) > 8000:
                warnings.append(f"Field {key} is unusually long and should be reviewed")

        state = AssuranceState.FAILED if failures else AssuranceState.PASSED
        return SubmissionAssuranceContract(
            state=state,
            checks=checks,
            warnings=tuple(warnings),
            failures=tuple(failures),
            assessed_at=datetime.now(timezone.utc),
        )
