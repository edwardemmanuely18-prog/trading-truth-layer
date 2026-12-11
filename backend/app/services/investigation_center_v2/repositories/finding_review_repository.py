from __future__ import annotations

import json
from typing import Any, Mapping

from sqlalchemy import text

from app.services.investigation_center_v2.repositories.finding_repository import FindingRepository


_TABLES = {
    "FINDING": {
        "review": "ttl_iis_finding_reviews_v2",
        "decision": "ttl_iis_finding_decisions_v2",
        "id": "finding_id",
        "version": "finding_version",
        "update": "ttl_iis_finding_versions_v2",
    },
    "CONCLUSION": {
        "review": "ttl_iis_conclusion_reviews_v2",
        "decision": "ttl_iis_conclusion_decisions_v2",
        "id": "conclusion_id",
        "version": "conclusion_version",
        "update": "ttl_iis_conclusion_versions_v2",
    },
}


class FindingReviewRepository:
    """Persistence adapter for immutable IIS-07 independent review history."""

    def __init__(self, db, *, record_repository=None) -> None:
        self.db = db
        self.records = record_repository or FindingRepository(db)

    @staticmethod
    def _table(record_type: str) -> dict[str, str]:
        key = str(record_type).upper()
        if key not in _TABLES:
            raise ValueError("record_type must be FINDING or CONCLUSION")
        return _TABLES[key]

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    def get_record(self, workspace_id: int, investigation_id: str, record_type: str,
                   record_id: str, version: int, *, for_update: bool = False) -> dict[str, Any]:
        if str(record_type).upper() == "FINDING":
            return self.records.get_finding(workspace_id, investigation_id, record_id, version, for_update=for_update)
        if str(record_type).upper() == "CONCLUSION":
            return self.records.get_conclusion(workspace_id, investigation_id, record_id, version, for_update=for_update)
        raise ValueError("record_type must be FINDING or CONCLUSION")

    def update_status(self, *, workspace_id: int, investigation_id: str, record_type: str,
                      record_id: str, version: int, current_status: str, target_status: str) -> bool:
        if str(record_type).upper() == "FINDING":
            return self.records.update_finding_status(
                workspace_id=workspace_id, investigation_id=investigation_id, finding_id=record_id,
                finding_version=version, current_status=current_status, target_status=target_status,
            )
        if str(record_type).upper() == "CONCLUSION":
            return self.records.update_conclusion_status(
                workspace_id=workspace_id, investigation_id=investigation_id, conclusion_id=record_id,
                conclusion_version=version, current_status=current_status, target_status=target_status,
            )
        raise ValueError("record_type must be FINDING or CONCLUSION")

    def get_submission_actor(self, *, workspace_id: int, investigation_id: str,
                             record_type: str, record_id: str, version: int) -> str | None:
        spec = self._table(record_type)
        event_type = "FINDING_SUBMITTED_FOR_REVIEW" if record_type == "FINDING" else "CONCLUSION_SUBMITTED_FOR_REVIEW"
        field = spec["id"]
        version_field = spec["version"]
        row = self.db.execute(text(f"""
            SELECT actor_id
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND aggregate_type='CASE' AND aggregate_id=:i
              AND event_type=:event_type
              AND payload_json->>'{field}'=:record_id
              AND payload_json->>'{version_field}'=:version
            ORDER BY event_sequence DESC
            LIMIT 1
        """), {"w": workspace_id, "i": investigation_id, "event_type": event_type,
                "record_id": record_id, "version": str(version)}).mappings().first()
        return str(row["actor_id"]) if row and row.get("actor_id") is not None else None

    def lock_idempotency(self, *, workspace_id: int, investigation_id: str,
                         record_type: str, operation: str, key: str) -> None:
        lock_key = f"iis07-review:{workspace_id}:{investigation_id}:{record_type}:{operation}:{key}"
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"), {"lock_key": lock_key})

    def find_review_by_key(self, *, workspace_id: int, investigation_id: str,
                           record_type: str, key: str) -> dict[str, Any] | None:
        table = self._table(record_type)["review"]
        row = self.db.execute(text(f"""
            SELECT * FROM {table}
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": key}).mappings().first()
        return dict(row) if row else None

    def find_decision_by_key(self, *, workspace_id: int, investigation_id: str,
                             record_type: str, key: str) -> dict[str, Any] | None:
        table = self._table(record_type)["decision"]
        row = self.db.execute(text(f"""
            SELECT * FROM {table}
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": key}).mappings().first()
        return dict(row) if row else None

    def get_latest_review(self, *, workspace_id: int, investigation_id: str,
                          record_type: str, record_id: str, version: int) -> dict[str, Any] | None:
        spec = self._table(record_type)
        row = self.db.execute(text(f"""
            SELECT * FROM {spec['review']}
            WHERE workspace_id=:w AND investigation_id=:i
              AND {spec['id']}=:record_id AND {spec['version']}=:version
            ORDER BY reviewed_at DESC, review_id DESC LIMIT 1
        """), {"w": workspace_id, "i": investigation_id,
                "record_id": record_id, "version": version}).mappings().first()
        return dict(row) if row else None

    def insert_review(self, *, workspace_id: int, investigation_id: str,
                      record_type: str, values: Mapping[str, Any]) -> None:
        spec = self._table(record_type)
        subject_id = values["record_id"]
        version = int(values["record_version"])
        self.db.execute(text(f"""
            INSERT INTO {spec['review']} (
                review_id, workspace_id, investigation_id, {spec['id']}, {spec['version']},
                reviewer_assignment_id, reviewer_user_id, review_decision, rationale,
                reviewer_comments_json, challenge_references_json, record_payload_hash, payload_hash,
                idempotency_key, reviewed_at
            ) VALUES (
                :review_id,:w,:i,:record_id,:record_version,:assignment_id,:actor_id,:decision,:rationale,
                CAST(:comments AS JSONB),CAST(:challenges AS JSONB),:record_payload_hash,:payload_hash,:idempotency_key,clock_timestamp()
            )
        """), {
            "review_id": values["review_id"], "w": workspace_id, "i": investigation_id,
            "record_id": subject_id, "record_version": version,
            "assignment_id": values["assignment_id"], "actor_id": values["actor_id"],
            "decision": values["decision"], "rationale": values["rationale"],
            "comments": self._json(values["reviewer_comments"]),
            "challenges": self._json(values["challenge_references"]),
            "record_payload_hash": values["record_payload_hash"],
            "payload_hash": values["payload_hash"], "idempotency_key": values["idempotency_key"],
        })

    def insert_decision(self, *, workspace_id: int, investigation_id: str,
                        record_type: str, values: Mapping[str, Any]) -> None:
        spec = self._table(record_type)
        self.db.execute(text(f"""
            INSERT INTO {spec['decision']} (
                decision_id, workspace_id, investigation_id, {spec['id']}, {spec['version']},
                review_id, reviewer_assignment_id, reviewer_user_id,
                approver_assignment_id, approver_user_id, review_decision,
                decision, rationale, record_payload_hash, payload_hash, idempotency_key, decided_at
            ) VALUES (
                :decision_id,:w,:i,:record_id,:record_version,:review_id,:reviewer_assignment_id,
                :reviewer_user_id,:approver_assignment_id,:approver_user_id,'RECOMMEND',
                :decision,:rationale,:record_payload_hash,:payload_hash,:idempotency_key,clock_timestamp()
            )
        """), {
            "decision_id": values["decision_id"], "w": workspace_id, "i": investigation_id,
            "record_id": values["record_id"], "record_version": values["record_version"],
            "review_id": values["review_id"], "reviewer_assignment_id": values["reviewer_assignment_id"],
            "reviewer_user_id": values["reviewer_user_id"],
            "approver_assignment_id": values["approver_assignment_id"],
            "approver_user_id": values["approver_user_id"],
            "decision": values["decision"], "rationale": values["rationale"],
            "record_payload_hash": values["record_payload_hash"],
            "payload_hash": values["payload_hash"], "idempotency_key": values["idempotency_key"],
        })


    def has_incompatible_reviewer_role(self, *, workspace_id: int, investigation_id: str, actor_id: str) -> bool:
        row = self.db.execute(text("""
            SELECT 1 FROM ttl_iis_case_access_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND principal_type='INTERNAL_USER' AND principal_id=:actor_id
              AND role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','APPROVER')
              AND revoked_at IS NULL AND effective_at <= NOW()
              AND (expires_at IS NULL OR expires_at > NOW())
            LIMIT 1
        """), {"w": workspace_id, "i": investigation_id, "actor_id": str(actor_id)}).first()
        return row is not None

    def list_history(self, *, workspace_id: int, investigation_id: str,
                     record_type: str, record_id: str, version: int) -> dict[str, list[dict[str, Any]]]:
        spec = self._table(record_type)
        params = {"w": workspace_id, "i": investigation_id, "record_id": record_id, "version": version}
        reviews = self.db.execute(text(f"""
            SELECT review_id, reviewer_assignment_id, reviewer_user_id, review_decision, rationale,
                   reviewer_comments_json, challenge_references_json, record_payload_hash, payload_hash, reviewed_at
            FROM {spec['review']}
            WHERE workspace_id=:w AND investigation_id=:i
              AND {spec['id']}=:record_id AND {spec['version']}=:version
            ORDER BY reviewed_at, review_id
        """), params).mappings().all()
        decisions = self.db.execute(text(f"""
            SELECT decision_id, review_id, reviewer_assignment_id, reviewer_user_id,
                   approver_assignment_id, approver_user_id, decision, rationale, payload_hash, decided_at
            FROM {spec['decision']}
            WHERE workspace_id=:w AND investigation_id=:i
              AND {spec['id']}=:record_id AND {spec['version']}=:version
            ORDER BY decided_at, decision_id
        """), params).mappings().all()
        return {"reviews": [dict(row) for row in reviews], "decisions": [dict(row) for row in decisions]}


__all__ = ["FindingReviewRepository"]
