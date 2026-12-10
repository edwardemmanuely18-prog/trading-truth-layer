from __future__ import annotations

from .capabilities import (
    IEAN_PARTICIPANT_MANAGE,
    IEAN_PARTICIPANT_READ,
    IEAN_REQUEST_CREATE,
    IEAN_REQUEST_READ,
    IEAN_SUBMISSION_READ,
    IEAN_SUBMISSION_REVIEW,
)


PAGE_CAPABILITIES: dict[str, frozenset[str]] = {
    "administration": frozenset({IEAN_PARTICIPANT_READ}),
    "administration.participants": frozenset({IEAN_PARTICIPANT_READ}),
    "administration.participants.manage": frozenset({IEAN_PARTICIPANT_MANAGE}),
    "administration.evidence_requests": frozenset({IEAN_REQUEST_READ}),
    "administration.evidence_requests.create": frozenset({IEAN_REQUEST_CREATE}),
    "administration.submissions": frozenset({IEAN_SUBMISSION_READ}),
    "administration.submissions.review": frozenset({IEAN_SUBMISSION_REVIEW}),
}
