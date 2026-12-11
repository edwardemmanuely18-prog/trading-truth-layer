from __future__ import annotations

from typing import Any, Mapping
from uuid import uuid4

from app.services.investigation_center_v2.contracts.recommendation_actions import (
    ActionContractError,
    normalize_action_plan_revision,
    normalize_action_status_update,
    normalize_management_response,
    normalize_recommendation,
)
from app.services.investigation_center_v2.contracts.analysis import sha256_json
from app.services.investigation_center_v2.domain.recommendation_actions import (
    ActionLifecycleConflict,
    ensure_deferred_period_elapsed,
    require_recommendation_revision,
    require_recommendation_submission,
    response_action_status,
    validate_action_transition,
    validate_milestone_updates,
    validate_scope_binding,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.repositories.analysis_repository import AnalysisRepository
from app.services.investigation_center_v2.repositories.recommendation_actions_repository import RecommendationActionRepository


class RecommendationActionServiceValidationError(ValueError):
    """A recommendation/action request violates IIS scope or ownership rules."""


class RecommendationActionServiceConflict(RuntimeError):
    """A recommendation/action request conflicts with governed current state."""


class RecommendationActionService:
    """IIS-07 recommendation and action lifecycle; evidence validation is IIS-07-06."""

    VERSION = "1.0.0"

    def __init__(self, db, *, repository=None, analysis_repository=None):
        self.db = db
        self.repo = repository or RecommendationActionRepository(db)
        self.analysis_repo = analysis_repository or AnalysisRepository(db)

    def _context(self, *, workspace_id: int, investigation_id: str, actor_id: str,
                 purpose: str, action: str, for_update: bool = False):
        access = require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action=action, purpose=purpose,
        )
        case = self.analysis_repo.get_case(workspace_id, investigation_id, for_update=for_update)
        if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
            raise RecommendationActionServiceConflict("Recommendations and actions require an authorized IIS case")
        if str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED", "CANCELLED", "REOPENING_PENDING"}:
            raise RecommendationActionServiceConflict("The current case lifecycle does not permit recommendation/action mutation")
        scope = self.analysis_repo.get_scope(case)
        return case, scope, access

    @staticmethod
    def _request_hash(kind: str, record: Mapping[str, Any], actor_id: str,
                      payload: Mapping[str, Any] | None = None) -> str:
        return sha256_json({
            "kind": kind,
            "record_id": record.get("recommendation_id") or record.get("action_id"),
            "record_version": record.get("recommendation_version") or record.get("current_version"),
            "record_hash": record.get("payload_hash") or record.get("plan_hash"),
            "actor_id": str(actor_id),
            "payload": dict(payload or {}),
        })

    @staticmethod
    def _assert_investigation(item: Mapping[str, Any], investigation_id: str) -> None:
        if str(item.get("investigation_id")) != str(investigation_id):
            raise RecommendationActionServiceValidationError("investigation_id must match the authorized IIS case")

    def _validate_recommendation_links(self, *, workspace_id: int, investigation_id: str,
                                       scope: Mapping[str, Any], item: Mapping[str, Any]) -> None:
        finding = item.get("finding_reference")
        if finding is not None:
            try:
                exact = self.repo.get_finding_version(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    finding_id=finding["finding_id"], finding_version=finding["finding_version"],
                )
            except KeyError as exc:
                raise RecommendationActionServiceValidationError("Recommendation must reference an exact existing finding version") from exc
            if str(exact.get("workflow_status") or "").upper() != "APPROVED":
                raise RecommendationActionServiceConflict("A recommendation cannot rely on a finding version that is not approved")
            if (str(exact.get("scope_version_id")) != str(scope["scope_version_id"])
                    or int(exact.get("scope_version_number") or 0) != int(scope["scope_version_number"])):
                raise RecommendationActionServiceValidationError("The exact finding version must match the current approved investigation scope")
        workplan_ref = item.get("workplan_reference")
        if workplan_ref is not None:
            try:
                workplan = self.repo.get_workplan(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    workplan_id=workplan_ref["workplan_id"], workplan_version=workplan_ref["workplan_version"],
                )
            except KeyError as exc:
                raise RecommendationActionServiceValidationError("Recommendation must reference an exact existing workplan version") from exc
            if str(workplan.get("status") or "").upper() != "APPROVED":
                raise RecommendationActionServiceConflict("A recommendation objective must belong to an approved workplan")
            if str(workplan.get("scope_version_id")) != str(scope["scope_version_id"]):
                raise RecommendationActionServiceValidationError("Workplan objective must belong to the current approved scope")
            payload = workplan.get("workplan_payload_json") or {}
            objectives = payload.get("objectives", []) if isinstance(payload, Mapping) else []
            if item.get("objective_text") not in objectives:
                raise RecommendationActionServiceValidationError("objective_text must exactly match an objective in the referenced approved workplan version")
        plan = item["action_plan"]
        if plan.get("owner_assignment_id"):
            party = plan["responsible_party"]
            try:
                self.repo.validate_owner_assignment(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    assignment_id=plan["owner_assignment_id"], principal_id=party["party_id"],
                )
            except ValueError as exc:
                raise RecommendationActionServiceValidationError(str(exc)) from exc
        try:
            self.repo.validate_action_dependencies(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=None, dependency_ids=plan.get("dependency_action_ids", []),
            )
        except ValueError as exc:
            raise RecommendationActionServiceValidationError(str(exc)) from exc

    def create_recommendation(self, *, workspace_id: int, investigation_id: str,
                              payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        case, scope, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_ACTIONS", for_update=True,
        )
        try:
            item = normalize_recommendation(payload)
        except ActionContractError as exc:
            raise RecommendationActionServiceValidationError(str(exc)) from exc
        self._assert_investigation(item, investigation_id)
        if item["recommendation_version"] != 1 or item["supersedes_version"] is not None:
            raise RecommendationActionServiceValidationError("A new recommendation must start at version 1 without a superseded version")
        self.repo.lock_case(workspace_id=workspace_id, investigation_id=investigation_id)
        request_hash = sha256_json({key: value for key, value in item.items() if key != "idempotency_key"})
        existing = self.repo.find_recommendation_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            idempotency_key=item["idempotency_key"],
        )
        if existing:
            if existing["payload_hash"] != request_hash or existing["recommendation_id"] != item["recommendation_id"]:
                raise RecommendationActionServiceConflict("Recommendation idempotency key was reused with different content")
            return self.repo.get_recommendation(
                workspace_id=workspace_id, investigation_id=investigation_id,
                recommendation_id=existing["recommendation_id"],
            )
        if (item["scope_version_id"] != str(scope["scope_version_id"])
                or item["scope_version_number"] != int(scope["scope_version_number"])):
            raise RecommendationActionServiceValidationError("Recommendation must bind to the exact current approved scope")
        self._validate_recommendation_links(workspace_id=workspace_id, investigation_id=investigation_id,
                                            scope=scope, item=item)
        try:
            self.repo.insert_recommendation(
                workspace_id=workspace_id, investigation_id=investigation_id,
                actor_id=actor_id, item=item, payload_hash=request_hash,
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="RECOMMENDATION_CREATED", actor_id=str(actor_id),
                idempotency_key=item["idempotency_key"],
                payload={"recommendation_id": item["recommendation_id"], "recommendation_version": 1,
                         "to_status": "DRAFT", "request_hash": request_hash,
                         "finding_reference": item.get("finding_reference"),
                         "workplan_reference": item.get("workplan_reference"),
                         "objective_text": item.get("objective_text")},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_recommendation(
            workspace_id=workspace_id, investigation_id=investigation_id,
            recommendation_id=item["recommendation_id"],
        )

    def submit_recommendation(self, *, workspace_id: int, investigation_id: str,
                              recommendation_id: str, actor_id: str, purpose: str,
                              idempotency_key: str) -> dict[str, Any]:
        _case, scope, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_ACTIONS", for_update=True,
        )
        self.repo.lock_case(workspace_id=workspace_id, investigation_id=investigation_id)
        rec = self.repo.get_recommendation(workspace_id=workspace_id, investigation_id=investigation_id,
                                           recommendation_id=recommendation_id, for_update=True)
        if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key.strip()) <= 256:
            raise RecommendationActionServiceValidationError("idempotency_key must contain 8 to 256 characters")
        idempotency_key = idempotency_key.strip()
        existing = self.repo.find_event_idempotency(workspace_id=workspace_id, investigation_id=investigation_id,
                                                    idempotency_key=idempotency_key)
        if existing:
            payload = existing.get("payload_json") or {}
            if (existing.get("event_type") != "RECOMMENDATION_SUBMITTED"
                    or payload.get("recommendation_id") != recommendation_id
                    or str(existing.get("actor_id")) != str(actor_id)):
                raise RecommendationActionServiceConflict("Submission idempotency key is already bound to another event")
            return self.repo.get_recommendation(workspace_id=workspace_id, investigation_id=investigation_id,
                                                recommendation_id=recommendation_id)
        try:
            validate_scope_binding(rec, scope)
            to_status = require_recommendation_submission(rec["current_status"])
        except ActionLifecycleConflict as exc:
            raise RecommendationActionServiceConflict(str(exc)) from exc
        request_hash = self._request_hash("RECOMMENDATION_SUBMIT", rec, actor_id)
        try:
            self.repo.update_recommendation_anchor(
                workspace_id=workspace_id, investigation_id=investigation_id,
                recommendation_id=recommendation_id, current_version=int(rec["current_version"]),
                current_status=to_status,
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="RECOMMENDATION_SUBMITTED", actor_id=str(actor_id),
                idempotency_key=idempotency_key,
                payload={"recommendation_id": recommendation_id, "recommendation_version": int(rec["current_version"]),
                         "from_status": rec["current_status"], "to_status": to_status, "request_hash": request_hash},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_recommendation(workspace_id=workspace_id, investigation_id=investigation_id,
                                            recommendation_id=recommendation_id)

    def revise_recommendation(self, *, workspace_id: int, investigation_id: str,
                              recommendation_id: str, payload: Mapping[str, Any],
                              actor_id: str, purpose: str) -> dict[str, Any]:
        _case, scope, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_ACTIONS", for_update=True,
        )
        try:
            item = normalize_recommendation(payload)
        except ActionContractError as exc:
            raise RecommendationActionServiceValidationError(str(exc)) from exc
        if item["recommendation_id"] != recommendation_id or item["investigation_id"] != investigation_id:
            raise RecommendationActionServiceValidationError("Recommendation identity and investigation cannot change during revision")
        self.repo.lock_case(workspace_id=workspace_id, investigation_id=investigation_id)
        request_hash = sha256_json({key: value for key, value in item.items() if key != "idempotency_key"})
        existing = self.repo.find_recommendation_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            idempotency_key=item["idempotency_key"],
        )
        if existing:
            if existing["payload_hash"] != request_hash or existing["recommendation_id"] != recommendation_id:
                raise RecommendationActionServiceConflict("Recommendation revision idempotency key was reused with different content")
            return self.repo.get_recommendation(workspace_id=workspace_id, investigation_id=investigation_id,
                                                recommendation_id=recommendation_id)
        rec = self.repo.get_recommendation(workspace_id=workspace_id, investigation_id=investigation_id,
                                           recommendation_id=recommendation_id, for_update=True)
        if item["recommendation_version"] != int(rec["current_version"]) + 1 or item["supersedes_version"] != int(rec["current_version"]):
            raise RecommendationActionServiceValidationError("Revision must be the next sequential recommendation version")
        if (item["scope_version_id"] != str(scope["scope_version_id"])
                or item["scope_version_number"] != int(scope["scope_version_number"])):
            raise RecommendationActionServiceValidationError("Recommendation revision must use the current approved scope")
        has_response = self.repo.get_management_response(
            workspace_id=workspace_id, investigation_id=investigation_id,
            recommendation_id=recommendation_id, recommendation_version=int(rec["current_version"]),
        ) if rec["current_status"] == "RESPONDED" else None
        has_action = self.repo.find_action_by_response(
            workspace_id=workspace_id, investigation_id=investigation_id,
            recommendation_id=recommendation_id, recommendation_version=int(rec["current_version"]),
        ) is not None
        try:
            require_recommendation_revision(
                current_version=int(rec["current_version"]), next_version=item["recommendation_version"],
                current_status=rec["current_status"], has_management_response=bool(has_response), has_action=has_action,
            )
        except ActionLifecycleConflict as exc:
            raise RecommendationActionServiceConflict(str(exc)) from exc
        self._validate_recommendation_links(workspace_id=workspace_id, investigation_id=investigation_id,
                                            scope=scope, item=item)
        try:
            self.repo.insert_recommendation_version(
                workspace_id=workspace_id, investigation_id=investigation_id,
                actor_id=actor_id, item=item, payload_hash=request_hash,
            )
            self.repo.update_recommendation_anchor(
                workspace_id=workspace_id, investigation_id=investigation_id,
                recommendation_id=recommendation_id, current_version=item["recommendation_version"],
                current_status="DRAFT",
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="RECOMMENDATION_REVISED", actor_id=str(actor_id),
                idempotency_key=item["idempotency_key"],
                payload={"recommendation_id": recommendation_id,
                         "recommendation_version": item["recommendation_version"],
                         "supersedes_version": rec["current_version"], "to_status": "DRAFT", "request_hash": request_hash},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_recommendation(workspace_id=workspace_id, investigation_id=investigation_id,
                                            recommendation_id=recommendation_id)

    def record_management_response(self, *, workspace_id: int, investigation_id: str,
                                   recommendation_id: str, payload: Mapping[str, Any],
                                   actor_id: str, purpose: str) -> dict[str, Any]:
        _case, scope, access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="RESPOND_ACTIONS", for_update=True,
        )
        if str(access.get("role") or "").upper() != "CASE_MANAGER":
            raise RecommendationActionServiceConflict("Management responses require an active CASE_MANAGER assignment")
        try:
            item = normalize_management_response(payload)
        except ActionContractError as exc:
            raise RecommendationActionServiceValidationError(str(exc)) from exc
        if item["responding_party"]["party_type"] == "INTERNAL_USER" and item["responding_party"]["party_id"] != str(actor_id):
            raise RecommendationActionServiceValidationError("An internal management response must identify the authenticated responding principal")
        self.repo.lock_case(workspace_id=workspace_id, investigation_id=investigation_id)
        request_hash = sha256_json({key: value for key, value in item.items() if key != "idempotency_key"})
        existing = self.repo.find_management_response_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            idempotency_key=item["idempotency_key"],
        )
        if existing:
            if existing["payload_hash"] != request_hash or str(existing.get("responded_by_user_id")) != str(actor_id):
                raise RecommendationActionServiceConflict("Management response idempotency key was reused with different content or actor")
            action = self.repo.find_action_by_response(
                workspace_id=workspace_id, investigation_id=investigation_id,
                recommendation_id=recommendation_id, recommendation_version=int(existing["recommendation_version"]),
            )
            if action:
                return self.get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                                       action_id=action["action_id"], actor_id=actor_id, purpose=purpose)
            return existing
        rec = self.repo.get_recommendation(workspace_id=workspace_id, investigation_id=investigation_id,
                                           recommendation_id=recommendation_id, for_update=True)
        try:
            validate_scope_binding(rec, scope)
        except ActionLifecycleConflict as exc:
            raise RecommendationActionServiceConflict(str(exc)) from exc
        if str(rec["current_status"]).upper() != "SUBMITTED":
            raise RecommendationActionServiceConflict("Only a submitted recommendation can receive a management response")
        # One governed management disposition per exact recommendation version.
        try:
            self.repo.get_management_response(
                workspace_id=workspace_id, investigation_id=investigation_id,
                recommendation_id=recommendation_id, recommendation_version=int(rec["current_version"]),
            )
        except KeyError:
            pass
        else:
            raise RecommendationActionServiceConflict("This recommendation version already has a management response; revise the recommendation to create a new response cycle")
        response_id = f"iis-management-response:{uuid4()}"
        action_id = f"iis-action:{uuid4()}"
        plan = item.get("modified_action_plan") or rec["action_plan"]
        try:
            self.repo.validate_owner_assignment(
                workspace_id=workspace_id, investigation_id=investigation_id,
                assignment_id=plan["owner_assignment_id"],
                principal_id=plan["responsible_party"]["party_id"],
            ) if plan.get("owner_assignment_id") else None
            self.repo.validate_action_dependencies(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, dependency_ids=plan.get("dependency_action_ids", []),
            )
        except ValueError as exc:
            raise RecommendationActionServiceValidationError(str(exc)) from exc
        initial_status = response_action_status(item["decision"])
        plan_hash = sha256_json(plan)
        try:
            self.repo.insert_management_response(
                workspace_id=workspace_id, investigation_id=investigation_id,
                recommendation_id=recommendation_id, recommendation_version=int(rec["current_version"]),
                response_id=response_id, actor_id=actor_id, assignment_id=str(access["assignment_id"]),
                item=item, payload_hash=request_hash,
            )
            self.repo.update_recommendation_anchor(
                workspace_id=workspace_id, investigation_id=investigation_id,
                recommendation_id=recommendation_id, current_version=int(rec["current_version"]),
                current_status="RESPONDED",
            )
            self.repo.create_action(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, recommendation_id=recommendation_id,
                recommendation_version=int(rec["current_version"]), response_id=response_id,
                actor_id=actor_id, status=initial_status,
                scope_version_id=str(rec["scope_version_id"]),
                scope_version_number=int(rec["scope_version_number"]),
                plan=plan, plan_hash=plan_hash,
                idempotency_key="action-plan:" + __import__("hashlib").sha256(item["idempotency_key"].encode("utf-8")).hexdigest(),
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="MANAGEMENT_RESPONSE_RECORDED", actor_id=str(actor_id),
                idempotency_key=item["idempotency_key"],
                payload={"recommendation_id": recommendation_id,
                         "recommendation_version": int(rec["current_version"]),
                         "response_id": response_id, "decision": item["decision"],
                         "to_status": "RESPONDED", "request_hash": request_hash},
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="ACTION_CREATED", actor_id=str(actor_id),
                idempotency_key=f"action-created:{action_id}",
                payload={"action_id": action_id, "recommendation_id": recommendation_id,
                         "recommendation_version": int(rec["current_version"]),
                         "response_id": response_id, "action_version": 1,
                         "to_status": initial_status, "plan_hash": plan_hash,
                         "management_decision": item["decision"]},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                                    action_id=action_id)

    def record_action_update(self, *, workspace_id: int, investigation_id: str,
                             action_id: str, payload: Mapping[str, Any],
                             actor_id: str, purpose: str) -> dict[str, Any]:
        _case, scope, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_ACTIONS", for_update=True,
        )
        try:
            item = normalize_action_status_update(payload)
        except ActionContractError as exc:
            raise RecommendationActionServiceValidationError(str(exc)) from exc
        self.repo.lock_case(workspace_id=workspace_id, investigation_id=investigation_id)
        action = self.repo.get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                                      action_id=action_id, for_update=True)
        existing = self.repo.find_event_idempotency(workspace_id=workspace_id, investigation_id=investigation_id,
                                                    idempotency_key=item["idempotency_key"])
        if existing:
            stored = existing.get("payload_json") or {}
            same_request = (
                existing.get("event_type") == "ACTION_STATUS_CHANGED"
                and stored.get("action_id") == action_id
                and str(existing.get("actor_id")) == str(actor_id)
                and stored.get("to_status") == item["target_status"]
                and stored.get("progress_note") == item["progress_note"]
                and stored.get("completion_assertion") == item.get("completion_assertion")
                and stored.get("milestone_updates", []) == item["milestone_updates"]
            )
            if not same_request:
                raise RecommendationActionServiceConflict("Action update idempotency key was reused with different content or actor")
            return self.get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                                   action_id=action_id, actor_id=actor_id, purpose=purpose)
        try:
            validate_scope_binding(action, scope)
            validate_action_transition(action["current_status"], item["target_status"])
        except ActionLifecycleConflict as exc:
            raise RecommendationActionServiceConflict(str(exc)) from exc
        if item["target_status"] == "OUTSTANDING" and action["current_status"] == "DEFERRED":
            response = self.repo.get_management_response(
                workspace_id=workspace_id, investigation_id=investigation_id,
                recommendation_id=action["recommendation_id"], recommendation_version=int(action["recommendation_version"]),
            )
            try:
                ensure_deferred_period_elapsed(response.get("deferred_until"))
            except ActionLifecycleConflict as exc:
                raise RecommendationActionServiceConflict(str(exc)) from exc
        milestones = validate_milestone_updates(action["action_plan"], item["milestone_updates"])
        request_hash = self._request_hash("ACTION_STATUS_UPDATE", action, actor_id, item)
        validation_status = "EVIDENCE_PENDING" if item["target_status"] == "COMPLETED" else None
        try:
            self.repo.update_action_state(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, current_version=int(action["current_version"]),
                current_status=item["target_status"], completion_validation_status=validation_status,
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="ACTION_STATUS_CHANGED", actor_id=str(actor_id),
                idempotency_key=item["idempotency_key"],
                payload={"action_id": action_id, "action_version": int(action["current_version"]),
                         "from_status": action["current_status"], "to_status": item["target_status"],
                         "progress_note": item["progress_note"],
                         "completion_assertion": item.get("completion_assertion"),
                         "milestone_updates": item["milestone_updates"],
                         "milestone_projection": milestones, "request_hash": request_hash,
                         "completion_validation_status": validation_status},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                               action_id=action_id, actor_id=actor_id, purpose=purpose)

    def revise_action_plan(self, *, workspace_id: int, investigation_id: str,
                           action_id: str, payload: Mapping[str, Any],
                           actor_id: str, purpose: str) -> dict[str, Any]:
        _case, scope, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_ACTIONS", for_update=True,
        )
        try:
            item = normalize_action_plan_revision(payload)
        except ActionContractError as exc:
            raise RecommendationActionServiceValidationError(str(exc)) from exc
        self.repo.lock_case(workspace_id=workspace_id, investigation_id=investigation_id)
        action = self.repo.get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                                      action_id=action_id, for_update=True)
        request_hash = sha256_json({"revision_rationale": item["revision_rationale"], "action_plan": item["action_plan"]})
        existing = self.repo.find_event_idempotency(workspace_id=workspace_id, investigation_id=investigation_id,
                                                    idempotency_key=item["idempotency_key"])
        if existing:
            stored = existing.get("payload_json") or {}
            if (existing.get("event_type") != "ACTION_PLAN_REVISED"
                    or stored.get("action_id") != action_id
                    or str(existing.get("actor_id")) != str(actor_id)
                    or stored.get("request_hash") != request_hash):
                raise RecommendationActionServiceConflict("Action plan idempotency key was reused with different content or actor")
            return self.get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                                   action_id=action_id, actor_id=actor_id, purpose=purpose)
        try:
            validate_scope_binding(action, scope)
        except ActionLifecycleConflict as exc:
            raise RecommendationActionServiceConflict(str(exc)) from exc
        if action["current_status"] in {"COMPLETED", "REJECTED", "CANCELLED"}:
            raise RecommendationActionServiceConflict("A terminal action cannot receive a plan revision")
        plan = item["action_plan"]
        try:
            if plan.get("owner_assignment_id"):
                self.repo.validate_owner_assignment(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    assignment_id=plan["owner_assignment_id"], principal_id=plan["responsible_party"]["party_id"],
                )
            self.repo.validate_action_dependencies(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, dependency_ids=plan.get("dependency_action_ids", []),
            )
        except ValueError as exc:
            raise RecommendationActionServiceValidationError(str(exc)) from exc
        request_hash = sha256_json({"revision_rationale": item["revision_rationale"], "action_plan": plan})
        new_version = int(action["current_version"]) + 1
        plan_hash = sha256_json(plan)
        try:
            self.repo.insert_action_version(
                workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
                version=new_version, supersedes_version=int(action["current_version"]),
                scope_version_id=str(action["scope_version_id"]),
                scope_version_number=int(action["scope_version_number"]),
                plan=plan, plan_hash=plan_hash, idempotency_key=item["idempotency_key"], actor_id=actor_id,
            )
            self.repo.update_action_state(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, current_version=new_version,
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="ACTION_PLAN_REVISED", actor_id=str(actor_id),
                idempotency_key=item["idempotency_key"],
                payload={"action_id": action_id, "action_version": new_version,
                         "supersedes_version": action["current_version"],
                         "to_status": action["current_status"],
                         "revision_rationale": item["revision_rationale"],
                         "plan_hash": plan_hash, "request_hash": request_hash},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.get_action(workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id, actor_id=actor_id, purpose=purpose)

    def get_recommendation(self, *, workspace_id: int, investigation_id: str,
                           recommendation_id: str, actor_id: str, purpose: str) -> dict[str, Any]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id,
                      actor_id=actor_id, purpose=purpose, action="READ", for_update=False)
        return self.repo.get_recommendation(workspace_id=workspace_id, investigation_id=investigation_id,
                                            recommendation_id=recommendation_id)

    def list_recommendations(self, *, workspace_id: int, investigation_id: str,
                             actor_id: str, purpose: str, limit: int = 100) -> list[dict[str, Any]]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id,
                      actor_id=actor_id, purpose=purpose, action="READ", for_update=False)
        return self.repo.list_recommendations(workspace_id=workspace_id, investigation_id=investigation_id, limit=limit)

    def get_action(self, *, workspace_id: int, investigation_id: str,
                   action_id: str, actor_id: str, purpose: str) -> dict[str, Any]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id,
                      actor_id=actor_id, purpose=purpose, action="READ", for_update=False)
        action = self.repo.get_action(workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id)
        projection = self.repo.get_action_milestone_projection(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id
        )
        if projection is not None:
            plan = dict(action.get("action_plan") or {})
            plan["milestones"] = projection
            action["action_plan"] = plan
        return action

    def list_actions(self, *, workspace_id: int, investigation_id: str,
                     actor_id: str, purpose: str, limit: int = 100) -> list[dict[str, Any]]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id,
                      actor_id=actor_id, purpose=purpose, action="READ", for_update=False)
        actions = self.repo.list_actions(workspace_id=workspace_id, investigation_id=investigation_id, limit=limit)
        for action in actions:
            projection = self.repo.get_action_milestone_projection(
                workspace_id=workspace_id, investigation_id=investigation_id, action_id=action["action_id"]
            )
            if projection is not None:
                plan = dict(action.get("action_plan") or {})
                plan["milestones"] = projection
                action["action_plan"] = plan
        return actions


__all__ = [
    "RecommendationActionServiceValidationError", "RecommendationActionServiceConflict",
    "RecommendationActionService",
]
