from __future__ import annotations
from sqlalchemy import text

class CaseGovernanceRepository:
    def __init__(self, db): self.db = db

    def get_case(self, *, workspace_id: int, investigation_id: str, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT investigation_id, workspace_id, status, authority_status,
                   current_mandate_version, current_scope_version,
                   current_workplan_version, initiated_by_user_id, case_classification,
                   subject_reference_json, claim_id, version_number, composite_snapshot_id,
                   correlation_id
            FROM ttl_investigation_cases_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        if row is None: raise KeyError("Investigation not found")
        return dict(row)

    def get_current_scope(self, *, workspace_id: int, investigation_id: str, case: dict) -> dict:
        if case.get("current_scope_version") is None or case.get("authority_status") != "AUTHORIZED":
            raise ValueError("An approved authority and scope are required before planning")
        row = self.db.execute(text("""
            SELECT s.scope_version_id, s.version_number, s.mandate_id, s.mandate_version,
                   s.scope_payload_json, s.scope_hash, s.status
            FROM ttl_iis_scope_versions_v2 s
            WHERE s.workspace_id=:workspace_id AND s.investigation_id=:investigation_id
              AND s.version_number=:version_number AND s.status='APPROVED'
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "version_number": int(case["current_scope_version"])}).mappings().first()
        if row is None: raise ValueError("The case has no currently approved scope version")
        result = dict(row)
        payload = result.get("scope_payload_json")
        if isinstance(payload, str):
            import json
            result["scope_payload_json"] = json.loads(payload)
        return result

    def list_assignments(self, *, workspace_id: int, investigation_id: str, active_only: bool = False) -> list[dict]:
        clause = "AND revoked_at IS NULL AND effective_at <= NOW() AND (expires_at IS NULL OR expires_at > NOW())" if active_only else ""
        rows = self.db.execute(text(f"""
            SELECT assignment_id, principal_type, principal_id, role, actions_json,
                   clearance_level, access_boundary_json, assignment_reason,
                   assigned_by_user_id, effective_at, expires_at, revoked_at,
                   revoked_by_user_id, assigned_at
            FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            {clause}
            ORDER BY assigned_at DESC, assignment_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        return [dict(row) for row in rows]

    def get_assignment(self, *, workspace_id: int, investigation_id: str, assignment_id: str, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "assignment_id": assignment_id}).mappings().first()
        if row is None: raise KeyError("Case assignment not found")
        return dict(row)

    def list_conflicts(self, *, workspace_id: int, investigation_id: str) -> list[dict]:
        rows = self.db.execute(text("""
            SELECT conflict_id, principal_type, principal_id, conflict_type, declaration,
                   conflict_status, declared_at, reviewed_by_user_id, reviewed_at, resolution_note
            FROM ttl_iis_case_conflicts_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY declared_at DESC, conflict_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        return [dict(row) for row in rows]

    def get_conflict(self, *, workspace_id: int, investigation_id: str, conflict_id: str, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_case_conflicts_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND conflict_id=:conflict_id {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "conflict_id": conflict_id}).mappings().first()
        if row is None: raise KeyError("Conflict declaration not found")
        return dict(row)

    def get_question(self, *, workspace_id: int, investigation_id: str, question_id: str) -> dict:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_questions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND question_id=:question_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "question_id": question_id}).mappings().first()
        if row is None: raise KeyError("Investigation question not found")
        return dict(row)

    def get_hypothesis(self, *, workspace_id: int, investigation_id: str, hypothesis_id: str) -> dict:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_hypotheses_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND hypothesis_id=:hypothesis_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "hypothesis_id": hypothesis_id}).mappings().first()
        if row is None: raise KeyError("Investigation hypothesis not found")
        return dict(row)

    def get_workplan(self, *, workspace_id: int, investigation_id: str, version_number: int, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_workplans_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND version_number=:version_number {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "version_number": version_number}).mappings().first()
        if row is None: raise KeyError("Workplan version not found")
        result = dict(row)
        payload = result.get("workplan_payload_json")
        if isinstance(payload, str):
            import json
            result["workplan_payload_json"] = json.loads(payload)
        return result

    def get_assessment_criteria_revision(
        self, *, workspace_id: int, investigation_id: str, revision_id: str, for_update: bool = False,
    ) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_question_criteria_revisions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND revision_id=:revision_id {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "revision_id": revision_id}).mappings().first()
        if row is None:
            raise KeyError("Assessment-criteria revision not found")
        result = dict(row)
        payload = result.get("criteria_payload_json")
        if isinstance(payload, str):
            import json
            result["criteria_payload_json"] = json.loads(payload)
        return result

    def list_assessment_criteria(self, *, workspace_id: int, investigation_id: str) -> list[dict]:
        rows = self.db.execute(text("""
            SELECT r.workspace_id, r.investigation_id, r.revision_id, r.question_id,
                   q.question_code, r.scope_version_id, r.scope_hash, r.question_record_hash,
                   r.mandate_id, r.mandate_version, r.workplan_id,
                   r.workplan_version_number, r.workplan_hash, r.version_number,
                   r.supersedes_revision_id, r.status, r.criteria_payload_json,
                   r.revision_hash, r.created_by_user_id, r.created_at,
                   r.submitted_by_user_id, r.submitted_at,
                   rv.reviewer_user_id, rv.review_decision, rv.rationale AS review_rationale, rv.reviewed_at,
                   rv.revision_hash AS reviewed_revision_hash,
                   d.approver_user_id, d.decision AS final_decision, d.rationale AS decision_rationale,
                   d.decided_at, d.revision_hash AS decided_revision_hash
            FROM ttl_iis_question_criteria_revisions_v2 r
            JOIN ttl_iis_questions_v2 q
              ON q.workspace_id=r.workspace_id AND q.investigation_id=r.investigation_id
             AND q.scope_version_id=r.scope_version_id AND q.question_id=r.question_id
            LEFT JOIN LATERAL (
                SELECT reviewer_user_id, review_decision, rationale, reviewed_at, revision_hash
                FROM ttl_iis_question_criteria_reviews_v2
                WHERE workspace_id=r.workspace_id AND investigation_id=r.investigation_id
                  AND revision_id=r.revision_id
                ORDER BY reviewed_at DESC LIMIT 1
            ) rv ON TRUE
            LEFT JOIN LATERAL (
                SELECT approver_user_id, decision, rationale, decided_at, revision_hash
                FROM ttl_iis_question_criteria_decisions_v2
                WHERE workspace_id=r.workspace_id AND investigation_id=r.investigation_id
                  AND revision_id=r.revision_id
                ORDER BY decided_at DESC LIMIT 1
            ) d ON TRUE
            WHERE r.workspace_id=:workspace_id AND r.investigation_id=:investigation_id
            ORDER BY r.created_at DESC, r.question_id, r.version_number DESC
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        result: list[dict] = []
        for row in rows:
            item = dict(row)
            payload = item.get("criteria_payload_json")
            if isinstance(payload, str):
                import json
                item["criteria_payload_json"] = json.loads(payload)
            result.append(item)
        return result

    def list_planning(self, *, workspace_id: int, investigation_id: str) -> dict:
        q = self.db.execute(text("""
            SELECT question_id, scope_version_id, question_code, question_text, objective,
                   criteria_json, assumptions_json, exclusions_json, record_status, record_hash,
                   created_by_user_id, created_at
            FROM ttl_iis_questions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY created_at, question_code
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        h = self.db.execute(text("""
            SELECT hypothesis_id, scope_version_id, question_id, hypothesis_code, title,
                   hypothesis_text, alternative_explanation, assumptions_json, testability,
                   hypothesis_state, created_by_user_id, created_at
            FROM ttl_iis_hypotheses_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY created_at, hypothesis_code
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        w = self.db.execute(text("""
            SELECT workplan_id, version_number, scope_version_id, status, plan_hash,
                   created_by_user_id, created_at, submitted_by_user_id, submitted_at,
                   reviewed_by_user_id, reviewed_at, decided_by_user_id, decided_at, decision_rationale
            FROM ttl_iis_workplans_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY version_number DESC
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        return {"questions": [dict(x) for x in q], "hypotheses": [dict(x) for x in h], "workplans": [dict(x) for x in w]}

__all__ = ["CaseGovernanceRepository"]
