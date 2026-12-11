from __future__ import annotations

from typing import Any, Mapping
from uuid import uuid4

from app.services.investigation_center_v2.contracts.analysis import sha256_json
from app.services.investigation_center_v2.contracts.finding_review import (
    FindingReviewContractError,
    normalize_approval_payload,
    normalize_review_payload,
)
from app.services.investigation_center_v2.domain.finding_review import (
    FindingReviewConflict,
    approval_target_status,
    require_approver_assignment,
    require_reviewer_assignment,
    review_target_status,
    validate_approver_separation,
    validate_reviewer_separation,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.repositories.analysis_repository import AnalysisRepository
from app.services.investigation_center_v2.repositories.finding_review_repository import FindingReviewRepository


class FindingReviewServiceValidationError(ValueError):
    """The review request does not match the exact subject or its challenge targets."""


class FindingReviewServiceConflict(RuntimeError):
    """The finding/conclusion review or approval conflicts with current governed state."""


class FindingReviewService:
    """Independent review, challenge and final decision services for IIS-07.

    Reviewer identity and capability continue to be governed by IIS case assignments
    and Authorization V2. This service applies the additional record-level separation
    rules and persists immutable review/decision history. It does not change claims,
    canonical evidence records or TVS verification outcomes.
    """

    VERSION = "1.0.0"

    def __init__(self, db, *, repository=None, analysis_repository=None) -> None:
        self.db = db
        self.repo = repository or FindingReviewRepository(db)
        self.analysis_repo = analysis_repository or AnalysisRepository(db)

    @staticmethod
    def _record_spec(record_type: str) -> tuple[str, str, str, str]:
        kind = str(record_type).upper()
        if kind == "FINDING":
            return "finding_id", "finding_version", "FINDING_REVIEW_RECORDED", "FINDING_DECIDED"
        if kind == "CONCLUSION":
            return "conclusion_id", "conclusion_version", "CONCLUSION_REVIEW_RECORDED", "CONCLUSION_DECIDED"
        raise FindingReviewServiceValidationError("record_type must be FINDING or CONCLUSION")

    def _access_and_record(self, *, workspace_id: int, investigation_id: str, record_type: str,
                           record_id: str, version: int, actor_id: str, purpose: str,
                           operation: str) -> tuple[dict[str, Any], dict[str, Any], str, str]:
        action = "REVIEW_ANALYSIS" if operation == "REVIEW" else "APPROVE"
        access = require_case_access(
            self.db,
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            principal_id=str(actor_id),
            action=action,
            purpose=purpose,
        )
        try:
            assignment_id = (
                require_reviewer_assignment(access) if operation == "REVIEW"
                else require_approver_assignment(access)
            )
        except FindingReviewConflict as exc:
            raise FindingReviewServiceConflict(str(exc)) from exc
        case = self.analysis_repo.get_case(workspace_id, investigation_id, for_update=True)
        if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
            raise FindingReviewServiceConflict("Finding/conclusion review requires an authorized IIS case")
        if str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED", "CANCELLED"}:
            raise FindingReviewServiceConflict("Closed, resolved or cancelled cases cannot receive finding/conclusion review decisions")
        record = self.repo.get_record(
            workspace_id, investigation_id, record_type, record_id, version, for_update=True
        )
        submitter_id = self.repo.get_submission_actor(
            workspace_id=workspace_id, investigation_id=investigation_id,
            record_type=record_type, record_id=record_id, version=version,
        )
        return case, record, assignment_id, submitter_id

    def _validate_current_scope(self, case: Mapping[str, Any], record: Mapping[str, Any]) -> None:
        current_scope = self.analysis_repo.get_scope(case)
        if (str(record.get("scope_version_id") or "") != str(current_scope.get("scope_version_id") or "")
                or int(record.get("scope_version_number") or 0) != int(current_scope.get("scope_version_number") or 0)):
            raise FindingReviewServiceConflict("The finding/conclusion is tied to an older scope version; it must be revised before review")

    @staticmethod
    def _validate_challenge_targets(record_type: str, record: Mapping[str, Any],
                                    challenge_references: list[dict[str, Any]]) -> None:
        if not challenge_references:
            return
        if record_type == "FINDING":
            known = {str(item.get("relationship_id")) for item in record.get("evidence_relationships", [])}
            for item in challenge_references:
                if item["reference_type"] != "EVIDENCE_RELATIONSHIP" or item["reference_id"] not in known:
                    raise FindingReviewServiceValidationError(
                        "A finding challenge must reference an evidence relationship on this exact finding version"
                    )
            return
        known = {
            (str(item.get("finding_id")), int(item.get("finding_version") or 0))
            for item in record.get("finding_references", [])
        }
        for item in challenge_references:
            identity = (item["reference_id"], int(item["reference_version"]))
            if item["reference_type"] != "FINDING_VERSION" or identity not in known:
                raise FindingReviewServiceValidationError(
                    "A conclusion challenge must reference an exact finding version already linked to this conclusion"
                )

    @staticmethod
    def _request_hash(*, record_type: str, record: Mapping[str, Any], actor_id: str,
                      operation: str, payload: Mapping[str, Any]) -> str:
        return sha256_json({
            "record_type": record_type,
            "record_id": record.get("finding_id") or record.get("conclusion_id"),
            "record_version": record.get("finding_version") or record.get("conclusion_version"),
            "record_payload_hash": record.get("payload_hash"),
            "actor_id": str(actor_id),
            "operation": operation,
            "payload": dict(payload),
        })

    def _review(self, *, record_type: str, workspace_id: int, investigation_id: str,
                record_id: str, version: int, payload: Mapping[str, Any],
                actor_id: str, purpose: str) -> dict[str, Any]:
        kind = str(record_type).upper()
        id_field, version_field, event_type, _ = self._record_spec(kind)
        try:
            normalized = normalize_review_payload(payload, record_type=kind)
        except FindingReviewContractError as exc:
            raise FindingReviewServiceValidationError(str(exc)) from exc

        case, record, assignment_id, submitter_id = self._access_and_record(
            workspace_id=workspace_id, investigation_id=investigation_id, record_type=kind,
            record_id=record_id, version=version, actor_id=actor_id, purpose=purpose, operation="REVIEW",
        )
        request_hash = self._request_hash(
            record_type=kind, record=record, actor_id=actor_id, operation="REVIEW", payload=normalized,
        )
        self.repo.lock_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            record_type=kind, operation="REVIEW", key=normalized["idempotency_key"],
        )
        existing = self.repo.find_review_by_key(
            workspace_id=workspace_id, investigation_id=investigation_id,
            record_type=kind, key=normalized["idempotency_key"],
        )
        if existing:
            if str(existing["payload_hash"]) != request_hash:
                raise FindingReviewServiceConflict("Review idempotency key was reused with a different request")
            self.db.commit()
            return {"review_id": existing["review_id"], "review_decision": existing["review_decision"],
                    "workflow_status": ("UNDER_REVIEW" if existing["review_decision"] == "RECOMMEND" else "DRAFT"),
                    "replayed": True}

        self._validate_current_scope(case, record)
        if self.repo.has_incompatible_reviewer_role(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=str(actor_id)
        ):
            raise FindingReviewServiceConflict("A reviewer cannot simultaneously hold an active operational or approver assignment on the same case")
        if not submitter_id:
            raise FindingReviewServiceConflict("The exact version has no recorded submission event; review is blocked")
        try:
            validate_reviewer_separation(
                actor_id=actor_id,
                creator_id=str(record.get("created_by_user_id") or record.get("anchor_created_by_user_id") or ""),
                submitter_id=submitter_id,
                initiator_id=str(case.get("initiated_by_user_id") or ""),
            )
            target_status = review_target_status(record.get("workflow_status"), normalized["review_decision"])
        except FindingReviewConflict as exc:
            raise FindingReviewServiceConflict(str(exc)) from exc
        self._validate_challenge_targets(kind, record, normalized["challenge_references"])

        review_id = f"iis07-review:{uuid4()}"
        try:
            self.repo.insert_review(
                workspace_id=workspace_id, investigation_id=investigation_id, record_type=kind,
                values={
                    "review_id": review_id, "record_id": record_id, "record_version": version,
                    "assignment_id": assignment_id, "actor_id": str(actor_id),
                    "decision": normalized["review_decision"], "rationale": normalized["rationale"],
                    "reviewer_comments": normalized["reviewer_comments"],
                    "challenge_references": normalized["challenge_references"],
                    "record_payload_hash": record.get("payload_hash"),
                    "payload_hash": request_hash, "idempotency_key": normalized["idempotency_key"],
                },
            )
            if target_status != "UNDER_REVIEW":
                changed = self.repo.update_status(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    record_type=kind, record_id=record_id, version=version,
                    current_status="UNDER_REVIEW", target_status=target_status,
                )
                if not changed:
                    raise FindingReviewServiceConflict("Finding/conclusion changed concurrently during review")
            event = append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id, event_type=event_type,
                payload={
                    id_field: record_id, version_field: version, "review_id": review_id,
                    "review_decision": normalized["review_decision"], "workflow_status": target_status,
                    "record_payload_hash": record.get("payload_hash"), "review_payload_hash": request_hash,
                    "challenge_reference_count": len(normalized["challenge_references"]),
                    "reviewer_comment_count": len(normalized["reviewer_comments"]),
                },
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                idempotency_key=f"iis07-review:{kind.lower()}:{normalized['idempotency_key']}",
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {"review_id": review_id, "review_decision": normalized["review_decision"],
                "workflow_status": target_status, "payload_hash": request_hash, "event": event}

    def _decide(self, *, record_type: str, workspace_id: int, investigation_id: str,
                record_id: str, version: int, payload: Mapping[str, Any],
                actor_id: str, purpose: str) -> dict[str, Any]:
        kind = str(record_type).upper()
        id_field, version_field, _, event_type = self._record_spec(kind)
        try:
            normalized = normalize_approval_payload(payload)
        except FindingReviewContractError as exc:
            raise FindingReviewServiceValidationError(str(exc)) from exc

        case, record, assignment_id, submitter_id = self._access_and_record(
            workspace_id=workspace_id, investigation_id=investigation_id, record_type=kind,
            record_id=record_id, version=version, actor_id=actor_id, purpose=purpose, operation="APPROVE",
        )
        latest_review = self.repo.get_latest_review(
            workspace_id=workspace_id, investigation_id=investigation_id,
            record_type=kind, record_id=record_id, version=version,
        )
        if not latest_review:
            raise FindingReviewServiceConflict("An independent review recommendation is required before final decision")
        request_hash = self._request_hash(
            record_type=kind, record=record, actor_id=actor_id, operation="DECIDE",
            payload={**normalized, "review_id": latest_review["review_id"],
                     "reviewer_user_id": latest_review["reviewer_user_id"]},
        )
        self.repo.lock_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            record_type=kind, operation="DECIDE", key=normalized["idempotency_key"],
        )
        existing = self.repo.find_decision_by_key(
            workspace_id=workspace_id, investigation_id=investigation_id,
            record_type=kind, key=normalized["idempotency_key"],
        )
        if existing:
            if str(existing["payload_hash"]) != request_hash:
                raise FindingReviewServiceConflict("Decision idempotency key was reused with a different request")
            self.db.commit()
            return {"decision_id": existing["decision_id"], "decision": existing["decision"],
                    "workflow_status": ("APPROVED" if existing["decision"] == "APPROVE" else "DRAFT"),
                    "replayed": True}

        self._validate_current_scope(case, record)
        if not submitter_id:
            raise FindingReviewServiceConflict("The exact version has no recorded submission event; approval is blocked")
        if str(latest_review.get("record_payload_hash") or "") != str(record.get("payload_hash") or ""):
            raise FindingReviewServiceConflict("The latest independent review does not match the exact immutable record payload")
        try:
            target_status = approval_target_status(record.get("workflow_status"), normalized["decision"], latest_review)
            validate_approver_separation(
                actor_id=actor_id,
                creator_id=str(record.get("created_by_user_id") or record.get("anchor_created_by_user_id") or ""),
                submitter_id=submitter_id,
                initiator_id=str(case.get("initiated_by_user_id") or ""),
                reviewer_id=str(latest_review.get("reviewer_user_id") or ""),
            )
        except FindingReviewConflict as exc:
            raise FindingReviewServiceConflict(str(exc)) from exc
        if str(record.get("payload_hash") or "") == "":
            raise FindingReviewServiceConflict("The finding/conclusion version has no immutable payload hash")

        decision_id = f"iis07-decision:{uuid4()}"
        try:
            changed = self.repo.update_status(
                workspace_id=workspace_id, investigation_id=investigation_id,
                record_type=kind, record_id=record_id, version=version,
                current_status="UNDER_REVIEW", target_status=target_status,
            )
            if not changed:
                raise FindingReviewServiceConflict("Finding/conclusion changed concurrently during final decision")
            self.repo.insert_decision(
                workspace_id=workspace_id, investigation_id=investigation_id, record_type=kind,
                values={
                    "decision_id": decision_id, "record_id": record_id, "record_version": version,
                    "review_id": latest_review["review_id"],
                    "reviewer_assignment_id": latest_review["reviewer_assignment_id"],
                    "reviewer_user_id": latest_review["reviewer_user_id"],
                    "approver_assignment_id": assignment_id, "approver_user_id": str(actor_id),
                    "decision": normalized["decision"], "rationale": normalized["rationale"],
                    "record_payload_hash": record.get("payload_hash"),
                    "payload_hash": request_hash, "idempotency_key": normalized["idempotency_key"],
                },
            )
            event = append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id, event_type=event_type,
                payload={
                    id_field: record_id, version_field: version, "decision_id": decision_id,
                    "review_id": latest_review["review_id"], "decision": normalized["decision"],
                    "workflow_status": target_status, "record_payload_hash": record.get("payload_hash"),
                    "decision_payload_hash": request_hash,
                },
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                idempotency_key=f"iis07-decision:{kind.lower()}:{normalized['idempotency_key']}",
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {"decision_id": decision_id, "decision": normalized["decision"],
                "workflow_status": target_status, "payload_hash": request_hash, "event": event}

    def review_finding(self, **kwargs) -> dict[str, Any]:
        return self._review(record_type="FINDING", **kwargs)

    def review_conclusion(self, **kwargs) -> dict[str, Any]:
        return self._review(record_type="CONCLUSION", **kwargs)

    def decide_finding(self, **kwargs) -> dict[str, Any]:
        return self._decide(record_type="FINDING", **kwargs)

    def decide_conclusion(self, **kwargs) -> dict[str, Any]:
        return self._decide(record_type="CONCLUSION", **kwargs)

    def get_finding_review_history(self, *, workspace_id: int, investigation_id: str,
                                  finding_id: str, finding_version: int,
                                  actor_id: str, purpose: str) -> dict[str, Any]:
        require_case_access(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                            principal_id=str(actor_id), action="READ", purpose=purpose)
        self.repo.get_record(workspace_id, investigation_id, "FINDING", finding_id, finding_version)
        return self.repo.list_history(workspace_id=workspace_id, investigation_id=investigation_id,
                                      record_type="FINDING", record_id=finding_id, version=finding_version)

    def get_conclusion_review_history(self, *, workspace_id: int, investigation_id: str,
                                      conclusion_id: str, conclusion_version: int,
                                      actor_id: str, purpose: str) -> dict[str, Any]:
        require_case_access(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                            principal_id=str(actor_id), action="READ", purpose=purpose)
        self.repo.get_record(workspace_id, investigation_id, "CONCLUSION", conclusion_id, conclusion_version)
        return self.repo.list_history(workspace_id=workspace_id, investigation_id=investigation_id,
                                      record_type="CONCLUSION", record_id=conclusion_id, version=conclusion_version)


__all__ = [
    "FindingReviewService", "FindingReviewServiceValidationError", "FindingReviewServiceConflict",
]
