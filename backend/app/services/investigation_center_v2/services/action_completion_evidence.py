from __future__ import annotations

from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from app.services.investigation_center_v2.contracts.action_completion import (
    ActionCompletionContractError,
    normalize_completion_evidence_submission,
    normalize_completion_validation,
    normalize_issue_resolution_assessment,
)
from app.services.investigation_center_v2.contracts.analysis import sha256_json
from app.services.investigation_center_v2.domain.action_completion import (
    ActionCompletionConflict,
    require_independent_validator,
    require_resolution_basis,
    validate_completion_submission,
    validation_state_for_decision,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.integrations.evidence_registry import (
    EvidenceRegistryAdapter,
    EvidenceRegistryUnavailable,
)
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.policies.evidence_policy import require_registry_lifecycle_linkable
from app.services.investigation_center_v2.repositories.analysis_repository import AnalysisRepository
from app.services.investigation_center_v2.repositories.action_completion_repository import ActionCompletionRepository
from app.services.investigation_center_v2.repositories.recommendation_actions_repository import RecommendationActionRepository
from app.services.investigation_center_v2.domain.recommendation_actions import validate_scope_binding


class ActionCompletionServiceValidationError(ValueError):
    """Invalid completion evidence, validation or resolution input/lineage."""


class ActionCompletionServiceConflict(RuntimeError):
    """Completion evidence, validation or resolution conflicts with current case/action state."""


class ActionCompletionEvidenceService:
    """Canonical Registry evidence, independent validation and separate issue-resolution lifecycle."""

    VERSION = "1.0.0"

    def __init__(self, db, *, repository=None, action_repository=None,
                 analysis_repository=None, registry_adapter=None):
        self.db = db
        self.repo = repository or ActionCompletionRepository(db)
        self.action_repo = action_repository or RecommendationActionRepository(db)
        self.analysis_repo = analysis_repository or AnalysisRepository(db)
        self.registry = registry_adapter or EvidenceRegistryAdapter()

    def _context(self, *, workspace_id: int, investigation_id: str,
                 actor_id: str, purpose: str, action: str, for_update: bool = False,
                 allow_closed: bool = False):
        access = require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action=action, purpose=purpose,
        )
        case = self.analysis_repo.get_case(workspace_id, investigation_id, for_update=for_update)
        if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
            raise ActionCompletionServiceConflict("Action completion evidence requires an authorized IIS case")
        if not allow_closed and str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED", "CANCELLED", "REOPENING_PENDING"}:
            raise ActionCompletionServiceConflict("The current case lifecycle does not permit action completion mutations")
        return case, self.analysis_repo.get_scope(case), access

    @staticmethod
    def _assert_scope(action: Mapping[str, Any], scope: Mapping[str, Any]) -> None:
        try:
            validate_scope_binding(action, scope)
        except Exception as exc:
            raise ActionCompletionServiceConflict(
                "Action completion operations must remain bound to the current approved scope version"
            ) from exc

    def _resolve_registry_links(self, *, workspace_id: int, investigation_id: str,
                                evidence_link_ids: list[str]) -> list[dict[str, Any]]:
        resolved: list[dict[str, Any]] = []
        for link_id in evidence_link_ids:
            link = self.repo.get_case_evidence_link(
                workspace_id=workspace_id, investigation_id=investigation_id,
                evidence_link_id=link_id,
            )
            try:
                identity = self.registry.get_identity(
                    workspace_id=workspace_id,
                    canonical_evidence_id=str(link["canonical_evidence_id"]),
                    expected_version=int(link["evidence_version"]),
                )
                require_registry_lifecycle_linkable(identity.lifecycle)
            except (KeyError, ValueError) as exc:
                raise ActionCompletionServiceValidationError(
                    "Completion evidence must resolve to the exact canonical Evidence Registry identity/version"
                ) from exc
            except EvidenceRegistryUnavailable:
                raise
            if (identity.canonical_evidence_id != str(link["canonical_evidence_id"])
                    or identity.evidence_version != int(link["evidence_version"])
                    or identity.evidence_hash.lower() != str(link["evidence_hash"]).lower()
                    or identity.evidence_type.upper() != str(link["evidence_type"]).upper()):
                raise ActionCompletionServiceValidationError(
                    "The Registry's current canonical ID, version, type or SHA-256 hash differs from the case evidence link"
                )
            resolved.append({
                "evidence_link_id": str(link["evidence_link_id"]),
                "canonical_evidence_id": identity.canonical_evidence_id,
                "evidence_version": identity.evidence_version,
                "evidence_type": identity.evidence_type,
                "evidence_hash": identity.evidence_hash.lower(),
                "registry_lifecycle": identity.lifecycle,
                "identity_snapshot": identity.snapshot(),
            })
        return resolved

    def _get_action(self, *, workspace_id: int, investigation_id: str,
                    action_id: str, for_update: bool = False) -> dict[str, Any]:
        return self.action_repo.get_action(
            workspace_id=workspace_id, investigation_id=investigation_id,
            action_id=action_id, for_update=for_update,
        )

    def submit_completion_evidence(self, *, workspace_id: int, investigation_id: str,
                                   action_id: str, payload: Mapping[str, Any],
                                   actor_id: str, purpose: str) -> dict[str, Any]:
        _case, scope, access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="SUBMIT_ACTION_EVIDENCE", for_update=True,
        )
        try:
            item = normalize_completion_evidence_submission(payload)
        except ActionCompletionContractError as exc:
            raise ActionCompletionServiceValidationError(str(exc)) from exc
        self.repo.lock_action(workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id)
        replay = self.repo.find_submission_by_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            idempotency_key=item["idempotency_key"],
        )
        if replay:
            replay_hash = sha256_json({
                "action_id": action_id,
                "action_version": int(replay["action_version"]),
                "evidence_link_ids": item["evidence_link_ids"],
                "submission_rationale": item["submission_rationale"],
            })
            if (replay["submission_payload_hash"] != replay_hash
                    or str(replay["submitted_by_user_id"]) != str(actor_id)
                    or str(replay["action_id"]) != action_id):
                raise ActionCompletionServiceConflict(
                    "Completion-evidence idempotency key was reused with different content, action or actor"
                )
            return self.repo.get_submission(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, submission_id=str(replay["submission_id"]),
            )

        action = self._get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                                  action_id=action_id, for_update=True)
        self._assert_scope(action, scope)
        action_plan = action.get("action_plan") or {}
        responsible_party = action_plan.get("responsible_party") or {}
        owner_type = str(responsible_party.get("party_type") or "").upper()
        owner_id = str(responsible_party.get("party_id") or "")
        owner_assignment_id = str(action_plan.get("owner_assignment_id") or "")
        if (owner_type != "INTERNAL_USER" or owner_id != str(actor_id)
                or not owner_assignment_id
                or owner_assignment_id != str(access.get("assignment_id") or "")):
            raise ActionCompletionServiceConflict(
                "Completion evidence can only be submitted by the designated internal action owner through the exact owner assignment"
            )
        request_payload = {
            "action_id": action_id,
            "action_version": int(action["current_version"]),
            "evidence_link_ids": item["evidence_link_ids"],
            "submission_rationale": item["submission_rationale"],
        }
        request_hash = sha256_json(request_payload)
        try:
            validate_completion_submission(action)
        except ActionCompletionConflict as exc:
            raise ActionCompletionServiceConflict(str(exc)) from exc
        resolved_links = self._resolve_registry_links(
            workspace_id=workspace_id, investigation_id=investigation_id,
            evidence_link_ids=item["evidence_link_ids"],
        )

        submission_id = f"iis-action-completion-submission:{uuid4()}"
        try:
            self.repo.create_submission(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, action_version=int(action["current_version"]),
                scope_version_id=str(action["scope_version_id"]),
                scope_version_number=int(action["scope_version_number"]),
                submission_id=submission_id, actor_id=actor_id,
                assignment_id=str(access["assignment_id"]),
                rationale=item["submission_rationale"], payload_hash=request_hash,
                idempotency_key=item["idempotency_key"], evidence_links=resolved_links,
            )
            self.repo.update_action_completion_state(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, validation_status="AWAITING_VALIDATION",
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="ACTION_STATUS_CHANGED", actor_id=str(actor_id),
                idempotency_key=f"action-completion-state:{submission_id}",
                payload={"action_id": action_id, "action_version": int(action["current_version"]),
                         "from_status": action["current_status"], "to_status": action["current_status"],
                         "completion_validation_status": "AWAITING_VALIDATION",
                         "issue_resolution_status": action["issue_resolution_status"],
                         "completion_submission_id": submission_id,
                         "request_hash": request_hash},
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="ACTION_COMPLETION_EVIDENCE_SUBMITTED", actor_id=str(actor_id),
                idempotency_key=item["idempotency_key"],
                payload={"action_id": action_id, "action_version": int(action["current_version"]),
                         "submission_id": submission_id,
                         "evidence_link_ids": item["evidence_link_ids"],
                         "canonical_evidence_count": len(resolved_links),
                         "to_validation_status": "AWAITING_VALIDATION",
                         "request_hash": request_hash},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_submission(
            workspace_id=workspace_id, investigation_id=investigation_id,
            action_id=action_id, submission_id=submission_id,
        )

    def validate_completion_evidence(self, *, workspace_id: int, investigation_id: str,
                                     action_id: str, payload: Mapping[str, Any],
                                     actor_id: str, purpose: str) -> dict[str, Any]:
        _case, scope, access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="VALIDATE_ACTION_COMPLETION", for_update=True,
        )
        try:
            item = normalize_completion_validation(payload)
        except ActionCompletionContractError as exc:
            raise ActionCompletionServiceValidationError(str(exc)) from exc
        self.repo.lock_action(workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id)
        submission = self.repo.get_submission(
            workspace_id=workspace_id, investigation_id=investigation_id,
            action_id=action_id, submission_id=item["submission_id"],
        )
        validation_status = validation_state_for_decision(item["decision"])
        replay = self.repo.find_validation_by_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            idempotency_key=item["idempotency_key"],
        )
        payload_hash = sha256_json({
            "action_id": action_id, "action_version": int(submission["action_version"]),
            "submission_id": item["submission_id"], "decision": item["decision"],
            "rationale": item["validation_rationale"], "validator": str(actor_id),
        })
        if replay:
            if (replay["validation_payload_hash"] != payload_hash
                    or str(replay["validator_user_id"]) != str(actor_id)
                    or str(replay["submission_id"]) != item["submission_id"]
                    or str(replay["action_id"]) != action_id):
                raise ActionCompletionServiceConflict("Validation idempotency key was reused with different content or actor")
            return replay

        action = self._get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                                  action_id=action_id, for_update=True)
        self._assert_scope(action, scope)
        if int(submission["action_version"]) != int(action["current_version"]):
            raise ActionCompletionServiceConflict("Completion submission references a superseded action-plan version")
        existing_validation = self.repo.get_submission_validation(
            workspace_id=workspace_id, investigation_id=investigation_id,
            submission_id=item["submission_id"],
        )
        if existing_validation:
            if (str(existing_validation["validator_user_id"]) == str(actor_id)
                    and str(existing_validation["decision"]) == item["decision"]
                    and str(existing_validation["validation_rationale"]) == item["validation_rationale"]):
                return existing_validation
            raise ActionCompletionServiceConflict("This completion-evidence submission already has an immutable validation decision")
        if str(action["completion_validation_status"]).upper() != "AWAITING_VALIDATION":
            raise ActionCompletionServiceConflict("The action is not awaiting independent completion validation")
        if not submission.get("evidence"):
            raise ActionCompletionServiceConflict("A completion submission must contain canonical Registry evidence")

        owner = (action.get("action_plan") or {}).get("responsible_party") or {}
        owner_id = owner.get("party_id") if str(owner.get("party_type") or "").upper() == "INTERNAL_USER" else None
        try:
            require_independent_validator(
                validator_id=actor_id,
                case_initiator_id=str(_case.get("initiated_by_user_id") or ""),
                action_creator_id=str(action.get("created_by_user_id") or ""),
                action_owner_id=str(owner_id) if owner_id else None,
                evidence_submitter_id=str(submission["submitted_by_user_id"]),
            )
        except ActionCompletionConflict as exc:
            raise ActionCompletionServiceConflict(str(exc)) from exc
        # Re-resolve every canonical record at validation time; stale, withdrawn,
        # or mutated Registry identities cannot be validated from an old IIS snapshot.
        self._resolve_registry_links(
            workspace_id=workspace_id, investigation_id=investigation_id,
            evidence_link_ids=[str(entry["evidence_link_id"]) for entry in submission["evidence"]],
        )
        validation_id = f"iis-action-completion-validation:{uuid4()}"
        try:
            self.repo.insert_validation(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, submission_id=item["submission_id"],
                validation_id=validation_id, actor_id=actor_id,
                assignment_id=str(access["assignment_id"]), decision=item["decision"],
                rationale=item["validation_rationale"], payload_hash=payload_hash,
                idempotency_key=item["idempotency_key"],
            )
            self.repo.update_action_completion_state(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, validation_status=validation_status,
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="ACTION_STATUS_CHANGED", actor_id=str(actor_id),
                idempotency_key=f"action-completion-validation-state:{validation_id}",
                payload={"action_id": action_id, "action_version": int(action["current_version"]),
                         "from_status": action["current_status"], "to_status": action["current_status"],
                         "completion_validation_status": validation_status,
                         "issue_resolution_status": action["issue_resolution_status"],
                         "validation_id": validation_id, "request_hash": payload_hash},
            )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="ACTION_COMPLETION_VALIDATED", actor_id=str(actor_id),
                idempotency_key=item["idempotency_key"],
                payload={"action_id": action_id, "action_version": int(action["current_version"]),
                         "submission_id": item["submission_id"], "validation_id": validation_id,
                         "decision": item["decision"], "completion_validation_status": validation_status,
                         "issue_resolution_status_unchanged": action["issue_resolution_status"],
                         "request_hash": payload_hash},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_submission_validation(
            workspace_id=workspace_id, investigation_id=investigation_id,
            submission_id=item["submission_id"],
        ) or {"validation_id": validation_id, "decision": item["decision"], "completion_validation_status": validation_status}

    def assess_issue_resolution(self, *, workspace_id: int, investigation_id: str,
                                action_id: str, payload: Mapping[str, Any],
                                actor_id: str, purpose: str) -> dict[str, Any]:
        _case, scope, access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="ASSESS_ISSUE_RESOLUTION", for_update=True,
        )
        try:
            item = normalize_issue_resolution_assessment(payload)
        except ActionCompletionContractError as exc:
            raise ActionCompletionServiceValidationError(str(exc)) from exc
        self.repo.lock_action(workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id)
        replay = self.repo.find_resolution_by_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            idempotency_key=item["idempotency_key"],
        )
        if replay:
            replay_hash = sha256_json({
                "action_id": action_id, "action_version": int(replay["action_version"]),
                "resolution_status": item["resolution_status"],
                "rationale": item["resolution_rationale"], "assessor": str(actor_id),
            })
            if (replay["assessment_payload_hash"] != replay_hash
                    or str(replay["assessed_by_user_id"]) != str(actor_id)
                    or str(replay["action_id"]) != action_id
                    or str(replay["resolution_status"]) != item["resolution_status"]):
                raise ActionCompletionServiceConflict("Resolution idempotency key was reused with different content or actor")
            return replay

        action = self._get_action(workspace_id=workspace_id, investigation_id=investigation_id,
                                  action_id=action_id, for_update=True)
        self._assert_scope(action, scope)
        try:
            require_resolution_basis(
                resolution_status=item["resolution_status"],
                completion_validation_status=action["completion_validation_status"],
                current_action_status=action["current_status"],
            )
        except ActionCompletionConflict as exc:
            raise ActionCompletionServiceConflict(str(exc)) from exc
        owner = (action.get("action_plan") or {}).get("responsible_party") or {}
        owner_id = owner.get("party_id") if str(owner.get("party_type") or "").upper() == "INTERNAL_USER" else None
        if str(actor_id) in {str(value) for value in (
            _case.get("initiated_by_user_id"), action.get("created_by_user_id"), owner_id
        ) if value is not None and str(value).strip()}:
            raise ActionCompletionServiceConflict(
                "Issue resolution assessor must be independent of the case initiator, action creator and internal responsible owner"
            )

        payload_hash = sha256_json({
            "action_id": action_id, "action_version": int(action["current_version"]),
            "resolution_status": item["resolution_status"],
            "rationale": item["resolution_rationale"], "assessor": str(actor_id),
        })
        latest = self.repo.get_latest_resolution(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
        )
        assessment_version = int(latest["assessment_version"]) + 1 if latest else 1
        validation_id = None
        if item["resolution_status"] == "RESOLVED":
            # The resolution assessment must point at the exact accepted validation
            # that currently establishes completion for this action version.
            latest_valid = self.db.execute(
                text("""
                    SELECT v.validation_id
                    FROM ttl_iis_action_completion_validations_v2 v
                    JOIN ttl_iis_action_completion_submissions_v2 s
                      ON s.workspace_id=v.workspace_id AND s.investigation_id=v.investigation_id
                     AND s.submission_id=v.submission_id
                    WHERE v.workspace_id=:w AND v.investigation_id=:i AND v.action_id=:action
                      AND v.decision='ACCEPT' AND s.action_version=:version
                    ORDER BY v.validated_at DESC LIMIT 1
                """), {"w": workspace_id, "i": investigation_id,
                        "action": action_id, "version": int(action["current_version"])}
            ).mappings().first()
            if latest_valid is None:
                raise ActionCompletionServiceConflict("RESOLVED requires an exact ACCEPT validation for the current action-plan version")
            validation_id = str(latest_valid["validation_id"])
        assessment_id = f"iis-action-resolution:{uuid4()}"
        try:
            self.repo.insert_resolution_assessment(
                workspace_id=workspace_id, investigation_id=investigation_id,
                action_id=action_id, action_version=int(action["current_version"]),
                assessment_version=assessment_version,
                supersedes_version=int(latest["assessment_version"]) if latest else None,
                validation_id=validation_id, assessment_id=assessment_id,
                actor_id=actor_id, assignment_id=str(access["assignment_id"]),
                status=item["resolution_status"], rationale=item["resolution_rationale"],
                payload_hash=payload_hash, idempotency_key=item["idempotency_key"],
            )
            previous_resolution = str(action.get("issue_resolution_status") or "NOT_ASSESSED").upper()
            if previous_resolution != item["resolution_status"]:
                self.repo.update_action_completion_state(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    action_id=action_id, resolution_status=item["resolution_status"],
                )
                append_event(
                    self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                    aggregate_type="CASE", aggregate_id=investigation_id,
                    event_type="ACTION_STATUS_CHANGED", actor_id=str(actor_id),
                    idempotency_key=f"action-resolution-state:{assessment_id}",
                    payload={"action_id": action_id, "action_version": int(action["current_version"]),
                             "from_status": action["current_status"], "to_status": action["current_status"],
                             "completion_validation_status": action["completion_validation_status"],
                             "issue_resolution_status": item["resolution_status"],
                             "resolution_assessment_id": assessment_id, "request_hash": payload_hash},
                )
            append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="ACTION_ISSUE_RESOLUTION_ASSESSED", actor_id=str(actor_id),
                idempotency_key=item["idempotency_key"],
                payload={"action_id": action_id, "action_version": int(action["current_version"]),
                         "assessment_id": assessment_id, "assessment_version": assessment_version,
                         "resolution_status": item["resolution_status"],
                         "validation_id": validation_id, "request_hash": payload_hash},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_latest_resolution(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
        ) or {"resolution_assessment_id": assessment_id, "resolution_status": item["resolution_status"]}

    def get_completion_history(self, *, workspace_id: int, investigation_id: str,
                               action_id: str, actor_id: str, purpose: str) -> dict[str, Any]:
        self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="READ", for_update=False, allow_closed=True,
        )
        self._get_action(workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id)
        return self.repo.list_completion_history(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
        )


__all__ = [
    "ActionCompletionServiceValidationError", "ActionCompletionServiceConflict",
    "ActionCompletionEvidenceService",
]
