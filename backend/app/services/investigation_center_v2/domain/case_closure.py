from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence

class CaseClosureConflict(RuntimeError):
    """Requested closure or reopening conflicts with current governed case state."""

class CaseClosureValidationError(ValueError):
    """Closure criteria or reopening trigger contract is invalid."""

CLOSED_CASE_STATUSES = {"CLOSED", "RESOLVED", "REFERRED", "DEFERRED", "CANCELLED"}
CLOSURE_STATUS_BY_DISPOSITION = {
    "RESOLVED": "RESOLVED",
    "CLOSED_WITH_OUTSTANDING_ACTIONS": "CLOSED",
    "REFERRED": "REFERRED",
    "DEFERRED": "DEFERRED",
    "CANCELLED": "CANCELLED",
}


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def lifecycle_event_hash(*, lifecycle_id: str, sequence: int, event_type: str,
                         payload: Mapping[str, Any], previous_hash: str | None,
                         actor_user_id: str, actor_assignment_id: str) -> str:
    basis = {
        "lifecycle_id": str(lifecycle_id), "event_sequence": int(sequence),
        "event_type": str(event_type), "event_payload": dict(payload),
        "previous_event_sha256": previous_hash,
        "actor_user_id": str(actor_user_id), "actor_assignment_id": str(actor_assignment_id),
    }
    return sha256_json(basis)


def verify_lifecycle_chain(events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    ordered = sorted(events, key=lambda e: int(e["event_sequence"]))
    previous = None
    for expected, event in enumerate(ordered, 1):
        if int(event["event_sequence"]) != expected:
            raise CaseClosureConflict("Lifecycle event sequence has a gap")
        stored_previous = event.get("previous_event_sha256")
        if (str(stored_previous).lower() if stored_previous else None) != previous:
            raise CaseClosureConflict("Lifecycle event hash chain predecessor mismatch")
        payload = event.get("event_payload_json") or {}
        if isinstance(payload, str): payload = json.loads(payload)
        calculated = lifecycle_event_hash(
            lifecycle_id=str(event["lifecycle_id"]), sequence=expected,
            event_type=str(event["event_type"]), payload=payload,
            previous_hash=previous, actor_user_id=str(event["actor_user_id"]),
            actor_assignment_id=str(event["actor_assignment_id"]),
        )
        if calculated != str(event["event_sha256"]).lower():
            raise CaseClosureConflict("Lifecycle event hash verification failed")
        previous = calculated
    return {"verified": True, "event_count": len(ordered), "head_sha256": previous}


def evaluate_closure_readiness(*, case: Mapping[str, Any], mandate: Mapping[str, Any] | None,
                               scope: Mapping[str, Any] | None, jurisdiction: Mapping[str, Any],
                               workplan: Mapping[str, Any] | None, findings: Sequence[Mapping[str, Any]],
                               conclusions: Sequence[Mapping[str, Any]], actions: Sequence[Mapping[str, Any]],
                               approved_report: Mapping[str, Any] | None,
                               generation: Mapping[str, Any] | None,
                               referrals: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def check(code: str, passed: bool, detail: str, *, blocking: bool = True) -> None:
        entry = {"code": code, "passed": bool(passed), "detail": detail, "blocking": blocking}
        checks.append(entry)
        if not passed:
            (blockers if blocking else warnings).append(entry)

    status = str(case.get("status") or "").upper()
    check("CASE_NOT_CLOSED", status not in CLOSED_CASE_STATUSES, f"Current case status: {status}")
    check("CASE_AT_REPORTING_STAGE", status == "REPORTING", f"Case must be at REPORTING stage before final closure; current status: {status}")
    check("AUTHORITY_APPROVED", str(case.get("authority_status") or "").upper() == "AUTHORIZED" and bool(mandate) and str((mandate or {}).get("status") or "").upper() == "APPROVED", "Formal authority and approved mandate are required")
    check("SCOPE_APPROVED", bool(scope) and str((scope or {}).get("status") or "").upper() == "APPROVED", "An exact approved scope version is required")
    j_total = int(jurisdiction.get("total") or 0)
    j_in = int(jurisdiction.get("in_scope") or 0)
    j_blocked = int(jurisdiction.get("blocking") or 0)
    check("JURISDICTION_IN_SCOPE", j_total > 0 and j_in == j_total and j_blocked == 0, f"Jurisdiction assessments: {j_in}/{j_total} in scope; {j_blocked} unresolved or out of scope")
    check("APPROVED_WORKPLAN", bool(workplan) and str((workplan or {}).get("status") or "").upper() == "APPROVED", "An approved workplan must anchor the investigation")

    finding_open = [f for f in findings if str(f.get("workflow_status") or "").upper() in {"DRAFT", "UNDER_REVIEW"}]
    check("FINDINGS_REVIEWED", len(finding_open) == 0, f"{len(finding_open)} current finding versions remain draft or under review")
    conclusion_open = [c for c in conclusions if str(c.get("workflow_status") or "").upper() in {"DRAFT", "UNDER_REVIEW"}]
    approved_conclusions = [c for c in conclusions if str(c.get("workflow_status") or "").upper() == "APPROVED"]
    check("CONCLUSION_REVIEWED", len(conclusion_open) == 0 and len(approved_conclusions) > 0, f"{len(approved_conclusions)} approved conclusions; {len(conclusion_open)} current conclusions remain under review")

    active_actions = [a for a in actions if str(a.get("current_status") or "").upper() in {"OUTSTANDING", "IN_PROGRESS", "OVERDUE", "DISPUTED", "ESCALATED", "DEFERRED", "REFERRED"}]
    accountable = []
    for action in active_actions:
        plan = action.get("action_plan") or {}
        if isinstance(plan, str):
            try: plan = json.loads(plan)
            except Exception: plan = {}
        owner = plan.get("responsible_party") if isinstance(plan, Mapping) else None
        if not isinstance(owner, Mapping) or not str(owner.get("party_id") or "").strip() or not str(plan.get("owner_assignment_id") or "").strip() or not plan.get("due_at") or not plan.get("acceptance_criteria"):
            accountable.append(str(action.get("action_id")))
    check("OUTSTANDING_ACTION_ACCOUNTABILITY", len(accountable) == 0, f"{len(active_actions)} outstanding actions; {len(accountable)} lack owner, assignment, due date or acceptance criteria")

    check("APPROVED_FINAL_REPORT", bool(approved_report) and str((approved_report or {}).get("workflow_status") or "").upper() == "APPROVED", "An approved report version is required")
    gen = generation or {}
    report = approved_report or {}
    gen_ok = (
        bool(gen.get("generation_run_id"))
        and bool(gen.get("document_id"))
        and bool(gen.get("artifact_id"))
        and bool(gen.get("document_sha256"))
        and bool(gen.get("artifact_sha256"))
        and int(gen.get("artifact_byte_length") or 0) > 0
        and str(gen.get("report_contract_hash") or "") == str(report.get("contract_hash") or "")
        and str(gen.get("source_snapshot_sha256") or "") == str(report.get("source_snapshot_sha256") or "")
        and str(gen.get("source_snapshot_id") or "") == str((report.get("source_snapshot_json") or {}).get("snapshot_id") or "")
    )
    check("REPORT_GENERATION_ARTIFACT", gen_ok, "Exact report generation run, document and PDF artifact must match the approved report contract and source snapshot")
    unresolved_referrals = [r for r in referrals if str(r.get("referral_status") or "").upper() in {"RECEIVED", "UNDER_TRIAGE"}]
    check("REFERRALS_DISPOSITIONED", len(unresolved_referrals) == 0, f"{len(unresolved_referrals)} originating referrals remain unresolved")

    return {
        "schema_version": "1.0", "ready": len(blockers) == 0,
        "checks": checks, "blockers": blockers, "warnings": warnings,
        "action_summary": {
            "total": len(actions), "active_outstanding": len(active_actions),
            "unaccountable_action_ids": accountable,
        },
        "finding_summary": {"total_current": len(findings), "under_review": len(finding_open)},
        "conclusion_summary": {"total_current": len(conclusions), "approved": len(approved_conclusions), "under_review": len(conclusion_open)},
        "referral_summary": {"total": len(referrals), "unresolved": len(unresolved_referrals)},
    }


__all__ = [
    "CaseClosureConflict", "CaseClosureValidationError", "CLOSED_CASE_STATUSES",
    "CLOSURE_STATUS_BY_DISPOSITION", "canonical_json", "sha256_json",
    "lifecycle_event_hash", "verify_lifecycle_chain", "evaluate_closure_readiness",
]
