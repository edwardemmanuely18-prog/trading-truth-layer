from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import administration_v2 as administration_routes
from app.services.administration_v2.iean import submission_service as submission_module
from app.services.administration_v2.iean.contracts import AssuranceState
from app.services.administration_v2.iean.submission_service import SubmissionService


class _Query:
    def __init__(self, result):
        self.result = result

    def filter(self, *args, **kwargs):
        return self

    def populate_existing(self):
        return self

    def with_for_update(self):
        return self

    def first(self):
        return self.result


class _FinalizeSession:
    def __init__(self, query_results, events):
        self._query_results = list(query_results)
        self.events = events
        self.commits = 0
        self.rollbacks = 0
        self.refreshes = 0

    def query(self, _model):
        if not self._query_results:
            raise AssertionError("Unexpected ORM query in finalize integration test")
        return _Query(self._query_results.pop(0))

    def commit(self):
        self.commits += 1
        self.events.append(("db_commit", self.commits))

    def rollback(self):
        self.rollbacks += 1
        self.events.append(("db_rollback", self.rollbacks))

    def refresh(self, _instance):
        self.refreshes += 1
        self.events.append(("db_refresh", self.refreshes))


class _LifecycleRecorder:
    def __init__(self, events):
        self.events = events

    def transition_submission(self, old_state, new_state):
        self.events.append(("submission_transition", str(old_state), str(new_state)))

    def transition_request(self, old_state, new_state):
        self.events.append(("request_transition", str(old_state), str(new_state)))


class _AuthorizationRecorder:
    def __init__(self, events):
        self.events = events

    def require_external_submission(self, **kwargs):
        self.events.append(("external_authorization", kwargs))


def _make_finalize_harness(monkeypatch, *, handoff_error=None, publisher_result=False):
    events = []

    session = SimpleNamespace(
        session_id="SES-APP-INTEGRATION-001",
        status="ACTIVE",
        completed_at=None,
        last_seen_at=None,
    )
    invitation = SimpleNamespace(invitation_id="INV-APP-INTEGRATION-001")
    request = SimpleNamespace(
        request_id="REQ-APP-INTEGRATION-001",
        participant_id="EPN-APP-INTEGRATION-001",
        evidence_class="REVIEW",
        status="ACCEPTED",
        revision=0,
        updated_at=None,
    )
    participant = SimpleNamespace(participant_id="EPN-APP-INTEGRATION-001")
    submission = SimpleNamespace(
        submission_id="SUB-APP-INTEGRATION-001",
        request_id=request.request_id,
        participant_id=participant.participant_id,
        evidence_class="REVIEW",
        status="STARTED",
        assurance_state="NOT_ASSESSED",
        canonicalization_state=None,
        canonical_evidence_id=None,
        artifact_metadata_json={"iean": {"session_id": session.session_id}},
        raw_payload_json={},
        attestation_payload_json=None,
        assurance_report_json=None,
        content_hash=None,
        submitted_at=None,
        updated_at=None,
        revision=0,
    )

    db = _FinalizeSession([submission, None], events)
    service = SubmissionService(db)
    service.authorization = _AuthorizationRecorder(events)
    service.lifecycle = _LifecycleRecorder(events)
    service._lock_session_context = lambda _token: (session, invitation, request, participant)

    assessed_at = datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc)
    assurance = SimpleNamespace(
        state=AssuranceState.PASSED,
        checks={"fixture_check": True},
        warnings=[],
        failures=[],
        assessed_at=assessed_at,
    )
    monkeypatch.setattr(
        submission_module.SubmissionAssuranceService,
        "assess",
        staticmethod(lambda **_kwargs: assurance),
    )
    monkeypatch.setattr(
        submission_module.AttestationService,
        "build",
        staticmethod(lambda **_kwargs: {"attestation": "test-fixture"}),
    )

    def synchronize_submission(**kwargs):
        events.append(("uea_handoff", kwargs["submission"].submission_id))
        if handoff_error is not None:
            raise handoff_error
        return {"canonical_evidence_id": "CANONICAL-APP-INTEGRATION-001"}

    monkeypatch.setattr(
        submission_module.IEANUEABridge,
        "synchronize_submission",
        staticmethod(synchronize_submission),
    )

    def restore_rls_context(_db, **kwargs):
        events.append(("restore_external_rls_scope", kwargs))

    monkeypatch.setattr(submission_module, "set_rls_context", restore_rls_context)

    def publish_registration(_db, *, submission_id):
        events.append(("publish_registration", submission_id))
        return publisher_result

    monkeypatch.setattr(
        submission_module,
        "publish_iean_submission_registered_best_effort",
        publish_registration,
    )

    return service, db, submission, request, session, events


def test_finalize_publishes_only_after_successful_uea_and_registered_commit(monkeypatch):
    service, db, submission, request, _session, events = _make_finalize_harness(
        monkeypatch,
        publisher_result=False,  # best-effort failure must not fail canonical registration
    )

    result = service.finalize(
        session_token_hash="a" * 64,
        submission_id=submission.submission_id,
        payload={"evidence_text": "non-sensitive test fixture"},
    )

    assert result is submission
    assert submission.status == "CANONICALIZED"
    assert submission.canonicalization_state == "REGISTERED"
    assert submission.canonical_evidence_id == "CANONICAL-APP-INTEGRATION-001"
    assert request.status == "REGISTERED"
    assert db.commits == 2
    assert db.rollbacks == 0

    names = [event[0] for event in events]
    uea_index = names.index("uea_handoff")
    registered_commit_index = names.index("db_commit", names.index("db_commit") + 1)
    registered_refresh_index = names.index("db_refresh", names.index("db_refresh") + 1)
    rls_index = names.index("restore_external_rls_scope")
    publish_index = names.index("publish_registration")

    assert names.index("db_commit") < uea_index
    assert uea_index < registered_commit_index
    assert registered_commit_index < registered_refresh_index < rls_index < publish_index
    assert events[rls_index][1] == {"iean_session_id": "SES-APP-INTEGRATION-001"}
    assert events[publish_index][1] == "SUB-APP-INTEGRATION-001"


def test_finalize_uea_failure_never_publishes_registration(monkeypatch):
    service, db, submission, request, _session, events = _make_finalize_harness(
        monkeypatch,
        handoff_error=RuntimeError("synthetic UEA failure"),
    )

    with pytest.raises(RuntimeError, match="IEAN.*canonicalization failed"):
        service.finalize(
            session_token_hash="b" * 64,
            submission_id=submission.submission_id,
            payload={"evidence_text": "non-sensitive test fixture"},
        )

    assert submission.status == "REJECTED"
    assert submission.canonicalization_state == "FAILED"
    assert submission.canonical_evidence_id is None
    assert request.status == "FAILED"
    assert db.commits == 2
    assert db.rollbacks == 0
    assert not any(event[0] == "publish_registration" for event in events)
    assert not any(event[0] == "restore_external_rls_scope" for event in events)


class _ReviewSession:
    def __init__(self, events):
        self.events = events
        self.audit_event = None
        self.commits = 0
        self.rollbacks = 0

    def add(self, instance):
        self.audit_event = instance
        self.events.append(("audit_add", instance))

    def flush(self):
        assert self.audit_event is not None
        self.audit_event.id = 9876
        self.events.append(("audit_flush", self.audit_event.id))

    def commit(self):
        self.commits += 1
        self.events.append(("audit_commit", self.commits))

    def refresh(self, instance):
        assert instance is self.audit_event
        self.events.append(("audit_refresh", instance.id))


class _ReviewAuthorization:
    def __init__(self, events):
        self.events = events

    def require_submission_review(self, **kwargs):
        self.events.append(("review_authorization", kwargs))


class _ReviewSubmissionService:
    def __init__(self, events, rows):
        self.events = events
        self.rows = rows

    def list_submissions(self, **kwargs):
        self.events.append(("list_submissions", kwargs))
        return self.rows


def test_review_route_commits_authoritative_audit_before_best_effort_publisher(monkeypatch):
    events = []
    db = _ReviewSession(events)
    current_user = SimpleNamespace(id=1)
    submission_id = "SUB-REVIEW-APP-INTEGRATION-001"
    rows = [{"submission_id": submission_id}]

    monkeypatch.setattr(
        administration_routes,
        "_actor_auth",
        lambda _db, _workspace_id, _user: _ReviewAuthorization(events),
    )
    monkeypatch.setattr(
        administration_routes,
        "SubmissionService",
        lambda _db: _ReviewSubmissionService(events, rows),
    )

    from app.services.audit_service import log_audit_event

    monkeypatch.setattr(administration_routes, "log_audit_event", log_audit_event)

    def publish_review(_db, *, audit_event_id):
        events.append(("publish_review", audit_event_id))
        return False  # publication failure must not erase or reject the audit review

    monkeypatch.setattr(
        administration_routes,
        "publish_iean_submission_review_best_effort",
        publish_review,
    )

    payload = administration_routes.SubmissionReviewPayload(
        decision=" accepted ",
        note="fixture note retained only in authoritative audit content",
    )

    response = administration_routes.review_submission(
        workspace_id=1,
        submission_id=submission_id,
        payload=payload,
        db=db,
        current_user=current_user,
    )

    assert response == {
        "submission_id": submission_id,
        "review_recorded": True,
        "decision": "ACCEPTED",
    }
    assert db.commits == 1
    assert db.rollbacks == 0

    names = [event[0] for event in events]
    audit_commit_index = names.index("audit_commit")
    publish_index = names.index("publish_review")
    assert audit_commit_index < publish_index
    assert events[publish_index][1] == 9876

    audit_instance = db.audit_event
    persisted_state = json.loads(audit_instance.new_state)
    assert persisted_state["decision"] == "ACCEPTED"
    assert persisted_state["note"] == "fixture note retained only in authoritative audit content"


def test_review_route_does_not_audit_or_publish_when_submission_is_missing(monkeypatch):
    events = []
    db = _ReviewSession(events)
    current_user = SimpleNamespace(id=1)

    monkeypatch.setattr(
        administration_routes,
        "_actor_auth",
        lambda _db, _workspace_id, _user: _ReviewAuthorization(events),
    )
    monkeypatch.setattr(
        administration_routes,
        "SubmissionService",
        lambda _db: _ReviewSubmissionService(events, []),
    )

    def unexpected_audit(*_args, **_kwargs):
        raise AssertionError("Audit must not be written for a missing submission")

    def unexpected_publish(*_args, **_kwargs):
        raise AssertionError("Notification must not be published for a missing submission")

    monkeypatch.setattr(administration_routes, "log_audit_event", unexpected_audit)
    monkeypatch.setattr(
        administration_routes,
        "publish_iean_submission_review_best_effort",
        unexpected_publish,
    )

    payload = administration_routes.SubmissionReviewPayload(decision="REJECTED")

    with pytest.raises(HTTPException) as exc:
        administration_routes.review_submission(
            workspace_id=1,
            submission_id="SUB-MISSING-APP-INTEGRATION-001",
            payload=payload,
            db=db,
            current_user=current_user,
        )

    assert exc.value.status_code == 404
    assert db.commits == 0
    assert db.audit_event is None


@pytest.mark.parametrize(
    ("raw_decision", "expected"),
    [
        ("ACCEPTED", "ACCEPTED"),
        (" rejected ", "REJECTED"),
        ("More_Information_Required", "MORE_INFORMATION_REQUIRED"),
    ],
)
def test_review_decision_normalization_is_applied_at_api_boundary(raw_decision, expected):
    payload = administration_routes.SubmissionReviewPayload(decision=raw_decision)
    assert payload.decision == expected


def test_review_decision_rejects_values_outside_approved_disposition_vocabulary():
    with pytest.raises(ValueError):
        administration_routes.SubmissionReviewPayload(decision="CANONICAL_EVIDENCE_VERIFIED")
