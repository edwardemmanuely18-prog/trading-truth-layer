from __future__ import annotations

from app.services.investigation_center_v2.repositories.action_completion_repository import ActionCompletionRepository


class _FakeResult:
    def mappings(self):
        return self

    def first(self):
        return None

    def all(self):
        return []


class _FakeDB:
    def __init__(self):
        self.calls = []

    def execute(self, statement, params=None):
        self.calls.append((str(statement), dict(params or {})))
        return _FakeResult()


def test_submission_repository_generates_required_completion_evidence_primary_key():
    db = _FakeDB()
    repo = ActionCompletionRepository(db)
    repo.create_submission(
        workspace_id=1, investigation_id="case-1", action_id="action-1",
        action_version=1, scope_version_id="scope-1", scope_version_number=1,
        submission_id="submission-1", actor_id="owner-1", assignment_id="assignment-1",
        rationale="The assigned owner has completed all required acceptance criteria.",
        payload_hash="a" * 64, idempotency_key="submit-action-0001",
        evidence_links=[{
            "evidence_link_id": "evidence-link-1", "canonical_evidence_id": "registry-evidence-1",
            "evidence_version": 3, "evidence_type": "DOCUMENT", "evidence_hash": "b" * 64,
            "registry_lifecycle": "ACTIVE",
            "identity_snapshot": {"canonical_evidence_id": "registry-evidence-1", "evidence_version": 3},
        }],
    )
    assert len(db.calls) == 2
    evidence_sql, evidence_params = db.calls[1]
    assert "completion_evidence_id" in evidence_sql
    assert evidence_params["evidence_id"].startswith("iis-action-completion-evidence:")
    assert evidence_params["canonical_id"] == "registry-evidence-1"


def test_no_registry_payload_column_is_used_for_completion_evidence():
    db = _FakeDB()
    repo = ActionCompletionRepository(db)
    repo.create_submission(
        workspace_id=1, investigation_id="case-1", action_id="action-1",
        action_version=1, scope_version_id="scope-1", scope_version_number=1,
        submission_id="submission-1", actor_id="owner-1", assignment_id="assignment-1",
        rationale="The assigned owner has completed all required acceptance criteria.",
        payload_hash="a" * 64, idempotency_key="submit-action-0001", evidence_links=[{
            "evidence_link_id": "evidence-link-1", "canonical_evidence_id": "registry-evidence-1",
            "evidence_version": 3, "evidence_type": "DOCUMENT", "evidence_hash": "b" * 64,
            "registry_lifecycle": "ACTIVE", "identity_snapshot": {"canonical_evidence_id": "registry-evidence-1"},
        }],
    )
    evidence_sql = db.calls[1][0].lower()
    assert "canonical_payload" not in evidence_sql
    assert "artifact_bytes" not in evidence_sql
    assert "raw_content" not in evidence_sql
