from __future__ import annotations

import json
from typing import Any, Mapping

from sqlalchemy import text


class ActionCompletionRepository:
    """Persistence adapter for canonical action completion evidence and its independent validation."""

    def __init__(self, db):
        self.db = db

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    @staticmethod
    def _json_value(value: Any) -> Any:
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value
        return value

    def lock_action(self, *, workspace_id: int, investigation_id: str, action_id: str) -> None:
        key = f"iis07-06-action:{workspace_id}:{investigation_id}:{action_id}"
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})

    def get_case_initiator(self, *, workspace_id: int, investigation_id: str) -> str:
        row = self.db.execute(text("""
            SELECT initiated_by_user_id FROM ttl_investigation_cases_v2
            WHERE workspace_id=:w AND investigation_id=:i
        """), {"w": workspace_id, "i": investigation_id}).mappings().first()
        if row is None:
            raise KeyError("Investigation not found")
        return str(row["initiated_by_user_id"])

    def get_case_evidence_link(self, *, workspace_id: int, investigation_id: str,
                               evidence_link_id: str) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT evidence_link_id, workspace_id, investigation_id, canonical_evidence_id,
                   evidence_version, evidence_type, evidence_hash, registry_lifecycle,
                   registry_identity_snapshot_json, relationship_type, target_type, target_id,
                   linked_by_user_id, linked_at
            FROM ttl_iis_evidence_links_v2
            WHERE workspace_id=:w AND investigation_id=:i AND evidence_link_id=:id
        """), {"w": workspace_id, "i": investigation_id, "id": evidence_link_id}).mappings().first()
        if row is None:
            raise KeyError(f"Canonical Evidence Registry link {evidence_link_id!r} is not linked to this investigation")
        result = dict(row)
        result["registry_identity_snapshot_json"] = self._json_value(result.get("registry_identity_snapshot_json"))
        return result

    def find_submission_by_idempotency(self, *, workspace_id: int, investigation_id: str,
                                       idempotency_key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT submission_id, action_id, action_version, submission_payload_hash,
                   submitted_by_user_id, idempotency_key, submitted_at
            FROM ttl_iis_action_completion_submissions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": idempotency_key}).mappings().first()
        return dict(row) if row else None

    def create_submission(self, *, workspace_id: int, investigation_id: str, action_id: str,
                          action_version: int, scope_version_id: str, scope_version_number: int,
                          submission_id: str, actor_id: str, assignment_id: str,
                          rationale: str, payload_hash: str, idempotency_key: str,
                          evidence_links: list[Mapping[str, Any]]) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_action_completion_submissions_v2 (
                submission_id, workspace_id, investigation_id, action_id, action_version,
                scope_version_id, scope_version_number, submission_rationale,
                submitted_by_user_id, submitted_assignment_id, submission_payload_hash,
                idempotency_key, submitted_at
            ) VALUES (
                :submission,:w,:i,:action,:version,:scope_id,:scope_number,:rationale,
                :actor,:assignment,:hash,:key,NOW()
            )
        """), {
            "submission": submission_id, "w": workspace_id, "i": investigation_id,
            "action": action_id, "version": action_version,
            "scope_id": scope_version_id, "scope_number": scope_version_number,
            "rationale": rationale, "actor": str(actor_id), "assignment": assignment_id,
            "hash": payload_hash, "key": idempotency_key,
        })
        for link in evidence_links:
            self.db.execute(text("""
                INSERT INTO ttl_iis_action_completion_evidence_v2 (
                    completion_evidence_id, workspace_id, investigation_id, submission_id, evidence_link_id,
                    canonical_evidence_id, evidence_version, evidence_type, evidence_hash,
                    registry_lifecycle, evidence_identity_snapshot_json, linked_at
                ) VALUES (
                    :evidence_id,:w,:i,:submission,:link_id,:canonical_id,:version,:evidence_type,:hash,
                    :lifecycle,CAST(:snapshot AS JSONB),NOW()
                )
            """), {
                "evidence_id": f"iis-action-completion-evidence:{__import__('uuid').uuid4()}",
                "w": workspace_id, "i": investigation_id, "submission": submission_id,
                "link_id": link["evidence_link_id"], "canonical_id": link["canonical_evidence_id"],
                "version": int(link["evidence_version"]), "evidence_type": link["evidence_type"],
                "hash": str(link["evidence_hash"]).lower(), "lifecycle": link["registry_lifecycle"],
                "snapshot": self._json(link["identity_snapshot"]),
            })

    def get_submission(self, *, workspace_id: int, investigation_id: str,
                       action_id: str, submission_id: str) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT s.*, a.current_version, a.current_status, a.completion_validation_status,
                   a.issue_resolution_status, av.action_plan_json, av.plan_hash
            FROM ttl_iis_action_completion_submissions_v2 s
            JOIN ttl_iis_actions_v2 a ON a.workspace_id=s.workspace_id
             AND a.investigation_id=s.investigation_id AND a.action_id=s.action_id
            JOIN ttl_iis_action_versions_v2 av ON av.workspace_id=s.workspace_id
             AND av.investigation_id=s.investigation_id AND av.action_id=s.action_id
             AND av.version_number=s.action_version
            WHERE s.workspace_id=:w AND s.investigation_id=:i
              AND s.action_id=:action AND s.submission_id=:submission
        """), {"w": workspace_id, "i": investigation_id, "action": action_id,
                "submission": submission_id}).mappings().first()
        if row is None:
            raise KeyError("Action completion-evidence submission not found")
        result = dict(row)
        result["action_plan_json"] = self._json_value(result.get("action_plan_json"))
        result["evidence"] = self.list_submission_evidence(
            workspace_id=workspace_id, investigation_id=investigation_id, submission_id=submission_id
        )
        return result

    def list_submission_evidence(self, *, workspace_id: int, investigation_id: str,
                                 submission_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT evidence_link_id, canonical_evidence_id, evidence_version,
                   evidence_type, evidence_hash, registry_lifecycle,
                   evidence_identity_snapshot_json, linked_at
            FROM ttl_iis_action_completion_evidence_v2
            WHERE workspace_id=:w AND investigation_id=:i AND submission_id=:submission
            ORDER BY canonical_evidence_id, evidence_version
        """), {"w": workspace_id, "i": investigation_id, "submission": submission_id}).mappings().all()
        result = []
        for row in rows:
            item = dict(row)
            item["evidence_identity_snapshot_json"] = self._json_value(item.get("evidence_identity_snapshot_json"))
            result.append(item)
        return result

    def find_validation_by_idempotency(self, *, workspace_id: int, investigation_id: str,
                                       idempotency_key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT validation_id, action_id, submission_id, decision, validator_user_id,
                   validation_payload_hash, idempotency_key, validated_at
            FROM ttl_iis_action_completion_validations_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": idempotency_key}).mappings().first()
        return dict(row) if row else None

    def get_submission_validation(self, *, workspace_id: int, investigation_id: str,
                                  submission_id: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_action_completion_validations_v2
            WHERE workspace_id=:w AND investigation_id=:i AND submission_id=:submission
        """), {"w": workspace_id, "i": investigation_id, "submission": submission_id}).mappings().first()
        return dict(row) if row else None

    def insert_validation(self, *, workspace_id: int, investigation_id: str,
                          action_id: str, submission_id: str, validation_id: str,
                          actor_id: str, assignment_id: str, decision: str,
                          rationale: str, payload_hash: str, idempotency_key: str) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_action_completion_validations_v2 (
                validation_id, workspace_id, investigation_id, action_id, submission_id,
                validator_user_id, validator_assignment_id, decision, validation_rationale,
                validation_payload_hash, idempotency_key, validated_at
            ) VALUES (:id,:w,:i,:action,:submission,:actor,:assignment,:decision,:rationale,:hash,:key,NOW())
        """), {
            "id": validation_id, "w": workspace_id, "i": investigation_id,
            "action": action_id, "submission": submission_id, "actor": str(actor_id),
            "assignment": assignment_id, "decision": decision, "rationale": rationale,
            "hash": payload_hash, "key": idempotency_key,
        })

    def find_resolution_by_idempotency(self, *, workspace_id: int, investigation_id: str,
                                       idempotency_key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT resolution_assessment_id, action_id, action_version, assessment_version,
                   resolution_status, resolution_rationale, assessed_by_user_id, assessment_payload_hash,
                   idempotency_key, assessed_at
            FROM ttl_iis_action_resolution_assessments_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": idempotency_key}).mappings().first()
        return dict(row) if row else None

    def get_latest_resolution(self, *, workspace_id: int, investigation_id: str,
                              action_id: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_action_resolution_assessments_v2
            WHERE workspace_id=:w AND investigation_id=:i AND action_id=:action
            ORDER BY assessment_version DESC LIMIT 1
        """), {"w": workspace_id, "i": investigation_id, "action": action_id}).mappings().first()
        return dict(row) if row else None

    def insert_resolution_assessment(self, *, workspace_id: int, investigation_id: str,
                                    action_id: str, action_version: int,
                                    assessment_version: int, supersedes_version: int | None,
                                    validation_id: str | None, assessment_id: str,
                                    actor_id: str, assignment_id: str, status: str,
                                    rationale: str, payload_hash: str, idempotency_key: str) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_action_resolution_assessments_v2 (
                resolution_assessment_id, workspace_id, investigation_id, action_id,
                action_version, assessment_version, supersedes_version, validation_id,
                resolution_status, resolution_rationale, assessed_by_user_id,
                assessor_assignment_id, assessment_payload_hash, idempotency_key, assessed_at
            ) VALUES (:id,:w,:i,:action,:action_version,:assessment_version,:supersedes,
                      :validation_id,:status,:rationale,:actor,:assignment,:hash,:key,NOW())
        """), {
            "id": assessment_id, "w": workspace_id, "i": investigation_id, "action": action_id,
            "action_version": action_version, "assessment_version": assessment_version,
            "supersedes": supersedes_version, "validation_id": validation_id,
            "status": status, "rationale": rationale, "actor": str(actor_id),
            "assignment": assignment_id, "hash": payload_hash, "key": idempotency_key,
        })

    def update_action_completion_state(self, *, workspace_id: int, investigation_id: str,
                                       action_id: str, validation_status: str | None = None,
                                       resolution_status: str | None = None) -> None:
        self.db.execute(text("""
            UPDATE ttl_iis_actions_v2
            SET completion_validation_status=COALESCE(:validation,completion_validation_status),
                issue_resolution_status=COALESCE(:resolution,issue_resolution_status),
                updated_at=NOW()
            WHERE workspace_id=:w AND investigation_id=:i AND action_id=:action
        """), {"validation": validation_status, "resolution": resolution_status,
                "w": workspace_id, "i": investigation_id, "action": action_id})

    def list_completion_history(self, *, workspace_id: int, investigation_id: str,
                                action_id: str) -> dict[str, Any]:
        submissions = self.db.execute(text("""
            SELECT submission_id, action_version, scope_version_id, scope_version_number,
                   submission_rationale, submitted_by_user_id, submitted_assignment_id,
                   submission_payload_hash, idempotency_key, submitted_at
            FROM ttl_iis_action_completion_submissions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND action_id=:action
            ORDER BY submitted_at DESC, submission_id DESC
        """), {"w": workspace_id, "i": investigation_id, "action": action_id}).mappings().all()
        validations = self.db.execute(text("""
            SELECT validation_id, submission_id, validator_user_id, validator_assignment_id,
                   decision, validation_rationale, validation_payload_hash, idempotency_key, validated_at
            FROM ttl_iis_action_completion_validations_v2
            WHERE workspace_id=:w AND investigation_id=:i AND action_id=:action
            ORDER BY validated_at DESC, validation_id DESC
        """), {"w": workspace_id, "i": investigation_id, "action": action_id}).mappings().all()
        resolutions = self.db.execute(text("""
            SELECT resolution_assessment_id, action_version, assessment_version,
                   supersedes_version, validation_id, resolution_status, resolution_rationale,
                   assessed_by_user_id, assessor_assignment_id, assessment_payload_hash,
                   idempotency_key, assessed_at
            FROM ttl_iis_action_resolution_assessments_v2
            WHERE workspace_id=:w AND investigation_id=:i AND action_id=:action
            ORDER BY assessment_version DESC
        """), {"w": workspace_id, "i": investigation_id, "action": action_id}).mappings().all()
        submission_values = []
        for row in submissions:
            item = dict(row)
            item["evidence"] = self.list_submission_evidence(
                workspace_id=workspace_id, investigation_id=investigation_id,
                submission_id=str(item["submission_id"]),
            )
            submission_values.append(item)
        return {
            "submissions": submission_values,
            "validations": [dict(row) for row in validations],
            "resolution_assessments": [dict(row) for row in resolutions],
        }


__all__ = ["ActionCompletionRepository"]
