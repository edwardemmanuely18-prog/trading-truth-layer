from __future__ import annotations

import json
from typing import Any, Mapping
from sqlalchemy import text


class RecommendationActionRepository:
    """Persistence adapter for IIS-07 recommendations and corrective actions."""

    def __init__(self, db):
        self.db = db

    @staticmethod
    def _json_value(value: Any) -> Any:
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value
        return value

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    def lock_case(self, *, workspace_id: int, investigation_id: str) -> None:
        lock_key = f"iis07-actions:{workspace_id}:{investigation_id}"
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"), {"lock_key": lock_key})

    def get_recommendation(self, *, workspace_id: int, investigation_id: str,
                           recommendation_id: str, for_update: bool = False) -> dict[str, Any]:
        suffix = " FOR UPDATE OF r" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT r.recommendation_id, r.current_version, r.current_status,
                   r.created_by_user_id AS recommendation_created_by_user_id,
                   r.created_at AS recommendation_created_at,
                   v.scope_version_id, v.scope_version_number, v.recommendation_type,
                   v.title, v.rationale, v.expected_outcome, v.priority,
                   v.finding_id, v.finding_version, v.workplan_id, v.workplan_version,
                   v.objective_text, v.action_plan_json, v.payload_hash, v.created_by_user_id,
                   v.created_at, v.idempotency_key
            FROM ttl_iis_recommendations_v2 r
            JOIN ttl_iis_recommendation_versions_v2 v
              ON v.workspace_id=r.workspace_id AND v.investigation_id=r.investigation_id
             AND v.recommendation_id=r.recommendation_id AND v.version_number=r.current_version
            WHERE r.workspace_id=:w AND r.investigation_id=:i AND r.recommendation_id=:id
            {suffix}
        """), {"w": workspace_id, "i": investigation_id, "id": recommendation_id}).mappings().first()
        if row is None:
            raise KeyError("IIS recommendation not found")
        result = dict(row)
        result["action_plan"] = self._json_value(result.pop("action_plan_json"))
        return result

    def get_recommendation_version(self, *, workspace_id: int, investigation_id: str,
                                  recommendation_id: str, version: int) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_recommendation_versions_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND recommendation_id=:id AND version_number=:v
        """), {"w": workspace_id, "i": investigation_id, "id": recommendation_id, "v": version}).mappings().first()
        if row is None:
            raise KeyError("Recommendation version not found")
        result = dict(row)
        result["action_plan_json"] = self._json_value(result.get("action_plan_json"))
        return result

    def find_recommendation_idempotency(self, *, workspace_id: int, investigation_id: str,
                                        idempotency_key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT recommendation_id, version_number, payload_hash
            FROM ttl_iis_recommendation_versions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": idempotency_key}).mappings().first()
        return dict(row) if row else None

    def find_management_response_idempotency(self, *, workspace_id: int, investigation_id: str,
                                             idempotency_key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT response_id, recommendation_id, recommendation_version, decision, payload_hash, responded_by_user_id
            FROM ttl_iis_management_responses_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": idempotency_key}).mappings().first()
        return dict(row) if row else None

    def find_event_idempotency(self, *, workspace_id: int, investigation_id: str,
                               idempotency_key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT event_id, event_type, actor_id, payload_json
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:w AND aggregate_type='CASE' AND aggregate_id=:i
              AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": idempotency_key}).mappings().first()
        if row is None:
            return None
        result = dict(row)
        result["payload_json"] = self._json_value(result.get("payload_json"))
        return result

    def get_finding_version(self, *, workspace_id: int, investigation_id: str,
                            finding_id: str, finding_version: int) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT finding_id, finding_version, scope_version_id, scope_version_number,
                   workflow_status, title, payload_hash
            FROM ttl_iis_finding_versions_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND finding_id=:id AND finding_version=:v
        """), {"w": workspace_id, "i": investigation_id, "id": finding_id, "v": finding_version}).mappings().first()
        if row is None:
            raise KeyError("Exact finding version not found")
        return dict(row)

    def get_workplan(self, *, workspace_id: int, investigation_id: str,
                     workplan_id: str, workplan_version: int) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT workplan_id, version_number, scope_version_id, status,
                   workplan_payload_json, plan_hash
            FROM ttl_iis_workplans_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND workplan_id=:id AND version_number=:v
        """), {"w": workspace_id, "i": investigation_id, "id": workplan_id, "v": workplan_version}).mappings().first()
        if row is None:
            raise KeyError("Exact workplan version not found")
        result = dict(row)
        result["workplan_payload_json"] = self._json_value(result.get("workplan_payload_json"))
        return result

    def validate_owner_assignment(self, *, workspace_id: int, investigation_id: str,
                                  assignment_id: str, principal_id: str) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT assignment_id, principal_type, principal_id, role, clearance_level,
                   actions_json, revoked_at, effective_at, expires_at
            FROM ttl_iis_case_access_v2
            WHERE workspace_id=:w AND investigation_id=:i AND assignment_id=:assignment
              AND principal_type='INTERNAL_USER' AND principal_id=:principal
              AND revoked_at IS NULL AND effective_at <= NOW()
              AND (expires_at IS NULL OR expires_at > NOW())
        """), {"w": workspace_id, "i": investigation_id,
                "assignment": assignment_id, "principal": principal_id}).mappings().first()
        if row is None:
            raise ValueError("The internal responsible party must have the exact active case assignment supplied in owner_assignment_id")
        return dict(row)

    def validate_action_dependencies(self, *, workspace_id: int, investigation_id: str,
                                     action_id: str | None, dependency_ids: list[str]) -> None:
        if not dependency_ids:
            return
        if action_id and action_id in dependency_ids:
            raise ValueError("An action cannot depend on itself")
        rows = self.db.execute(text("""
            SELECT action_id, current_status
            FROM ttl_iis_actions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND action_id = ANY(:ids)
        """), {"w": workspace_id, "i": investigation_id, "ids": dependency_ids}).mappings().all()
        found = {str(row["action_id"]) for row in rows}
        missing = set(dependency_ids) - found
        if missing:
            raise ValueError(f"Action dependencies must reference existing actions in this investigation: {sorted(missing)}")

    def insert_recommendation(self, *, workspace_id: int, investigation_id: str,
                              actor_id: str, item: Mapping[str, Any], payload_hash: str) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_recommendations_v2
                (recommendation_id, workspace_id, investigation_id, current_version,
                 current_status, created_by_user_id, created_at)
            VALUES (:id,:w,:i,1,'DRAFT',:actor,NOW())
        """), {"id": item["recommendation_id"], "w": workspace_id,
                "i": investigation_id, "actor": str(actor_id)})
        self.insert_recommendation_version(workspace_id=workspace_id, investigation_id=investigation_id,
                                           actor_id=actor_id, item=item, payload_hash=payload_hash)

    def insert_recommendation_version(self, *, workspace_id: int, investigation_id: str,
                                      actor_id: str, item: Mapping[str, Any], payload_hash: str) -> None:
        finding = item.get("finding_reference") or {}
        workplan = item.get("workplan_reference") or {}
        self.db.execute(text("""
            INSERT INTO ttl_iis_recommendation_versions_v2 (
                workspace_id, investigation_id, recommendation_id, version_number, supersedes_version,
                scope_version_id, scope_version_number, recommendation_type, title, rationale,
                expected_outcome, priority, finding_id, finding_version, workplan_id, workplan_version,
                objective_text, action_plan_json, payload_hash, idempotency_key, created_by_user_id, created_at
            ) VALUES (
                :w,:i,:id,:version,:supersedes,:scope_id,:scope_number,:type,:title,:rationale,
                :expected,:priority,:finding_id,:finding_version,:workplan_id,:workplan_version,
                :objective,CAST(:action_plan AS JSONB),:hash,:idempotency,:actor,NOW()
            )
        """), {
            "w": workspace_id, "i": investigation_id, "id": item["recommendation_id"],
            "version": item["recommendation_version"], "supersedes": item.get("supersedes_version"),
            "scope_id": item["scope_version_id"], "scope_number": item["scope_version_number"],
            "type": item["recommendation_type"], "title": item["title"], "rationale": item["rationale"],
            "expected": item["expected_outcome"], "priority": item["priority"],
            "finding_id": finding.get("finding_id"), "finding_version": finding.get("finding_version"),
            "workplan_id": workplan.get("workplan_id"), "workplan_version": workplan.get("workplan_version"),
            "objective": item.get("objective_text"), "action_plan": self._json(item["action_plan"]),
            "hash": payload_hash, "idempotency": item["idempotency_key"], "actor": str(actor_id),
        })

    def update_recommendation_anchor(self, *, workspace_id: int, investigation_id: str,
                                     recommendation_id: str, current_version: int,
                                     current_status: str) -> None:
        self.db.execute(text("""
            UPDATE ttl_iis_recommendations_v2
            SET current_version=:version, current_status=:status, updated_at=NOW()
            WHERE workspace_id=:w AND investigation_id=:i AND recommendation_id=:id
        """), {"version": current_version, "status": current_status,
                "w": workspace_id, "i": investigation_id, "id": recommendation_id})

    def insert_management_response(self, *, workspace_id: int, investigation_id: str,
                                   recommendation_id: str, recommendation_version: int,
                                   response_id: str, actor_id: str, assignment_id: str,
                                   item: Mapping[str, Any], payload_hash: str) -> None:
        party = item["responding_party"]
        modified = item.get("modified_action_plan")
        self.db.execute(text("""
            INSERT INTO ttl_iis_management_responses_v2 (
                response_id, workspace_id, investigation_id, recommendation_id, recommendation_version,
                decision, response_rationale, responding_party_type, responding_party_id,
                responding_party_name, authorization_reference, modified_action_plan_json,
                deferred_until, referred_to, responded_by_user_id, responding_assignment_id,
                record_payload_hash, payload_hash, idempotency_key, responded_at
            ) VALUES (
                :response,:w,:i,:recommendation,:version,:decision,:rationale,:party_type,:party_id,
                :party_name,:authorization,CAST(:modified AS JSONB),:deferred,:referred,:actor,:assignment,
                :record_hash,:hash,:idempotency,NOW()
            )
        """), {
            "response": response_id, "w": workspace_id, "i": investigation_id,
            "recommendation": recommendation_id, "version": recommendation_version,
            "decision": item["decision"], "rationale": item["response_rationale"],
            "party_type": party["party_type"], "party_id": party["party_id"],
            "party_name": party["display_name"], "authorization": item["authorization_reference"],
            "modified": self._json(modified) if modified is not None else None,
            "deferred": item.get("deferred_until"), "referred": item.get("referred_to"),
            "actor": str(actor_id), "assignment": assignment_id,
            "record_hash": payload_hash, "hash": payload_hash,
            "idempotency": item["idempotency_key"],
        })

    def get_management_response(self, *, workspace_id: int, investigation_id: str,
                                recommendation_id: str, recommendation_version: int) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_management_responses_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND recommendation_id=:id AND recommendation_version=:v
        """), {"w": workspace_id, "i": investigation_id,
                "id": recommendation_id, "v": recommendation_version}).mappings().first()
        if row is None:
            raise KeyError("Management response not found")
        result = dict(row)
        result["modified_action_plan_json"] = self._json_value(result.get("modified_action_plan_json"))
        return result

    def create_action(self, *, workspace_id: int, investigation_id: str, action_id: str,
                      recommendation_id: str, recommendation_version: int,
                      response_id: str, actor_id: str, status: str,
                      scope_version_id: str, scope_version_number: int,
                      plan: Mapping[str, Any], plan_hash: str, idempotency_key: str) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_actions_v2 (
                action_id, workspace_id, investigation_id, recommendation_id, recommendation_version,
                response_id, current_version, current_status, completion_validation_status,
                issue_resolution_status, created_by_user_id, created_at, updated_at
            ) VALUES (:action,:w,:i,:recommendation,:recommendation_version,:response,1,:status,
                      'NOT_STARTED','NOT_ASSESSED',:actor,NOW(),NOW())
        """), {
            "action": action_id, "w": workspace_id, "i": investigation_id,
            "recommendation": recommendation_id, "recommendation_version": recommendation_version,
            "response": response_id, "status": status, "actor": str(actor_id),
        })
        self.insert_action_version(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
            version=1, supersedes_version=None, scope_version_id=scope_version_id,
            scope_version_number=scope_version_number, plan=plan, plan_hash=plan_hash,
            idempotency_key=idempotency_key, actor_id=actor_id,
        )

    def insert_action_version(self, *, workspace_id: int, investigation_id: str, action_id: str,
                              version: int, supersedes_version: int | None,
                              scope_version_id: str, scope_version_number: int,
                              plan: Mapping[str, Any], plan_hash: str,
                              idempotency_key: str, actor_id: str) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_action_versions_v2 (
                workspace_id, investigation_id, action_id, version_number, supersedes_version,
                scope_version_id, scope_version_number, action_plan_json, plan_hash,
                idempotency_key, created_by_user_id, created_at
            ) VALUES (:w,:i,:action,:version,:supersedes,:scope_id,:scope_number,
                      CAST(:plan AS JSONB),:hash,:idempotency,:actor,NOW())
        """), {
            "w": workspace_id, "i": investigation_id, "action": action_id,
            "version": version, "supersedes": supersedes_version,
            "scope_id": scope_version_id, "scope_number": scope_version_number,
            "plan": self._json(plan), "hash": plan_hash,
            "idempotency": idempotency_key, "actor": str(actor_id),
        })

    def get_action(self, *, workspace_id: int, investigation_id: str,
                   action_id: str, for_update: bool = False) -> dict[str, Any]:
        suffix = " FOR UPDATE OF a" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT a.action_id, a.recommendation_id, a.recommendation_version, a.response_id,
                   a.current_version, a.current_status, a.completion_validation_status,
                   a.issue_resolution_status, a.created_by_user_id, a.created_at, a.updated_at,
                   r.scope_version_id, r.scope_version_number,
                   v.action_plan_json, v.plan_hash, v.idempotency_key
            FROM ttl_iis_actions_v2 a
            JOIN ttl_iis_action_versions_v2 v
              ON v.workspace_id=a.workspace_id AND v.investigation_id=a.investigation_id
             AND v.action_id=a.action_id AND v.version_number=a.current_version
            JOIN ttl_iis_recommendation_versions_v2 r
              ON r.workspace_id=a.workspace_id AND r.investigation_id=a.investigation_id
             AND r.recommendation_id=a.recommendation_id AND r.version_number=a.recommendation_version
            WHERE a.workspace_id=:w AND a.investigation_id=:i AND a.action_id=:id
            {suffix}
        """), {"w": workspace_id, "i": investigation_id, "id": action_id}).mappings().first()
        if row is None:
            raise KeyError("Corrective action not found")
        result = dict(row)
        result["action_plan"] = self._json_value(result.pop("action_plan_json"))
        return result

    def find_action_by_response(self, *, workspace_id: int, investigation_id: str,
                                recommendation_id: str, recommendation_version: int) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT action_id, current_status, current_version
            FROM ttl_iis_actions_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND recommendation_id=:recommendation AND recommendation_version=:version
        """), {"w": workspace_id, "i": investigation_id,
                "recommendation": recommendation_id, "version": recommendation_version}).mappings().first()
        return dict(row) if row else None

    def update_action_state(self, *, workspace_id: int, investigation_id: str,
                            action_id: str, current_version: int,
                            current_status: str | None = None,
                            completion_validation_status: str | None = None) -> None:
        self.db.execute(text("""
            UPDATE ttl_iis_actions_v2
            SET current_version=:version,
                current_status=COALESCE(:status,current_status),
                completion_validation_status=COALESCE(:validation,completion_validation_status),
                updated_at=NOW()
            WHERE workspace_id=:w AND investigation_id=:i AND action_id=:id
        """), {"version": current_version, "status": current_status,
                "validation": completion_validation_status,
                "w": workspace_id, "i": investigation_id, "id": action_id})

    def get_action_milestone_projection(self, *, workspace_id: int, investigation_id: str,
                                        action_id: str) -> list[dict[str, Any]] | None:
        row = self.db.execute(text("""
            SELECT payload_json
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:w AND investigation_id=:i AND aggregate_type='CASE'
              AND aggregate_id=:i AND event_type='ACTION_STATUS_CHANGED'
              AND payload_json->>'action_id'=:action_id
              AND jsonb_typeof(payload_json->'milestone_projection')='array'
            ORDER BY event_sequence DESC LIMIT 1
        """), {"w": workspace_id, "i": investigation_id, "action_id": action_id}).mappings().first()
        if row is None:
            return None
        payload = self._json_value(row.get("payload_json")) or {}
        projection = payload.get("milestone_projection") if isinstance(payload, Mapping) else None
        return [dict(item) for item in projection] if isinstance(projection, list) else None

    def list_recommendations(self, *, workspace_id: int, investigation_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Return current recommendations with linked-finding materiality and case classification.

        Materiality is projected from the latest assessment for the exact finding
        version referenced by this recommendation. Classification is inherited
        from the parent investigation case. Both are read-only display projections;
        neither value is copied into or written to the recommendation record.
        """
        rows = self.db.execute(text("""
            SELECT r.recommendation_id, r.current_version, r.current_status, r.created_by_user_id,
                   r.created_at, v.title, v.priority, v.recommendation_type, v.finding_id,
                   v.finding_version, v.workplan_id, v.workplan_version, v.objective_text,
                   v.scope_version_id, v.scope_version_number,
                   ma.assessment AS materiality,
                   c.case_classification AS classification
            FROM ttl_iis_recommendations_v2 r
            JOIN ttl_iis_recommendation_versions_v2 v
              ON v.workspace_id=r.workspace_id AND v.investigation_id=r.investigation_id
             AND v.recommendation_id=r.recommendation_id AND v.version_number=r.current_version
            LEFT JOIN ttl_investigation_cases_v2 c
              ON c.workspace_id=r.workspace_id AND c.investigation_id=r.investigation_id
            LEFT JOIN LATERAL (
                SELECT m.assessment
                FROM ttl_iis_finding_materiality_assessments_v2 m
                WHERE m.workspace_id=v.workspace_id AND m.investigation_id=v.investigation_id
                  AND m.finding_id=v.finding_id AND m.finding_version=v.finding_version
                ORDER BY m.assessed_at DESC, m.assessment_version DESC, m.assessment_id DESC
                LIMIT 1
            ) ma ON TRUE
            WHERE r.workspace_id=:w AND r.investigation_id=:i
            ORDER BY r.created_at DESC, r.recommendation_id DESC LIMIT :limit
        """), {"w": workspace_id, "i": investigation_id, "limit": max(1, min(int(limit), 250))}).mappings().all()
        return [dict(row) for row in rows]

    def list_actions(self, *, workspace_id: int, investigation_id: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT a.action_id, a.recommendation_id, a.recommendation_version,
                   a.current_version, a.current_status, a.completion_validation_status,
                   a.issue_resolution_status, a.created_by_user_id, a.created_at,
                   v.action_plan_json, r.title AS recommendation_title,
                   ma.assessment AS materiality, c.case_classification AS classification
            FROM ttl_iis_actions_v2 a
            JOIN ttl_iis_action_versions_v2 v
              ON v.workspace_id=a.workspace_id AND v.investigation_id=a.investigation_id
             AND v.action_id=a.action_id AND v.version_number=a.current_version
            JOIN ttl_iis_recommendation_versions_v2 r
              ON r.workspace_id=a.workspace_id AND r.investigation_id=a.investigation_id
             AND r.recommendation_id=a.recommendation_id AND r.version_number=a.recommendation_version
            LEFT JOIN ttl_investigation_cases_v2 c
              ON c.workspace_id=a.workspace_id AND c.investigation_id=a.investigation_id
            LEFT JOIN LATERAL (
                SELECT m.assessment
                FROM ttl_iis_finding_materiality_assessments_v2 m
                WHERE m.workspace_id=r.workspace_id AND m.investigation_id=r.investigation_id
                  AND m.finding_id=r.finding_id AND m.finding_version=r.finding_version
                ORDER BY m.assessed_at DESC, m.assessment_version DESC, m.assessment_id DESC
                LIMIT 1
             ) ma ON TRUE            WHERE a.workspace_id=:w AND a.investigation_id=:i
            ORDER BY a.created_at DESC, a.action_id DESC LIMIT :limit
        """), {"w": workspace_id, "i": investigation_id, "limit": max(1, min(int(limit), 250))}).mappings().all()
        result = []
        for row in rows:
            item = dict(row)
            item["action_plan"] = self._json_value(item.pop("action_plan_json"))
            result.append(item)
        return result


__all__ = ["RecommendationActionRepository"]
