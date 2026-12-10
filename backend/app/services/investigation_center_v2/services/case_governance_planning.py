from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from app.models.authorization_v2_grant import AuthorizationV2Grant

from app.services.authorization_v2.capabilities import (
    INVESTIGATION_ASSIGNMENT_READ, INVESTIGATION_ASSIGNMENT_MANAGE,
    INVESTIGATION_PLAN_MANAGE, INVESTIGATION_PLAN_READ, INVESTIGATION_PLAN_REVIEW, INVESTIGATION_PLAN_DECIDE,
)
from app.services.authorization_v2.member_capability import (
    MemberCapabilityAuthorizationError, require_member_capability,
)

from app.services.investigation_center_v2.contracts.assignment import (
    AssignmentValidationError, normalize_assignment, normalize_conflict,
    OPERATIONAL_ROLES,
)
from app.services.investigation_center_v2.contracts.planning import (
    PlanningValidationError, normalize_hypothesis, normalize_workplan,
)
from app.services.investigation_center_v2.contracts.assessment_criteria import normalize_assessment_criteria
from app.services.investigation_center_v2.contracts.referral import canonical_json, payload_hash
from app.services.investigation_center_v2.domain.planning import PlanningConflict
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.events.idempotency import (
    begin_idempotent_operation, complete_idempotent_operation,
)
from app.services.investigation_center_v2.policies.access_policy import case_action_is_permitted, require_case_access
from app.services.investigation_center_v2.policies.assignment_policy import (
    validate_assignment_set, validate_reviewer_independence, validate_approver_independence,
)
from app.services.investigation_center_v2.policies.planning_policy import next_status, require_status
from app.services.investigation_center_v2.repositories.governance_planning_repository import CaseGovernanceRepository
from app.services.investigation_center_v2.repositories.case_repository import CaseRepository
from app.services.investigation_center_v2.services.planning_materialization import materialize_scope_questions


class CaseGovernanceConflict(RuntimeError):
    """Case access, assignment, conflict or planning governance rejected a mutation."""


class CaseGovernancePlanningService:
    VERSION = "1.0.0"

    def __init__(self, db) -> None:
        self.db = db
        self.repo = CaseGovernanceRepository(db)

    # ------------------------------------------------------------------
    # Internal access and authorization helpers
    # ------------------------------------------------------------------
    def _require_case(self, *, workspace_id: int, investigation_id: str, for_update: bool = False) -> dict:
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=for_update)
        if case.get("authority_status") != "AUTHORIZED":
            raise CaseGovernanceConflict("Case access and planning administration require approved IIS-02 authority")
        if str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED"}:
            raise CaseGovernanceConflict("Closed or resolved cases cannot receive new assignments or planning changes")
        return case

    def _require_access(self, *, workspace_id: int, investigation_id: str, actor_id: str,
                        action: str, purpose: str) -> dict:
        return require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action=action, purpose=purpose,
        )

    def _membership(self, *, workspace_id: int, user_id: int) -> dict:
        row = self.db.execute(text("""
            SELECT wm.user_id, wm.membership_status
            FROM workspace_memberships wm
            JOIN users u ON u.id=wm.user_id
            WHERE wm.workspace_id=:workspace_id AND wm.user_id=:user_id
            LIMIT 1
        """), {"workspace_id": workspace_id, "user_id": user_id}).mappings().first()
        if row is None:
            raise CaseGovernanceConflict("Case assignment target must be an existing internal member of this workspace")
        membership = dict(row)
        status = str(membership.get("membership_status") or "").strip().lower()
        if status != "active":
            raise CaseGovernanceConflict(
                f"Case assignment target workspace membership is {status}; only active members may be assigned"
            )
        return membership

    def _require_member_capability(self, *, workspace_id: int, user_id: int, capability: str) -> None:
        try:
            require_member_capability(
                self.db,
                workspace_id=workspace_id,
                user_id=user_id,
                capability=capability,
            )
        except MemberCapabilityAuthorizationError as exc:
            raise CaseGovernanceConflict(
                f"Assignment target lacks the required effective Authorization V2 capability: {capability}"
            ) from exc

    def _target_capability(self, role: str) -> str:
        if role == "CASE_MANAGER":
            return INVESTIGATION_ASSIGNMENT_MANAGE
        if role in {"CASE_LEAD", "INVESTIGATOR"}:
            return INVESTIGATION_PLAN_MANAGE
        if role == "REVIEWER":
            return INVESTIGATION_PLAN_REVIEW
        if role == "WORKPLAN_REVIEWER":
            # A workplan-only reviewer needs read access as a member. The
            # assignment transaction issues the separate case-scoped
            # investigation.plan.review grant after all case controls pass.
            return INVESTIGATION_PLAN_READ
        return INVESTIGATION_ASSIGNMENT_READ

    @staticmethod
    def _workplan_review_grant_id(assignment_id: str) -> str:
        return f"iis-workplan-review:{assignment_id}"

    def _issue_workplan_review_grant(
        self, *, workspace_id: int, investigation_id: str, principal_id: int,
        assignment_id: str, actor_id: str, effective_at: datetime,
        expires_at: datetime | None, reason: str,
    ) -> str:
        """Issue the minimum V2 capability for this exact case assignment.

        The row is added to the caller's SQLAlchemy transaction; it is committed
        together with the IIS case assignment and assignment event.
        """
        grant_id = self._workplan_review_grant_id(assignment_id)
        metadata = {
            "source": "iis_case_assignment",
            "assignment_id": assignment_id,
            "investigation_id": investigation_id,
            "role": "WORKPLAN_REVIEWER",
            "capability": INVESTIGATION_PLAN_REVIEW,
        }
        self.db.add(AuthorizationV2Grant(
            grant_id=grant_id,
            workspace_id=workspace_id,
            principal_kind="internal_user",
            principal_id=str(principal_id),
            capability=INVESTIGATION_PLAN_REVIEW,
            resource_kind="workspace",
            resource_id=str(workspace_id),
            scope_kind="investigation",
            scope_resource_kind="investigation",
            scope_resource_id=investigation_id,
            issued_at=datetime.now(timezone.utc),
            effective_at=effective_at,
            expires_at=expires_at,
            status="active",
            issued_by_kind="internal_user",
            issued_by_id=str(actor_id),
            reason=reason,
            metadata_json=json.dumps(metadata, sort_keys=True),
        ))
        self.db.flush()
        return grant_id

    def _revoke_workplan_review_grant(
        self, *, assignment_id: str, actor_id: str, reason: str,
    ) -> bool:
        grant_id = self._workplan_review_grant_id(assignment_id)
        grant = (
            self.db.query(AuthorizationV2Grant)
            .filter(AuthorizationV2Grant.grant_id == grant_id)
            .with_for_update()
            .first()
        )
        if grant is None or grant.status != "active":
            return False
        grant.status = "revoked"
        grant.revoked_at = datetime.now(timezone.utc)
        grant.revoked_by_kind = "internal_user"
        grant.revoked_by_id = str(actor_id)
        grant.revocation_reason = reason
        self.db.flush()
        return True

    def _authorize_assignment_manager(self, *, case: dict, workspace_id: int,
                                      investigation_id: str, actor_id: str,
                                      requested_role: str, purpose: str) -> bool:
        """Require case-manager access, except for the one-time first-manager bootstrap.

        The bootstrap is allowed only to the case initiator or the actor who
        recorded the approved initial IIS-02 authority decision, and only to
        create the first CASE_MANAGER assignment. The route separately checks
        Authorization V2 investigation.assignment.manage capability.
        """
        active_manager = self.db.execute(text("""
            SELECT 1 FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND principal_type='INTERNAL_USER' AND role='CASE_MANAGER'
              AND revoked_at IS NULL AND effective_at <= NOW()
              AND (expires_at IS NULL OR expires_at > NOW())
            LIMIT 1
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).first()
        if active_manager is not None:
            self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                                 actor_id=actor_id, action="ASSIGN", purpose=purpose)
            return False
        if requested_role != "CASE_MANAGER":
            raise CaseGovernanceConflict("The first case assignment must establish a CASE_MANAGER")
        is_initiator = str(case.get("initiated_by_user_id") or "") == str(actor_id)
        is_authority_approver = self.db.execute(text("""
            SELECT 1 FROM ttl_iis_authority_decisions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND decision_type='INITIAL_AUTHORITY' AND decision='APPROVE'
              AND decided_by_user_id=:actor_id
            LIMIT 1
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "actor_id": str(actor_id)}).first() is not None
        if not (is_initiator or is_authority_approver):
            raise CaseGovernanceConflict("Only the case initiator or initial authority approver may bootstrap the first CASE_MANAGER")
        actor_conflict = self.db.execute(text("""
            SELECT 1 FROM ttl_iis_case_conflicts_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND principal_type='INTERNAL_USER' AND principal_id=:actor_id
              AND conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED','RECUSAL_ACCEPTED')
            LIMIT 1
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "actor_id": str(actor_id)}).first()
        if actor_conflict is not None:
            raise CaseGovernanceConflict("A principal with an active conflict cannot bootstrap case access")
        return True

    def list_conflicts(self, *, workspace_id: int, investigation_id: str,
                       actor_id: str, purpose: str) -> dict:
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="READ", purpose=purpose)
        # This projection only controls whether the UI offers review controls.
        # review_conflict() repeats the check through require_case_access under
        # the normal case lock before writing any decision or event.
        can_review_conflicts = case_action_is_permitted(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=actor_id, action="REVIEW_CONFLICT", purpose=purpose,
        )
        return {
            "investigation_id": investigation_id,
            "conflicts": self.repo.list_conflicts(workspace_id=workspace_id, investigation_id=investigation_id),
            "can_review_conflicts": can_review_conflicts,
        }

    def _validate_assignment_owner(self, *, workspace_id: int, investigation_id: str,
                                   assignment_id: str) -> dict:
        row = self.db.execute(text("""
            SELECT assignment_id, principal_id, role, clearance_level
            FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id AND principal_type='INTERNAL_USER'
              AND role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR')
              AND revoked_at IS NULL AND effective_at <= NOW()
              AND (expires_at IS NULL OR expires_at > NOW())
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "assignment_id": assignment_id}).mappings().first()
        if row is None:
            raise PlanningValidationError("Procedure and milestone owners must reference an active operational case assignment")
        return dict(row)

    def _require_current_scope(self, *, workspace_id: int, investigation_id: str, case: dict) -> dict:
        return self.repo.get_current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)

    def _assessment_criteria_schema_available(self) -> bool:
        row = self.db.execute(text("""
            WITH target_tables(table_name, required_trigger) AS (
                VALUES
                  ('ttl_iis_question_criteria_revisions_v2', 'trg_iis_assessment_criteria_revision_immutable'),
                  ('ttl_iis_question_criteria_reviews_v2', 'trg_iis_assessment_criteria_review_append_only'),
                  ('ttl_iis_question_criteria_decisions_v2', 'trg_iis_assessment_criteria_decision_append_only')
            ), source_state AS (
                SELECT c.relrowsecurity, c.relforcerowsecurity,
                       (SELECT COUNT(*) FROM pg_policies p
                        WHERE p.schemaname='public' AND p.tablename='ttl_iis_workplans_v2') AS policy_count
                FROM pg_class c WHERE c.oid=to_regclass('public.ttl_iis_workplans_v2')
            ), required_guards(table_name, trigger_name, event_mask, function_signature) AS (
                VALUES
                  ('ttl_iis_question_criteria_revisions_v2', 'trg_iis_assessment_criteria_revision_immutable', 27, 'public.ttl_iis_guard_assessment_criteria_revision_v2()'),
                  ('ttl_iis_question_criteria_reviews_v2', 'trg_iis_assessment_criteria_review_append_only', 27, 'public.ttl_iis_reject_assessment_criteria_ledger_mutation_v2()'),
                  ('ttl_iis_question_criteria_decisions_v2', 'trg_iis_assessment_criteria_decision_append_only', 27, 'public.ttl_iis_reject_assessment_criteria_ledger_mutation_v2()'),
                  ('ttl_iis_question_criteria_revisions_v2', 'trg_iis_assessment_criteria_revision_insert_guard', 7, 'public.ttl_iis_guard_assessment_criteria_ledger_insert_v2()'),
                  ('ttl_iis_question_criteria_reviews_v2', 'trg_iis_assessment_criteria_review_insert_guard', 7, 'public.ttl_iis_guard_assessment_criteria_ledger_insert_v2()'),
                  ('ttl_iis_question_criteria_decisions_v2', 'trg_iis_assessment_criteria_decision_insert_guard', 7, 'public.ttl_iis_guard_assessment_criteria_ledger_insert_v2()')
            ), expected_revision_fks(child_table, constraint_name) AS (
                VALUES
                  ('ttl_iis_question_criteria_reviews_v2', 'fk_iis_criteria_review_revision'),
                  ('ttl_iis_question_criteria_decisions_v2', 'fk_iis_criteria_decision_revision')
            )
            SELECT
                (SELECT COUNT(*) FROM target_tables t
                 JOIN pg_class c ON c.oid=to_regclass('public.' || t.table_name)
                 WHERE c.relrowsecurity IS TRUE
                   AND c.relforcerowsecurity=(SELECT relforcerowsecurity FROM source_state)
                   AND (SELECT COUNT(*) FROM pg_policies p
                        WHERE p.schemaname='public' AND p.tablename=t.table_name)
                       =(SELECT policy_count FROM source_state)) = 3
                AND EXISTS (SELECT 1 FROM source_state
                            WHERE relrowsecurity IS TRUE AND policy_count > 0)
                AND NOT EXISTS (
                    SELECT 1
                    FROM target_tables t
                    CROSS JOIN pg_policies source_policy
                    LEFT JOIN pg_policies target_policy
                      ON target_policy.schemaname='public'
                     AND target_policy.tablename=t.table_name
                     AND target_policy.policyname='iis_acr_' ||
                         CASE t.table_name
                           WHEN 'ttl_iis_question_criteria_revisions_v2' THEN 'revision'
                           WHEN 'ttl_iis_question_criteria_reviews_v2' THEN 'review'
                           ELSE 'decision'
                         END || '_' || substr(md5(source_policy.policyname), 1, 16)
                    WHERE source_policy.schemaname='public'
                      AND source_policy.tablename='ttl_iis_workplans_v2'
                      AND (target_policy.policyname IS NULL
                           OR target_policy.permissive IS DISTINCT FROM source_policy.permissive
                           OR target_policy.roles IS DISTINCT FROM source_policy.roles
                           OR target_policy.cmd IS DISTINCT FROM source_policy.cmd
                           OR target_policy.qual IS DISTINCT FROM source_policy.qual
                           OR target_policy.with_check IS DISTINCT FROM source_policy.with_check)
                )
                AND (SELECT COUNT(*) FROM target_tables t
                     JOIN pg_class c ON c.oid=to_regclass('public.' || t.table_name)
                     JOIN pg_trigger g ON g.tgrelid=c.oid AND g.tgname=t.required_trigger
                     WHERE g.tgisinternal IS FALSE) = 3
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'status', 'UPDATE')
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'submitted_by_user_id', 'UPDATE')
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'submitted_at', 'UPDATE')
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'updated_at', 'UPDATE')
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'reviewed_by_user_id', 'UPDATE')
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'reviewed_at', 'UPDATE')
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'review_rationale', 'UPDATE')
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'decided_by_user_id', 'UPDATE')
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'decided_at', 'UPDATE')
                AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'decision_rationale', 'UPDATE')
                AND NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'UPDATE')
                AND NOT EXISTS (
                    SELECT 1 FROM information_schema.columns c
                    WHERE c.table_schema='public' AND c.table_name='ttl_iis_workplans_v2'
                      AND c.column_name <> ALL(ARRAY[
                          'status','submitted_by_user_id','submitted_at','updated_at',
                          'reviewed_by_user_id','reviewed_at','review_rationale',
                          'decided_by_user_id','decided_at','decision_rationale'
                      ])
                      AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', c.column_name, 'UPDATE')
                )
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_revisions_v2') IS NOT NULL
                         THEN has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'SELECT')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_revisions_v2') IS NOT NULL
                         THEN has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'INSERT')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_revisions_v2') IS NOT NULL THEN
                         has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'status', 'UPDATE')
                         AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'submitted_by_user_id', 'UPDATE')
                         AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'submitted_at', 'UPDATE')
                         AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'updated_at', 'UPDATE')
                         AND NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'UPDATE')
                         AND NOT EXISTS (
                             SELECT 1 FROM information_schema.columns c
                             WHERE c.table_schema='public' AND c.table_name='ttl_iis_question_criteria_revisions_v2'
                               AND c.column_name <> ALL(ARRAY['status','submitted_by_user_id','submitted_at','updated_at'])
                               AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', c.column_name, 'UPDATE')
                         )
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_revisions_v2') IS NOT NULL
                         THEN NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'DELETE')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_reviews_v2') IS NOT NULL
                         THEN has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'SELECT')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_reviews_v2') IS NOT NULL
                         THEN has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'INSERT')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_reviews_v2') IS NOT NULL
                         THEN NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'UPDATE')
                          AND NOT has_any_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'UPDATE')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_reviews_v2') IS NOT NULL
                         THEN NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'DELETE')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_decisions_v2') IS NOT NULL
                         THEN has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'SELECT')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_decisions_v2') IS NOT NULL
                         THEN has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'INSERT')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_decisions_v2') IS NOT NULL
                         THEN NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'UPDATE')
                          AND NOT has_any_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'UPDATE')
                         ELSE false END
                AND CASE WHEN to_regclass('public.ttl_iis_question_criteria_decisions_v2') IS NOT NULL
                         THEN NOT has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'DELETE')
                         ELSE false END
                AND (SELECT COUNT(*) FROM required_guards t
                     JOIN pg_class c ON c.oid=to_regclass('public.' || t.table_name)
                     JOIN pg_trigger g ON g.tgrelid=c.oid AND g.tgname=t.trigger_name
                     WHERE g.tgisinternal IS FALSE
                       AND (g.tgtype::INTEGER & t.event_mask)=t.event_mask
                       AND g.tgfoid=to_regprocedure(t.function_signature)::oid) = 6
                AND EXISTS (
                    SELECT 1 FROM pg_constraint c
                    WHERE c.conrelid=to_regclass('public.ttl_iis_question_criteria_revisions_v2')
                      AND c.conname='uq_iis_criteria_revision_case_identity'
                      AND c.contype='u'
                      AND pg_get_constraintdef(c.oid)='UNIQUE (workspace_id, investigation_id, revision_id)'
                )
                AND (SELECT COUNT(*) FROM expected_revision_fks expected
                     JOIN pg_constraint fk
                       ON fk.conrelid=to_regclass('public.' || expected.child_table)
                      AND fk.conname=expected.constraint_name
                     WHERE fk.contype='f'
                       AND fk.confrelid=to_regclass('public.ttl_iis_question_criteria_revisions_v2')
                       AND fk.confdeltype='r'
                       AND ARRAY(
                           SELECT a.attname::TEXT
                           FROM unnest(fk.conkey) WITH ORDINALITY key_columns(attnum, position)
                           JOIN pg_attribute a ON a.attrelid=fk.conrelid AND a.attnum=key_columns.attnum
                           ORDER BY key_columns.position
                       )=ARRAY['workspace_id','investigation_id','revision_id']::TEXT[]
                       AND ARRAY(
                           SELECT a.attname::TEXT
                           FROM unnest(fk.confkey) WITH ORDINALITY key_columns(attnum, position)
                           JOIN pg_attribute a ON a.attrelid=fk.confrelid AND a.attnum=key_columns.attnum
                           ORDER BY key_columns.position
                       )=ARRAY['workspace_id','investigation_id','revision_id']::TEXT[]) = 2
                AS available
        """)).mappings().first()
        return bool(row and row.get("available"))

    def _require_assessment_criteria_schema(self) -> None:
        if not self._assessment_criteria_schema_available():
            raise PlanningConflict("Versioned assessment criteria are not enabled yet. The additive IIS criteria database package must be applied after its preflight passes.")

    def _current_criteria_binding(
        self, *, workspace_id: int, investigation_id: str, case: dict, question_id: str,
    ) -> tuple[dict, dict, dict]:
        """Resolve the exact current approved scope, question and workplan binding."""
        scope = self._require_current_scope(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case,
        )
        workplan_version = case.get("current_workplan_version")
        if workplan_version is None:
            raise PlanningConflict("An approved current workplan is required before assessment criteria can be drafted")
        plan = self.repo.get_workplan(
            workspace_id=workspace_id, investigation_id=investigation_id,
            version_number=int(workplan_version), for_update=True,
        )
        plan_payload = plan.get("workplan_payload_json")
        if (str(plan.get("status") or "").upper() != "APPROVED"
                or str(plan.get("scope_version_id") or "") != str(scope.get("scope_version_id") or "")
                or str(plan.get("mandate_id") or "") != str(scope.get("mandate_id") or "")
                or int(plan.get("mandate_version") or 0) != int(scope.get("mandate_version") or 0)
                or not isinstance(plan_payload, Mapping)):
            raise PlanningConflict("The current approved workplan is not bound to the current approved scope and mandate")
        question = self.repo.get_question(
            workspace_id=workspace_id, investigation_id=investigation_id, question_id=question_id,
        )
        approved_questions = (scope.get("scope_payload_json") or {}).get("questions", [])
        if (str(question.get("scope_version_id") or "") != str(scope.get("scope_version_id") or "")
                or str(question.get("record_status") or "").upper() != "ACTIVE"
                or str(question.get("question_text") or "") not in approved_questions):
            raise PlanningValidationError("Assessment criteria must reference an active question in the exact current approved scope")
        if question_id not in {str(item) for item in (plan_payload.get("question_ids") or [])}:
            raise PlanningValidationError("The current approved workplan does not include the selected investigation question")
        for source_name, source_hash in (
            ("approved scope", scope.get("scope_hash")),
            ("approved question", question.get("record_hash")),
            ("approved workplan", plan.get("plan_hash")),
        ):
            if not re.fullmatch(r"[0-9a-f]{64}", str(source_hash or "")):
                raise PlanningConflict(f"The current {source_name} has no valid integrity hash")
        return scope, plan, question

    @staticmethod
    def _criteria_revision_hash_basis(row: Mapping[str, Any]) -> dict[str, Any]:
        payload = row.get("criteria_payload_json")
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, Mapping):
            raise PlanningConflict("Assessment-criteria revision payload is unavailable")
        return {
            "workspace_id": int(row["workspace_id"]),
            "investigation_id": str(row["investigation_id"]),
            "question_id": str(row["question_id"]),
            "scope_version_id": str(row["scope_version_id"]),
            "scope_hash": str(row["scope_hash"]),
            "question_record_hash": str(row["question_record_hash"]),
            "mandate_id": str(row["mandate_id"]),
            "mandate_version": int(row["mandate_version"]),
            "workplan_id": str(row["workplan_id"]),
            "workplan_version_number": int(row["workplan_version_number"]),
            "workplan_hash": str(row["workplan_hash"]),
            "version_number": int(row["version_number"]),
            "supersedes_revision_id": str(row.get("supersedes_revision_id") or "") or None,
            "criteria_payload": dict(payload),
        }

    def _validate_current_criteria_revision(
        self, *, workspace_id: int, investigation_id: str, case: dict, revision: dict,
    ) -> tuple[dict, dict, dict]:
        scope, plan, question = self._current_criteria_binding(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case,
            question_id=str(revision.get("question_id") or ""),
        )
        if (str(revision.get("scope_version_id") or "") != str(scope.get("scope_version_id") or "")
                or str(revision.get("workplan_id") or "") != str(plan.get("workplan_id") or "")
                or int(revision.get("workplan_version_number") or 0) != int(plan.get("version_number") or 0)
                or str(revision.get("workplan_hash") or "") != str(plan.get("plan_hash") or "")
                or str(revision.get("scope_hash") or "") != str(scope.get("scope_hash") or "")
                or str(revision.get("question_record_hash") or "") != str(question.get("record_hash") or "")
                or str(revision.get("mandate_id") or "") != str(scope.get("mandate_id") or "")
                or int(revision.get("mandate_version") or 0) != int(scope.get("mandate_version") or 0)):
            raise PlanningConflict("The approved scope or workplan changed; this criteria revision is historical and cannot advance")
        expected_hash = payload_hash(self._criteria_revision_hash_basis(revision))
        if expected_hash != str(revision.get("revision_hash") or ""):
            raise PlanningConflict("Assessment-criteria revision integrity validation failed")
        return scope, plan, question

    def materialize_current_scope_questions(self, *, workspace_id: int, investigation_id: str,
                                            actor_id: str, purpose: str) -> dict:
        """Backfill approved-scope questions for cases authorized before auto-materialization shipped."""
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="UPDATE", purpose=purpose)
        scope = self._require_current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)
        result = materialize_scope_questions(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            scope=scope, actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
        )
        self.db.commit()
        return result

    def _next_hypothesis_code(self, *, workspace_id: int, investigation_id: str, scope_version_id: str) -> str:
        rows = self.db.execute(text("""
            SELECT hypothesis_code FROM ttl_iis_hypotheses_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND scope_version_id=:scope_version_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "scope_version_id": scope_version_id}).mappings().all()
        used = {str(row.get("hypothesis_code") or "").upper() for row in rows}
        maximum = 0
        for code in used:
            match = re.fullmatch(r"HYP-(\d+)", code)
            if match:
                maximum = max(maximum, int(match.group(1)))
        candidate = maximum + 1
        while f"HYP-{candidate:03d}" in used:
            candidate += 1
        return f"HYP-{candidate:03d}"

    # ------------------------------------------------------------------
    # Case assignments
    # ------------------------------------------------------------------
    def list_assignments(self, *, workspace_id: int, investigation_id: str,
                         actor_id: str, purpose: str) -> dict:
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="READ", purpose=purpose)
        return {"investigation_id": investigation_id,
                "assignments": self.repo.list_assignments(workspace_id=workspace_id, investigation_id=investigation_id)}

    def preflight_assignment(
        self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
        actor_id: str, purpose: str,
    ) -> dict[str, Any]:
        """Check assignment prerequisites without creating a case assignment.

        require_case_access records its allow/deny decision for audit. This
        preflight does not create an assignment or a V2 capability grant; the
        create endpoint repeats every check inside the mutation transaction.
        """
        checks: list[dict[str, str]] = []
        try:
            case = self._require_case(
                workspace_id=workspace_id, investigation_id=investigation_id,
            )
            normalized = normalize_assignment(payload, case)
            checks.append({"check": "case_authority", "status": "PASS", "detail": "Case authority is approved."})

            bootstrap = self._authorize_assignment_manager(
                case=case, workspace_id=workspace_id,
                investigation_id=investigation_id, actor_id=actor_id,
                requested_role=normalized["role"], purpose=purpose,
            )
            checks.append({
                "check": "assignment_authority", "status": "PASS",
                "detail": "Case-manager assignment authority is satisfied." if not bootstrap else "One-time first Case Manager bootstrap conditions are satisfied.",
            })

            self._membership(workspace_id=workspace_id, user_id=normalized["user_id"])
            checks.append({"check": "active_membership", "status": "PASS", "detail": "Target has an active workspace membership."})

            target_capability = self._target_capability(normalized["role"])
            self._require_member_capability(
                workspace_id=workspace_id, user_id=normalized["user_id"],
                capability=target_capability,
            )
            checks.append({
                "check": "base_capability", "status": "PASS",
                "detail": f"Target has the prerequisite capability {target_capability}.",
            })

            if normalized["role"] in {"REVIEWER", "WORKPLAN_REVIEWER"}:
                if str(normalized["user_id"]) == str(case.get("initiated_by_user_id") or ""):
                    raise CaseGovernanceConflict("The case initiator cannot be assigned as independent reviewer")
                if str(normalized["user_id"]) == str(actor_id):
                    raise CaseGovernanceConflict("An assigning user cannot assign themselves as independent reviewer")
            checks.append({"check": "separation_of_duties", "status": "PASS", "detail": "Target is not the case initiator or assigning actor for this reviewer assignment."})

            existing = self.db.execute(text("""
                SELECT role FROM ttl_iis_case_access_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND principal_type='INTERNAL_USER' AND principal_id=:principal_id
                  AND revoked_at IS NULL AND effective_at <= NOW()
                  AND (expires_at IS NULL OR expires_at > NOW())
            """), {
                "workspace_id": workspace_id, "investigation_id": investigation_id,
                "principal_id": str(normalized["user_id"]),
            }).mappings().all()
            validate_assignment_set(existing, normalized["role"])
            checks.append({"check": "role_separation", "status": "PASS", "detail": "Target's existing case roles are compatible."})

            if normalized["role"] == "WORKPLAN_REVIEWER":
                reviewer_exists = self.db.execute(text("""
                    SELECT 1 FROM ttl_iis_case_access_v2
                    WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                      AND principal_type='INTERNAL_USER' AND role='WORKPLAN_REVIEWER'
                      AND revoked_at IS NULL AND effective_at <= NOW()
                      AND (expires_at IS NULL OR expires_at > NOW())
                    LIMIT 1
                """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).first()
                if reviewer_exists is not None:
                    raise CaseGovernanceConflict("An active WORKPLAN_REVIEWER is already assigned; revoke that assignment before appointing a replacement")
            checks.append({"check": "reviewer_slot", "status": "PASS", "detail": "No conflicting active workplan-reviewer designation exists."})

            if normalized["role"] == "CASE_LEAD":
                lead = self.db.execute(text("""
                    SELECT 1 FROM ttl_iis_case_access_v2
                    WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                      AND role='CASE_LEAD' AND revoked_at IS NULL
                    LIMIT 1
                """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).first()
                if lead is not None:
                    raise CaseGovernanceConflict("A prior CASE_LEAD assignment must be explicitly revoked before appointing another lead")

            active_conflict = self.db.execute(text("""
                SELECT 1 FROM ttl_iis_case_conflicts_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND principal_type='INTERNAL_USER' AND principal_id=:principal_id
                  AND conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED','RECUSAL_ACCEPTED')
                LIMIT 1
            """), {
                "workspace_id": workspace_id, "investigation_id": investigation_id,
                "principal_id": str(normalized["user_id"]),
            }).first()
            if active_conflict is not None:
                raise CaseGovernanceConflict("A principal with an active conflict cannot receive a new case assignment")
            checks.append({"check": "conflict_clearance", "status": "PASS", "detail": "No active conflict or recusal restriction blocks the target."})

            grant_note = (
                "A case-scoped investigation.plan.review grant will be created atomically with this assignment."
                if normalized["role"] == "WORKPLAN_REVIEWER"
                else "No additional case-scoped V2 grant is created by this assignment type."
            )
            checks.append({"check": "grant_plan", "status": "PASS", "detail": grant_note})
            return {
                "eligible": True,
                "user_id": normalized["user_id"],
                "role": normalized["role"],
                "required_base_capability": target_capability,
                "case_scoped_capability": INVESTIGATION_PLAN_REVIEW if normalized["role"] == "WORKPLAN_REVIEWER" else None,
                "checks": checks,
                "message": "Assignment prerequisites passed. The create endpoint will revalidate all checks before committing.",
            }
        except (CaseGovernanceConflict, AssignmentValidationError, PermissionError, ValueError) as exc:
            checks.append({"check": "eligibility", "status": "BLOCKED", "detail": str(exc)})
            return {
                "eligible": False,
                "user_id": payload.get("user_id"),
                "role": str(payload.get("role") or "").upper(),
                "checks": checks,
                "blocking_reason": str(exc),
            }

    def assign_member(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
                      actor_id: str, purpose: str) -> dict:
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        normalized = normalize_assignment(payload, case)
        actor_is_bootstrap = self._authorize_assignment_manager(
            case=case, workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, requested_role=normalized["role"], purpose=purpose,
        )
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._membership(workspace_id=workspace_id, user_id=normalized["user_id"])
        target_capability = self._target_capability(normalized["role"])
        self._require_member_capability(workspace_id=workspace_id, user_id=normalized["user_id"],
                                        capability=target_capability)
        if normalized["role"] in {"REVIEWER", "WORKPLAN_REVIEWER"} and str(normalized["user_id"]) == str(case.get("initiated_by_user_id") or ""):
            raise CaseGovernanceConflict("The case initiator cannot be assigned as independent reviewer")
        if str(normalized["user_id"]) == str(actor_id) and normalized["role"] in {"REVIEWER", "WORKPLAN_REVIEWER"}:
            raise CaseGovernanceConflict("An assigning user cannot assign themselves as independent reviewer")
        existing = self.db.execute(text("""
            SELECT role FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND principal_type='INTERNAL_USER' AND principal_id=:principal_id
              AND revoked_at IS NULL AND effective_at <= NOW()
              AND (expires_at IS NULL OR expires_at > NOW())
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "principal_id": str(normalized["user_id"])}).mappings().all()
        validate_assignment_set(existing, normalized["role"])
        if normalized["role"] == "WORKPLAN_REVIEWER":
            reviewer_exists = self.db.execute(text("""
                SELECT 1 FROM ttl_iis_case_access_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND principal_type='INTERNAL_USER' AND role='WORKPLAN_REVIEWER'
                  AND revoked_at IS NULL AND effective_at <= NOW()
                  AND (expires_at IS NULL OR expires_at > NOW())
                LIMIT 1
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).first()
            if reviewer_exists is not None:
                raise CaseGovernanceConflict("An active WORKPLAN_REVIEWER is already assigned; revoke that assignment before appointing a replacement")
        if normalized["role"] == "CASE_LEAD":
            lead = self.db.execute(text("""
                SELECT 1 FROM ttl_iis_case_access_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND role='CASE_LEAD' AND revoked_at IS NULL
                LIMIT 1
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).first()
            if lead is not None:
                raise CaseGovernanceConflict("A prior CASE_LEAD assignment must be explicitly revoked before appointing another lead")
        active_conflict = self.db.execute(text("""
            SELECT 1 FROM ttl_iis_case_conflicts_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND principal_type='INTERNAL_USER' AND principal_id=:principal_id
              AND conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED','RECUSAL_ACCEPTED')
            LIMIT 1
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "principal_id": str(normalized["user_id"])}).first()
        if active_conflict is not None:
            raise CaseGovernanceConflict("A principal with an active conflict cannot receive a new case assignment")

        assignment_id = f"iis-assignment:{uuid4()}"
        boundary = {"subject_reference": case.get("subject_reference_json") or {},
                    "claim_id": int(case["claim_id"]) if case.get("claim_id") is not None else None,
                    "claim_version": int(case["version_number"]) if case.get("version_number") is not None else None}
        if actor_is_bootstrap:
            self.db.execute(text("""
                INSERT INTO ttl_iis_access_decisions_v2
                    (decision_id, workspace_id, investigation_id, principal_type, principal_id,
                     action, access_purpose, permitted, decision_reason, decided_at)
                VALUES (:decision_id, :workspace_id, :investigation_id, 'INTERNAL_USER', :actor_id,
                        'ASSIGN', :purpose, TRUE, 'FIRST_CASE_MANAGER_BOOTSTRAP', NOW())
            """), {"decision_id": f"iis-access:{uuid4()}", "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "actor_id": str(actor_id), "purpose": purpose})
        self.db.execute(text("""
            INSERT INTO ttl_iis_case_access_v2
                (assignment_id, workspace_id, investigation_id, principal_type, principal_id,
                 role, actions_json, clearance_level, access_boundary_json, assignment_reason,
                 assigned_by_user_id, effective_at, expires_at, assigned_at)
            VALUES (:assignment_id, :workspace_id, :investigation_id, 'INTERNAL_USER', :principal_id,
                    :role, CAST(:actions AS JSONB), :clearance, CAST(:boundary AS JSONB), :reason,
                    :assigned_by, :effective_at, :expires_at, NOW())
        """), {"assignment_id": assignment_id, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "principal_id": str(normalized["user_id"]),
                "role": normalized["role"], "actions": json.dumps(normalized["actions"]),
                "clearance": normalized["clearance_level"], "boundary": json.dumps(boundary, sort_keys=True),
                "reason": normalized["assignment_reason"], "assigned_by": str(actor_id),
                "effective_at": normalized["effective_at"], "expires_at": normalized["expires_at"]})
        authorization_grant_id = None
        if normalized["role"] == "WORKPLAN_REVIEWER":
            authorization_grant_id = self._issue_workplan_review_grant(
                workspace_id=workspace_id, investigation_id=investigation_id,
                principal_id=normalized["user_id"], assignment_id=assignment_id,
                actor_id=actor_id, effective_at=normalized["effective_at"],
                expires_at=normalized["expires_at"], reason=normalized["assignment_reason"],
            )
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="CASE_MEMBER_ASSIGNED",
            payload={"assignment_id": assignment_id, "principal_id": str(normalized["user_id"]),
                     "role": normalized["role"], "clearance_level": normalized["clearance_level"],
                     "authorization_grant_id": authorization_grant_id,
                     "bootstrap": actor_is_bootstrap}, actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"assignment_id": assignment_id, "principal_id": str(normalized["user_id"]),
                "role": normalized["role"], "actions": normalized["actions"], "clearance_level": normalized["clearance_level"],
                "effective_at": normalized["effective_at"].isoformat(),
                "expires_at": normalized["expires_at"].isoformat() if normalized["expires_at"] else None,
                "authorization_grant_id": authorization_grant_id,
                "bootstrap": actor_is_bootstrap, "event": event}

    def revoke_assignment(self, *, workspace_id: int, investigation_id: str, assignment_id: str,
                          rationale: str, actor_id: str, purpose: str) -> dict:
        reason = str(rationale or "").strip()
        if not 16 <= len(reason) <= 2000: raise ValueError("revocation rationale must contain 16 to 2000 characters")
        self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="ASSIGN", purpose=purpose)
        self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        assignment = self.repo.get_assignment(workspace_id=workspace_id, investigation_id=investigation_id,
                                              assignment_id=assignment_id, for_update=True)
        if assignment.get("revoked_at") is not None: raise CaseGovernanceConflict("Assignment is already revoked")
        if assignment.get("role") == "APPROVER": raise CaseGovernanceConflict("Authority approver assignment must be managed through the IIS-02 authority workflow")
        if assignment.get("role") == "CASE_MANAGER":
            others = self.db.execute(text("""
                SELECT COUNT(*) FROM ttl_iis_case_access_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND role='CASE_MANAGER' AND revoked_at IS NULL
                  AND effective_at <= NOW() AND (expires_at IS NULL OR expires_at > NOW())
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).scalar_one()
            if int(others) <= 1: raise CaseGovernanceConflict("The last active CASE_MANAGER cannot be revoked")
        self.db.execute(text("""
            UPDATE ttl_iis_case_access_v2 SET revoked_at=NOW(), revoked_by_user_id=:actor_id
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id AND revoked_at IS NULL
        """), {"actor_id": str(actor_id), "workspace_id": workspace_id,
                "investigation_id": investigation_id, "assignment_id": assignment_id})
        authorization_grant_revoked = False
        if str(assignment.get("role") or "").upper() == "WORKPLAN_REVIEWER":
            authorization_grant_revoked = self._revoke_workplan_review_grant(
                assignment_id=assignment_id, actor_id=actor_id, reason=reason,
            )
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id)
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="CASE_MEMBER_ASSIGNMENT_REVOKED",
            payload={"assignment_id": assignment_id, "principal_id": assignment["principal_id"],
                     "role": assignment["role"], "authorization_grant_revoked": authorization_grant_revoked,
                     "rationale": reason}, actor_id=str(actor_id),
            correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"assignment_id": assignment_id, "revoked": True,
                "authorization_grant_revoked": authorization_grant_revoked, "event": event}

    # ------------------------------------------------------------------
    # Conflict declaration and independent review
    # ------------------------------------------------------------------
    def create_conflict(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
                        actor_id: str, purpose: str) -> dict:
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="DECLARE_CONFLICT", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        normalized = normalize_conflict(payload)
        conflict_id = f"iis-conflict:{uuid4()}"
        self.db.execute(text("""
            INSERT INTO ttl_iis_case_conflicts_v2
                (conflict_id, workspace_id, investigation_id, principal_type, principal_id,
                 conflict_type, declaration, conflict_status, declared_at)
            VALUES (:conflict_id, :workspace_id, :investigation_id, 'INTERNAL_USER', :principal_id,
                    :conflict_type, :declaration, 'DECLARED', NOW())
        """), {"conflict_id": conflict_id, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "principal_id": str(actor_id),
                **normalized})
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="CASE_CONFLICT_DECLARED",
            payload={"conflict_id": conflict_id, "principal_id": str(actor_id), **normalized},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"conflict_id": conflict_id, "conflict_status": "DECLARED", "event": event}

    def review_conflict(self, *, workspace_id: int, investigation_id: str, conflict_id: str,
                        decision: str, rationale: str, actor_id: str, purpose: str) -> dict:
        decision = str(decision or "").strip().upper()
        if decision not in {"CLEAR", "RECUSAL_REQUIRED"}: raise ValueError("decision must be CLEAR or RECUSAL_REQUIRED")
        reason = str(rationale or "").strip()
        if not 16 <= len(reason) <= 3000: raise ValueError("conflict review rationale must contain 16 to 3000 characters")
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="REVIEW_CONFLICT", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        conflict = self.repo.get_conflict(workspace_id=workspace_id, investigation_id=investigation_id,
                                          conflict_id=conflict_id, for_update=True)
        if str(conflict["principal_id"]) == str(actor_id): raise CaseGovernanceConflict("A principal cannot review their own conflict declaration")
        if conflict["conflict_status"] not in {"DECLARED", "UNDER_REVIEW"}:
            raise CaseGovernanceConflict("Only declared or under-review conflicts can receive a decision")
        target = "CLEARED" if decision == "CLEAR" else "RECUSAL_REQUIRED"
        result = self.db.execute(text("""
            UPDATE ttl_iis_case_conflicts_v2
            SET conflict_status=:status, reviewed_by_user_id=:actor_id, reviewed_at=NOW(), resolution_note=:note
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND conflict_id=:conflict_id AND conflict_status IN ('DECLARED','UNDER_REVIEW')
        """), {"status": target, "actor_id": str(actor_id), "note": reason,
                "workspace_id": workspace_id, "investigation_id": investigation_id, "conflict_id": conflict_id})
        if result.rowcount != 1: raise CaseGovernanceConflict("Conflict record changed concurrently; reload and retry")
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="CASE_CONFLICT_REVIEWED",
            payload={"conflict_id": conflict_id, "decision": decision, "status": target, "rationale": reason},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"conflict_id": conflict_id, "conflict_status": target, "event": event}

    # ------------------------------------------------------------------
    # Questions and hypothesis registers
    # ------------------------------------------------------------------
    def create_question(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
                        actor_id: str, purpose: str) -> dict:
        """Compatibility selector for approved-scope questions; never creates ad hoc questions."""
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="UPDATE", purpose=purpose)
        scope = self._require_current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)
        question_text = str(payload.get("question_text") or "").strip()
        approved_questions = (scope.get("scope_payload_json") or {}).get("questions", [])
        if question_text not in approved_questions:
            raise PlanningValidationError(
                "Questions must be copied from the approved scope. To add or change a question, submit a governed scope amendment."
            )
        materialization = materialize_scope_questions(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            scope=scope, actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
        )
        selected = next((item for item in materialization["questions"] if item.get("question_text") == question_text), None)
        if selected is None:
            raise PlanningValidationError("The selected approved-scope question could not be materialized")
        self.db.commit()
        return {
            "question_id": selected["question_id"],
            "question_code": selected["question_code"],
            "scope_version_id": scope["scope_version_id"],
            "record_status": selected["record_status"],
            "materialization": materialization,
        }

    def create_hypothesis(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
                          actor_id: str, purpose: str) -> dict:
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="UPDATE", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        scope = self._require_current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)
        # Generate the same semantic request fingerprint on retries. The generated
        # HYP code is deliberately excluded from idempotency input and assigned only
        # after a replay check, so a retried request returns its original record.
        normalized = normalize_hypothesis({**dict(payload), "hypothesis_code": "HYP-GENERATED"})
        question = self.repo.get_question(workspace_id=workspace_id, investigation_id=investigation_id,
                                          question_id=normalized["question_id"])
        approved_questions = (scope.get("scope_payload_json") or {}).get("questions", [])
        if (question["scope_version_id"] != scope["scope_version_id"]
                or question["record_status"] != "ACTIVE"
                or question.get("question_text") not in approved_questions):
            raise PlanningValidationError("Hypothesis must link to an active question declared in the currently approved scope")
        request = {key_name: value for key_name, value in normalized.items() if key_name != "hypothesis_code"}
        request["scope_version_id"] = scope["scope_version_id"]
        key = str(payload.get("idempotency_key") or "").strip()
        if not 8 <= len(key) <= 256: raise ValueError("idempotency_key must contain 8 to 256 characters")
        replay = begin_idempotent_operation(self.db, workspace_id=workspace_id, operation="HYPOTHESIS_CREATE",
                                            key=key, request_payload=request)
        if replay:
            self.db.commit(); return replay.response
        # The code is an administrative identifier, never an investigator input.
        normalized["hypothesis_code"] = self._next_hypothesis_code(
            workspace_id=workspace_id, investigation_id=investigation_id,
            scope_version_id=str(scope["scope_version_id"]),
        )
        record_hash = payload_hash({**normalized, "scope_version_id": scope["scope_version_id"]})
        hypothesis_id = f"iis-hypothesis:{uuid4()}"
        self.db.execute(text("""
            INSERT INTO ttl_iis_hypotheses_v2
                (hypothesis_id, workspace_id, investigation_id, mandate_id, mandate_version,
                 scope_version_id, question_id, hypothesis_code, title, hypothesis_text,
                 alternative_explanation, assumptions_json, testability, hypothesis_state, record_hash,
                 created_by_user_id, created_at)
            VALUES (:hypothesis_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                    :scope_version_id, :question_id, :hypothesis_code, :title, :hypothesis_text,
                    :alternative_explanation, CAST(:assumptions AS JSONB), :testability, 'PROPOSED', :record_hash,
                    :actor_id, NOW())
        """), {"hypothesis_id": hypothesis_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
                "mandate_id": scope["mandate_id"], "mandate_version": scope["mandate_version"],
                "scope_version_id": scope["scope_version_id"], "question_id": normalized["question_id"],
                "hypothesis_code": normalized["hypothesis_code"], "title": normalized["title"],
                "hypothesis_text": normalized["hypothesis_text"], "alternative_explanation": normalized["alternative_explanation"],
                "assumptions": json.dumps(normalized["assumptions"]), "testability": normalized["testability"],
                "record_hash": record_hash, "actor_id": str(actor_id)})
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="INVESTIGATION_HYPOTHESIS_PROPOSED",
            payload={"hypothesis_id": hypothesis_id, "question_id": normalized["question_id"],
                     "hypothesis_code": normalized["hypothesis_code"], "state": "PROPOSED"},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        response = {"hypothesis_id": hypothesis_id, "question_id": normalized["question_id"],
                    "hypothesis_state": "PROPOSED", "event": event}
        complete_idempotent_operation(self.db, workspace_id=workspace_id, operation="HYPOTHESIS_CREATE",
                                       key=key, request_payload=request, response=response)
        self.db.commit()
        return response

    # ------------------------------------------------------------------
    # Workplan version, independent review and approval
    # ------------------------------------------------------------------
    def create_workplan(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
                        actor_id: str, purpose: str) -> dict:
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="UPDATE", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        scope = self._require_current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)
        normalized = normalize_workplan(payload)
        request = {**normalized, "scope_version_id": scope["scope_version_id"], "mandate_version": scope["mandate_version"]}
        key = str(payload.get("idempotency_key") or "").strip()
        if not 8 <= len(key) <= 256: raise ValueError("idempotency_key must contain 8 to 256 characters")
        replay = begin_idempotent_operation(self.db, workspace_id=workspace_id, operation="WORKPLAN_CREATE",
                                            key=key, request_payload=request)
        if replay:
            self.db.commit(); return replay.response
        scope_payload = scope.get("scope_payload_json") or {}
        approved_question_texts = set(scope_payload.get("questions", []))
        approved_objective = str(scope_payload.get("objective") or "").strip()
        permitted_activities = set(scope_payload.get("permitted_activities", []))
        if normalized["objectives"] != [approved_objective]:
            raise PlanningValidationError("Workplan objectives must inherit the exact currently approved scope objective")
        qrows = self.db.execute(text("""
            SELECT question_id, question_text, record_status FROM ttl_iis_questions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND scope_version_id=:scope_version_id AND question_id = ANY(:ids)
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "scope_version_id": scope["scope_version_id"], "ids": normalized["question_ids"]}).mappings().all()
        if (len(qrows) != len(normalized["question_ids"])
                or any(row["record_status"] != "ACTIVE" or row["question_text"] not in approved_question_texts for row in qrows)):
            raise PlanningValidationError("All workplan questions must be active records explicitly declared in the current approved scope")
        hrows = []
        if normalized["hypothesis_ids"]:
            hrows = self.db.execute(text("""
                SELECT hypothesis_id, question_id, hypothesis_state FROM ttl_iis_hypotheses_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND scope_version_id=:scope_version_id AND hypothesis_id = ANY(:ids)
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "scope_version_id": scope["scope_version_id"], "ids": normalized["hypothesis_ids"]}).mappings().all()
        if len(hrows) != len(normalized["hypothesis_ids"]):
            raise PlanningValidationError("All workplan hypotheses must belong to the current approved scope")
        if any(str(row.get("hypothesis_state") or "").upper() not in {"PROPOSED", "UNDER_EXAMINATION"} for row in hrows):
            raise PlanningValidationError("Only proposed or under-examination hypotheses may be included in a new workplan")
        hypothesis_question_by_id = {str(row["hypothesis_id"]): str(row["question_id"]) for row in hrows}
        selected_question_ids = set(normalized["question_ids"])
        if any(question_id not in selected_question_ids for question_id in hypothesis_question_by_id.values()):
            raise PlanningValidationError("Every included hypothesis must link to a question included in the workplan")
        for procedure in normalized["procedures"]:
            if procedure["permitted_activity"] not in permitted_activities:
                raise PlanningValidationError("Every procedure must map to an activity explicitly permitted by the current approved mandate and scope")
            procedure_question_ids = set(procedure["question_ids"])
            if not procedure_question_ids.issubset(selected_question_ids):
                raise PlanningValidationError("Procedure question references must be included in the workplan")
            if not set(procedure["hypothesis_ids"]).issubset(set(normalized["hypothesis_ids"])):
                raise PlanningValidationError("Procedure hypothesis references must be included in the workplan")
            if any(hypothesis_question_by_id.get(hypothesis_id) not in procedure_question_ids
                   for hypothesis_id in procedure["hypothesis_ids"]):
                raise PlanningValidationError("Each procedure hypothesis must be linked to one of that procedure's questions")
            self._validate_assignment_owner(workspace_id=workspace_id, investigation_id=investigation_id,
                                            assignment_id=procedure["owner_assignment_id"])
        for milestone in normalized["milestones"]:
            self._validate_assignment_owner(workspace_id=workspace_id, investigation_id=investigation_id,
                                            assignment_id=milestone["owner_assignment_id"])
        current = self.db.execute(text("""
            SELECT COALESCE(MAX(version_number),0) AS version,
                   MAX(workplan_id) FILTER (WHERE status='APPROVED') AS current_workplan_id
            FROM ttl_iis_workplans_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        version = int(current["version"]) + 1
        workplan_id = f"iis-workplan:{uuid4()}"
        request_payload = {**normalized, "scope_version_id": scope["scope_version_id"],
                           "mandate_id": scope["mandate_id"], "mandate_version": scope["mandate_version"],
                           "version_number": version}
        plan_hash = payload_hash(request_payload)
        self.db.execute(text("""
            INSERT INTO ttl_iis_workplans_v2
                (workplan_id, workspace_id, investigation_id, mandate_id, mandate_version,
                 scope_version_id, version_number, supersedes_workplan_id, status,
                 workplan_payload_json, plan_hash, created_by_user_id, created_at)
            VALUES (:workplan_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                    :scope_version_id, :version_number, :supersedes_workplan_id, 'DRAFT',
                    CAST(:payload AS JSONB), :plan_hash, :actor_id, NOW())
        """), {"workplan_id": workplan_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
                "mandate_id": scope["mandate_id"], "mandate_version": scope["mandate_version"],
                "scope_version_id": scope["scope_version_id"], "version_number": version,
                "supersedes_workplan_id": current.get("current_workplan_id"),
                "payload": json.dumps(normalized, sort_keys=True), "plan_hash": plan_hash, "actor_id": str(actor_id)})
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="INVESTIGATION_WORKPLAN_DRAFTED",
            payload={"workplan_id": workplan_id, "version_number": version, "scope_version_id": scope["scope_version_id"],
                     "plan_hash": plan_hash, "question_count": len(normalized["question_ids"]),
                     "hypothesis_count": len(normalized["hypothesis_ids"]),
                     "procedure_count": len(normalized["procedures"]), "milestone_count": len(normalized["milestones"])},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        response = {"workplan_id": workplan_id, "version_number": version, "status": "DRAFT",
                    "plan_hash": plan_hash, "event": event}
        complete_idempotent_operation(self.db, workspace_id=workspace_id, operation="WORKPLAN_CREATE",
                                       key=key, request_payload=request, response=response)
        self.db.commit()
        return response

    def submit_workplan(self, *, workspace_id: int, investigation_id: str, version_number: int,
                        actor_id: str, purpose: str) -> dict:
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="UPDATE", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        scope = self._require_current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)
        plan = self.repo.get_workplan(workspace_id=workspace_id, investigation_id=investigation_id,
                                      version_number=version_number, for_update=True)
        require_status(plan["status"], "DRAFT", "Submit")
        if plan["scope_version_id"] != scope["scope_version_id"] or int(plan["mandate_version"]) != int(scope["mandate_version"]):
            raise PlanningConflict("The approved mandate or scope changed; create a new workplan version")
        payload = plan["workplan_payload_json"]
        for procedure in payload["procedures"]:
            self._validate_assignment_owner(workspace_id=workspace_id, investigation_id=investigation_id,
                                            assignment_id=procedure["owner_assignment_id"])
        for milestone in payload["milestones"]:
            self._validate_assignment_owner(workspace_id=workspace_id, investigation_id=investigation_id,
                                            assignment_id=milestone["owner_assignment_id"])
        result = self.db.execute(text("""
            UPDATE ttl_iis_workplans_v2 SET status='SUBMITTED', submitted_by_user_id=:actor_id,
                submitted_at=NOW(), updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND version_number=:version_number AND status='DRAFT'
        """), {"actor_id": str(actor_id), "workspace_id": workspace_id,
                "investigation_id": investigation_id, "version_number": version_number})
        if result.rowcount != 1: raise PlanningConflict("Workplan changed concurrently; reload and retry")
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="INVESTIGATION_WORKPLAN_SUBMITTED",
            payload={"workplan_id": plan["workplan_id"], "version_number": version_number,
                     "plan_hash": plan["plan_hash"]}, actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"workplan_id": plan["workplan_id"], "version_number": version_number,
                "status": "SUBMITTED", "event": event}

    def review_workplan(self, *, workspace_id: int, investigation_id: str, version_number: int,
                        decision: str, rationale: str, actor_id: str, purpose: str) -> dict:
        decision = str(decision or "").upper().strip()
        if decision not in {"RECOMMEND", "RETURN"}: raise ValueError("decision must be RECOMMEND or RETURN")
        reason = str(rationale or "").strip()
        if not 16 <= len(reason) <= 5000: raise ValueError("review rationale must contain 16 to 5000 characters")
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="REVIEW_WORKPLAN", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        plan = self.repo.get_workplan(workspace_id=workspace_id, investigation_id=investigation_id,
                                      version_number=version_number, for_update=True)
        require_status(plan["status"], "SUBMITTED", "Review")
        validate_reviewer_independence(actor_id=actor_id, creator_id=plan["created_by_user_id"],
                                       submitter_id=plan.get("submitted_by_user_id"))
        target = next_status("SUBMITTED", decision)
        review_id = f"iis-workplan-review:{uuid4()}"
        self.db.execute(text("""
            INSERT INTO ttl_iis_workplan_reviews_v2
                (review_id, workspace_id, investigation_id, workplan_id, version_number,
                 reviewer_user_id, review_decision, rationale, plan_hash, reviewed_at)
            VALUES (:review_id, :workspace_id, :investigation_id, :workplan_id, :version_number,
                    :reviewer_id, :decision, :rationale, :plan_hash, NOW())
        """), {"review_id": review_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
                "workplan_id": plan["workplan_id"], "version_number": version_number,
                "reviewer_id": str(actor_id), "decision": decision, "rationale": reason,
                "plan_hash": plan["plan_hash"]})
        result = self.db.execute(text("""
            UPDATE ttl_iis_workplans_v2 SET status=:status, reviewed_by_user_id=:actor_id,
                reviewed_at=NOW(), review_rationale=:rationale, updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND version_number=:version_number AND status='SUBMITTED'
        """), {"status": target, "actor_id": str(actor_id), "rationale": reason,
                "workspace_id": workspace_id, "investigation_id": investigation_id,
                "version_number": version_number})
        if result.rowcount != 1: raise PlanningConflict("Workplan changed concurrently during review")
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="INVESTIGATION_WORKPLAN_REVIEWED",
            payload={"workplan_id": plan["workplan_id"], "version_number": version_number,
                     "review_id": review_id, "decision": decision, "status": target,
                     "rationale": reason}, actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"workplan_id": plan["workplan_id"], "version_number": version_number,
                "review_id": review_id, "decision": decision, "status": target, "event": event}

    def decide_workplan(self, *, workspace_id: int, investigation_id: str, version_number: int,
                        decision: str, rationale: str, actor_id: str, purpose: str) -> dict:
        decision = str(decision or "").upper().strip()
        if decision not in {"APPROVE", "REJECT"}: raise ValueError("decision must be APPROVE or REJECT")
        reason = str(rationale or "").strip()
        if not 16 <= len(reason) <= 5000: raise ValueError("decision rationale must contain 16 to 5000 characters")
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="APPROVE", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        plan = self.repo.get_workplan(workspace_id=workspace_id, investigation_id=investigation_id,
                                      version_number=version_number, for_update=True)
        require_status(plan["status"], "REVIEWED", "Decide")
        review = self.db.execute(text("""
            SELECT reviewer_user_id, review_decision FROM ttl_iis_workplan_reviews_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND workplan_id=:workplan_id
            ORDER BY reviewed_at DESC LIMIT 1
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "workplan_id": plan["workplan_id"]}).mappings().first()
        if review is None or review["review_decision"] != "RECOMMEND":
            raise PlanningConflict("An independent reviewer must recommend the workplan before an approval decision")
        validate_approver_independence(actor_id=actor_id, creator_id=plan["created_by_user_id"],
            submitter_id=plan.get("submitted_by_user_id"), reviewer_id=review["reviewer_user_id"])
        target = next_status("REVIEWED", decision)
        decision_id = f"iis-workplan-decision:{uuid4()}"
        if decision == "APPROVE":
            current = self.db.execute(text("""
                SELECT workplan_id FROM ttl_iis_workplans_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND status='APPROVED'
                FOR UPDATE
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
            if current:
                self.db.execute(text("""
                    UPDATE ttl_iis_workplans_v2 SET status='SUPERSEDED', updated_at=NOW()
                    WHERE workplan_id=:workplan_id AND status='APPROVED'
                """), {"workplan_id": current["workplan_id"]})
        self.db.execute(text("""
            INSERT INTO ttl_iis_workplan_decisions_v2
                (decision_id, workspace_id, investigation_id, workplan_id, version_number,
                 approver_user_id, decision, rationale, plan_hash, decided_at)
            VALUES (:decision_id, :workspace_id, :investigation_id, :workplan_id, :version_number,
                    :approver_id, :decision, :rationale, :plan_hash, NOW())
        """), {"decision_id": decision_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
                "workplan_id": plan["workplan_id"], "version_number": version_number,
                "approver_id": str(actor_id), "decision": decision, "rationale": reason,
                "plan_hash": plan["plan_hash"]})
        result = self.db.execute(text("""
            UPDATE ttl_iis_workplans_v2 SET status=:status, decided_by_user_id=:actor_id,
                decided_at=NOW(), decision_rationale=:rationale, updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND version_number=:version_number AND status='REVIEWED'
        """), {"status": target, "actor_id": str(actor_id), "rationale": reason,
                "workspace_id": workspace_id, "investigation_id": investigation_id,
                "version_number": version_number})
        if result.rowcount != 1: raise PlanningConflict("Workplan changed concurrently during approval")
        if decision == "APPROVE":
            self.db.execute(text("""
                UPDATE ttl_investigation_cases_v2
                SET current_workplan_version=:version_number, status='PLANNING', updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND authority_status='AUTHORIZED'
            """), {"version_number": version_number, "workspace_id": workspace_id,
                    "investigation_id": investigation_id})
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="INVESTIGATION_WORKPLAN_DECIDED",
            payload={"workplan_id": plan["workplan_id"], "version_number": version_number,
                     "decision_id": decision_id, "decision": decision, "status": target,
                     "rationale": reason, "plan_hash": plan["plan_hash"]},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"workplan_id": plan["workplan_id"], "version_number": version_number,
                "decision_id": decision_id, "decision": decision, "status": target,
                "current_workplan_version": version_number if decision == "APPROVE" else case.get("current_workplan_version"),
                "event": event}

    def commence_investigation(
        self, *, workspace_id: int, investigation_id: str, version_number: int,
        rationale: str, actor_id: str, purpose: str,
    ) -> dict:
        """Commence only from an approved, current IIS planning baseline.

        This is deliberately separate from the IIS-01 generic status endpoint.
        The transition reserves and commits ``quota.investigations.active`` via
        CaseRepository.update_status in the same caller-owned transaction as
        the case lifecycle event.
        """
        reason = str(rationale or "").strip()
        if not 16 <= len(reason) <= 5000:
            raise ValueError("commencement rationale must contain 16 to 5000 characters")

        case = self._require_case(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            for_update=True,
        )
        if str(case.get("status") or "").upper() != "PLANNING":
            raise PlanningConflict(
                "Investigation commencement requires the case to be in PLANNING state"
            )
        self._require_access(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            actor_id=actor_id,
            action="COMMENCE_INVESTIGATION",
            purpose=purpose,
        )

        scope = self._require_current_scope(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            case=case,
        )
        current_mandate_version = case.get("current_mandate_version")
        if current_mandate_version is None or int(scope["mandate_version"]) != int(current_mandate_version):
            raise PlanningConflict(
                "The approved scope is not bound to the current authorized mandate"
            )
        if case.get("current_workplan_version") is None or int(case["current_workplan_version"]) != int(version_number):
            raise PlanningConflict(
                "Only the case's current approved workplan version may commence the investigation"
            )

        plan = self.repo.get_workplan(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            version_number=int(version_number),
            for_update=True,
        )
        if str(plan.get("status") or "").upper() != "APPROVED":
            raise PlanningConflict("Investigation commencement requires an APPROVED workplan")
        if (
            str(plan.get("scope_version_id") or "") != str(scope["scope_version_id"])
            or int(plan.get("mandate_version") or 0) != int(scope["mandate_version"])
        ):
            raise PlanningConflict(
                "The approved workplan is stale against the current mandate or approved scope; create and approve a new version"
            )

        payload = plan.get("workplan_payload_json") or {}
        procedures = payload.get("procedures") or []
        milestones = payload.get("milestones") or []
        if not procedures or not milestones:
            raise PlanningConflict(
                "The approved workplan must retain at least one procedure and milestone before commencement"
            )
        owner_ids = {
            str(item.get("owner_assignment_id") or "").strip()
            for item in [*procedures, *milestones]
            if isinstance(item, Mapping)
        }
        if "" in owner_ids or not owner_ids:
            raise PlanningConflict("Every workplan procedure and milestone must retain an assigned owner")
        for assignment_id in sorted(owner_ids):
            self._validate_assignment_owner(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                assignment_id=assignment_id,
            )

        # Repository hook performs reserve -> state update -> reservation commit
        # on this same SQLAlchemy transaction. Fail-closed catalogue/mapping
        # errors abort the entire transition.
        updated = CaseRepository(self.db).update_status(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            expected_status="PLANNING",
            status="ACTIVE_INVESTIGATION",
            actor_user_id=actor_id,
        )
        event = append_event(
            self.db,
            workspace_id=workspace_id,
            aggregate_type="CASE",
            aggregate_id=investigation_id,
            investigation_id=investigation_id,
            event_type="INVESTIGATION_COMMENCED",
            payload={
                "before": "PLANNING",
                "after": "ACTIVE_INVESTIGATION",
                "workplan_id": plan["workplan_id"],
                "workplan_version_number": int(version_number),
                "workplan_hash": plan["plan_hash"],
                "scope_version_id": str(scope["scope_version_id"]),
                "scope_hash": scope["scope_hash"],
                "mandate_version": int(scope["mandate_version"]),
                "rationale": reason,
            },
            actor_id=str(actor_id),
            correlation_id=case.get("correlation_id"),
        )
        self.db.commit()
        return {
            "investigation_id": investigation_id,
            "status": str(updated.get("status") or "ACTIVE_INVESTIGATION"),
            "workplan_id": plan["workplan_id"],
            "workplan_version_number": int(version_number),
            "event": event,
        }

    # ------------------------------------------------------------------
    # Versioned question assessment criteria and independent governance
    # ------------------------------------------------------------------
    def create_assessment_criteria_revision(
        self, *, workspace_id: int, investigation_id: str, question_id: str,
        payload: Mapping[str, Any], idempotency_key: str, actor_id: str, purpose: str,
    ) -> dict:
        self._require_assessment_criteria_schema()
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="UPDATE", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        scope, plan, _question = self._current_criteria_binding(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case,
            question_id=question_id,
        )
        normalized = normalize_assessment_criteria(payload)
        idempotency_payload = {
            "workspace_id": int(workspace_id),
            "investigation_id": str(investigation_id),
            "question_id": str(question_id),
            "scope_version_id": str(scope["scope_version_id"]),
            "scope_hash": str(scope["scope_hash"]),
            "question_record_hash": str(_question["record_hash"]),
            "workplan_id": str(plan["workplan_id"]),
            "workplan_version_number": int(plan["version_number"]),
            "workplan_hash": str(plan["plan_hash"]),
            "criteria_payload": normalized,
        }
        replay = begin_idempotent_operation(
            self.db, workspace_id=workspace_id, operation="ASSESSMENT_CRITERIA_CREATE",
            key=str(idempotency_key), request_payload=idempotency_payload,
        )
        if replay is not None:
            self.db.commit()
            return replay.response
        latest = self.db.execute(text("""
            SELECT revision_id, version_number, status, workplan_id
            FROM ttl_iis_question_criteria_revisions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND question_id=:question_id AND scope_version_id=:scope_version_id
            ORDER BY version_number DESC LIMIT 1 FOR UPDATE
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "question_id": question_id, "scope_version_id": scope["scope_version_id"]}).mappings().first()
        latest_status = str(latest["status"]).upper() if latest else ""
        latest_same_workplan = bool(latest and str(latest.get("workplan_id") or "") == str(plan["workplan_id"]))
        if latest and latest_same_workplan and latest_status in {"SUBMITTED", "REVIEWED"}:
            raise PlanningConflict("An assessment-criteria revision is already awaiting independent review or decision")
        if latest and latest_status in {"DRAFT", "SUBMITTED", "REVIEWED"}:
            # A newer approved workplan makes an unfinished criteria revision for
            # its predecessor historical. Its review/decision ledger is retained.
            self.db.execute(text("""
                UPDATE ttl_iis_question_criteria_revisions_v2
                SET status='SUPERSEDED', updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND revision_id=:revision_id AND status IN ('DRAFT','SUBMITTED','REVIEWED')
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "revision_id": latest["revision_id"]})
        version = int(latest["version_number"]) + 1 if latest else 1
        revision_id = f"iis-assessment-criteria:{uuid4()}"
        supersedes_revision_id = str(latest["revision_id"]) if latest else None
        hash_basis = {
            "workspace_id": int(workspace_id),
            "investigation_id": str(investigation_id),
            "question_id": str(question_id),
            "scope_version_id": str(scope["scope_version_id"]),
            "scope_hash": str(scope["scope_hash"]),
            "question_record_hash": str(_question["record_hash"]),
            "mandate_id": str(scope["mandate_id"]),
            "mandate_version": int(scope["mandate_version"]),
            "workplan_id": str(plan["workplan_id"]),
            "workplan_version_number": int(plan["version_number"]),
            "workplan_hash": str(plan["plan_hash"]),
            "version_number": version,
            "supersedes_revision_id": supersedes_revision_id,
            "criteria_payload": normalized,
        }
        revision_hash = payload_hash(hash_basis)
        self.db.execute(text("""
            INSERT INTO ttl_iis_question_criteria_revisions_v2
                (revision_id, workspace_id, investigation_id, question_id, scope_version_id,
                 scope_hash, question_record_hash, mandate_id, mandate_version, workplan_id,
                 workplan_version_number, workplan_hash, version_number, supersedes_revision_id,
                 status, criteria_payload_json, revision_hash, created_by_user_id, created_at, updated_at)
            VALUES (:revision_id, :workspace_id, :investigation_id, :question_id, :scope_version_id,
                    :scope_hash, :question_record_hash, :mandate_id, :mandate_version, :workplan_id,
                    :workplan_version_number, :workplan_hash, :version_number, :supersedes_revision_id,
                    'DRAFT', CAST(:payload AS JSONB),
                    :revision_hash, :actor_id, NOW(), NOW())
        """), {"revision_id": revision_id, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "question_id": question_id,
                "scope_version_id": scope["scope_version_id"], "scope_hash": scope["scope_hash"],
                "question_record_hash": _question["record_hash"],
                "mandate_id": scope["mandate_id"], "mandate_version": scope["mandate_version"],
                "workplan_id": plan["workplan_id"], "workplan_version_number": plan["version_number"],
                "workplan_hash": plan["plan_hash"], "version_number": version,
                "supersedes_revision_id": supersedes_revision_id,
                "payload": json.dumps(normalized, sort_keys=True, ensure_ascii=False),
                "revision_hash": revision_hash, "actor_id": str(actor_id)})
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="INVESTIGATION_QUESTION_CRITERIA_DRAFTED",
            payload={"revision_id": revision_id, "question_id": question_id,
                     "scope_version_id": scope["scope_version_id"], "workplan_id": plan["workplan_id"],
                     "workplan_version_number": plan["version_number"], "version_number": version,
                     "revision_hash": revision_hash, "criterion_count": len(normalized["criteria"])},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        response = {"revision_id": revision_id, "question_id": question_id,
                    "version_number": version, "status": "DRAFT", "revision_hash": revision_hash, "event": event}
        complete_idempotent_operation(
            self.db, workspace_id=workspace_id, operation="ASSESSMENT_CRITERIA_CREATE",
            key=str(idempotency_key), request_payload=idempotency_payload, response=response,
        )
        self.db.commit()
        return response

    def submit_assessment_criteria_revision(
        self, *, workspace_id: int, investigation_id: str, revision_id: str,
        actor_id: str, purpose: str,
    ) -> dict:
        self._require_assessment_criteria_schema()
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="UPDATE", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        revision = self.repo.get_assessment_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, revision_id=revision_id, for_update=True,
        )
        if str(revision.get("status") or "").upper() != "DRAFT":
            raise PlanningConflict("Only a draft assessment-criteria revision can be submitted")
        if str(revision.get("created_by_user_id") or "") != str(actor_id):
            raise CaseGovernanceConflict("Only the criteria revision author may submit that revision")
        self._validate_current_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case, revision=revision,
        )
        result = self.db.execute(text("""
            UPDATE ttl_iis_question_criteria_revisions_v2
            SET status='SUBMITTED', submitted_by_user_id=:actor_id, submitted_at=NOW(), updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND revision_id=:revision_id AND status='DRAFT'
        """), {"actor_id": str(actor_id), "workspace_id": workspace_id,
                "investigation_id": investigation_id, "revision_id": revision_id})
        if result.rowcount != 1:
            raise PlanningConflict("Assessment-criteria revision changed concurrently; reload and retry")
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="INVESTIGATION_QUESTION_CRITERIA_SUBMITTED",
            payload={"revision_id": revision_id, "question_id": revision["question_id"],
                     "version_number": revision["version_number"], "revision_hash": revision["revision_hash"]},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"revision_id": revision_id, "status": "SUBMITTED", "event": event}

    def review_assessment_criteria_revision(
        self, *, workspace_id: int, investigation_id: str, revision_id: str,
        decision: str, rationale: str, actor_id: str, purpose: str,
    ) -> dict:
        decision = str(decision or "").upper().strip()
        if decision not in {"RECOMMEND", "RETURN"}:
            raise ValueError("decision must be RECOMMEND or RETURN")
        reason = str(rationale or "").strip()
        if not 16 <= len(reason) <= 5000:
            raise ValueError("review rationale must contain 16 to 5000 characters")
        self._require_assessment_criteria_schema()
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="REVIEW_WORKPLAN", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        revision = self.repo.get_assessment_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, revision_id=revision_id, for_update=True,
        )
        if str(revision.get("status") or "").upper() != "SUBMITTED":
            raise PlanningConflict("Only a submitted assessment-criteria revision can be independently reviewed")
        self._validate_current_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case, revision=revision,
        )
        validate_reviewer_independence(
            actor_id=actor_id, creator_id=revision["created_by_user_id"],
            submitter_id=revision.get("submitted_by_user_id"),
        )
        review_id = f"iis-assessment-criteria-review:{uuid4()}"
        self.db.execute(text("""
            INSERT INTO ttl_iis_question_criteria_reviews_v2
                (review_id, workspace_id, investigation_id, revision_id, reviewer_user_id,
                 review_decision, rationale, revision_hash, reviewed_at)
            VALUES (:review_id, :workspace_id, :investigation_id, :revision_id, :reviewer_id,
                    :decision, :rationale, :revision_hash, NOW())
        """), {"review_id": review_id, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "revision_id": revision_id,
                "reviewer_id": str(actor_id), "decision": decision, "rationale": reason,
                "revision_hash": revision["revision_hash"]})
        target = "REVIEWED" if decision == "RECOMMEND" else "RETURNED"
        result = self.db.execute(text("""
            UPDATE ttl_iis_question_criteria_revisions_v2
            SET status=:status, updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND revision_id=:revision_id AND status='SUBMITTED'
        """), {"status": target, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "revision_id": revision_id})
        if result.rowcount != 1:
            raise PlanningConflict("Assessment-criteria revision changed concurrently during review")
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="INVESTIGATION_QUESTION_CRITERIA_REVIEWED",
            payload={"revision_id": revision_id, "review_id": review_id,
                     "question_id": revision["question_id"], "version_number": revision["version_number"],
                     "decision": decision, "status": target, "rationale": reason,
                     "revision_hash": revision["revision_hash"]},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"revision_id": revision_id, "review_id": review_id,
                "decision": decision, "status": target, "event": event}

    def decide_assessment_criteria_revision(
        self, *, workspace_id: int, investigation_id: str, revision_id: str,
        decision: str, rationale: str, actor_id: str, purpose: str,
    ) -> dict:
        decision = str(decision or "").upper().strip()
        if decision not in {"APPROVE", "REJECT"}:
            raise ValueError("decision must be APPROVE or REJECT")
        reason = str(rationale or "").strip()
        if not 16 <= len(reason) <= 5000:
            raise ValueError("decision rationale must contain 16 to 5000 characters")
        self._require_assessment_criteria_schema()
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="APPROVE", purpose=purpose)
        case = self._require_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        revision = self.repo.get_assessment_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, revision_id=revision_id, for_update=True,
        )
        if str(revision.get("status") or "").upper() != "REVIEWED":
            raise PlanningConflict("An independent recommendation is required before the final criteria decision")
        self._validate_current_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case, revision=revision,
        )
        review = self.db.execute(text("""
            SELECT review_id, reviewer_user_id, review_decision, revision_hash
            FROM ttl_iis_question_criteria_reviews_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND revision_id=:revision_id
            ORDER BY reviewed_at DESC LIMIT 1
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "revision_id": revision_id}).mappings().first()
        if (review is None or review["review_decision"] != "RECOMMEND"
                or str(review["revision_hash"]) != str(revision["revision_hash"])):
            raise PlanningConflict("A matching independent recommendation for this exact criteria hash is required")
        validate_approver_independence(
            actor_id=actor_id, creator_id=revision["created_by_user_id"],
            submitter_id=revision.get("submitted_by_user_id"), reviewer_id=review["reviewer_user_id"],
        )
        decision_id = f"iis-assessment-criteria-decision:{uuid4()}"
        self.db.execute(text("""
            INSERT INTO ttl_iis_question_criteria_decisions_v2
                (decision_id, workspace_id, investigation_id, revision_id, approver_user_id,
                 decision, rationale, revision_hash, decided_at)
            VALUES (:decision_id, :workspace_id, :investigation_id, :revision_id, :approver_id,
                    :decision, :rationale, :revision_hash, NOW())
        """), {"decision_id": decision_id, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "revision_id": revision_id,
                "approver_id": str(actor_id), "decision": decision, "rationale": reason,
                "revision_hash": revision["revision_hash"]})
        target = "APPROVED" if decision == "APPROVE" else "REJECTED"
        if decision == "APPROVE":
            self.db.execute(text("""
                UPDATE ttl_iis_question_criteria_revisions_v2
                SET status='SUPERSEDED', updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND question_id=:question_id AND scope_version_id=:scope_version_id
                  AND status='APPROVED' AND revision_id<>:revision_id
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "question_id": revision["question_id"], "scope_version_id": revision["scope_version_id"],
                    "revision_id": revision_id})
        result = self.db.execute(text("""
            UPDATE ttl_iis_question_criteria_revisions_v2
            SET status=:status, updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND revision_id=:revision_id AND status='REVIEWED'
        """), {"status": target, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "revision_id": revision_id})
        if result.rowcount != 1:
            raise PlanningConflict("Assessment-criteria revision changed concurrently during final decision")
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="INVESTIGATION_QUESTION_CRITERIA_DECIDED",
            payload={"revision_id": revision_id, "decision_id": decision_id,
                     "question_id": revision["question_id"], "version_number": revision["version_number"],
                     "decision": decision, "status": target, "rationale": reason,
                     "revision_hash": revision["revision_hash"]},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"revision_id": revision_id, "decision_id": decision_id,
                "decision": decision, "status": target, "event": event}

    def get_planning_bundle(self, *, workspace_id: int, investigation_id: str,
                            actor_id: str, purpose: str) -> dict:
        self._require_access(workspace_id=workspace_id, investigation_id=investigation_id,
                             actor_id=actor_id, action="READ", purpose=purpose)
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id)

        # This is a UI-only eligibility projection. The mutation endpoints repeat
        # Authorization V2 and case-access checks inside their own transactions.
        # It intentionally exposes no principal IDs or other members' assignments.
        actor_workplan_eligibility = {
            "can_submit": case_action_is_permitted(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                principal_id=str(actor_id), action="UPDATE", purpose=purpose,
            ),
            "can_review": case_action_is_permitted(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                principal_id=str(actor_id), action="REVIEW_WORKPLAN", purpose=purpose,
            ),
            "can_approve": case_action_is_permitted(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                principal_id=str(actor_id), action="APPROVE", purpose=purpose,
            ),
            # Successor workplan creation is offered only to an actor who can
            # update this case. The create endpoint repeats authorization and
            # creates an immutable next version; the approved version is never edited.
            "can_create_successor": case_action_is_permitted(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                principal_id=str(actor_id), action="UPDATE", purpose=purpose,
            ),
        }
        planning_records = self.repo.list_planning(workspace_id=workspace_id, investigation_id=investigation_id)
        criteria_schema_available = self._assessment_criteria_schema_available()
        criteria_revisions = (
            self.repo.list_assessment_criteria(workspace_id=workspace_id, investigation_id=investigation_id)
            if criteria_schema_available else []
        )
        current_approved_workplan = None
        current_workplan_version = case.get("current_workplan_version")
        if current_workplan_version is not None:
            try:
                current_scope = self.repo.get_current_scope(
                    workspace_id=workspace_id, investigation_id=investigation_id, case=case,
                )
                workplan = self.repo.get_workplan(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    version_number=int(current_workplan_version),
                )
                workplan_payload = workplan.get("workplan_payload_json")
                if (str(workplan.get("status") or "").upper() == "APPROVED"
                        and str(workplan.get("scope_version_id") or "") == str(current_scope.get("scope_version_id") or "")
                        and isinstance(workplan_payload, dict)):
                    # Expose only the exact current approved workplan's reference IDs
                    # plus a bounded methodology-selection projection. Do not expose the
                    # complete plan payload, assignment owners, due dates, dependencies,
                    # evidence-needs internals, internal notes or unrelated governance data.
                    methodology_procedures = []
                    for procedure in workplan_payload.get("procedures") or []:
                        if not isinstance(procedure, Mapping):
                            continue
                        procedure_code = str(procedure.get("procedure_code") or "").strip()
                        procedure_title = str(procedure.get("title") or "").strip()
                        procedure_method = str(procedure.get("method") or "").strip()
                        if procedure_code and 2 <= len(procedure_title) <= 200 and procedure_method:
                            # Expose only the minimum approved procedure fields needed to
                            # select the method actually applied. Assignment ownership,
                            # due dates, dependencies, evidence-needs internals and the
                            # complete workplan payload remain private to the server.
                            methodology_procedures.append({
                                "procedure_code": procedure_code,
                                "title": procedure_title,
                                "method": procedure_method,
                                "supported_artifact_types": list(procedure.get("supported_artifact_types") or []),
                            })
                    current_approved_workplan = {
                        "workplan_id": workplan.get("workplan_id"),
                        "version_number": int(workplan.get("version_number")),
                        "plan_hash": str(workplan.get("plan_hash") or ""),
                        "scope_version_id": current_scope.get("scope_version_id"),
                        "scope_hash": str(current_scope.get("scope_hash") or ""),
                        "question_ids": list(workplan_payload.get("question_ids") or []),
                        "hypothesis_ids": list(workplan_payload.get("hypothesis_ids") or []),
                        "methodology_procedures": methodology_procedures,
                    }
                    if actor_workplan_eligibility["can_create_successor"]:
                        # This bounded amendment seed is returned only to a
                        # case actor who can UPDATE the workplan. It is not an
                        # editable view of the approved record: create_workplan
                        # always creates a new immutable successor version.
                        # The prior rationale and decision history are omitted.
                        current_approved_workplan["amendment_seed"] = {
                            "title": str(workplan_payload.get("title") or ""),
                            "objectives": list(workplan_payload.get("objectives") or []),
                            "assumptions": list(workplan_payload.get("assumptions") or []),
                            "exclusions": list(workplan_payload.get("exclusions") or []),
                            "question_ids": list(workplan_payload.get("question_ids") or []),
                            "hypothesis_ids": list(workplan_payload.get("hypothesis_ids") or []),
                            "hypothesis_mode": str(workplan_payload.get("hypothesis_mode") or "NOT_REQUIRED"),
                            "hypothesis_rationale": str(workplan_payload.get("hypothesis_rationale") or ""),
                            "procedures": [
                                {
                                    "title": str(item.get("title") or ""),
                                    "method": str(item.get("method") or ""),
                                    "permitted_activity": str(item.get("permitted_activity") or ""),
                                    "question_ids": list(item.get("question_ids") or []),
                                    "hypothesis_ids": list(item.get("hypothesis_ids") or []),
                                    "evidence_needs": list(item.get("evidence_needs") or []),
                                    "supported_artifact_types": list(item.get("supported_artifact_types") or []),
                                    "expected_output": str(item.get("expected_output") or ""),
                                    "owner_assignment_id": str(item.get("owner_assignment_id") or ""),
                                    "due_at": str(item.get("due_at") or ""),
                                    "dependencies": list(item.get("dependencies") or []),
                                    "sequence": int(item.get("sequence") or 1),
                                }
                                for item in (workplan_payload.get("procedures") or [])
                                if isinstance(item, Mapping)
                            ],
                            "milestones": [
                                {
                                    "title": str(item.get("title") or ""),
                                    "description": str(item.get("description") or ""),
                                    "owner_assignment_id": str(item.get("owner_assignment_id") or ""),
                                    "due_at": str(item.get("due_at") or ""),
                                    "acceptance_criteria": list(item.get("acceptance_criteria") or []),
                                    "dependencies": list(item.get("dependencies") or []),
                                    "sequence": int(item.get("sequence") or 1),
                                }
                                for item in (workplan_payload.get("milestones") or [])
                                if isinstance(item, Mapping)
                            ],
                        }
            except (KeyError, TypeError, ValueError):
                current_approved_workplan = None
        current_question_hashes = {
            str(question.get("question_id") or ""): str(question.get("record_hash") or "")
            for question in planning_records["questions"]
        }
        current_workplan_id = str((current_approved_workplan or {}).get("workplan_id") or "")
        current_scope_id = str((current_approved_workplan or {}).get("scope_version_id") or "")
        current_scope_hash = str((current_approved_workplan or {}).get("scope_hash") or "")
        current_workplan_hash = str((current_approved_workplan or {}).get("plan_hash") or "")
        for revision in criteria_revisions:
            status = str(revision.get("status") or "").upper()
            is_author = str(revision.get("created_by_user_id") or "") == str(actor_id)
            is_submitter = str(revision.get("submitted_by_user_id") or "") == str(actor_id)
            is_reviewer = str(revision.get("reviewer_user_id") or "") == str(actor_id)
            is_hash_valid = False
            try:
                is_hash_valid = payload_hash(self._criteria_revision_hash_basis(revision)) == str(revision.get("revision_hash") or "")
            except (KeyError, TypeError, ValueError):
                is_hash_valid = False
            review_hash_matches = not revision.get("reviewed_revision_hash") or str(revision.get("reviewed_revision_hash")) == str(revision.get("revision_hash"))
            decision_hash_matches = not revision.get("decided_revision_hash") or str(revision.get("decided_revision_hash")) == str(revision.get("revision_hash"))
            revision["integrity_valid"] = bool(is_hash_valid and review_hash_matches and decision_hash_matches)
            question_id = str(revision.get("question_id") or "")
            current_binding_valid = bool(
                current_workplan_id and current_scope_id
                and str(revision.get("workplan_id") or "") == current_workplan_id
                and str(revision.get("scope_version_id") or "") == current_scope_id
                and str(revision.get("scope_hash") or "") == current_scope_hash
                and str(revision.get("workplan_hash") or "") == current_workplan_hash
                and str(revision.get("question_record_hash") or "") == current_question_hashes.get(question_id)
            )
            revision["current_binding_valid"] = current_binding_valid
            revision["can_submit"] = bool(current_binding_valid and status == "DRAFT" and is_author and actor_workplan_eligibility["can_submit"])
            revision["can_review"] = bool(current_binding_valid and status == "SUBMITTED" and not is_author and not is_submitter
                                            and actor_workplan_eligibility["can_review"])
            revision["can_decide"] = bool(current_binding_valid and status == "REVIEWED" and not is_author and not is_submitter and not is_reviewer
                                            and actor_workplan_eligibility["can_approve"])
        effective_criteria_by_question: dict[str, dict[str, Any]] = {}
        if current_approved_workplan is not None:
            current_workplan_id = str(current_approved_workplan.get("workplan_id") or "")
            current_scope_id = str(current_approved_workplan.get("scope_version_id") or "")
            for revision in criteria_revisions:
                question_id = str(revision.get("question_id") or "")
                if (str(revision.get("status") or "").upper() == "APPROVED"
                        and revision.get("integrity_valid") is True
                        and str(revision.get("review_decision") or "").upper() == "RECOMMEND"
                        and str(revision.get("final_decision") or "").upper() == "APPROVE"
                        and str(revision.get("workplan_id") or "") == current_workplan_id
                        and str(revision.get("scope_version_id") or "") == current_scope_id
                        and str(revision.get("scope_hash") or "") == str(current_approved_workplan.get("scope_hash") or "")
                        and str(revision.get("workplan_hash") or "") == str(current_approved_workplan.get("plan_hash") or "")
                        and str(revision.get("question_record_hash") or "") == current_question_hashes.get(question_id)):

                    current = effective_criteria_by_question.get(question_id)
                    if current is None or int(revision.get("version_number") or 0) > int(current.get("version_number") or 0):
                        payload = revision.get("criteria_payload_json") or {}
                        effective_criteria_by_question[question_id] = {
                            "revision_id": revision.get("revision_id"),
                            "version_number": revision.get("version_number"),
                            "revision_hash": revision.get("revision_hash"),
                            "workplan_id": revision.get("workplan_id"),
                            "scope_version_id": revision.get("scope_version_id"),
                            "workplan_version_number": revision.get("workplan_version_number"),
                            "scope_hash": revision.get("scope_hash"),
                            "question_record_hash": revision.get("question_record_hash"),
                            "workplan_hash": revision.get("workplan_hash"),
                            "criteria": list(payload.get("criteria") or []) if isinstance(payload, Mapping) else [],
                        }
        for question in planning_records["questions"]:
            question["approved_assessment_criteria"] = effective_criteria_by_question.get(str(question.get("question_id") or ""))
        return {"investigation_id": investigation_id,
                "current_scope_version": case.get("current_scope_version"),
                "current_workplan_version": case.get("current_workplan_version"),
                "current_approved_workplan": current_approved_workplan,
                "actor_workplan_eligibility": actor_workplan_eligibility,
                "assessment_criteria_available": criteria_schema_available,
                "assessment_criteria_revisions": criteria_revisions,
                **planning_records}


__all__ = ["CaseGovernancePlanningService", "CaseGovernanceConflict"]
