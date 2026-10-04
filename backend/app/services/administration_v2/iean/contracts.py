from __future__ import annotations

"""Canonical IEAN domain contracts.

IEAN (Institutional Evidence Attestation Network) is the governed external
participation boundary of Administration V2. These contracts describe who
participates, what was requested, what was submitted, and the pre-canonical
assurance boundary. IEAN does not own canonical evidence.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping


class ParticipantType(str, Enum):
    REVIEWER = "REVIEWER"
    REFERENCE_PROVIDER = "REFERENCE_PROVIDER"
    COUNTERPARTY_REPRESENTATIVE = "COUNTERPARTY_REPRESENTATIVE"
    EXTERNAL_VALIDATOR = "EXTERNAL_VALIDATOR"

    @classmethod
    def _missing_(cls, value: object):
        # Transitional compatibility for existing legacy persisted values.
        if str(value).strip().upper() == "COUNTERPARTY":
            return cls.COUNTERPARTY_REPRESENTATIVE
        return None


class EvidenceClass(str, Enum):
    REVIEW = "REVIEW"
    REFERENCE = "REFERENCE"
    COUNTERPARTY_RECORD = "COUNTERPARTY_RECORD"
    EXTERNAL_VALIDATION = "EXTERNAL_VALIDATION"


class ParticipantStatus(str, Enum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    DISABLED = "DISABLED"


class IdentityAssuranceState(str, Enum):
    DECLARED = "DECLARED"
    LINK_POSSESSION_CONFIRMED = "LINK_POSSESSION_CONFIRMED"
    ORGANIZATION_DECLARED = "ORGANIZATION_DECLARED"
    ORGANIZATION_ASSURED = "ORGANIZATION_ASSURED"

    @classmethod
    def _missing_(cls, value: object):
        # Read compatibility for legacy rows during controlled migration.
        legacy = {
            "UNVERIFIED": cls.DECLARED,
            "CONTACT_CONFIRMED": cls.LINK_POSSESSION_CONFIRMED,
            "ORGANIZATION_ASSOCIATED": cls.ORGANIZATION_DECLARED,
            "CAPACITY_CONFIRMED": cls.ORGANIZATION_ASSURED,
            "STRONG": cls.ORGANIZATION_ASSURED,
        }
        return legacy.get(str(value).strip().upper())


class RequestStatus(str, Enum):
    DRAFT = "DRAFT"
    AUTHORIZED = "AUTHORIZED"
    ISSUED = "ISSUED"
    ACCEPTED = "ACCEPTED"
    SUBMITTED = "SUBMITTED"
    PRESERVED = "PRESERVED"
    ASSURED = "ASSURED"
    CANONICALIZATION_PENDING = "CANONICALIZATION_PENDING"
    REGISTERED = "REGISTERED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    DECLINED = "DECLINED"
    FAILED = "FAILED"


class InvitationStatus(str, Enum):
    ISSUED = "ISSUED"
    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class SubmissionStatus(str, Enum):
    STARTED = "STARTED"
    SUBMITTED = "SUBMITTED"
    WITHDRAWN = "WITHDRAWN"
    ASSURANCE_FAILED = "ASSURANCE_FAILED"
    READY_FOR_CANONICALIZATION = "READY_FOR_CANONICALIZATION"
    CANONICALIZED = "CANONICALIZED"
    REJECTED = "REJECTED"


class AssuranceState(str, Enum):
    NOT_ASSESSED = "NOT_ASSESSED"
    PASSED = "PASSED"
    FAILED = "FAILED"
    REQUIRES_REVIEW = "REQUIRES_REVIEW"


@dataclass(frozen=True, slots=True)
class EvidenceRequestScope:
    claim_id: int
    claim_version: int
    evidence_class: EvidenceClass
    period_start: datetime | None = None
    period_end: datetime | None = None
    scope: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ExternalParticipantContract:
    participant_id: str
    workspace_id: int
    participant_type: ParticipantType
    name: str
    organization: str | None
    email: str | None
    identity_assurance_state: IdentityAssuranceState
    status: ParticipantStatus
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class EvidenceRequestContract:
    request_id: str
    workspace_id: int
    requested_by_user_id: int
    participant_id: str
    scope: EvidenceRequestScope
    purpose: str
    instructions: str | None
    status: RequestStatus
    issued_at: datetime | None
    expires_at: datetime
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class EvidenceInvitationContract:
    invitation_id: str
    request_id: str
    participant_id: str
    status: InvitationStatus
    issued_at: datetime
    expires_at: datetime
    accepted_at: datetime | None = None
    revoked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class EvidenceSubmissionContract:
    submission_id: str
    request_id: str
    participant_id: str
    evidence_class: EvidenceClass
    status: SubmissionStatus
    assurance_state: AssuranceState
    submitted_at: datetime | None
    content_hash: str | None
    canonical_evidence_id: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SubmissionAssuranceContract:
    state: AssuranceState
    checks: Mapping[str, bool]
    warnings: tuple[str, ...] = ()
    failures: tuple[str, ...] = ()
    assessed_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


# ---------------------------------------------------------------------------
# Explicit authority handoff contract
# ---------------------------------------------------------------------------
#
# Reputation Plane-A requires INDEPENDENT_REVIEWER authority. IEAN's REVIEWER
# participant role is the only IEAN participant role that can carry that
# authority type into UEA.
#
# This declaration does NOT establish analytical independence of the evidence
# source. Evidence Reasoning remains the owner of independence/reconciliation.
# The declaration only establishes the REVIEWER participant's scoped authority
# when the IEAN control-plane predicates have all been satisfied.
# ---------------------------------------------------------------------------

IEAN_REVIEW_AUTHORITY_TYPE = "INDEPENDENT_REVIEWER"
IEAN_AUTHORITY_ELIGIBLE_REQUEST_STATES = frozenset(
    {
        RequestStatus.ASSURED.value,
        RequestStatus.CANONICALIZATION_PENDING.value,
    }
)


def build_iean_authority_context(
    *,
    participant_id: str,
    participant_type: ParticipantType | str,
    participant_display_name: str | None,
    participant_organization: str | None,
    participant_status: ParticipantStatus | str,
    identity_assurance_level: IdentityAssuranceState | str,
    evidence_class: EvidenceClass | str,
    workspace_id: int,
    claim_id: int,
    claim_version: int,
    request_id: str,
    request_status: RequestStatus | str,
    invitation_id: str,
    session_id: str,
    period_start: str | None = None,
    period_end: str | None = None,
    scope: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build only an explicitly supportable IEAN authority declaration.

    The helper is deliberately fail-closed. A REVIEWER produces no authority
    basis unless the participant, assurance state, exact request/version
    binding, and governed canonicalization state all qualify.

    ``independent=False`` is intentional. This is scoped participant authority,
    not a claim about analytical independence.
    """

    participant_type_value = getattr(
        participant_type,
        "value",
        participant_type,
    )
    participant_status_value = getattr(
        participant_status,
        "value",
        participant_status,
    )
    assurance_value = getattr(
        identity_assurance_level,
        "value",
        identity_assurance_level,
    )
    evidence_class_value = getattr(
        evidence_class,
        "value",
        evidence_class,
    )
    request_status_value = getattr(
        request_status,
        "value",
        request_status,
    )

    participant_id = str(participant_id or "").strip()
    organization = str(participant_organization or "").strip()
    display_name = str(participant_display_name or "").strip()
    request_id = str(request_id or "").strip()
    invitation_id = str(invitation_id or "").strip()
    session_id = str(session_id or "").strip()

    if workspace_id < 1 or claim_id < 1 or claim_version < 1:
        return {}
    if not participant_id or not request_id or not invitation_id or not session_id:
        return {}
    if (
        str(participant_type_value).strip().upper()
        != ParticipantType.REVIEWER.value
    ):
        return {}
    if (
        str(participant_status_value).strip().upper()
        != ParticipantStatus.ACTIVE.value
    ):
        return {}
    if (
        str(assurance_value).strip().upper()
        != IdentityAssuranceState.ORGANIZATION_ASSURED.value
    ):
        return {}
    if (
        str(evidence_class_value).strip().upper()
        != EvidenceClass.REVIEW.value
    ):
        return {}
    if (
        str(request_status_value).strip().upper()
        not in IEAN_AUTHORITY_ELIGIBLE_REQUEST_STATES
    ):
        return {}
    if not organization:
        return {}

    scope_payload = dict(scope or {})
    scope_payload.setdefault("workspace_id", workspace_id)
    scope_payload.setdefault("claim_id", claim_id)
    scope_payload.setdefault("claim_version", claim_version)
    scope_payload.setdefault("evidence_class", EvidenceClass.REVIEW.value)

    basis = (
        "IEAN-scoped REVIEW authority established for the exact claim/version "
        "through an active REVIEWER participant with organization assurance at "
        "the governed canonicalization boundary."
    )

    return {
        "status": "OBSERVED",
        "authority_bases": (
            {
                "authority_type": IEAN_REVIEW_AUTHORITY_TYPE,
                "source_id": participant_id,
                "source_name": organization,
                "basis": basis,
                "contract_id": request_id,
                "jurisdiction": None,
                "effective_from": period_start,
                "effective_to": period_end,
                "scope_description": scope_payload,
                "authority_weight": 1.0,
                "independent": False,
                "limitations": (),
            },
        ),
        "authority_type": IEAN_REVIEW_AUTHORITY_TYPE,
        "authority_source_id": participant_id,
        "authority_source_name": organization,
        "contract_id": request_id,
        "participant_id": participant_id,
        "participant_type": ParticipantType.REVIEWER.value,
        "participant_display_name": display_name or None,
        "participant_organization": organization,
        "participant_status": ParticipantStatus.ACTIVE.value,
        "identity_assurance_level": (
            IdentityAssuranceState.ORGANIZATION_ASSURED.value
        ),
        "evidence_class": EvidenceClass.REVIEW.value,
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "claim_version": claim_version,
        "request_id": request_id,
        "request_status": str(request_status_value).strip().upper(),
        "invitation_id": invitation_id,
        "session_id": session_id,
        "period_start": period_start,
        "period_end": period_end,
        "scope": scope_payload,
        "independent": False,
        "source": "IEAN_EXTERNAL_PARTICIPATION",
    }


__all__ = [
    "AssuranceState",
    "EvidenceClass",
    "EvidenceInvitationContract",
    "EvidenceRequestContract",
    "EvidenceRequestScope",
    "EvidenceSubmissionContract",
    "ExternalParticipantContract",
    "IdentityAssuranceState",
    "InvitationStatus",
    "ParticipantStatus",
    "ParticipantType",
    "RequestStatus",
    "SubmissionAssuranceContract",
    "SubmissionStatus",
    "IEAN_AUTHORITY_ELIGIBLE_REQUEST_STATES",
    "IEAN_REVIEW_AUTHORITY_TYPE",
    "build_iean_authority_context",
]
