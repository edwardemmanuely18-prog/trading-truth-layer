from __future__ import annotations

from enum import Enum


class CaseLifecycle(str, Enum):
    TRIAGE = "TRIAGE"
    AUTHORIZATION_PENDING = "AUTHORIZATION_PENDING"
    AUTHORIZED = "AUTHORIZED"
    PLANNING = "PLANNING"
    ACTIVE_INVESTIGATION = "ACTIVE_INVESTIGATION"
    ANALYSIS = "ANALYSIS"
    INDEPENDENT_REVIEW = "INDEPENDENT_REVIEW"
    REPORTING = "REPORTING"
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"
    # Historical vocabulary retained for the compatibility response surface.
    OPEN = "OPEN"
    IN_REVIEW = "IN_REVIEW"
    REMEDIATION = "REMEDIATION"
    RESOLVED = "RESOLVED"


class CaseClassification(str, Enum):
    INTERNAL = "INTERNAL"
    CONFIDENTIAL = "CONFIDENTIAL"
    RESTRICTED = "RESTRICTED"


class PreliminaryMateriality(str, Enum):
    NOT_ASSESSED = "NOT_ASSESSED"
    MATERIAL = "MATERIAL"
    NON_MATERIAL = "NON_MATERIAL"
    UNKNOWN = "UNKNOWN"


CASE_CLASSIFICATION_RANK = {
    CaseClassification.INTERNAL.value: 1,
    CaseClassification.CONFIDENTIAL.value: 2,
    CaseClassification.RESTRICTED.value: 3,
}
