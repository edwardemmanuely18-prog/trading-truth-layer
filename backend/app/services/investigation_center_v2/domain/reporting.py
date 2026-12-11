from __future__ import annotations

from typing import Mapping


class ReportContractConflict(RuntimeError):
    """A governed IIS report lifecycle or version transition is not permitted."""


REPORT_VERSION_TRANSITIONS = {
    ("DRAFT", "SUBMIT"): "SUBMITTED",
    ("SUBMITTED", "RECOMMEND_APPROVAL"): "REVIEW_RECOMMENDED",
    ("SUBMITTED", "RETURN_FOR_REVISION"): "RETURNED",
    ("SUBMITTED", "DECLINE"): "REJECTED",
    ("REVIEW_RECOMMENDED", "APPROVE"): "APPROVED",
    ("REVIEW_RECOMMENDED", "RETURN_FOR_REVISION"): "RETURNED",
    ("REVIEW_RECOMMENDED", "DECLINE_APPROVAL"): "REJECTED",
}


def next_report_version_status(current_status: str, action: str) -> str:
    key = (str(current_status or "").strip().upper(), str(action or "").strip().upper())
    try:
        return REPORT_VERSION_TRANSITIONS[key]
    except KeyError as exc:
        raise ReportContractConflict("The requested report-version transition is not permitted") from exc


def validate_report_reviewer_separation(
    *, actor_id: str, author_id: str, submitter_id: str | None = None,
    initiator_id: str | None,
) -> None:
    prohibited = {str(author_id), str(submitter_id or ""), str(initiator_id or "")}
    prohibited.discard("")
    if str(actor_id) in prohibited:
        raise ReportContractConflict("Report author, submitter or case initiator cannot independently review the report")


def validate_report_approver_separation(
    *, actor_id: str, author_id: str, reviewer_id: str,
    submitter_id: str | None = None, initiator_id: str | None,
) -> None:
    prohibited = {str(author_id), str(reviewer_id), str(submitter_id or ""), str(initiator_id or "")}
    prohibited.discard("")
    if str(actor_id) in prohibited:
        raise ReportContractConflict("Report approver must be independent of the author, submitter, reviewer and case initiator")


def validate_current_approved_scope(contract: Mapping[str, object], current_scope: Mapping[str, object]) -> None:
    if str(current_scope.get("status") or "").upper() != "APPROVED":
        raise ReportContractConflict("Investigation reporting requires an approved scope version")
    if (
        str(contract.get("scope_version_id") or "") != str(current_scope.get("scope_version_id") or "")
        or int(contract.get("scope_version_number") or 0) != int(current_scope.get("version_number") or 0)
    ):
        raise ReportContractConflict("Report contract must reference the exact current approved IIS scope version")


__all__ = [
    "ReportContractConflict", "next_report_version_status", "validate_report_reviewer_separation",
    "validate_report_approver_separation", "validate_current_approved_scope",
]
