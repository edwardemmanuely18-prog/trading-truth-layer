from __future__ import annotations
from typing import Any, Mapping
from app.services.investigation_center_v2.domain.analysis import require_analysis_ready


class AnalysisPolicyConflict(ValueError):
    pass


def require_current_analysis_context(case: Mapping[str, Any], scope: Mapping[str, Any], workplan: Mapping[str, Any]) -> None:
    try:
        require_analysis_ready(case, scope, workplan)
    except Exception as exc:
        raise AnalysisPolicyConflict(str(exc)) from exc


def require_review_separation(*, author_id: str, reviewer_id: str, case_initiator_id: str | None, reviewer_role: str) -> None:
    if str(author_id) == str(reviewer_id):
        raise AnalysisPolicyConflict("Analytical workpaper author cannot independently review the same workpaper")
    if case_initiator_id and str(case_initiator_id) == str(reviewer_id):
        raise AnalysisPolicyConflict("Case initiator cannot independently review analytical workpapers")
    if str(reviewer_role).upper() not in {"REVIEWER", "APPROVER"}:
        raise AnalysisPolicyConflict("Independent analytical review requires a REVIEWER assignment")


__all__ = ["AnalysisPolicyConflict", "require_current_analysis_context", "require_review_separation"]
