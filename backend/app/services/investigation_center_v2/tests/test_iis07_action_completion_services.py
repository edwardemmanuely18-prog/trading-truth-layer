from __future__ import annotations

from types import SimpleNamespace

from app.services.investigation_center_v2.contracts.analysis import sha256_json
from app.services.investigation_center_v2.services.action_completion_evidence import ActionCompletionEvidenceService


class _Repo:
    def __init__(self):
        self.calls = []
        self.submission_replay = None
        self.validation_replay = None
        self.resolution_replay = None
        self.submission = None

    def lock_action(self, **kwargs):
        self.calls.append(("lock", kwargs))

    def find_submission_by_idempotency(self, **kwargs):
        self.calls.append(("find_submission_replay", kwargs))
        return self.submission_replay

    def get_submission(self, **kwargs):
        self.calls.append(("get_submission", kwargs))
        return self.submission or {"submission_id": kwargs["submission_id"], "action_version": 1, "evidence": []}

    def find_validation_by_idempotency(self, **kwargs):
        self.calls.append(("find_validation_replay", kwargs))
        return self.validation_replay

    def find_resolution_by_idempotency(self, **kwargs):
        self.calls.append(("find_resolution_replay", kwargs))
        return self.resolution_replay


class _ActionRepo:
    def __init__(self):
        self.calls = []

    def get_action(self, **kwargs):
        self.calls.append(kwargs)
        raise AssertionError("A replay must not re-evaluate the current mutable action state")


class _AnalysisRepo:
    pass


class _DB:
    pass


def _service():
    repo = _Repo()
    actions = _ActionRepo()
    svc = ActionCompletionEvidenceService(
        _DB(), repository=repo, action_repository=actions,
        analysis_repository=_AnalysisRepo(), registry_adapter=object(),
    )
    svc._context = lambda **kwargs: (
        {"initiated_by_user_id": "initiator"},
        {"scope_version_id": "scope-current", "scope_version_number": 2},
        {"assignment_id": "assignment"},
    )
    return svc, repo, actions


def test_submission_idempotency_replays_before_current_action_or_scope_checks():
    svc, repo, actions = _service()
    payload = {
        "evidence_link_ids": ["evidence-link:abc"],
        "submission_rationale": "The action owner has completed the approved acceptance criteria.",
        "idempotency_key": "submission-replay-0001",
    }
    expected_hash = sha256_json({
        "action_id": "action-1", "action_version": 1,
        "evidence_link_ids": payload["evidence_link_ids"],
        "submission_rationale": payload["submission_rationale"],
    })
    repo.submission_replay = {
        "submission_id": "submission-1", "action_version": 1,
        "submission_payload_hash": expected_hash, "submitted_by_user_id": "owner",
        "action_id": "action-1",
    }
    repo.submission = {"submission_id": "submission-1", "action_version": 1, "evidence": [{"evidence_link_id": "evidence-link:abc"}]}
    result = svc.submit_completion_evidence(
        workspace_id=1, investigation_id="case-1", action_id="action-1",
        payload=payload, actor_id="owner", purpose="Owner completion evidence submission",
    )
    assert result["submission_id"] == "submission-1"
    assert not actions.calls
    assert [name for name, _ in repo.calls] == ["lock", "find_submission_replay", "get_submission"]


def test_validation_idempotency_replays_for_previously_validated_immutable_submission():
    svc, repo, actions = _service()
    payload = {
        "submission_id": "submission-1", "decision": "ACCEPT",
        "validation_rationale": "The exact canonical evidence supports the action acceptance criteria.",
        "idempotency_key": "validation-replay-0001",
    }
    expected_hash = sha256_json({
        "action_id": "action-1", "action_version": 1,
        "submission_id": "submission-1", "decision": "ACCEPT",
        "rationale": payload["validation_rationale"], "validator": "reviewer",
    })
    repo.submission = {
        "submission_id": "submission-1", "action_version": 1,
        "submitted_by_user_id": "owner", "evidence": [{"evidence_link_id": "evidence-link:abc"}],
    }
    repo.validation_replay = {
        "validation_id": "validation-1", "action_id": "action-1", "submission_id": "submission-1",
        "validator_user_id": "reviewer", "validation_payload_hash": expected_hash,
    }
    result = svc.validate_completion_evidence(
        workspace_id=1, investigation_id="case-1", action_id="action-1",
        payload=payload, actor_id="reviewer", purpose="Independent action completion validation",
    )
    assert result["validation_id"] == "validation-1"
    assert not actions.calls


def test_resolution_idempotency_replays_after_later_action_state_changes():
    svc, repo, actions = _service()
    payload = {
        "resolution_status": "RESOLVED",
        "resolution_rationale": "The accepted completion evidence established the issue resolution criteria.",
        "idempotency_key": "resolution-replay-0001",
    }
    expected_hash = sha256_json({
        "action_id": "action-1", "action_version": 1,
        "resolution_status": "RESOLVED", "rationale": payload["resolution_rationale"],
        "assessor": "independent-manager",
    })
    repo.resolution_replay = {
        "resolution_assessment_id": "resolution-1", "action_id": "action-1", "action_version": 1,
        "resolution_status": "RESOLVED", "resolution_rationale": payload["resolution_rationale"],
        "assessed_by_user_id": "independent-manager", "assessment_payload_hash": expected_hash,
    }
    result = svc.assess_issue_resolution(
        workspace_id=1, investigation_id="case-1", action_id="action-1",
        payload=payload, actor_id="independent-manager", purpose="Independent issue resolution assessment",
    )
    assert result["resolution_assessment_id"] == "resolution-1"
    assert not actions.calls
