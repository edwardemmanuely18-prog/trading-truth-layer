from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.investigation_center_v2.services import recommendations_actions as module
from app.services.investigation_center_v2.services.recommendations_actions import (
    RecommendationActionService,
    RecommendationActionServiceConflict,
    RecommendationActionServiceValidationError,
)


W = 41
I = "iis-case-001"
SCOPE = {"scope_version_id": "scope-v3", "scope_version_number": 3}
PURPOSE = "corrective action governance"


def action_plan():
    return {
        "action_rationale": "The accepted finding requires a controlled corrective response.",
        "required_outcome": "Restore complete and independently traceable control coverage.",
        "responsible_party": {"party_type": "EXTERNAL_PARTY", "party_id": "provider-7", "display_name": "Responsible Provider"},
        "owner_assignment_id": None,
        "due_at": "2026-12-15T17:00:00+03:00",
        "dependency_action_ids": [],
        "acceptance_criteria": ["All required records are reconciled"],
        "milestones": [
            {"milestone_code": "ASSESS", "title": "Complete root cause assessment", "description": "Document and approve the principal contributing causes.", "due_at": "2026-11-20T12:00:00Z", "acceptance_criteria": ["Assessment is approved"], "dependencies": []},
        ],
    }


def recommendation_payload(rec_id="recommendation-001", **overrides):
    value = {
        "recommendation_id": rec_id, "recommendation_version": 1, "supersedes_version": None,
        "investigation_id": I, "scope_version_id": SCOPE["scope_version_id"],
        "scope_version_number": SCOPE["scope_version_number"], "recommendation_type": "CONTROL_REMEDIATION",
        "title": "Restore complete control evidence coverage",
        "rationale": "The approved finding identifies a material evidence and control coverage deficiency.",
        "expected_outcome": "The approved control operates with complete traceable records.", "priority": "HIGH",
        "finding_reference": {"finding_id": "finding-001", "finding_version": 2},
        "workplan_reference": None, "objective_text": None, "action_plan": action_plan(),
        "idempotency_key": f"recommend-create-{rec_id}",
    }
    value.update(overrides)
    return value


def response_payload(key="management-response-001", decision="ACCEPT", **overrides):
    value = {
        "decision": decision,
        "response_rationale": "Management accepts the recommendation and commits to the defined corrective outcome.",
        "responding_party": {"party_type": "INTERNAL_USER", "party_id": "manager-1", "display_name": "Case Manager"},
        "authorization_reference": "MANAGEMENT-DECISION-2026-001",
        "modified_action_plan": action_plan() if decision == "MODIFY" else None,
        "deferred_until": "2026-12-01T00:00:00Z" if decision == "DEFER" else None,
        "referred_to": "Independent Legal Function" if decision == "REFER" else None,
        "idempotency_key": key,
    }
    value.update(overrides)
    return value


class FakeDB:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0
        self.events = []

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class FakeAnalysisRepository:
    def __init__(self):
        self.scope = dict(SCOPE)
        self.case = {"authority_status": "AUTHORIZED", "status": "ANALYSIS", "initiated_by_user_id": "initiator-1"}

    def get_case(self, workspace_id, investigation_id, for_update=False):
        return dict(self.case)

    def get_scope(self, case):
        return dict(self.scope)


class FakeActionRepository:
    def __init__(self, db):
        self.db = db
        self.recommendations = {}
        self.responses = {}
        self.actions = {}
        self.findings = {("finding-001", 2): {
            "finding_id": "finding-001", "finding_version": 2, "workflow_status": "APPROVED",
            "scope_version_id": SCOPE["scope_version_id"], "scope_version_number": SCOPE["scope_version_number"],
        }}
        self.workplans = {("workplan-1", 4): {
            "workplan_id": "workplan-1", "version_number": 4, "status": "APPROVED",
            "scope_version_id": SCOPE["scope_version_id"],
            "workplan_payload_json": {"objectives": ["Establish independent source reconciliation controls"]},
        }}
        self.lock_calls = 0
        self.owner_validation_calls = 0

    def lock_case(self, **kwargs):
        self.lock_calls += 1

    def get_finding_version(self, *, finding_id, finding_version, **kwargs):
        try:
            return deepcopy(self.findings[(finding_id, finding_version)])
        except KeyError:
            raise KeyError("finding version missing")

    def get_workplan(self, *, workplan_id, workplan_version, **kwargs):
        try:
            return deepcopy(self.workplans[(workplan_id, workplan_version)])
        except KeyError:
            raise KeyError("workplan missing")

    def validate_owner_assignment(self, **kwargs):
        self.owner_validation_calls += 1
        return {"assignment_id": kwargs["assignment_id"], "principal_id": kwargs["principal_id"]}

    def validate_action_dependencies(self, *, dependency_ids, action_id=None, **kwargs):
        if action_id and action_id in dependency_ids:
            raise ValueError("An action cannot depend on itself")
        missing = set(dependency_ids) - set(self.actions)
        if missing:
            raise ValueError("Missing action dependency")

    def find_recommendation_idempotency(self, *, idempotency_key, **kwargs):
        for rec_id, data in self.recommendations.items():
            for version in data["versions"].values():
                if version["idempotency_key"] == idempotency_key:
                    return {"recommendation_id": rec_id, "version_number": version["recommendation_version"],
                            "payload_hash": version["payload_hash"]}
        return None

    def insert_recommendation(self, *, item, payload_hash, actor_id, **kwargs):
        rec_id = item["recommendation_id"]
        if rec_id in self.recommendations:
            raise RuntimeError("duplicate recommendation")
        version = deepcopy(dict(item))
        version["payload_hash"] = payload_hash
        version["created_by_user_id"] = actor_id
        self.recommendations[rec_id] = {
            "current_version": 1, "current_status": "DRAFT", "created_by_user_id": actor_id,
            "versions": {1: version},
        }

    def insert_recommendation_version(self, *, item, payload_hash, actor_id, **kwargs):
        rec = self.recommendations[item["recommendation_id"]]
        version = deepcopy(dict(item))
        version["payload_hash"] = payload_hash
        version["created_by_user_id"] = actor_id
        rec["versions"][item["recommendation_version"]] = version

    def update_recommendation_anchor(self, *, recommendation_id, current_version, current_status, **kwargs):
        rec = self.recommendations[recommendation_id]
        rec["current_version"] = current_version
        rec["current_status"] = current_status

    def get_recommendation(self, *, recommendation_id, **kwargs):
        rec = self.recommendations[recommendation_id]
        version = deepcopy(rec["versions"][rec["current_version"]])
        # Mirror the flattened SQL row returned by RecommendationActionRepository.get_recommendation.
        finding_reference = version.pop("finding_reference", None)
        workplan_reference = version.pop("workplan_reference", None)
        version["finding_id"] = finding_reference.get("finding_id") if finding_reference else None
        version["finding_version"] = finding_reference.get("finding_version") if finding_reference else None
        version["workplan_id"] = workplan_reference.get("workplan_id") if workplan_reference else None
        version["workplan_version"] = workplan_reference.get("workplan_version") if workplan_reference else None
        version.update({"recommendation_id": recommendation_id, "current_version": rec["current_version"],
                        "current_status": rec["current_status"], "scope_version_id": version["scope_version_id"],
                        "scope_version_number": version["scope_version_number"]})
        return version

    def get_management_response(self, *, recommendation_id, recommendation_version, **kwargs):
        try:
            return deepcopy(self.responses[(recommendation_id, recommendation_version)])
        except KeyError:
            raise KeyError("response missing")

    def find_management_response_idempotency(self, *, idempotency_key, **kwargs):
        for (rec_id, version), value in self.responses.items():
            if value["idempotency_key"] == idempotency_key:
                return {"response_id": value["response_id"], "recommendation_id": rec_id,
                        "recommendation_version": version, "decision": value["decision"],
                        "payload_hash": value["payload_hash"], "responded_by_user_id": value["responded_by_user_id"]}
        return None

    def find_event_idempotency(self, *, idempotency_key, **kwargs):
        for event in self.db.events:
            if event["idempotency_key"] == idempotency_key:
                return deepcopy(event)
        return None

    def insert_management_response(self, *, recommendation_id, recommendation_version, response_id,
                                   actor_id, item, payload_hash, assignment_id, **kwargs):
        value = deepcopy(dict(item))
        value.update({"response_id": response_id, "payload_hash": payload_hash,
                      "responded_by_user_id": actor_id, "responding_assignment_id": assignment_id})
        self.responses[(recommendation_id, recommendation_version)] = value

    def create_action(self, *, action_id, recommendation_id, recommendation_version, response_id,
                      actor_id, status, plan, plan_hash, **kwargs):
        self.actions[action_id] = {
            "action_id": action_id, "recommendation_id": recommendation_id,
            "recommendation_version": recommendation_version, "response_id": response_id,
            "current_version": 1, "current_status": status,
            "completion_validation_status": "NOT_STARTED", "issue_resolution_status": "NOT_ASSESSED",
            "created_by_user_id": actor_id, "scope_version_id": SCOPE["scope_version_id"],
            "scope_version_number": SCOPE["scope_version_number"], "action_plan": deepcopy(dict(plan)),
            "plan_hash": plan_hash,
        }

    def get_action(self, *, action_id, **kwargs):
        return deepcopy(self.actions[action_id])

    def find_action_by_response(self, *, recommendation_id, recommendation_version, **kwargs):
        for action in self.actions.values():
            if action["recommendation_id"] == recommendation_id and action["recommendation_version"] == recommendation_version:
                return {"action_id": action["action_id"], "current_status": action["current_status"],
                        "current_version": action["current_version"]}
        return None

    def update_action_state(self, *, action_id, current_version, current_status=None,
                            completion_validation_status=None, **kwargs):
        action = self.actions[action_id]
        action["current_version"] = current_version
        if current_status is not None:
            action["current_status"] = current_status
        if completion_validation_status is not None:
            action["completion_validation_status"] = completion_validation_status

    def insert_action_version(self, *, action_id, version, plan, plan_hash, **kwargs):
        action = self.actions[action_id]
        action["current_version"] = version
        action["action_plan"] = deepcopy(dict(plan))
        action["plan_hash"] = plan_hash

    def get_action_milestone_projection(self, *, action_id, **kwargs):
        for event in reversed(self.db.events):
            payload = event.get("payload_json") or {}
            if payload.get("action_id") == action_id and isinstance(payload.get("milestone_projection"), list):
                return deepcopy(payload["milestone_projection"])
        return None

    def list_recommendations(self, **kwargs):
        return [self.get_recommendation(recommendation_id=key) for key in self.recommendations]

    def list_actions(self, **kwargs):
        return [deepcopy(item) for item in self.actions.values()]


def make_service(monkeypatch, role="CASE_LEAD"):
    db = FakeDB()
    repo = FakeActionRepository(db)
    analysis = FakeAnalysisRepository()
    monkeypatch.setattr(module, "require_case_access", lambda *args, **kwargs: {
        "assignment_id": "assignment-1", "role": role, "action": kwargs.get("action"),
    })

    def append_event(_db, *, event_type, actor_id, idempotency_key, payload, **kwargs):
        _db.events.append({"event_id": f"event-{len(_db.events)+1}", "event_type": event_type,
                           "actor_id": actor_id, "idempotency_key": idempotency_key,
                           "payload_json": deepcopy(dict(payload))})
        return {"event_id": _db.events[-1]["event_id"]}

    monkeypatch.setattr(module, "append_event", append_event)
    return RecommendationActionService(db, repository=repo, analysis_repository=analysis), db, repo, analysis


def create_and_submit(service, rec_id="recommendation-001"):
    created = service.create_recommendation(
        workspace_id=W, investigation_id=I, payload=recommendation_payload(rec_id),
        actor_id="case-lead-1", purpose=PURPOSE,
    )
    submitted = service.submit_recommendation(
        workspace_id=W, investigation_id=I, recommendation_id=rec_id,
        actor_id="case-lead-1", purpose=PURPOSE, idempotency_key=f"submit-{rec_id}-001",
    )
    return created, submitted


def test_service_creates_finding_linked_recommendation_without_workplan(monkeypatch):
    service, db, repo, _ = make_service(monkeypatch)
    created, _ = create_and_submit(service)
    assert created["current_status"] == "DRAFT"
    assert created["finding_id"] == "finding-001"
    assert created["finding_version"] == 2
    assert created["workplan_id"] is None
    assert created["workplan_version"] is None
    assert len(repo.recommendations) == 1
    assert db.commits == 2


def test_service_allows_exact_approved_workplan_objective_without_finding(monkeypatch):
    service, _, repo, _ = make_service(monkeypatch)
    payload = recommendation_payload(
        "recommendation-workplan-only", finding_reference=None,
        workplan_reference={"workplan_id": "workplan-1", "workplan_version": 4},
        objective_text="Establish independent source reconciliation controls",
        idempotency_key="workplan-only-key-001",
    )
    created = service.create_recommendation(workspace_id=W, investigation_id=I, payload=payload,
                                            actor_id="case-lead-1", purpose=PURPOSE)
    assert created["workplan_id"] == "workplan-1"
    assert len(repo.recommendations) == 1


def test_service_rejects_unapproved_finding(monkeypatch):
    service, _, repo, _ = make_service(monkeypatch)
    repo.findings[("finding-001", 2)]["workflow_status"] = "UNDER_REVIEW"
    with pytest.raises(RecommendationActionServiceConflict, match="not approved"):
        service.create_recommendation(workspace_id=W, investigation_id=I,
                                      payload=recommendation_payload(), actor_id="case-lead-1", purpose=PURPOSE)


def test_service_rejects_workplan_objective_not_exactly_present(monkeypatch):
    service, _, _, _ = make_service(monkeypatch)
    payload = recommendation_payload(
        "recommendation-workplan-only", finding_reference=None,
        workplan_reference={"workplan_id": "workplan-1", "workplan_version": 4},
        objective_text="Similar but not the exact approved objective",
        idempotency_key="workplan-only-key-002",
    )
    with pytest.raises(RecommendationActionServiceValidationError, match="exactly match"):
        service.create_recommendation(workspace_id=W, investigation_id=I, payload=payload,
                                      actor_id="case-lead-1", purpose=PURPOSE)


def test_recommendation_creation_idempotency_replays_after_create(monkeypatch):
    service, db, repo, _ = make_service(monkeypatch)
    payload = recommendation_payload()
    first = service.create_recommendation(workspace_id=W, investigation_id=I, payload=payload,
                                          actor_id="case-lead-1", purpose=PURPOSE)
    replay = service.create_recommendation(workspace_id=W, investigation_id=I, payload=payload,
                                           actor_id="case-lead-1", purpose=PURPOSE)
    assert first["recommendation_id"] == replay["recommendation_id"]
    assert len(repo.recommendations) == 1
    assert len(db.events) == 1


def test_recommendation_idempotency_key_cannot_be_reused_for_other_content(monkeypatch):
    service, _, _, _ = make_service(monkeypatch)
    payload = recommendation_payload()
    service.create_recommendation(workspace_id=W, investigation_id=I, payload=payload,
                                   actor_id="case-lead-1", purpose=PURPOSE)
    changed = recommendation_payload(title="A different corrective recommendation")
    with pytest.raises(RecommendationActionServiceConflict, match="reused with different content"):
        service.create_recommendation(workspace_id=W, investigation_id=I, payload=changed,
                                      actor_id="case-lead-1", purpose=PURPOSE)


def test_submit_recommendation_is_idempotent_after_status_changes(monkeypatch):
    service, db, _, _ = make_service(monkeypatch)
    create_and_submit(service)
    replay = service.submit_recommendation(workspace_id=W, investigation_id=I,
                                            recommendation_id="recommendation-001", actor_id="case-lead-1",
                                            purpose=PURPOSE, idempotency_key="submit-recommendation-001-001")
    assert replay["current_status"] == "SUBMITTED"
    assert sum(event["event_type"] == "RECOMMENDATION_SUBMITTED" for event in db.events) == 1


def test_submission_key_cannot_be_replayed_by_another_actor(monkeypatch):
    service, _, _, _ = make_service(monkeypatch)
    create_and_submit(service)
    with pytest.raises(RecommendationActionServiceConflict, match="already bound"):
        service.submit_recommendation(workspace_id=W, investigation_id=I,
                                      recommendation_id="recommendation-001", actor_id="another-user",
                                      purpose=PURPOSE, idempotency_key="submit-recommendation-001-001")


def test_management_response_requires_case_manager_assignment(monkeypatch):
    service, _, _, _ = make_service(monkeypatch, role="CASE_LEAD")
    create_and_submit(service)
    with pytest.raises(RecommendationActionServiceConflict, match="CASE_MANAGER"):
        service.record_management_response(workspace_id=W, investigation_id=I,
                                           recommendation_id="recommendation-001", payload=response_payload(),
                                           actor_id="manager-1", purpose=PURPOSE)


def test_management_response_creates_outstanding_action_and_event(monkeypatch):
    service, db, repo, _ = make_service(monkeypatch, role="CASE_MANAGER")
    create_and_submit(service)
    action = service.record_management_response(workspace_id=W, investigation_id=I,
                                                recommendation_id="recommendation-001", payload=response_payload(),
                                                actor_id="manager-1", purpose=PURPOSE)
    assert action["current_status"] == "OUTSTANDING"
    assert action["completion_validation_status"] == "NOT_STARTED"
    assert action["issue_resolution_status"] == "NOT_ASSESSED"
    assert len(repo.responses) == 1
    assert sum(event["event_type"] == "ACTION_CREATED" for event in db.events) == 1


def test_management_response_idempotency_replays_after_recommendation_becomes_responded(monkeypatch):
    service, db, repo, _ = make_service(monkeypatch, role="CASE_MANAGER")
    create_and_submit(service)
    payload = response_payload()
    first = service.record_management_response(workspace_id=W, investigation_id=I,
                                               recommendation_id="recommendation-001", payload=payload,
                                               actor_id="manager-1", purpose=PURPOSE)
    replay = service.record_management_response(workspace_id=W, investigation_id=I,
                                                recommendation_id="recommendation-001", payload=payload,
                                                actor_id="manager-1", purpose=PURPOSE)
    assert first["action_id"] == replay["action_id"]
    assert len(repo.actions) == 1
    assert sum(event["event_type"] == "MANAGEMENT_RESPONSE_RECORDED" for event in db.events) == 1


@pytest.mark.parametrize(("decision", "expected"), [
    ("REJECT", "REJECTED"), ("DEFER", "DEFERRED"), ("REFER", "REFERRED"),
])
def test_management_dispositions_create_explicit_non_outstanding_states(monkeypatch, decision, expected):
    service, _, _, _ = make_service(monkeypatch, role="CASE_MANAGER")
    rec_id = f"recommendation-{decision.lower()}"
    create_and_submit(service, rec_id)
    action = service.record_management_response(workspace_id=W, investigation_id=I,
                                                recommendation_id=rec_id,
                                                payload=response_payload(key=f"response-{decision.lower()}-001", decision=decision),
                                                actor_id="manager-1", purpose=PURPOSE)
    assert action["current_status"] == expected


def test_action_completion_is_owner_reported_and_not_issue_resolution(monkeypatch):
    service, _, _, _ = make_service(monkeypatch, role="CASE_MANAGER")
    create_and_submit(service)
    action = service.record_management_response(workspace_id=W, investigation_id=I,
                                                recommendation_id="recommendation-001", payload=response_payload(),
                                                actor_id="manager-1", purpose=PURPOSE)
    updated = service.record_action_update(workspace_id=W, investigation_id=I, action_id=action["action_id"],
                                           payload={"target_status": "COMPLETED",
                                                    "progress_note": "The responsible party reports completion of the approved action.",
                                                    "completion_assertion": "The responsible party asserts that all acceptance criteria are met; validation is pending.",
                                                    "idempotency_key": "action-completion-0001"},
                                           actor_id="case-lead-1", purpose=PURPOSE)
    assert updated["current_status"] == "COMPLETED"
    assert updated["completion_validation_status"] == "EVIDENCE_PENDING"
    assert updated["issue_resolution_status"] == "NOT_ASSESSED"


def test_action_milestone_projection_is_visible_on_read(monkeypatch):
    service, _, _, _ = make_service(monkeypatch, role="CASE_MANAGER")
    create_and_submit(service)
    action = service.record_management_response(workspace_id=W, investigation_id=I,
                                                recommendation_id="recommendation-001", payload=response_payload(),
                                                actor_id="manager-1", purpose=PURPOSE)
    updated = service.record_action_update(workspace_id=W, investigation_id=I, action_id=action["action_id"],
                                           payload={"target_status": "IN_PROGRESS",
                                                    "progress_note": "The first implementation activity is underway.",
                                                    "milestone_updates": [{"milestone_code": "ASSESS", "status": "IN_PROGRESS",
                                                                           "progress_note": "The assessment activity has started."}],
                                                    "idempotency_key": "action-milestone-0001"},
                                           actor_id="case-lead-1", purpose=PURPOSE)
    assert updated["action_plan"]["milestones"][0]["status"] == "IN_PROGRESS"


def test_action_update_idempotency_replays_after_state_changes(monkeypatch):
    service, db, _, _ = make_service(monkeypatch, role="CASE_MANAGER")
    create_and_submit(service)
    action = service.record_management_response(workspace_id=W, investigation_id=I,
                                                recommendation_id="recommendation-001", payload=response_payload(),
                                                actor_id="manager-1", purpose=PURPOSE)
    payload = {"target_status": "IN_PROGRESS", "progress_note": "Implementation has started under the approved plan.",
               "idempotency_key": "action-update-replay-001"}
    service.record_action_update(workspace_id=W, investigation_id=I, action_id=action["action_id"], payload=payload,
                                 actor_id="case-lead-1", purpose=PURPOSE)
    replay = service.record_action_update(workspace_id=W, investigation_id=I, action_id=action["action_id"], payload=payload,
                                          actor_id="case-lead-1", purpose=PURPOSE)
    assert replay["current_status"] == "IN_PROGRESS"
    assert sum(event["event_type"] == "ACTION_STATUS_CHANGED" for event in db.events) == 1


def test_action_update_rejects_idempotency_key_reuse_with_different_payload(monkeypatch):
    service, _, _, _ = make_service(monkeypatch, role="CASE_MANAGER")
    create_and_submit(service)
    action = service.record_management_response(workspace_id=W, investigation_id=I,
                                                recommendation_id="recommendation-001", payload=response_payload(),
                                                actor_id="manager-1", purpose=PURPOSE)
    payload = {"target_status": "IN_PROGRESS", "progress_note": "Implementation has started under the approved plan.",
               "idempotency_key": "action-update-replay-002"}
    service.record_action_update(workspace_id=W, investigation_id=I, action_id=action["action_id"], payload=payload,
                                 actor_id="case-lead-1", purpose=PURPOSE)
    changed = {**payload, "progress_note": "A different request attempted to reuse this identifier."}
    with pytest.raises(RecommendationActionServiceConflict, match="different content or actor"):
        service.record_action_update(workspace_id=W, investigation_id=I, action_id=action["action_id"], payload=changed,
                                     actor_id="case-lead-1", purpose=PURPOSE)


def test_action_update_rejects_mutation_after_scope_version_changes(monkeypatch):
    service, _, _, analysis = make_service(monkeypatch, role="CASE_MANAGER")
    create_and_submit(service)
    action = service.record_management_response(workspace_id=W, investigation_id=I,
                                                recommendation_id="recommendation-001", payload=response_payload(),
                                                actor_id="manager-1", purpose=PURPOSE)
    analysis.scope = {"scope_version_id": "scope-v4", "scope_version_number": 4}
    with pytest.raises(RecommendationActionServiceConflict, match="older approved scope"):
        service.record_action_update(workspace_id=W, investigation_id=I, action_id=action["action_id"],
                                     payload={"target_status": "IN_PROGRESS", "progress_note": "The action will now be mutated.",
                                              "idempotency_key": "action-scope-change-001"},
                                     actor_id="case-lead-1", purpose=PURPOSE)


def test_recommendation_revision_replays_idempotently_after_version_advances(monkeypatch):
    service, _, repo, _ = make_service(monkeypatch)
    service.create_recommendation(workspace_id=W, investigation_id=I, payload=recommendation_payload(),
                                  actor_id="case-lead-1", purpose=PURPOSE)
    revised_payload = recommendation_payload(
        recommendation_version=2, supersedes_version=1, title="Restore evidence and control coverage in revised scope",
        idempotency_key="recommendation-revision-0001",
    )
    first = service.revise_recommendation(workspace_id=W, investigation_id=I,
                                          recommendation_id="recommendation-001", payload=revised_payload,
                                          actor_id="case-lead-1", purpose=PURPOSE)
    replay = service.revise_recommendation(workspace_id=W, investigation_id=I,
                                           recommendation_id="recommendation-001", payload=revised_payload,
                                           actor_id="case-lead-1", purpose=PURPOSE)
    assert first["current_version"] == 2
    assert replay["current_version"] == 2
    assert len(repo.recommendations["recommendation-001"]["versions"]) == 2


def test_action_plan_revision_preserves_prior_version_and_advances_one(monkeypatch):
    service, _, repo, _ = make_service(monkeypatch, role="CASE_MANAGER")
    create_and_submit(service)
    action = service.record_management_response(workspace_id=W, investigation_id=I,
                                                recommendation_id="recommendation-001", payload=response_payload(),
                                                actor_id="manager-1", purpose=PURPOSE)
    revised_plan = action_plan()
    revised_plan["required_outcome"] = "Restore complete source lineage and independently validated operating effectiveness."
    result = service.revise_action_plan(
        workspace_id=W, investigation_id=I, action_id=action["action_id"], actor_id="case-lead-1", purpose=PURPOSE,
        payload={"revision_rationale": "The acceptance outcome is more explicit after stakeholder clarification.",
                 "action_plan": revised_plan, "idempotency_key": "action-plan-revision-0001"},
    )
    assert result["current_version"] == 2
    assert result["action_plan"]["required_outcome"].startswith("Restore complete source lineage")
    assert repo.actions[action["action_id"]]["current_status"] == "OUTSTANDING"
