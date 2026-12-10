from __future__ import annotations

from enum import Enum


class AuthorityStatus(str, Enum):
    PENDING = "PENDING"
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    AUTHORIZED = "AUTHORIZED"
    REJECTED = "REJECTED"


class MandateStatus(str, Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


class JurisdictionDetermination(str, Enum):
    IN_SCOPE = "IN_SCOPE"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    REQUIRES_EXTERNAL_AUTHORITY = "REQUIRES_EXTERNAL_AUTHORITY"
    UNDETERMINED = "UNDETERMINED"


class AuthorityDecision(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
