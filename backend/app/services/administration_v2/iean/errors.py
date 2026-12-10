from __future__ import annotations


class IEANError(Exception):
    """Base exception for governed IEAN domain failures."""


class ParticipantNotFound(IEANError):
    pass


class RequestNotFound(IEANError):
    pass


class InvitationNotFound(IEANError):
    pass


class SubmissionNotFound(IEANError):
    pass


class InvitationExpired(IEANError):
    pass


class InvitationRevoked(IEANError):
    pass


class AuthorizationDenied(IEANError):
    pass


class ScopeViolation(IEANError):
    pass


class InvalidStateTransition(IEANError):
    pass


class DuplicateSubmission(IEANError):
    pass


class SubmissionAssuranceFailed(IEANError):
    pass


class UnsupportedAttestationType(IEANError):
    pass


class CanonicalizationUnavailable(IEANError):
    """UEA does not yet expose the required external evidence contract."""


__all__ = [
    "AuthorizationDenied",
    "CanonicalizationUnavailable",
    "DuplicateSubmission",
    "IEANError",
    "InvalidStateTransition",
    "InvitationExpired",
    "InvitationNotFound",
    "InvitationRevoked",
    "ParticipantNotFound",
    "RequestNotFound",
    "ScopeViolation",
    "SubmissionAssuranceFailed",
    "SubmissionNotFound",
    "UnsupportedAttestationType",
]
