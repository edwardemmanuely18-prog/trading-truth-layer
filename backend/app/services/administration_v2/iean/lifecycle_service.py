from __future__ import annotations

from collections.abc import Mapping

from .contracts import InvitationStatus, RequestStatus, SubmissionStatus
from .errors import InvalidStateTransition


_REQUEST_TRANSITIONS: Mapping[str, frozenset[str]] = {
    RequestStatus.DRAFT.value: frozenset({RequestStatus.AUTHORIZED.value, RequestStatus.CANCELLED.value}),
    RequestStatus.AUTHORIZED.value: frozenset({RequestStatus.ISSUED.value, RequestStatus.CANCELLED.value}),
    RequestStatus.ISSUED.value: frozenset({RequestStatus.ACCEPTED.value, RequestStatus.EXPIRED.value, RequestStatus.REVOKED.value}),
    RequestStatus.ACCEPTED.value: frozenset({RequestStatus.SUBMITTED.value, RequestStatus.EXPIRED.value, RequestStatus.REVOKED.value}),
    RequestStatus.SUBMITTED.value: frozenset({RequestStatus.PRESERVED.value, RequestStatus.FAILED.value}),
    RequestStatus.PRESERVED.value: frozenset({RequestStatus.ASSURED.value, RequestStatus.FAILED.value}),
    RequestStatus.ASSURED.value: frozenset({RequestStatus.CANONICALIZATION_PENDING.value, RequestStatus.FAILED.value}),
    RequestStatus.CANONICALIZATION_PENDING.value: frozenset({RequestStatus.REGISTERED.value, RequestStatus.FAILED.value}),
    RequestStatus.REGISTERED.value: frozenset(),
    RequestStatus.CANCELLED.value: frozenset(),
    RequestStatus.EXPIRED.value: frozenset(),
    RequestStatus.REVOKED.value: frozenset(),
    RequestStatus.DECLINED.value: frozenset(),
    RequestStatus.FAILED.value: frozenset(),
}


_SUBMISSION_TRANSITIONS: Mapping[str, frozenset[str]] = {
    SubmissionStatus.STARTED.value: frozenset({SubmissionStatus.SUBMITTED.value, SubmissionStatus.REJECTED.value}),
    SubmissionStatus.SUBMITTED.value: frozenset({SubmissionStatus.READY_FOR_CANONICALIZATION.value, SubmissionStatus.ASSURANCE_FAILED.value, SubmissionStatus.WITHDRAWN.value}),
    SubmissionStatus.READY_FOR_CANONICALIZATION.value: frozenset({SubmissionStatus.CANONICALIZED.value, SubmissionStatus.REJECTED.value}),
    SubmissionStatus.ASSURANCE_FAILED.value: frozenset({SubmissionStatus.STARTED.value}),
    SubmissionStatus.CANONICALIZED.value: frozenset(),
    SubmissionStatus.WITHDRAWN.value: frozenset(),
    SubmissionStatus.REJECTED.value: frozenset(),
}


class IEANLifecycleService:
    """Validates IEAN state transitions before persistence."""

    @staticmethod
    def transition_request(current: str, target: RequestStatus) -> None:
        allowed = _REQUEST_TRANSITIONS.get(current, frozenset())
        if target.value not in allowed:
            raise InvalidStateTransition(
                f"Request cannot transition from {current} to {target.value}"
            )

    @staticmethod
    def transition_submission(current: str, target: SubmissionStatus) -> None:
        allowed = _SUBMISSION_TRANSITIONS.get(current, frozenset())
        if target.value not in allowed:
            raise InvalidStateTransition(
                f"Submission cannot transition from {current} to {target.value}"
            )

    @staticmethod
    def validate_invitation_status(current: str, target: InvitationStatus) -> None:
        transitions = {
            InvitationStatus.ISSUED.value: {
                InvitationStatus.ACCEPTED.value,
                InvitationStatus.DECLINED.value,
                InvitationStatus.REVOKED.value,
                InvitationStatus.EXPIRED.value,
            },
            InvitationStatus.ACCEPTED.value: {
                InvitationStatus.REVOKED.value,
                InvitationStatus.EXPIRED.value,
            },
        }
        if target.value not in transitions.get(current, set()):
            raise InvalidStateTransition(
                f"Invitation cannot transition from {current} to {target.value}"
            )
