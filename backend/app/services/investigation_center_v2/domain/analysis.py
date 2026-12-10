from __future__ import annotations
from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.analysis import (
    ANALYTICAL_VIEWS, SUPPORT_ASSESSMENTS, AnalysisConflict,
)


def require_analysis_ready(case: Mapping[str, Any], scope: Mapping[str, Any], workplan: Mapping[str, Any]) -> None:
    if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
        raise AnalysisConflict("Investigative analysis requires an approved IIS-02 authority decision")
    status = str(case.get("status") or "").upper()
    if status in {"CLOSED", "RESOLVED", "REOPENING_PENDING", "AUTHORIZATION_PENDING", "INTAKE"}:
        raise AnalysisConflict("Case lifecycle does not permit investigative analysis")
    if str(scope.get("mandate_status") or "").upper() != "APPROVED" or str(workplan.get("status") or "").upper() != "APPROVED":
        raise AnalysisConflict("Investigative analysis requires the current approved mandate, scope and workplan")
    if int(workplan.get("scope_version_number") or 0) != int(scope.get("scope_version_number") or 0):
        raise AnalysisConflict("Approved workplan is not aligned with the current approved scope version")


def require_hypothesis_assessment(value: str) -> None:
    if str(value).upper() not in SUPPORT_ASSESSMENTS:
        raise AnalysisConflict("Unsupported hypothesis examination state")


def require_view(value: str) -> str:
    normalized = str(value).upper()
    if normalized not in ANALYTICAL_VIEWS:
        raise AnalysisConflict("Unknown IIS analytical view")
    return normalized


__all__ = ["require_analysis_ready", "require_hypothesis_assessment", "require_view"]
