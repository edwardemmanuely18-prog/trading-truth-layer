from __future__ import annotations

from enum import Enum


class ScopeVersionStatus(str, Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class ScopeDecision(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
